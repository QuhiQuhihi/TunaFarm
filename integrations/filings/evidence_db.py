"""Companion ledger for source vintages and auditor or note passages."""
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path
import json
import re
import sys
import unicodedata

from engine import INDEX, api, encode, require, sha

ACCOUNTING = "tuna-accounting-v1"
SCOPES = {"accounting": ["audit","notes"], "audit":["audit"], "notes":["notes"],
          "boilerplate":["boilerplate"]}
SUPPLEMENTS="""SELECT DISTINCT ON (job) job,release_id FROM filing_seen
             WHERE left(job,9)='audit-kr-' ORDER BY job,recorded_at DESC,seq DESC"""
ALL_ACTIVE="SELECT job,release_id FROM market_active UNION ALL ("+SUPPLEMENTS+")"


def inventory(con):
    con.execute("SELECT pg_advisory_xact_lock(75198612)")
    if not con.execute("SELECT to_regclass('public.accounting_section') AS t").fetchone()["t"]:
        con.execute(Path("/app/evidence.sql").read_text())
    rows=con.execute("""SELECT f.release_id, coalesce(a.job,'pilot') AS job, f.regulator,
        f.symbol, f.issuer_id, f.form,f.accession, f.filed, f.narrative->>'sha256' AS panel_sha,
        h.accession IS NOT NULL AS registered
        FROM filing f LEFT JOIN market_active a USING(release_id)
        LEFT JOIN filing_header h USING(release_id,accession)
        WHERE a.job IS NOT NULL OR f.release_id=(SELECT id FROM active)
        ORDER BY f.release_id,f.filed,f.accession""")
    jobs={}
    for row in rows:
        key=row["job"]
        j=jobs.setdefault(key,dict(version=row["release_id"],receipts={},panel_sha=None,narrative=[]))
        if not row["registered"]:
            j["receipts"][row["accession"]]=[row["form"],str(row["filed"]),row["issuer_id"],row["symbol"]]
        if row["panel_sha"]:
            j["panel_sha"]=row["panel_sha"]
            j["narrative"].append(row["accession"])
    batches={r["batch"] for r in con.execute("SELECT batch FROM accounting_batch")}
    return dict(jobs=jobs,batches=sorted(batches))


def register(con,meta):
    con.execute("SELECT pg_advisory_xact_lock(75198612)")
    con.execute("""CREATE TEMP TABLE covers(release_id text, accession text, amendment boolean,
                period_start date, period_end date, original_filed date, exclusion text,
                PRIMARY KEY(release_id,accession)) ON COMMIT DROP""")
    with con.cursor().copy("COPY covers FROM STDIN") as copy:
        for row in meta:
            copy.write_row(row)
    count=con.execute("""SELECT count(*) AS n FROM filing f LEFT JOIN market_active a USING(release_id)
        LEFT JOIN covers c USING(release_id,accession)
        LEFT JOIN filing_header h USING(release_id,accession)
        WHERE (a.job IS NOT NULL OR f.release_id=(SELECT id FROM active))
          AND ((c.accession IS NULL AND h.accession IS NULL)
               OR c.period_end>f.filed OR c.original_filed>f.filed)""").fetchone()
    require(not count["n"], "자료판 또는 제출일 변경")
    # A current period end must be unique within this submission. 8-K / 6-K
    # cannot identify a unique event by financial period alone.
    con.execute("""WITH ends AS (
         SELECT v.release_id,v.accession,min(v.period_end) AS ending
         FROM fact v JOIN covers c USING(release_id,accession)
         JOIN filing f USING(release_id,accession)
         WHERE f.regulator='SEC' AND f.form ~ '^(10-[KQ]|20-F|40-F)(/A)?$' AND v.current_period
         GROUP BY 1,2 HAVING min(v.period_end)=max(v.period_end))
         UPDATE covers c SET period_end=e.ending FROM ends e WHERE c.release_id=e.release_id
         AND c.accession=e.accession AND c.period_end IS NULL""")
    # Header decisions belong to the release first observed. A later public
    # edition can add another release, never revise this one in place.
    con.execute("""INSERT INTO filing_header SELECT * FROM covers
         ON CONFLICT(release_id,accession) DO NOTHING""")
    activated=con.execute("""WITH last AS (
         SELECT DISTINCT ON(job) job,release_id FROM filing_seen ORDER BY job,recorded_at DESC,seq DESC),
         live AS (SELECT job,release_id FROM market_active UNION ALL SELECT 'pilot',id FROM active)
         INSERT INTO filing_seen(job,release_id)
         SELECT a.job,a.release_id FROM live a LEFT JOIN last b USING(job)
         WHERE b.release_id IS DISTINCT FROM a.release_id""").rowcount
    return dict(activated=activated,headers=len(meta))


def initialize_index():
    if api(ACCOUNTING+"?allow_no_indices=true&ignore_unavailable=true",method="GET").get(ACCOUNTING):
        return
    spec=deepcopy(INDEX)
    fields=spec["mappings"]["properties"]
    fields.update(kind={"type":"keyword"},doc_key={"type":"keyword"})
    for lang in ("ko","en"):
        fields[lang].pop("fields",None)
        fields[lang]["index_options"]="offsets"
    spec["settings"]["refresh_interval"]="30s"
    api(ACCOUNTING,spec,"PUT")


def topic_key(topic):
    label=unicodedata.normalize("NFC",topic).strip()
    if re.fullmatch(r"(?:Note\s*\d+|재무제표 주석|주석)",label,re.I):
        return ""
    return re.sub(r"^(?:(?:note|주석)\s*)?\d+(?:[.\-]\d+)*\s*[.·):\-–—]?\s*","",label,flags=re.I).casefold().strip()


def store_sections(con,item,*,digests=None):
    release=item["release"]
    batch=sha((release+"."+item["parser"]).encode())[:40]
    require(batch==item["batch"],"회계 자료판 확인 필요")
    if con.execute("SELECT 1 FROM accounting_batch WHERE batch=%s",(batch,)).fetchone():
        return {"cached":True}
    headers={r["accession"]:r for r in con.execute("""SELECT f.accession,f.symbol,f.issuer_id,
            f.filed,f.regulator,f.narrative->>'sha256' AS sha,f.narrative->>'source_url' AS url
            FROM filing f
            JOIN filing_header h USING(release_id,accession)
            WHERE f.release_id=%s AND h.exclusion IS NULL
            AND (%s OR EXISTS(SELECT 1 FROM market_active a WHERE a.release_id=f.release_id))""",
            (release,digests is not None))}
    require(headers,"원장에 없는 제출인")
    data=[]
    pending=bytearray()
    docs=item["docs"]
    for acc,parts in docs.items():
        f=headers[acc]
        expected=digests[acc] if digests is not None else item["panel_sha"]
        require(f["sha"]==expected and f["url"],"본문 사본 불일치")
        lang="ko" if f["regulator"]=="DART" else "en"
        for i,section in enumerate(parts,1):
            text=section["text"].replace("\x00","").strip()
            kind,title,scope,topic=(section[k] for k in ("kind","title","scope","topic"))
            require(kind in ("audit","notes","boilerplate") and scope in ("CFS","OFS","unknown")
                    and text and title and topic,"회계 문단 형식 오류")
            digest=sha(" ".join(text.split()).encode())
            key=batch+"."+acc
            data.append((batch,acc,i,kind,scope,topic,topic_key(topic),title,digest,text[:460]))
            for offset in range(0,len(text),120000):
                part=dict(doc_key=key,accession=acc,section=i,kind=kind,filed=f["filed"],symbol=f["symbol"],
                          issuer_id=f["issuer_id"],sha256=f["sha"],url=f["url"],title=title,
                          **{lang:text[max(0,offset-256):offset+120000]})
                pending.extend((encode({"index":{"_id":f"{key}-{i}-{offset}"}})+"\n"+encode(part)+"\n").encode())
                if len(pending)>=4_000_000:
                    api(ACCOUNTING+"/_bulk",bytes(pending))
                    pending.clear()
    if pending:
        api(ACCOUNTING+"/_bulk",bytes(pending))
    con.execute("""INSERT INTO accounting_batch(batch,release_id,parser,receipts,passages)
                   VALUES(%s,%s,%s,%s,%s)""",(batch,release,item["parser"],len(docs),len(data)))
    with con.cursor().copy("COPY accounting_section FROM STDIN") as copy:
        for row in data:
            copy.write_row(row)
    return {"sections":len(data),"reports":len(docs)}


def worker(con):
    with con.transaction():
        state=inventory(con)
    print(encode(state),flush=True)
    for line in sys.stdin.buffer:
        req=json.loads(line)
        with con.transaction():
            if "headers" in req:
                reply=register(con,req["headers"])
            elif req.get("index"):
                initialize_index()
                reply={"ok":True}
            elif req.get("refresh"):
                api(ACCOUNTING+"/_refresh")
                reply={"ok":True}
            elif req.get("supplement"):
                from standalone_db import ingest
                reply=ingest(con,req["supplement"])
            else:
                reply=store_sections(con,req)
        print(encode(reply),flush=True)


def validate_window(con,opts):
    """A retrospective through-day is inclusive. A PIT day starts at Seoul midnight."""
    if not opts.get("point_in_time"):
        return None
    if not opts.get("through"):
        return "연구용 시점 조회에는 기준일이 필요합니다."
    if opts.get("include_comparatives"):
        return "시점 조회에서는 후속 보고서의 과거 비교열을 허용하지 않습니다."
    state=con.execute("""SELECT %s::date::timestamp AT TIME ZONE 'Asia/Seoul' AS cutoff,
        min(recorded_at) AS first_seen, current_timestamp AS ts FROM filing_seen""",
        (opts["through"],)).fetchone()
    if state["cutoff"]>state["ts"]:
        return "기준일 한국 시각 자정이 아직 지나지 않았습니다."
    if not state["first_seen"] or state["cutoff"]<=state["first_seen"]:
        return "기준일 전에 로컬 보관을 확인한 자료판이 없습니다. 과거 제출본 탐색에는 제출일 기준 사후 조회를 이용하세요."
    opts["_cutoff"]=state["cutoff"]
    return None


def visibility(con,opts,market,version):
    """Always restrict the ledger before numeric thresholds and textual matching."""
    parts=["EXISTS (SELECT 1 FROM filing_header x WHERE x.release_id=f.release_id "
           "AND x.accession=f.accession AND x.exclusion IS NULL)"]
    args=[]
    include_audits=opts.get("scope","body")!="body" and opts.get("metric")=="any"
    if opts.get("_cutoff"):
        parts.append("f.filed<%s")
        args.append(opts["through"])
        if market:
            parts.append("""f.release_id IN (SELECT DISTINCT ON (job) release_id FROM filing_seen
                WHERE job<>'pilot' AND (%s OR left(job,9)<>'audit-kr-') AND recorded_at<%s
                ORDER BY job,recorded_at DESC,seq DESC)""")
            args.extend([include_audits,opts["_cutoff"]])
        else:
            parts.append("f.release_id=%s")
            args.append(version)
    elif market:
        src="("+ALL_ACTIVE+") AS a" if include_audits else "market_active"
        parts.append("f.release_id IN (SELECT release_id FROM "+src+")")
    else:
        parts.append("f.release_id=%s")
        args.append(version)
    return " AND ".join(parts),args


def revision(con,row):
    """Link only an earlier, unambiguous issuer/form/period. No knowledge of future amendments."""
    args=(row["release_id"],row["accession"])
    header=con.execute("SELECT * FROM filing_header WHERE release_id=%s AND accession=%s",args).fetchone()
    if not header:
        return {"amendment": True if row["form"].endswith("/A") else None}
    item={"amendment":header["amendment"]}
    if not header["amendment"]:
        return item
    item["version_note"]="정정 전 제출본 연결 보류 · 이전 수치를 대체하지 않습니다."
    end=header["period_end"]
    if not end:
        return item
    previous=con.execute("""SELECT f.accession,f.filed,h.amendment,h.original_filed FROM filing f
           JOIN filing_header h USING(release_id,accession)
           WHERE f.release_id=%s AND f.issuer_id=%s AND f.filed<=%s AND f.accession<>%s
           AND regexp_replace(f.form,'/A$','')=%s AND h.period_end=%s
           AND h.period_start IS NOT DISTINCT FROM %s AND h.exclusion IS NULL
           ORDER BY f.filed DESC""",(row["release_id"],row["issuer_id"],row["filed"],row["accession"],
           row["form"].removesuffix("/A"),end,header["period_start"])).fetchall()
    return link_revision(row,header,previous)


def link_revision(row,header,previous):
    """Candidates must be from this edition, ordered newest first and already date limited."""
    item={"amendment":True,"version_note":"정정 전 제출본 연결 보류 · 이전 수치를 대체하지 않습니다."}
    if not previous or previous[0]["filed"]>=row["filed"]:
        return item
    if len(previous)>1 and previous[0]["filed"]==previous[1]["filed"]:
        return item
    if header["original_filed"]:
        originals=[v for v in previous if v["filed"]==header["original_filed"] and v["amendment"] is False]
        if len(originals)!=1:
            return item
        if any(v["filed"]>=header["original_filed"] and v is not originals[0] and
               (not v["amendment"] or v["original_filed"]!=header["original_filed"]
                or v["filed"]==header["original_filed"]) for v in previous):
            return item
        label="표지의 최초 제출일과 결산기 대조 · 보관본 중 직전 제출"
        item["original"]=originals[0]["accession"]
        item["original_filed"]=originals[0]["filed"]
    else:
        if sum(v["amendment"] is False for v in previous)>1:
            return item
        label="동일 제출인·보고서·결산기에 따른 직전 후보 · 직접 연결 미확인"
    item.update(previous=previous[0]["accession"], previous_filed=previous[0]["filed"], version_note=label)
    return item


def accounting_candidates(con,opts,tickets):
    """Keep one active parser vintage per release, also when papers are re-parsed."""
    kinds=SCOPES[opts["scope"]]
    versions=sorted({r["release_id"] for r in tickets})
    if not versions:
        return {}
    params=[versions]
    where="release_id=ANY(%s)"
    if opts.get("_cutoff"):
        where+=" AND indexed_at<%s"
        params.append(opts["_cutoff"])
    params.append(kinds)
    sections=con.execute("""WITH versions AS (
            SELECT DISTINCT ON (release_id) release_id,batch FROM accounting_batch
            WHERE """+where+""" ORDER BY release_id,indexed_at DESC,batch DESC)
            SELECT v.release_id,v.batch,s.accession FROM versions v JOIN accounting_section s USING(batch)
            WHERE s.kind=ANY(%s) GROUP BY 1,2,3""",params)
    return {(row["release_id"],row["accession"]):row["batch"] for row in sections}


def opinion_label(preview):
    """Accept only a single, complete Korean current-year audit table cell."""
    if len(preview)>=460 or "\n" in preview:
        return None
    cells=["".join(field.split()) for field in preview.split("|")]
    if (len(cells)!=5 or "당기" not in cells[0] or cells[3]!="감사의견"
            or cells[1] not in {"감사보고서","연결감사보고서","별도감사보고서"}):
        return None
    return {"적정":"적정","적정의견":"적정","부적정":"부적정","부적정의견":"부적정",
            "한정":"한정","한정의견":"한정","의견거절":"의견거절"}.get(cells[4])


def compare(con,batch,acc,section,fact,point_in_time):
    info={k:section[k] for k in ("kind","scope","topic")}
    info["change"]="비교 보류"
    if (point_in_time or not section["topic_key"] or section["scope"]=="unknown"
            or section["topic"].startswith(("비교연도","연도 미확인"))):
        return info
    # Select the prior filing before checking for a matching section. Never
    # fall back to a superseded note when its successor has no such section.
    peers=con.execute("""SELECT s.digest,s.preview,f.accession,f.filed,
        f.narrative->>'source_url' AS url,h.period_end,h.amendment
        FROM filing f JOIN filing_header h USING(release_id,accession)
        LEFT JOIN accounting_section s ON s.accession=f.accession
          AND s.batch=%s AND s.kind=%s AND s.scope=%s AND s.topic_key=%s
        WHERE f.release_id=%s AND f.issuer_id=%s AND regexp_replace(f.form,'/A$','')=%s AND h.exclusion IS NULL
          AND f.filed<=%s ORDER BY f.filed DESC""",
        (batch,section["kind"],section["scope"],section["topic_key"],
         fact["release_id"],fact["issuer_id"],fact["form"].removesuffix("/A"),fact["filed"])).fetchall()
    current=[p for p in peers if p["filed"]==fact["filed"]]
    if len(current)!=1 or current[0]["accession"]!=acc or not current[0]["period_end"]:
        return info
    end=current[0]["period_end"]
    if current[0]["amendment"] is None:
        return info
    if current[0]["amendment"]:
        link=revision(con,fact)
        if not link.get("original"):
            return info
        prior=[p for p in peers if p["accession"]==link["previous"]]
    else:
        prior=sorted((p for p in peers if p["filed"]<fact["filed"] and p["period_end"]
                      and p["period_end"]<end),key=lambda p:(p["period_end"],p["filed"]),reverse=True)
    if not prior or (len(prior)>1 and prior[0]["filed"]==prior[1]["filed"]
                      and prior[0]["period_end"]==prior[1]["period_end"]):
        return info
    p=prior[0]
    if (not p["digest"] or not p["url"] or p["amendment"] is None
            or any(not other["period_end"] and other["filed"]>=p["filed"] for other in peers)):
        return info
    info.update(previous=p["accession"],previous_filed=p["filed"],previous_url=p["url"],
                previous_excerpt=p["preview"],change=("공백 제외 동일" if p["digest"]==section["digest"]
                else "문구 차이 있음 · 날짜·수치 포함, 회계적 중요성 미판정"))
    if section["topic"]=="감사의견" and fact["form"]=="사업보고서":
        old,new=opinion_label(p["preview"]),opinion_label(section["preview"])
        if old and new:
            info["change"]="감사의견 표기 동일 · "+new if old==new else f"감사의견 표기 변경 · {old} → {new} · 원문 확인 필요"
    return info


def annotate(con,key,hit,opts):
    batch,acc=key.split(".",1)
    ordinal=hit["section"]
    args=[batch,acc,SCOPES[opts["scope"]]]
    where="batch=%s AND accession=%s AND kind=ANY(%s)"
    if ordinal is not None:
        where+=" AND ordinal=%s"
        args.append(ordinal)
    section=con.execute("""SELECT * FROM accounting_section WHERE """+where+"""
         ORDER BY (kind='audit') DESC,(topic='감사의견') DESC,ordinal LIMIT 1""",args).fetchone()
    require(section,"회계 구간 식별 불가")
    if ordinal is not None:
        require(section["title"]==hit["title"],"회계 제목 불일치")
    hit["accounting"]=compare(con,batch,acc,section,hit["facts"][0],opts.get("point_in_time"))
    hit.update(title=section["title"],section=section["ordinal"],excerpt=hit["excerpt"] or section["preview"])
    return hit


def verify_index(expected):
    """Verify every receipt and ordinal. Long sections may have multiple chunks."""
    size=max(expected.values())
    counts=api(ACCOUNTING+"/_search",{
        "size":0,
        "query":{"terms":{"doc_key":list(expected)}},
        "aggs":{"docs":{"terms":{"field":"doc_key","size":len(expected)},
                        "aggs":{"sections":{"terms":{"field":"section","size":size}}}}}
    })["aggregations"]["docs"]
    require(not counts["sum_other_doc_count"] and len(counts["buckets"])==len(expected),
            "회계 색인 접수번호 누락")
    for doc in counts["buckets"]:
        slots=doc["sections"]
        expected_count=expected[doc["key"]]
        require(not slots["sum_other_doc_count"]
                and {int(x["key"]) for x in slots["buckets"]}==set(range(1,expected_count+1))
                and sum(x["doc_count"] for x in slots["buckets"])==doc["doc_count"],
                "회계 색인 문단 번호 오류")


def revision_counts(con):
    stats=defaultdict(Counter)
    seen=defaultdict(list)
    rows=con.execute("""SELECT f.release_id,CASE WHEN left(a.job,9)='audit-kr-' THEN 'DART_audit'
                           ELSE f.regulator END AS regulator,f.issuer_id,f.form,f.accession,f.filed,
                      h.amendment,h.period_start,h.period_end,h.original_filed,h.exclusion
               FROM ("""+ALL_ACTIVE+""") a JOIN filing f USING(release_id)
               JOIN filing_header h USING(release_id,accession)
               ORDER BY f.release_id,f.filed DESC""")
    for f in rows:
        counts=stats[f["regulator"]]
        counts["headers"]+=1
        if f["exclusion"]:
            counts["excluded"]+=1
            continue
        if f["amendment"] is None:
            counts["unclassified"]+=1
        key=(f["release_id"], f["issuer_id"], f["form"].removesuffix("/A"), f["period_start"], f["period_end"])
        if f["period_end"]:
            seen[key].append(f)
        elif f["amendment"]:
            counts["amended"]+=1
            counts["missing_period"]+=1
    for group in seen.values():
        for f in group:
            if f["amendment"]:
                counts=stats[f["regulator"]]
                counts["amended"]+=1
                earlier=[p for p in group if p["filed"]<=f["filed"] and p["accession"]!=f["accession"]]
                link=link_revision(f,f,earlier)
                counts["matched" if link.get("original") else "candidate" if link.get("previous")
                       else "unresolved"]+=1
    return stats


def audit(con):
    """Audit committed market batches. The pilot has no accounting source panels."""
    stamps=con.execute("""WITH latest AS (SELECT DISTINCT ON(job) job,release_id
                            FROM filing_seen ORDER BY job,recorded_at DESC,seq DESC)
                 SELECT count(*) AS issuers,
                      count(*) FILTER (WHERE l.release_id IS DISTINCT FROM a.release_id) AS missing
                 FROM market_active a LEFT JOIN latest l USING(job)""").fetchone()
    require(not stamps["missing"],"현재 자료판의 보관 확인 기록 누락")
    meta=con.execute("""SELECT min(recorded_at) AS first_seen, current_timestamp AS checked_at
                         FROM filing_seen""").fetchone()
    rows=con.execute("""WITH active AS (
                    SELECT a.release_id,count(*) AS filings,count(h.accession) AS headers,
                           count(*) FILTER (WHERE f.sections>0 AND h.exclusion IS NULL) AS texts
                    FROM ("""+ALL_ACTIVE+""") a JOIN filing f USING(release_id)
                    LEFT JOIN filing_header h USING(release_id,accession) GROUP BY a.release_id)
                SELECT a.*,b.batch,b.receipts,b.passages,b.parser
                FROM active a LEFT JOIN LATERAL (
                    SELECT * FROM accounting_batch b WHERE b.release_id=a.release_id
                    ORDER BY b.indexed_at DESC,b.batch DESC LIMIT 1) b ON true
                ORDER BY a.release_id""").fetchall()
    require(all(r["filings"]==r["headers"] for r in rows),"정정 표지 정보 누락")
    missing=sum(1 for r in rows if r["texts"] and not r["batch"])
    tracked={r["batch"]:r for r in rows if r["batch"]}
    require(tracked,"회계 구간 색인 없음")
    api(ACCOUNTING+"/_refresh")
    by_kind=defaultdict(Counter)
    batches=defaultdict(Counter)
    expected={}
    scanned=0
    with con.cursor(name="audit_sections") as cursor:
        cursor.execute("""SELECT s.batch,s.accession,CASE WHEN left(b.release_id,2)='a-' THEN 'DART_audit'
                          ELSE f.regulator END AS regulator,count(*) AS n,
              min(ordinal) AS first,max(ordinal) AS last,
              count(*) FILTER (WHERE kind='audit') AS audit,
              count(*) FILTER (WHERE kind='notes') AS notes,
              count(*) FILTER (WHERE kind='boilerplate') AS boilerplate
            FROM accounting_section s JOIN accounting_batch b USING(batch)
            LEFT JOIN filing f ON f.release_id=b.release_id AND f.accession=s.accession
            WHERE s.batch=ANY(%s) GROUP BY s.batch,s.accession,f.regulator,b.release_id""",(list(tracked),))
        for r in cursor:
            require(r["regulator"] and r["first"]==1 and r["last"]==r["n"]
                    and r["n"]==r["audit"]+r["notes"]+r["boilerplate"],"회계 원장 구간 오류")
            counts=by_kind[r["regulator"]]
            counts["reports"]+=1
            for kind in ("audit","notes","boilerplate"):
                counts[kind]+=r[kind]
                counts[kind+"_reports"]+=int(r[kind]>0)
            batches[r["batch"]].update(receipts=1,passages=r["n"])
            expected[r["batch"]+"."+r["accession"]]=r["n"]
            scanned+=r["n"]
            if len(expected)>=800 or scanned>=18000:
                verify_index(expected)
                expected={}
                scanned=0
    if expected:
        verify_index(expected)
    for batch,r in tracked.items():
        require(r["receipts"]<=r["texts"] and r["receipts"]==batches[batch]["receipts"]
                and r["passages"]==batches[batch]["passages"],"자료판 회계 구간 수 불일치")
    extra=sum(r["release_id"].startswith("a-") for r in tracked.values())
    return dict(release="evidence-"+sha(encode(rows).encode())[:24],**meta,
                issuers=stamps["issuers"],eligible_issuers=len(tracked)-extra+missing,
                processed_issuers=len(tracked)-extra,supplemental_issuers=extra,pending=missing,complete=not missing,
                parsers=Counter(r["parser"] for r in tracked.values()),
                checked_reports=sum(b["receipts"] for b in tracked.values()),
                checked_sections=sum(b["passages"] for b in tracked.values()),
                reports_by_regulator=by_kind,revisions=revision_counts(con))
