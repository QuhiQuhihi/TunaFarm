"""Identity-bound filing cover supplements, separate from selected statement rows."""
from collections import defaultdict
from datetime import date
import hashlib
import json
from pathlib import Path
import re
from unicodedata import normalize

import duckdb
import market_kr
import market_source as source


_ORIGINAL = re.compile(r"정정대상공시서류의최초제출일(?:자)?:?")
_FORM = re.compile(r"(?:사업|반기|분기|감사|검토)보고서")
_DAY = re.compile(r"([12][0-9]{3})(?:년([0-9]{1,2})월([0-9]{1,2})일|([./-])([0-9]{1,2})\4([0-9]{1,2})\.?)")


def _original_filed(blocks, header):
    """Read the labelled field on an amendment cover, never an inferred earlier filing."""
    if not header["amendment"] or not any("최" in b for b in blocks):
        return None
    # Older paragraph covers combine items 1-3. Newer versions put them in
    # separate tables. Keep the correction details themselves outside the field.
    parts = [normalize("NFKC", market_kr._plain(b)).replace(" ", "") for b in blocks]
    if "정정신고" not in re.sub(r"정정신고\(보고\)-[^가-힣]*대표이사등의확인\.LCOMMON", "", parts[0].upper()):
        return None
    dates = set()
    for i, part in enumerate(parts):
        for field in _ORIGINAL.finditer(part):
            # A later attached audit report can carry its own first-submission
            # date. It cannot supply a missing date or contradict the cover.
            if i >= 10 and not dates:
                return None
            before = "".join(parts[:i]) + part[:field.start()]
            target = before.rpartition("정정대상공시서류:")[2] if "정정대상공시서류:" in before else ""
            if any(form != header["form"] for form in _FORM.findall(target)):
                return None
            value = part[field.end():] or next((s for s in parts[i+1:] if s), "")
            value = re.split(r"(?:[34][.)])?정정(?:사항|사유)|(?:2[.)])?정정대상공시서류", value, 1)[0]
            match = _DAY.fullmatch(value)
            if not match:
                return None
            try:
                original = date(int(match[1]), int(match[2] or match[5]), int(match[3] or match[6]))
            except ValueError:
                return None
            if original.isoformat() > header["filed"] or (header["term"] and original <= header["term"][1]):
                return None
            dates.add(original.isoformat())
    return dates.pop() if len(dates) == 1 else None


def covers(rows, jobs):
    result = {}
    for sym, acc, blocks in rows:
        job=jobs.get(sym)
        if not job or not re.fullmatch(r"\d{14}",acc or ""):
            continue
        blocks = [b for b in blocks if b]
        header = market_kr._cover(blocks,job["issuer_id"],acc)
        if not header:
            continue
        original = _original_filed(blocks,header)
        interval=header.pop("term")
        result[acc]=dict(job=job["id"],accession=acc,form=header["form"],amendment=header["amendment"],
                         period_end=interval[1].isoformat() if interval else None,
                         period_start=interval[0].isoformat() if interval else None)
        if original:
            result[acc]["original_filed"] = original
    # The printed date is evidence, not a link. The version resolver separately
    # requires an unambiguous original with matching issuer, form and period.
    return result


def korea(plan):
    jobs = [j for j in plan["jobs"] if j["country"]=="kr" and j["panel"]]
    dest=source.ROOT/"headers-v3"
    dest.mkdir(exist_ok=True)
    headers={}
    pending=[]
    for j in jobs:
        spec=j["panel"]
        path=source.target("kr",spec)
        if not path.is_file():
            continue
        cache=dest/(spec["sha"]+".json")
        if cache.is_file() and not cache.is_symlink():
            records = json.loads(cache.read_bytes())
            # A revision may change the symbol-to-issuer mapping even if the
            # panel bytes did not change. Never inherit another issuer's dates.
            if all(record["job"] == j["id"] and record["accession"] == acc
                   for acc, record in records.items()):
                headers.update(records)
            continue
        pending.append(j)
    with duckdb.connect(config={"threads":3,"memory_limit":"1GB","autoinstall_known_extensions":False,
                                "autoload_known_extensions":False}) as db:
        for i in range(0,len(pending),15):
            group=pending[i:i+15]
            paths={}
            for j in group:
                file=source.target("kr",j["panel"])
                if file.is_symlink() or hashlib.sha256(file.read_bytes()).hexdigest()!=file.stem:
                    raise ValueError("공시 표지 파일 검증 실패")
                paths[str(file)]=j
            rows=db.execute("""SELECT filename,corp,rceptNo,list(contentRaw ORDER BY blockOrder)
                  FROM read_parquet(?,filename=true,union_by_name=true)
                  WHERE coalesce(chapter,'')='' AND blockOrder<100 AND rceptNo IS NOT NULL
                  GROUP BY 1,2,3""",[list(paths)]).fetchall()
            by_file=defaultdict(list)
            for path,sym,acc,parts in rows:
                by_file[str(Path(path))].append((sym,acc,parts))
            for path,job in paths.items():
                records=covers(by_file[path],{job["symbol"]:job})
                if records:
                    source.save(dest/(job["panel"]["sha"]+".json"),records)
                    headers.update(records)
            if i%150==0:
                print("covers",i,len(headers),sum(x["amendment"] for x in headers.values()),flush=True)
    return headers


if __name__=="__main__":
    p=json.loads((source.ROOT/"plan.json").read_bytes())
    headers=korea(p)
    print("complete",len(headers),sum(x["amendment"] for x in headers.values()))
