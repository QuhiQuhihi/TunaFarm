"""Incremental filings import. The Windows schedule and interactive runs share a local lock."""
import argparse
from collections import Counter, defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1]/"src")]
import market_source as source
import market_kr
import market_us
import us

ROOT = source.ROOT
HOME = ROOT.parent


def read(name):
    return json.loads((ROOT/name).read_bytes())


@contextmanager
def exclusive():
    import msvcrt
    ROOT.mkdir(exist_ok=True, parents=True)
    with (ROOT/"job.lock").open("a+b") as lock:
        try:
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)


def command():
    return ["docker","compose","-f",str(HERE/"compose.yaml"),"run","--rm","--no-deps","-T","tool"]


@contextmanager
def worker():
    env = dict(os.environ,FILINGS_HOME=HOME.as_posix())
    with subprocess.Popen(command(),env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
        def send(item):
            proc.stdin.write(us.encode(item)+b"\n")
            proc.stdin.flush()
            line=proc.stdout.readline()
            if not line:
                raise RuntimeError("공시 DB 연결이 끊겼습니다.")
            return json.loads(line)
        try:
            yield send
        finally:
            proc.stdin.close()
            if proc.wait(timeout=180):
                raise RuntimeError("DB 작업 종료 상태 확인 필요")


def paths(job):
    return [source.target(job["country"],job[k]) if job[k] else None for k in ("finance","panel")]


def load_docs(meta,job):
    import insights
    from notice_filter import exclusion_reason
    files=paths(job)
    for p in files:
        if p and (p.is_symlink() or us.digest(p.read_bytes())!=p.stem):
            raise ValueError("unverified_file")
    reader = market_kr if job["country"]=="kr" else market_us
    if (job["panel"] or {}).get("path","").startswith("edgar/docs/"):
        import market_us_docs as reader
    docs=reader.read(job["symbol"],job["issuer_id"],*files,meta["start"],meta["end"])
    if job["country"]=="kr":
        docs=[doc for doc in docs if not exclusion_reason(doc.get("report_name") or doc["form"],
                                                          doc.get("kind_form",""))]
    if not docs:
        raise ValueError("no_verified_filings")
    insights.analyze(docs)
    return docs


def legacy(send):
    import insights
    groups=defaultdict(list)
    for cc in ("kr","us"):
        for file in (HOME/cc).glob("*.json"):
            if not file.stem.replace("-","").isdigit():
                continue
            raw=file.read_bytes()
            d=json.loads(raw)
            if d.get("sections") and d.get("accession")==file.stem:
                d["extract"]=us.digest(raw)
                d["facts"]=[]
                groups[d["issuer_id"]].append(d)
    for docs in groups.values():
        insights.analyze(docs)
        result=send({"legacy":{d["accession"]:{"extract":d["extract"],"insight":d["insight"]}
                              for d in docs if d.get("insight")}})
        if not result.get("ok"):
            raise RuntimeError(result.get("error"))


def summarize(plan,active,errors):
    counts={"kr":Counter(),"us":Counter()}
    for job in plan["jobs"]:
        if row:=active.get(job["id"]):
            group=counts[job["country"]]
            group.update(row["counts"])
            group["issuers"]+=1
            group["with_text"]+=int(row["counts"]["text"]>0)
            group["with_joint"]+=int(row["counts"]["joint"]>0)
    listing=defaultdict(Counter)
    for r in plan["listings"]:
        reason=r["reason"]
        if r["job"] in active:
            totals=active[r["job"]]["counts"]
            reason="joint" if totals["joint"] else "text" if totals["text"] else "finance"
        elif r["job"] in errors:
            reason="held"
        listing[r["country"]][reason]+=1
    return dict(counts=counts,listings=listing)


def fingerprint(job,code,meta):
    return us.digest(us.encode([job,code,meta["start"],meta["end"]]))


def sync(plan, follow=False, download=None, limit=None, do_legacy=True):
    meta={k:plan[k] for k in ("rev","start","end","price_rows","created","market")}
    meta["loaded"]=source.now()
    code=us.digest(b"\n".join((HERE/name).read_bytes() for name in
        ("market_us.py","market_us_docs.py","market_kr.py","insights.py")))
    errors={}
    with worker() as send, worker() as second, ThreadPoolExecutor(max_workers=2) as writers:
        active=send({"action":"market_worker"})["active"]
        second({"action":"market_worker"})
        if do_legacy:
            legacy(send)
        done=0
        last=time.monotonic()
        jobs=plan["jobs"]
        wanted={j["id"]:fingerprint(j,code,meta) for j in jobs}
        def status(phase):
            result=dict(meta,updated=source.now(),phase=phase,total=len(jobs),saved_this_run=done,
                        errors=errors,**summarize(plan,active,errors))
            source.save(ROOT/"progress.json",result)
            print(result["updated"],phase,done,len(active),len(errors),flush=True)
        status("loading")
        pending=deque()

        def finish():
            nonlocal done,last
            key,future=pending.popleft()
            result=future.result()
            if result.get("error"):
                errors[key]=result
                print(key,result,flush=True)
                if sum(isinstance(error,dict) for error in errors.values())>=5:
                    status("db_error")
                    raise RuntimeError("DB에 공시 저장 실패")
                return
            done+=1
            active[key]=result
            if done==1 or time.monotonic()-last>=15:
                status("loading")
                last=time.monotonic()

        channels=(send,second)
        while True:
            waiting=False
            for job in jobs:
                key=job["id"]
                if active.get(key,{}).get("fingerprint")==wanted[key] or key in errors:
                    continue
                if not all(p is None or p.is_file() for p in paths(job)):
                    waiting=True
                    continue
                if shutil.disk_usage(ROOT).free<40*1024**3:
                    status("low_disk")
                    raise RuntimeError("남은 저장 공간 확인 필요")
                try:
                    docs=load_docs(meta,job)
                except (ValueError,OSError,source.duckdb.Error,ArithmeticError,KeyError,TypeError) as e:
                    errors[key]=str(e)[:100] if isinstance(e,ValueError) else type(e).__name__
                    continue
                if len(pending)==len(channels):
                    finish()
                payload=dict(meta=meta,item=dict(job=job,docs=docs,fingerprint=wanted[key]))
                pending.append((key,writers.submit(channels[0],payload)))
                channels=channels[::-1]
                if limit and done+len(pending)>=limit:
                    break
            while pending:
                finish()
            if limit and done>=limit:
                send({"refresh":True})
                status("sample")
                return True
            if not waiting or not follow:
                break
            if download is not None and download.done():
                download.result()
                follow=False
                continue
            if download is None:
                log=read("download.json")
                if log.get("stop") or sum(log["summary"].values())>=log["total"] or (
                        time.time()-(ROOT/"download.json").stat().st_mtime>300):
                    follow=False
                    continue
            time.sleep(5)
        if not send({"refresh":True}).get("ok"):
            raise RuntimeError("색인 공개 확인 필요")
        status("incomplete" if waiting else "loaded_with_gaps" if errors else "loaded")
        return not waiting and not any(isinstance(v,dict) for v in errors.values())


def refresh_evidence(plan, download_ok):
    import accounting
    import notice_check
    accounting.run(plan)
    if download_ok:
        # Respect a source stop during the main download.
        import supplement
        _,files=source.catalog(plan["rev"])
        source.Fetch(plan["rev"]).retrieve("reference",files[notice_check.CATALOG])
        checked=notice_check.run(plan)
        print("Screened DART titles",checked["receipts"],checked["excluded"],flush=True)
        supplement.run(plan)
    audit=subprocess.run([sys.executable,"-B","-X","utf8",str(HERE/"run.py"),"evidence-check"],
                         check=True,capture_output=True)
    result=json.loads(audit.stdout)
    source.save(ROOT/"evidence-check.json",result)
    print("Verified accounting sections",result["checked_sections"],flush=True)
    if not result["complete"]:
        raise RuntimeError("처리되지 않은 회계 자료판이 있습니다.")


def main():
    parser=argparse.ArgumentParser()
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--daily",action="store_true")
    mode.add_argument("--check",action="store_true")
    mode.add_argument("--follow",action="store_true")
    mode.add_argument("--resume",action="store_true")
    parser.add_argument("--limit",type=int)
    parser.add_argument("--skip-legacy",action="store_true")
    args=parser.parse_args()
    if args.check:
        import insights
        snap,rows=source.listings()
        print(snap,len(rows))
        with worker() as send:
            print("DB issuers",len(send({"action":"market_worker"})["active"]))
        return 0
    with exclusive() as entered:
        if not entered:
            print("기존 수집 작업 실행 중")
            return 0
        if args.daily or args.resume:
            plan=source.prepare() if args.daily else read("plan.json")
            with ThreadPoolExecutor(max_workers=1) as pool:
                task=pool.submit(source.download,plan)
                ok=sync(plan,True,task)
                download_ok=task.result()
                success=download_ok and ok
            audit=subprocess.run([sys.executable,"-B","-X","utf8",str(HERE/"run.py"),"market-check"],
                                 check=True,capture_output=True)
            verified=json.loads(audit.stdout)
            source.save(ROOT/"verified.json",verified)
            print("Verified",verified["checked_text"],verified["checked_facts"],flush=True)
            refresh_evidence(plan,download_ok)
            return 0 if success else 1
        return 0 if sync(read("plan.json"),args.follow,limit=args.limit,
                         do_legacy=not args.skip_legacy) else 1


if __name__=="__main__":
    raise SystemExit(main())
