"""Local filing ledger and full-text index. No host or internet access required."""

from collections import defaultdict
from datetime import date
from decimal import Decimal
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import psycopg
from psycopg.rows import dict_row

sys.path.insert(0, str(Path(__file__).resolve().parent))

SAMPLES = [
    ("20260310002989", "클라우드", "KRW", 957102744609),
    ("0000824142-26-000005", "cooling", "USD", 146248000),
]
INDEX = {
    "settings": {
        "number_of_shards": 1, "number_of_replicas": 0,
        "analysis": {
            "tokenizer": {"tuna_ko": {"type":"nori_tokenizer","decompound_mode":"mixed"}},
            "analyzer": {"ko": {"type":"custom","tokenizer":"tuna_ko","filter":["lowercase"]}},
        },
    },
    "mappings": {
        "dynamic":"strict",
        "properties": {
            "accession":{"type":"keyword"}, "issuer_id":{"type":"keyword"},
            "filed":{"type":"date"}, "section":{"type":"integer"},
            "symbol":{"type":"keyword"}, "sha256":{"type":"keyword"},
            "url":{"type":"keyword","index":False}, "title":{"type":"text","index":False},
            "ko":{"type":"text","analyzer":"ko","fields":{"pair":{"type":"text","analyzer":"cjk"}}},
            "en":{"type":"text","analyzer":"english","fields":{"exact":{"type":"text","analyzer":"standard"}}},
        },
    },
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, default=str)


def api(endpoint, body=None, method="POST"):
    bulk = isinstance(body, bytes)
    data = body if bulk or body is None else encode(body).encode()
    req = Request("http://search:9200/" + endpoint, data, method=method,
                  headers={"Content-Type":"application/x-ndjson" if bulk else "application/json"})
    try:
        with urlopen(req, timeout=120) as response:
            result = json.load(response)
    except HTTPError as exc:
        raise ValueError(f"OpenSearch {endpoint} HTTP {exc.code}") from None
    require(not result.get("timed_out") and not result.get("errors")
            and not result.get("_shards",{}).get("failed"), "OpenSearch 결과 일부 누락")
    return result


def sha(data):
    return hashlib.sha256(data).hexdigest()


def check_raw(folder, key, known):
    require(re.fullmatch("[a-f0-9]{64}",key), "공시 지문 형식 오류")
    if (folder,key) not in known:
        with gzip.open(folder/"raw"/(key+".gz")) as fh:
            require(sha(fh.read(64 * 1024**2 + 1)) == key, "공시 원본 지문 불일치")
        known.add((folder,key))


def narrative(folder, header, known):
    acc = header["accession"]
    require(re.fullmatch(r"\d{14}|\d{10}-\d{2}-\d{6}",acc), "접수번호 오류")
    path = folder/(acc+".json")
    if not path.is_file():
        return None, []
    raw = path.read_bytes()
    doc = json.loads(raw)
    for k in ("accession","issuer_id","symbol","filed"):
        require(doc[k] == header[k], f"{acc} {k} 불일치")
    require(not header["form"] or header["form"] == doc["form"], "문서 양식 불일치")
    for name in ("sha256","toc_sha256","management_sha256"):
        if name in doc:
            check_raw(folder,doc[name],known)
    doc["extract_sha256"] = sha(raw)
    lang = "ko" if header["regulator"] == "DART" else "en"
    parts = []
    for seq,s in enumerate(doc.pop("sections"),1):
        url = s.get("source_url",doc["source_url"])
        key = s.get("sha256",doc["sha256"])
        check_raw(folder,key,known)
        if lang == "ko":
            require(url.startswith("https://dart.fss.or.kr/report/viewer.do?rcpNo="+acc+"&")
                    and "&dcmNo="+doc["document_id"]+"&" in url, "DART 원본 연결 오류")
        else:
            prefix = f"https://www.sec.gov/Archives/edgar/data/{int(header['issuer_id'])}/{acc.replace('-','')}/"
            require(url.startswith(prefix), "SEC 원본 연결 오류")
        require(s["text"].strip() and s["title"].strip(), "빈 공시 본문")
        parts.append(dict(accession=acc, issuer_id=doc["issuer_id"], filed=doc["filed"],
                          symbol=doc["symbol"], section=seq, sha256=key, url=url,
                          title=s["title"], **{lang:s["text"]}))
    require(parts,"공시 구간 누락")
    return doc,parts


def read_snapshot(digest, sample):
    require(re.fullmatch("[0-9a-f]{64}",digest), "자료 버전 오류")
    payload = Path("/input",digest+".json").read_bytes()
    require(sha(payload)==digest, "재무 원본 지문 불일치")
    snap = json.loads(payload)
    if sample:
        snap["records"] = {a:snap["records"][a] for a,*_ in SAMPLES}
    # A new extract or a changed index definition creates a new immutable pair.
    h = hashlib.sha256(encode([digest,INDEX,sample,sha(Path(__file__).read_bytes())]).encode())
    for acc,record in snap["records"].items():
        header = record["header"]
        require(acc==header["accession"] and snap["start"]<=header["filed"]<=snap["end"],
                "공시의 시장 DB 기준 기간 불일치")
        folder = Path("/kr" if header["regulator"]=="DART" else "/us")
        file = folder/(acc+".json")
        record["folder"] = folder
        record["extract"] = sha(file.read_bytes()) if file.exists() else None
        h.update(encode([acc,record["extract"]]).encode())
    return snap, "filings-"+h.hexdigest()[:32]


def load(con, version, snap):
    con.execute("INSERT INTO release(id, starts, ends, price_rows, feed_version) VALUES(%s,%s,%s,%s,%s)",
                (version,snap["start"],snap["end"],snap["price_rows"],snap["feed_version"]))
    try:
        api(version,INDEX,"PUT")
    except ValueError:
        # Resume an unpublished partial bulk operation with deterministic IDs.
        if not api(version+"/_mapping",method="GET").get(version):
            raise
    known = set()
    pending = bytearray()
    facts = []
    for acc,record in snap["records"].items():
        header = record["header"]
        doc,parts = narrative(record["folder"],header,known)
        require((doc or {}).get("extract_sha256")==record["extract"], "적재 중 공시 변경")
        con.execute("INSERT INTO filing VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (version,acc,header["regulator"],header["issuer_id"],header["symbol"],
                     header["name"],header["filed"],(doc or header)["form"],
                     encode(doc) if doc else None,len(parts)))
        for ordinal,f in enumerate(record["facts"]):
            facts.append((version,acc,ordinal,f["metric"],f["concept"],Decimal(f["value"]),f["unit"],
                          f["period_start"],f["period_end"],f["period_kind"],f["current_period"],
                          f["source"],f["source_version"],f["source_url"],f["accepted_at"],
                          f["available_at"],f["acquired_at"],f["original_fields"]))
        for part in parts:
            pending.extend((encode({"index":{"_id":acc+"-"+str(part["section"])}})+"\n"
                            +encode(part)+"\n").encode())
            if len(pending) >= 3_000_000:
                api(version+"/_bulk",bytes(pending))
                pending.clear()
    if pending:
        api(version+"/_bulk",bytes(pending))
    with con.cursor().copy("COPY fact FROM STDIN") as copy:
        for values in facts:
            copy.write_row(values)
    api(version+"/_refresh")
    count = con.execute("SELECT count(*) AS n FROM fact WHERE release_id=%s",(version,)).fetchone()
    require(count["n"]==len(facts),"재무 행 누락")

def find(con, version, opts):
    filters = ["f.release_id=%s","f.sections>0","v.metric=%s","v.unit=%s"]
    if not opts.get("include_comparatives"):
        filters.append("v.current_period")
    values = [version,opts["metric"],opts["unit"]]
    for key,expr in (("symbol","f.symbol="),("accession","f.accession="),("period","v.period_kind="),
                     ("through","f.filed<=")):
        if opts.get(key):
            filters.append(expr+"%s")
            values.append(opts[key])
    sql = """
        SELECT f.accession, f.issuer_name, f.issuer_id, f.symbol, f.filed, f.regulator, f.form,
               f.narrative ->> 'raw_kind' AS raw_kind, f.narrative ->> 'mirror_url' AS mirror_url,
               f.narrative ->> 'attribution' AS attribution,
               v.period_start, v.period_end, v.period_kind, v.metric, v.unit, v.current_period,
               min(v.amount) AS amount, array_agg(DISTINCT v.concept) AS concepts,
               min(v.source_url) AS fact_url, min(v.available_at) AS available_at
          FROM filing f JOIN fact v USING (release_id,accession)
         WHERE """ + " AND ".join(filters) + """
         GROUP BY f.release_id,f.accession,v.period_start,v.period_end,v.period_kind,v.metric,v.unit,v.current_period
        HAVING min(v.amount) = max(v.amount)"""
    if opts.get("minimum") is not None:
        sql += " AND min(v.amount)>=%s"
        values.append(Decimal(opts["minimum"]))
    eligible = defaultdict(list)
    for row in con.execute(sql+" ORDER BY v.period_start DESC", values):
        eligible[row["accession"]].append(row)
    if not eligible:
        return []
    query = opts["text"].strip()
    body = {
        "size":opts.get("limit",10),
        "query":{"bool":{
            "filter":[{"terms":{"accession":list(eligible)}}],
            "must":[{"multi_match":{"query":query, "type":"phrase", "fields":["ko","ko.pair","en","en.exact"]}}],
        }},
        "collapse":{"field":"accession"},
        "sort":[{"filed":"desc"},"_score",{"accession":"asc"},{"section":"asc"}],
        "highlight":{"fields":{"ko":{}, "en":{}},"number_of_fragments":1,"fragment_size":180,
                     "pre_tags":["〖"],"post_tags":["〗"]},
        "_source":{"excludes":["ko","en"]},
    }
    matched = []
    for hit in api(version+"/_search",body)["hits"]["hits"]:
        part = hit["_source"]
        rows = eligible[part["accession"]]
        require(rows and all(part[k] == str(rows[0][k]) for k in ("issuer_id","symbol","filed")),
                "검색 색인과 원장의 공시 식별자 불일치")
        excerpt = next(iter(hit.get("highlight",{}).values()),[""])[0]
        matched.append(dict(facts=rows, title=part["title"], section=part["section"],
                            excerpt=excerpt, url=part["url"], raw_sha256=part["sha256"]))
    return matched


def verify(con, version):
    expected = {r["accession"]:r["sections"] for r in con.execute(
        "SELECT accession, sections FROM filing WHERE release_id=%s AND sections>0",(version,))}
    result = api(version+"/_search",{"size":0,"aggs":{"receipts":{
        "terms":{"field":"accession","size":len(expected)+1}}}})
    agg = result["aggregations"]["receipts"]
    observed = {bucket["key"]:bucket["doc_count"] for bucket in agg["buckets"]}
    require(not agg["sum_other_doc_count"] and expected==observed, "접수번호별 본문 수 불일치")
    anomalies = con.execute("""
        SELECT count(*) AS n FROM fact JOIN filing USING(release_id,accession)
        WHERE release_id=%s AND
            (period_end > filed OR amount <> (original_fields->>'value')::numeric
             OR accession <> original_fields->>'accession' OR concept <> original_fields->>'concept'
             OR unit <> original_fields->>'unit'
             OR period_end <> (original_fields->>'end')::date
             OR period_start <> (original_fields->>'start')::date)
    """,(version,)).fetchone()["n"]
    require(not anomalies,"재무 수치 또는 원문 대조 오류")
    cases = []
    for acc,text,unit,amount in SAMPLES:
        opts = dict(accession=acc,metric="operating_income",period="annual",
                    text=text,unit=unit,minimum=amount)
        tests = [
            ("inclusive",{},1), ("above",{"minimum":amount+1},0),
            ("currency",{"unit":"USD" if unit=="KRW" else "KRW"},0),
            ("before",{"through":"2026-03-01"},0), ("period",{"period":"quarter"},0),
            ("term",{"text":"unrelatedstring87654"},0),
        ]
        for name,change,expected_count in tests:
            hits = find(con,version,{**opts,**change})
            require(len(hits)==expected_count, f"{acc} {name} 검사 실패")
            if hits:
                fact = hits[0]["facts"][0]
                require(fact["amount"]==amount and fact["period_end"]==date(2025,12,31)
                        and hits[0]["excerpt"],"원문과 결산기 확인 필요")
            cases.append([acc,name,len(hits)])
    require(find(con,version,dict(accession=SAMPLES[0][0],metric="revenue",period="annual",
                                  text="재고",unit="KRW")), "두 글자 한국어 검색 누락")
    for (acc,term,unit,_),assets,cash in zip(SAMPLES,(13453704199195,1686510000),
                                               (1203327812666,534000),strict=True):
        opts = dict(accession=acc, text=term, unit=unit)
        for metric,period,amount in (("assets","instant",assets),("operating_cash_flow","annual",cash)):
            hits = find(con,version,dict(opts,metric=metric,period=period))
            require(len(hits)==1 and hits[0]["facts"][0]["amount"]==amount,"기말 자산 또는 현금흐름 대조 실패")
            cases.append([acc,metric,len(hits)])
        require(not find(con,version,dict(opts,metric="assets",period="annual")),"시점과 기간 혼동")
        cases.append([acc,"balance_as_duration",0])
    return {"matched_documents":len(observed),"matched_sections":sum(observed.values()),
            "fact_mismatches":anomalies,"checks":cases,"short_korean_term":True}


def status(con, version):
    info = con.execute("SELECT * FROM release WHERE id=%s",(version,)).fetchone()
    totals = con.execute("""
        SELECT regulator, count(DISTINCT issuer_id) AS issuers, count(*) AS filings,
               count(*) FILTER(WHERE sections>0) AS with_text,
               count(DISTINCT issuer_id) FILTER(WHERE sections>0) AS covered_issuers,
               sum(sections) AS sections, min(filed) FILTER(WHERE sections>0) AS first_text,
               max(filed) FILTER(WHERE sections>0) AS last_text
        FROM filing WHERE release_id=%s GROUP BY regulator ORDER BY regulator
        """,(version,)).fetchall()
    counts = con.execute("""
        SELECT count(*) AS facts,count(*) FILTER(WHERE current_period) AS current_period_facts,
               count(available_at) AS known_public_times,
               count(DISTINCT accession) FILTER (WHERE current_period AND sections>0) AS joint
        FROM fact JOIN filing USING(release_id,accession) WHERE release_id=%s
        """,(version,)).fetchone()
    by_year = con.execute("""
        SELECT regulator,extract(year FROM filed)::int AS year,count(*) AS filings,
               count(*) FILTER(WHERE sections>0) AS with_text
        FROM filing WHERE release_id=%s GROUP BY 1,2 ORDER BY 1,2
        """,(version,)).fetchall()
    source = con.execute("""
        SELECT coalesce(narrative->>'raw_kind','dart_html') AS kind, count(*) AS docs
        FROM filing WHERE release_id=%s AND sections>0 GROUP BY 1 ORDER BY 1
        """,(version,)).fetchall()
    metrics = con.execute("""
        SELECT regulator, metric, count(*) AS n, count(DISTINCT issuer_id) AS issuers,
               count(DISTINCT accession) FILTER (WHERE sections>0 AND current_period) AS with_current_text
        FROM fact JOIN filing USING(release_id,accession) WHERE release_id=%s
        GROUP BY 1,2 ORDER BY 1,2""",(version,)).fetchall()
    return dict(metadata=info,by_regulator=totals,by_year=by_year,by_source=source,
                by_metric=metrics, **counts)


def execute(con, opts):
    action = opts["action"]
    if action=="public_review":
        from market_db import public_review
        return public_review(con,opts)
    if action in ("build","sample"):
        con.execute("SELECT pg_advisory_xact_lock(75198612)")
        con.execute(Path("/app/schema.sql").read_text())
        snap,version = read_snapshot(opts["snapshot"],action=="sample")
        if not con.execute("SELECT id FROM release WHERE id=%s",(version,)).fetchone():
            load(con,version,snap)
        result = verify(con,version)
        if action=="build":
            con.execute("""INSERT INTO active VALUES(true,%s)
                           ON CONFLICT(singleton) DO UPDATE SET id=excluded.id""",(version,))
        return dict(release=version,verification=result,**status(con,version))
    con.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    if action=="evidence-check":
        from evidence_db import audit
        return audit(con)
    if action in ("market-status","market-check"):
        from market_db import audit
        return audit(con,action=="market-check")
    current = con.execute("SELECT id FROM active").fetchone()
    version = current["id"] if current else None
    if action=="search":
        import market_db
        import evidence_db
        configured=con.execute("SELECT to_regclass('public.filing_seen') AS t").fetchone()["t"]
        opts["_evidence"]=bool(configured)
        opts.pop("_cutoff",None)
        strict=opts.get("point_in_time")
        if not configured and (strict or opts.get("scope","body")!="body"):
            return dict(release="",matches=[],withheld=True,basis="공시 자료판 및 회계 색인의 초기화가 필요합니다.")
        if strict:
            reason=evidence_db.validate_window(con,opts)
            if reason:
                return dict(release="",matches=[],withheld=True,basis=reason)
            for field in ("issuers","preferred","inferred"):
                opts.pop(field,None)
            old=con.execute("""SELECT release_id FROM filing_seen WHERE job='pilot' AND recorded_at<%s
                           ORDER BY recorded_at DESC,seq DESC LIMIT 1""",(opts["_cutoff"],)).fetchone()
            version=old["release_id"] if old else None
        blocked = opts["metric"].startswith("eps_") and opts.get("preferred")
        matches = [] if blocked else market_db.search(con,version,opts)
        note = (" · 우선주와 발행사 연결은 종목코드·이름·상장 기간으로 추정" if opts.get("inferred") else "")
        if opts.get("preferred"):
            note += " · 발행사 공시만 조회하며 우선주별 주당이익은 보류합니다."
        versions = sorted({m["facts"][0]["release_id"] for m in matches})
        basis=("기준일 한국 시각 자정 전 보관 확인본만 · 당일 제출·현재 별칭·사후 해설 제외"
               if strict else "제출일 기준 사후 조회 · 최초 공개 시각 미확인")
        if opts.get("scope","body")!="body":
            note+=" · 확인 가능한 감사·주석 구간만 표시 · 문구 차이는 감사의견 변경을 뜻하지 않습니다."
        return dict(release=versions[0] if len(versions)==1 else "조회 결과별 자료판 "+sha(encode(versions).encode())[:16], withheld=False,basis=basis
                    + note + (" · 비교 기간 포함" if opts.get("include_comparatives") else ""),
                    matches=matches)
    if action=="missing":
        gaps = con.execute("""
            SELECT regulator, issuer_name, symbol, issuer_id, accession, form, filed
            FROM filing WHERE release_id=%s AND sections=0 ORDER BY filed,accession""",
            (version,)).fetchall()
        return dict(release=version,missing=gaps)
    if action=="check":
        return dict(release=version,verification=verify(con,version),**status(con,version))
    return dict(release=version,**status(con,version))


if __name__ == "__main__":
    with psycopg.connect(host="ledger",dbname="research",user="filings",row_factory=dict_row,
                         password=Path("/run/secrets/ledger_password").read_text().strip()) as con:
        opts = json.loads(sys.stdin.buffer.readline())
        if opts["action"]=="market_worker":
            from market_db import worker
            worker(con)
        elif opts["action"]=="evidence_worker":
            from evidence_db import worker
            worker(con)
        else:
            print(encode(execute(con,opts)))
