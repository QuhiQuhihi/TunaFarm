"""Versioned, public issuer files for the non-fund listings in the local market snapshot."""

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
from threading import Event, Lock
import time
from urllib.error import HTTPError
from urllib.request import Request, build_opener
from uuid import uuid4

import duckdb
import us

ROOT = Path(os.environ["LOCALAPPDATA"]) / "Tuna Farm/Filings/market"
MARKET = Path("C:/workspace/tuna/stock_etf_history")
HOME = f"https://huggingface.co/datasets/{us.REPO}/resolve/"
PIN = re.compile("[a-f0-9]{40}")
FOCUS = ("005930","AAPL","000660","MSFT","035420","NVDA","035720","GOOGL","005380","TSLA",
         "207940","META","373220","AMZN","068270","AMD","012450","PLTR","018260","AAON")
TIMEOUT = 60


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    us.save(path, us.encode(obj))


def catalog(rev=None):
    if rev is None:
        rev = json.loads(us.get(f"https://huggingface.co/api/datasets/{us.REPO}?expand=sha"))["sha"]
    if not PIN.fullmatch(rev):
        raise ValueError("공개 자료판 식별자 오류")
    file = ROOT/(rev+".json.gz")
    if file.exists():
        raw = gzip.decompress(file.read_bytes())
    else:
        raw = us.get(f"https://huggingface.co/api/datasets/{us.REPO}/revision/{rev}?blobs=true")
    meta = json.loads(raw)
    if meta["id"] != us.REPO or meta["sha"] != rev or meta["cardData"]["license"] != "cc-by-4.0":
        raise ValueError("DartLab 출처 또는 이용 조건 확인 필요")
    if not file.exists():
        us.save(file,gzip.compress(raw,compresslevel=1,mtime=0))
    files = {}
    for row in meta["siblings"]:
        if not row["rfilename"].endswith(".parquet") or "lfs" not in row:
            continue
        files[row["rfilename"]] = dict(path=row["rfilename"],sha=row["lfs"]["sha256"],size=row["size"])
    return rev,files


def target(country,spec):
    if country not in ("us","kr","reference") or not us.SHA.fullmatch(spec["sha"]):
        raise ValueError("공시 보관 위치 확인 필요")
    return ROOT/country/(spec["sha"]+".parquet")


class Fetch:
    def __init__(self,rev):
        if not PIN.fullmatch(rev):
            raise ValueError("revision")
        self.rev = rev
        self.stop = Event()
        self.lock = Lock()
        self.last = 0
        self.reason = None

    def retrieve(self, country, spec):
        path = target(country,spec)
        if path.exists() and path.stat().st_size == spec["size"]:
            return path
        limit = 640 if country=="reference" and spec["path"]=="dart/searchCatalog/allFilings/allFilings.catalog_snapshot.parquet" else 96
        if not (0 < spec["size"] <= limit*1024**2 and
                re.fullmatch(r"(dart|edgar|metadata)/[a-zA-Z0-9._/-]+\.parquet",spec["path"])
                and ".." not in spec["path"]):
            raise ValueError("원본 경로 또는 크기 확인 필요")
        with self.lock:
            time.sleep(max(0,.15-(time.monotonic()-self.last)))
            if self.stop.is_set():
                raise RuntimeError(self.reason)
            if shutil.disk_usage(ROOT).free < 40*1024**3:
                self.reason = "low_disk"
                self.stop.set()
                raise RuntimeError(self.reason)
            self.last=time.monotonic()
        temp = path.with_suffix("."+uuid4().hex+".tmp")
        path.parent.mkdir(parents=True,exist_ok=True)
        try:
            req = Request(HOME+self.rev+"/"+spec["path"], headers={"User-Agent":us.AGENT})
            with build_opener(us._MirrorRedirect()).open(req,timeout=TIMEOUT) as r, temp.open("xb") as out:
                h = hashlib.sha256()
                while block:=r.read(256*1024):
                    if out.tell()+len(block)>spec["size"]:
                        raise ValueError("파일 크기 불일치")
                    out.write(block)
                    h.update(block)
                if r.status!=200 or out.tell()!=spec["size"] or h.hexdigest()!=spec["sha"]:
                    raise ValueError("공개 사본 지문 불일치")
            temp.replace(path)
        except HTTPError as e:
            if e.code in (401,403,429):
                self.reason="HTTP_"+str(e.code)
                self.stop.set()
            raise
        finally:
            temp.unlink(missing_ok=True)
        return path


def listings():
    paths = sorted(f for f in MARKET.glob("US_KR_stocks_ETFs_*.sqlite")
                   if re.fullmatch(r"US_KR_stocks_ETFs_\d{4}-\d\d-\d\d_\d{4}-\d\d-\d\d\.sqlite",f.name))
    if not paths:
        raise FileNotFoundError("시세 DB 필요")
    path = paths[-1]
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        start,end,n=db.execute("SELECT min(trade_date),max(trade_date),count(*) FROM prices").fetchone()
        rows = [dict(r) for r in db.execute("""
            SELECT listing_id,country,symbol,name,cik,asset_type,mic,identity,
                   range_start,range_end,is_active_listing,first_date,last_date,listing_source,source_url,reference_name
            FROM listings WHERE country IN ('KR','US') AND asset_type IN ('Stock','DR','Preferred')
            ORDER BY listing_id""")]
    if not n or not rows or start>end:
        raise ValueError("시세 DB 자료 확인 필요")
    return dict(market=path.name,start=start,end=end,price_rows=n),rows


def prepare(rev=None):
    import market_preferred
    import market_us_docs
    ROOT.mkdir(parents=True,exist_ok=True)
    rev, catalog_files=catalog(rev)
    fetch=Fetch(rev)
    meta, rows=listings()
    meta.update(rev=rev,created=now())
    def reference(k,fields):
        path=fetch.retrieve("reference",catalog_files[k])
        if us.digest(path.read_bytes())!=catalog_files[k]["sha"]:
            raise ValueError("기준 파일 지문 불일치")
        with duckdb.connect(":memory:", config={"threads":1}) as db:
            return db.read_parquet(str(path)).select(fields).fetchall()
    corp=reference("metadata/dartList.parquet","stock_code,corp_code,corp_name")
    tickers=reference("edgar/tickers/tickers.parquet","ticker,cik,title")
    ids=defaultdict(list)
    by_id=defaultdict(list)
    for sym,key,name in corp:
        if sym and sym.strip():
            ids[("kr",sym)].append((key,name))
    for sym,key,name in tickers:
        ids[("us",sym)].append((key,name))
        by_id[key].append((sym,name))
    jobs={}
    for row in rows:
        cc=row["country"].lower()
        sym=row["symbol"].replace("/","-") if cc=="us" else row["symbol"]
        row["job"]=None
        row["reason"]="no_verified_identifier"
        matches=ids[cc,sym]
        if cc=="us":
            key=str(row.get("cik") or "")
            if not key.isdigit():
                continue
            key=key.zfill(10)
            if len(matches)==1 and matches[0][0]==key:
                name=matches[0][1]
            else:
                # Search by exact CIK even if a ticker was re-used. Never attach
                # the replacement issuer's panel to that listing.
                options=sorted(by_id[key],key=lambda a:(not bool(catalog_files.get("edgar/panel/"+a[0]+".parquet")),len(a[0]),a[0]))
                sym,name=options[0] if options else (sym,row["name"])
                if not options:
                    sym=""
            finance=catalog_files.get(f"edgar/finance/{key}.parquet")
            panel=catalog_files.get(f"edgar/panel/{sym}.parquet") if sym and finance else None
            if not panel:
                docs=market_us_docs.select(key,row["symbol"].replace("/","-"),by_id,catalog_files)
                if docs:
                    sym,name,panel=docs
                    name=name or row["name"]
            sym=sym or row["symbol"]
        else:
            if len(matches)!=1:
                continue
            key,name=matches[0]
            finance=catalog_files.get(f"dart/finance/{sym}.parquet")
            panel=catalog_files.get(f"dart/panel/{sym}.parquet")
        row["issuer_id"]=key
        if not (finance or panel):
            row["reason"]="no_public_archive"
            continue
        job_id=cc+"-"+key
        row.update(job=job_id, reason="candidate")
        job=dict(id=job_id,country=cc,symbol=sym,issuer_id=key,name=name,finance=finance,panel=panel)
        if (job_id not in jobs or (not jobs[job_id]["panel"] and panel)
                or (panel and sym in FOCUS) or
                (panel and "/panel/" in panel["path"] and "/docs/" in jobs[job_id]["panel"]["path"])):
            jobs[job_id]=job
    def order(job):
        sym=job["symbol"]
        return (FOCUS.index(sym) if sym in FOCUS else len(FOCUS),us.digest(sym.encode())[:12])
    jobs=sorted(jobs.values(),key=order)
    market_preferred.link(rows)
    link_existing(rows,jobs)
    meta.update(listings=rows,jobs=jobs)
    save(ROOT/"plan.json",meta)
    save(ROOT/"plans"/(rev+"-"+meta["end"]+".json"),meta)
    return meta


def link_existing(rows,jobs):
    # Old share classes may lack their own file while a sibling symbol for
    # exactly the same CIK has a document archive.
    ids={j["id"] for j in jobs}
    for r in rows:
        if r["country"]=="US" and r["reason"]=="no_public_archive":
            expected="us-"+r["issuer_id"]
            if expected in ids:
                r.update(job=expected,reason="candidate",issuer_link="same_cik")


def download(plan,workers=12):
    fetch=Fetch(plan["rev"])
    stats=Counter()
    errors={}
    def transfer(job):
        if fetch.stop.is_set():
            return None
        try:
            for field in ("finance","panel"):
                if job[field]:
                    fetch.retrieve(job["country"],job[field])
            return job["id"],"ok"
        except HTTPError as e:
            return job["id"],"HTTP_"+str(e.code)
        except (OSError,ValueError,RuntimeError) as e:
            return job["id"],type(e).__name__
    def report():
        result=dict(rev=plan["rev"],end=plan["end"],updated=now(),summary=dict(stats),
                    total=len(plan["jobs"]),stop=fetch.reason,errors=errors)
        save(ROOT/"download.json",result)
        print(now(),dict(stats),fetch.reason,flush=True)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for pos,item in enumerate(pool.map(transfer,plan["jobs"])):
            if item is None:
                continue
            key,code=item
            stats[code]+=1
            if code!="ok":
                errors[key]=code
            if pos%20==0:
                report()
    report()
    return not errors and not fetch.reason


if __name__=="__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"src"))
    plan=prepare() if "--resume" not in sys.argv else json.loads((ROOT/"plan.json").read_bytes())
    print(plan["rev"],len(plan["listings"]), len(plan["jobs"]),
          Counter((j["country"],bool(j["finance"]),bool(j["panel"])) for j in plan["jobs"]),flush=True)
    if "--plan" not in sys.argv:
        raise SystemExit(0 if download(plan) else 1)
