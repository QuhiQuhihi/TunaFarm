"""Build per-accession evidence from already verified public panel files."""
import argparse
from collections import Counter, deque
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import ExitStack
import gzip
import hashlib
import json
from pathlib import Path
import sys
import time

import market_job as m
import market_source as source
import filing_headers
from notice_filter import exclusion_reason
import us

ROOT=source.ROOT
CODE=Path(__file__).with_name("audit_sections.py")
REFINE=Path(__file__).with_name("audit_refine.py")
CACHE=ROOT/"accounting"


def parser_id(country):
    code=CODE.read_bytes()
    if country=="us":
        code+=b"\n"+REFINE.read_bytes()
    return us.digest(code)


def register(send, jobs, plan):
    covers=filing_headers.korea(plan)
    rows=[]
    for name,job in jobs.items():
        for acc,(form,filed,issuer,symbol) in job["receipts"].items():
            dart=len(issuer)==8
            cover=covers.get(acc,{}) if dart else {}
            if cover and (cover["job"]!="kr-"+issuer or cover["form"]!=form):
                cover={}
            amendment=cover.get("amendment") if dart else form.endswith("/A")
            reason=exclusion_reason(form) if dart else None
            rows.append([job["version"],acc,amendment,cover.get("period_start"),cover.get("period_end"),
                         cover.get("original_filed"),reason])
    print("Header registration",send({"headers":rows}),flush=True)


def prepare(arg):
    job,member,parser,batch=arg
    import audit_sections
    if parser_id(job["country"])!=parser:
        raise RuntimeError("추출 코드가 변경되었습니다. 다시 실행하세요.")
    file=CACHE/(batch+".gz")
    if not file.exists():
        panel=m.paths(job)[1]
        if (not panel or panel.is_symlink() or panel.stem!=member["panel_sha"]
                or hashlib.sha256(panel.read_bytes()).hexdigest()!=panel.stem):
            raise ValueError("본문 파일과 자료판 불일치")
        docs=audit_sections.read(job["country"],job["symbol"],job["issuer_id"],panel,
                                 set(member["narrative"]))
        if job["country"]=="us":
            from audit_refine import refine
            docs={acc:[part for section in sections for part in refine(section)]
                  for acc,sections in docs.items()}
        raw=us.encode(dict(batch=batch,parser=parser,release=member["version"],panel_sha=panel.stem,docs=docs))
        us.save(file,gzip.compress(raw,compresslevel=1,mtime=0))
    return batch


def upload(send,batch):
    item=json.loads(gzip.decompress((CACHE/(batch+".gz")).read_bytes()))
    if item["batch"]!=batch:
        raise ValueError("회계 자료판 불일치")
    return send(item)


def run(plan, *, limit=None, headers_only=False, workers=3):
    parsers={key:parser_id(key) for key in ("kr","us")}
    CACHE.mkdir(exist_ok=True,parents=True)
    with ExitStack() as stack:
        send=stack.enter_context(m.worker())
        state=send({"action":"evidence_worker"})
        jobs=state["jobs"]
        register(send,jobs,plan)
        if headers_only:
            return
        done=set(state["batches"])
        targets=[]
        for job in plan["jobs"]:
            member=jobs.get(job["id"])
            if not member or not member["panel_sha"] or not job["panel"]:
                continue
            if member["panel_sha"]!=job["panel"]["sha"]:
                continue  # an older preserved release is still in use
            parser=parsers[job["country"]]
            batch=us.digest((member["version"]+"."+parser).encode())[:40]
            targets.append((job,member,parser,batch))
        pending=[arg for arg in targets if arg[-1] not in done]
        before=len(targets)-len(pending)
        if limit:
            pending=pending[:limit]
        send({"index":True})
        stats=Counter()
        started=last=time.monotonic()
        def progress(phase):
            report=dict(phase=phase,updated=source.now(),parsers=parsers,existing=before,
                        available_issuers=len(targets),added=stats,seconds=round(time.monotonic()-started,1))
            source.save(ROOT/"accounting-progress.json",report)
            print(report,flush=True)
        progress("loading")
        if pending:
            send_b=stack.enter_context(m.worker())
            send_b({"action":"evidence_worker"})
            channels=deque([send,send_b])
            readers=stack.enter_context(ProcessPoolExecutor(max_workers=workers))
            writers=stack.enter_context(ThreadPoolExecutor(max_workers=2))
            reading,writing=deque(),deque()
            def finish():
                stats.update(writing.popleft().result())
                stats["issuers"]+=1
            def dispatch():
                nonlocal last
                if len(writing)==2:
                    finish()
                batch=reading.popleft().result()
                writing.append(writers.submit(upload,channels[0],batch))
                channels.rotate()
                if time.monotonic()-last>20:
                    progress("loading")
                    last=time.monotonic()
            for arg in pending:
                reading.append(readers.submit(prepare,arg))
                if len(reading)>=workers*3:
                    dispatch()
            while reading:
                dispatch()
            while writing:
                finish()
        send({"refresh":True})
        progress("sample" if limit else "indexed")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--limit",type=int)
    parser.add_argument("--headers-only",action="store_true")
    parser.add_argument("--workers",type=int,default=3,choices=range(1,6))
    args=parser.parse_args()
    with m.exclusive() as entered:
        if not entered:
            raise RuntimeError("수집 작업이 이미 실행 중입니다.")
        run(m.read("plan.json"),**vars(args))
