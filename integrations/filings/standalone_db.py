"""Separate receipt series for Korean audit reports and filing notices."""

from datetime import date
import re

from engine import encode, require, sha
from evidence_db import store_sections


def ingest(con, item):
    """Store only selected public passages. Never link a different filing's numbers."""
    meta, docs, parser=item["meta"], item["records"], item["parser"]
    job=item["job"]
    require(docs and re.fullmatch(r"audit-kr-[0-9]{8}",job)
            and re.fullmatch(r"[a-f0-9]{64}",parser)
            and re.fullmatch(r"[a-f0-9]{40}",meta["rev"]),"감사보고서 출처 오류")
    release="a-"+sha(encode([parser,job,docs]).encode())[:40]
    batch=sha((release+"."+parser).encode())[:40]
    last=con.execute("""SELECT release_id FROM filing_seen WHERE job=%s
                       ORDER BY recorded_at DESC,seq DESC LIMIT 1""",(job,)).fetchone()
    if last and last["release_id"]==release:
        return {"cached":1}
    if con.execute("SELECT 1 FROM accounting_batch WHERE batch=%s",(batch,)).fetchone():
        result={"reactivated":1}
    else:
        con.execute("INSERT INTO release(id,starts,ends,price_rows,feed_version) VALUES(%s,%s,%s,%s,%s)",
                    (release,meta["start"],meta["end"],meta["price_rows"],meta["created"]))
        digests, sections={},{}
        for doc in docs:
            acc, filed, form=doc["accession"],doc["filed"],doc["form"]
            direct=doc["source_path"]==f"dart/direct/{acc}.html"
            if direct:
                require(re.fullmatch("[a-f0-9]{64}",doc["main_sha"]) and
                        re.fullmatch("[0-9]{5,12}",doc["dcmNo"]) and acc[:8]==filed.replace("-",""),
                        "금감원 직접 보관본 확인 필요")
            require(re.fullmatch(r"[0-9]{14}",acc)
                    and meta["start"]<=filed<=meta["end"]
                    and job=="audit-kr-"+doc["issuer_id"] and re.fullmatch("[A-Z0-9]{6}",doc["symbol"])
                    and doc["name"].strip() and (direct or
                         doc["source_path"]=="dart/allFilings/"+filed.replace("-","")+".parquet")
                    and re.fullmatch("[a-f0-9]{64}",doc["sha256"])
                    and doc["source_url"]=="https://dart.fss.or.kr/dsaf001/main.do?rcpNo="+acc,
                    "감사보고서 접수번호·자료판 불일치")
            require(form in ("감사보고서","연결감사보고서","감사보고서제출","감사보고서 제출 지연")
                    and type(doc["amendment"]) is bool and acc not in digests,"감사보고서 유형 오류")
            start,end,original=[doc.get(k) for k in ("period_start","period_end","original_filed")]
            require((not end or date.fromisoformat(end)<date.fromisoformat(filed))
                    and (not start or (end and start<=end))
                    and (not original or (doc["amendment"] and original<=filed and (not end or end<original))),
                    "감사보고서 기간 오류")
            digests[acc]=doc["sha256"]
            parts=doc["parts"]
            narrative=None
            if parts:
                sections[acc]=parts
                url=("https://huggingface.co/datasets/eddmpython/dartlab-data/blob/"
                     +meta["rev"]+"/"+doc["source_path"])
                entry=dict(raw_kind="dartlab_all_filings",mirror_url=url,
                           sha256=doc["sha256"],source_url=doc["source_url"],
                           report_name=doc["report_name"],
                           attribution="DartLab · CC BY 4.0 · 일별 공시 사본에서 감사 관련 문단 선별")
                if direct:
                    entry.update(raw_kind="dart_direct",mirror_url=None,main_sha=doc["main_sha"],
                                 dcmNo=doc["dcmNo"],attribution="금융감독원 DART · 제출 공지 원문 대조")
                narrative=encode(entry)
            con.execute("INSERT INTO filing VALUES(%s,%s,'DART',%s,%s,%s,%s,%s,%s,%s)",
                        (release,acc,doc["issuer_id"],doc["symbol"],doc["name"],filed,form,narrative,len(parts)))
            con.execute("INSERT INTO filing_header VALUES(%s,%s,%s,%s,%s,%s,NULL)",
                        (release,acc,doc["amendment"],start,end,original))
        result=store_sections(con,dict(batch=batch,parser=parser,release=release,docs=sections),
                              digests=digests)
    con.execute("INSERT INTO filing_seen(job,release_id) VALUES(%s,%s)",(job,release))
    return result
