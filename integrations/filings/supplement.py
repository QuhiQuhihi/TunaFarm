"""Index independently filed Korean audit reports without borrowing periodic report facts."""
from collections import Counter
import gzip
import json
from pathlib import Path
import re

import market_job
import market_source as source
from notice_filter import exclusion_reason
import us


def classify(title):
    compact="".join(title.split())
    if exclusion_reason(title):
        return None
    label=re.sub(r"^\[(?:기재정정|첨부정정|첨부추가|정정)\]","",compact)
    if re.fullmatch(r"(?:연결)?감사보고서\(\d{4}\.\d\d\)",label):
        return "연결감사보고서" if label.startswith("연결") else "감사보고서"
    if re.fullmatch(r"감사보고서제출(?:\(.+\))?",label):
        return "감사보고서제출"
    if (label.startswith("기타경영사항(자율공시)") and "감사보고서" in label
            and "제출" in label and ("지연" in label or "연기" in label)):
        return "감사보고서 제출 지연"
    return None


def records(key, docs, extractor, counts):
    items=[]
    for doc in docs:
        title=doc["form"]
        label=classify(title)
        if label is None or "자회사의주요경영사항" in "".join(title.split()):
            counts["withheld_title"]+=1
            continue
        if key!="kr-"+doc["issuer_id"]:
            raise ValueError("감사 제출인 확인 필요")
        item={k:doc[k] for k in ("issuer_id","symbol","accession","filed","name",
                                 "source_path","source_url","sha256")}
        if doc["source_path"].startswith("dart/direct/"):
            item.update(main_sha=doc["main_sha"],dcmNo=doc["dcmNo"])
            counts["official_dart"]+=1
        fragments=extractor.extract(doc)
        dates=extractor.period(doc)
        allowed={"period_start","period_end","original_filed"}
        if not dates.keys()<=allowed:
            raise ValueError("감사 기간 필드 확인 필요")
        item.update(dates,parts=fragments,form=label,report_name=title,
                    amendment=title.startswith("[") and ("정정" in title or "첨부추가" in title))
        counts[label]+=1
        counts["passages"]+=len(fragments)
        counts["searchable" if fragments else "no_passage"]+=1
        if fragments:
            counts[label+"_searchable"]+=1
        items.append(item)
    return sorted(items,key=lambda d:d["accession"])


def run(plan):
    import audit_sources
    import audit_standalone
    groups=audit_sources.run(plan)
    code=us.digest(b"\n".join(Path(f).read_bytes() for f in
                (__file__,audit_standalone.__file__,audit_sources.__file__)))
    meta={k:plan[k] for k in ("rev","created","start","end","price_rows")}
    counts=Counter()
    with market_job.worker() as send:
        send({"action":"evidence_worker"})
        send({"index":True})
        for key,path in sorted(groups.items()):
            data=json.loads(gzip.decompress(path.read_bytes()))
            items=records(key,data,audit_standalone,counts)
            if not items:
                continue
            r=send({"supplement":dict(meta=meta,parser=code,job="audit-"+key,records=items)})
            counts["issuers"]+=1
            counts["cached"]+=r.get("cached",0)
            if counts["issuers"]%300==0:
                print("Audit filings",dict(counts),flush=True)
        send({"refresh":True})
    report=dict(meta,checked_at=source.now(),counts=counts,parser=code)
    source.save(source.ROOT/"audit-supplement.json",report)
    print("Audit filings",report,flush=True)
    return report


if __name__=="__main__":
    with market_job.exclusive() as entered:
        if not entered:
            raise RuntimeError("수집 작업이 이미 실행 중입니다.")
        run(market_job.read("plan.json"))
