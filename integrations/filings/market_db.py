"""Versioned market-wide imports and search inside the private Docker network."""
from collections import Counter, defaultdict
from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
import re
import sys

from engine import INDEX, api, encode, require, sha

NAME = "tuna-market-v1"
ATTR = "DartLab · CC BY 4.0 · 공개 사본에서 본문과 계정을 선별·가공"
SEARCH_UNITS = ("USD","KRW","USD/shares","KRW/shares")


def has_searchable_value(facts):
    groups=defaultdict(set)
    for f in facts:
        if f["current_period"] and f["unit"] in SEARCH_UNITS:
            key=tuple(f[k] for k in ("metric","unit","period_start","period_end","period_kind"))
            groups[key].add(Decimal(str(f["value"])))
    return any(len(values)==1 for values in groups.values())


def eligible_receipts(con):
    """Match the unbounded financial search, including the conflict and unit filters."""
    return con.execute("""
        WITH versions AS (SELECT release_id FROM market_active UNION ALL SELECT id FROM active)
        SELECT f.release_id, f.accession, f.regulator, f.issuer_id, f.filed, f.sections>0 AS has_text,
               f.sections>0 AND EXISTS (
                 SELECT 1 FROM fact v WHERE v.release_id=f.release_id AND v.accession=f.accession
                   AND v.current_period AND v.unit=ANY(%s)
                 GROUP BY v.metric,v.unit,v.period_start,v.period_end,v.period_kind
                 HAVING min(v.amount)=max(v.amount)) AS joint,
               s.insight IS NOT NULL AND s.insight->>'summary' NOT LIKE '발췌 보류%%' AS excerpt,
               s.insight IS NOT NULL AND s.insight->>'anomaly' NOT LIKE '전년 동기 비교 보류%%' AS comparable
        FROM filing f JOIN versions USING(release_id) LEFT JOIN filing_summary s USING(release_id,accession)
        """,(list(SEARCH_UNITS),))


def count_searchable(con):
    per_release=Counter()
    unique=defaultdict(set)
    for row in eligible_receipts(con):
        if row["joint"]:
            per_release[row["release_id"]]+=1
        key=(row["regulator"],row["issuer_id"],row["filed"],row["accession"])
        unique[key].update(k for k in ("has_text","joint","excerpt","comparable") if row[k])
    total=defaultdict(Counter)
    issuers=defaultdict(set)
    for (cc,issuer,_,_),available in unique.items():
        total[cc].update(available)
        total[cc]["filings"]+=1
        for field in ("issuers","has_text","joint"):
            if field=="issuers" or field in available:
                issuers[cc,field].add(issuer)
    for (cc,field),ids in issuers.items():
        total[cc][field if field=="issuers" else field+"_issuers"]=len(ids)
    return per_release,total


def initialize(con):
    con.execute("SELECT pg_advisory_xact_lock(75198612)")
    if not con.execute("SELECT to_regclass('public.filing_review') AS present").fetchone()["present"]:
        for name in ("schema.sql", "market.sql"):
            con.execute(Path("/app", name).read_text())
    if not api(NAME + "?allow_no_indices=true&ignore_unavailable=true", method="GET").get(NAME):
        mapping = deepcopy(INDEX)
        mapping["mappings"]["properties"]["doc_key"] = {"type": "keyword"}
        mapping["settings"].update(refresh_interval="15s")
        api(NAME, mapping, "PUT")


def ingest(con, meta, item):
    job, docs, fingerprint = item["job"], item["docs"], item["fingerprint"]
    # A later market close can require a new eligibility check even if the
    # archival source has not changed. Reuse the identical resulting release.
    version = "m-" + sha(encode([job, docs]).encode())[:40]
    country = job["country"]
    regulator, lang = {"kr": ("DART","ko"), "us": ("SEC","en")}[country]
    require(docs and re.fullmatch(r"(kr|us)-\d+",job["id"]), "제출인 확인 필요")
    require(job["id"] == country + "-" + job["issuer_id"], "기업 식별자 불일치")
    counts = Counter(filings=len(docs), text=0, joint=0, facts=0, sections=0, summaries=0)
    provenance = dict(job, rev=meta["rev"], name=job["name"], loaded=meta["loaded"])
    before = con.execute("SELECT 1 FROM release WHERE id=%s",(version,)).fetchone()
    if not before:
        con.execute("INSERT INTO release(id,starts,ends,price_rows,feed_version) VALUES(%s,%s,%s,%s,%s)",
                    (version,meta["start"],meta["end"],meta["price_rows"],meta["created"]))
        con.execute("INSERT INTO market_history VALUES(%s,%s,%s)",(version,job["id"],encode(provenance)))
    pending = bytearray()
    values = []
    prior = {r["accession"]:r for r in con.execute("""
        SELECT r.*, f.filed, f.form FROM filing_review r JOIN filing f USING(release_id,accession)
        JOIN market_active a ON a.release_id=r.release_id WHERE a.job=%s
        ORDER BY r.created_at""",(job["id"],))}
    for doc in docs:
        acc, filed = doc["accession"], doc["filed"]
        require(meta["start"] <= filed <= meta["end"] and doc["issuer_id"] == job["issuer_id"]
                and doc["symbol"] == job["symbol"], "공시 식별자 또는 기간 불일치")
        if regulator == "DART":
            require(re.fullmatch(r"\d{14}",acc) and filed.replace("-","")==acc[:8], "접수번호 오류")
        else:
            require(re.fullmatch(r"\d{10}-\d{2}-\d{6}",acc), "접수번호 오류")
        key = version+"."+acc
        n = 0
        carry = None
        narrative = None
        if doc["sections"]:
            spec = job["panel"]
            mirror = "https://huggingface.co/datasets/eddmpython/dartlab-data/blob/"+meta["rev"]+"/"+spec["path"]
            kind = "dartlab_docs" if spec["path"].startswith("edgar/docs/") else "dartlab_panel"
            narrative = encode(dict(doc_key=key, raw_kind=kind, attribution=ATTR,
                                    mirror_url=mirror, sha256=spec["sha"], source_url=doc["source_url"]))
            counts["text"]+=1
            if has_searchable_value(doc["facts"]):
                counts["joint"]+=1
            for section in doc["sections"]:
                text = section["text"]
                require(text.strip() and section["title"].strip(), "빈 절")
                for offset in range(0,len(text),240000):
                    n+=1
                    if before:
                        continue
                    part = dict(doc_key=key,accession=acc,issuer_id=job["issuer_id"],filed=filed,
                                symbol=job["symbol"],section=n,sha256=spec["sha"],url=doc["source_url"],
                                title=section["title"],**{lang:text[max(offset-256,0):offset+240000]})
                    if old:=prior.get(acc):
                        anchor=old["evidence"]
                        start=anchor["start"]
                        if (n==anchor["section"] and part["title"]==anchor["title"]
                                and filed==str(old["filed"]) and doc["form"]==old["form"]
                                and sha(part[lang][start:start+anchor["length"]].encode())==anchor["digest"]):
                            carry=old
                    pending.extend((encode({"index":{"_id":key+"-"+str(n)}})+"\n"+encode(part)+"\n").encode())
                    if len(pending)>4_000_000:
                        api(NAME+"/_bulk",bytes(pending))
                        pending.clear()
        counts["sections"]+=n
        if doc.get("insight"):
            counts["summaries"]+=1
        counts["facts"]+=len(doc["facts"])
        if before:
            continue
        con.execute("INSERT INTO filing VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (version,acc,regulator,job["issuer_id"],job["symbol"],doc.get("name") or job["name"],
                     filed,doc["form"],narrative,n))
        if doc.get("insight"):
            con.execute("INSERT INTO filing_summary VALUES(%s,%s,%s)",(version,acc,encode(doc["insight"])))
        if carry:
            con.execute("INSERT INTO filing_review VALUES(%s,%s,%s,%s,%s)",
                        (version,acc,carry["created_at"],encode(carry["insight"]),
                         encode(dict(carry["evidence"],sha256=job["panel"]["sha"]))))
        for i,f in enumerate(doc["facts"]):
            number = Decimal(str(f["value"]))
            require(number.is_finite() and f["period_start"] <= f["period_end"] <= filed, "공시 기간 또는 수치 오류")
            original = dict(f, accession=acc, start=f["period_start"], end=f["period_end"])
            values.append((version,acc,i,f["metric"],f["concept"],number,f["unit"],f["period_start"],
                           f["period_end"],f["period_kind"],f["current_period"],regulator+" · DartLab",
                           job["finance"]["sha"],doc["source_url"],None,None,meta["loaded"],encode(original)))
    if pending:
        api(NAME+"/_bulk",bytes(pending))
    if values:
        with con.cursor().copy("COPY fact FROM STDIN") as copy:
            for row in values:
                copy.write_row(row)
    con.execute("""INSERT INTO market_active VALUES(%s,%s,%s,%s,%s)
        ON CONFLICT(job) DO UPDATE SET release_id=excluded.release_id,fingerprint=excluded.fingerprint,
        provenance=excluded.provenance,counts=excluded.counts""",
        (job["id"],version,fingerprint,encode(provenance),encode(counts)))
    return {"version":version, "counts":counts, "fingerprint":fingerprint}


def criteria(opts):
    tests, params = [], []
    for key,col in (("symbol","f.symbol="),("accession","f.accession="),("through","f.filed<=")):
        if key=="symbol" and opts.get("issuers"):
            tests.append("f.issuer_id=ANY(%s)")
            params.append(opts["issuers"])
            continue
        if opts.get(key):
            tests.append(col+"%s")
            params.append(opts[key])
    if opts["metric"]=="any":
        tests.append("f.regulator=%s")
        params.append("DART" if opts["unit"]=="KRW" else "SEC")
    else:
        tests.extend(["v.metric=%s","v.unit=%s"])
        params.extend([opts["metric"],opts["unit"]])
        if not opts.get("include_comparatives"):
            tests.append("v.current_period")
        if opts.get("_cutoff"):
            tests.append("(v.available_at IS NULL OR v.available_at<%s)")
            params.append(opts["_cutoff"])
        if opts.get("period"):
            tests.append("v.period_kind=%s")
            params.append(opts["period"])
    return " AND ".join(tests),params


def search_one(con, index, opts, ready):
    import evidence_db
    market = index==NAME
    scope=opts.get("scope","body")
    accounting=scope!="body"
    if accounting and not market:
        return []
    numeric = opts["metric"]!="any"
    filters,params = criteria(opts)
    base = " FROM filing f "
    if opts.get("_evidence"):
        extra,values=evidence_db.visibility(con,opts,market,index)
        filters+=" AND "+extra
        params+=values
    elif market:
        base += "JOIN market_active a ON f.release_id=a.release_id "
    else:
        filters+=" AND f.release_id=%s"
        params.append(index)
    if numeric:
        base += "JOIN fact v USING (release_id,accession) " if not market else (
            "JOIN fact v ON v.release_id=f.release_id AND v.accession=f.accession ")
    if opts["text"] or not numeric:
        filters+=" AND f.sections>0"
    grouping = ""
    if numeric:
        grouping = """ GROUP BY f.release_id,f.accession,v.period_start,v.period_end,v.period_kind,
                         v.metric,v.unit,v.current_period HAVING min(v.amount)=max(v.amount)"""
        if opts.get("minimum") is not None:
            grouping+=" AND min(v.amount)>=%s"
            params.append(Decimal(opts["minimum"]))
    # The ledger limits OpenSearch to exact receipt/edition pairs. Restrict the
    # second, wider SELECT to the winning documents, never all financial rows.
    tickets = con.execute("SELECT DISTINCT f.release_id,f.accession,f.filed"+base+" WHERE "+
                          filters+grouping+" ORDER BY f.filed DESC,f.accession",params).fetchall()
    if not tickets:
        return []
    limit = opts.get("limit",10)
    parts = {}
    ids = {}
    batches=evidence_db.accounting_candidates(con,opts,tickets) if accounting else {}
    for row in tickets:
        acc = row["accession"]
        key = row["release_id"]+"."+acc if market else acc
        if accounting:
            batch=batches.get((row["release_id"],acc))
            if batch is None:
                continue
            key=batch+"."+acc
        ids[key] = (row["release_id"],acc)
    query = opts["text"].strip()
    if not query:
        for k in list(ids)[:limit]:
            parts[k] = (None,"")
    else:
        field = "doc_key" if market else "accession"
        keys = list(ids)
        for start in range(0,len(keys),24000):
            body = {
                "size":limit-len(parts),
                "query":{"bool":{
                    "filter":[{"terms":{field:keys[start:start+24000]}}],
                    "must":[{"multi_match":{"query":query,"type":"phrase","fields":["ko","ko.pair","en","en.exact"]}}]}},
                "collapse":{"field":field},
                "sort":[{"filed":"desc"},{"accession":"asc"},"_score",{"section":"asc"}],
                "highlight":{"fields":{"ko":{}, "en":{}},"number_of_fragments":1,"fragment_size":180,
                             "pre_tags":["〖"],"post_tags":["〗"]},
                "_source":{"excludes":["ko","en"]},
            }
            if opts.get("through"):
                body["sort"].remove("_score")
            if accounting:
                body["query"]["bool"]["filter"].append({"terms":{"kind":evidence_db.SCOPES[scope]}})
                body["query"]["bool"]["must"][0]["multi_match"]["fields"]=["ko","en"]
            target=evidence_db.ACCOUNTING if accounting else index
            for hit in api(target+"/_search",body)["hits"]["hits"]:
                part = hit["_source"]
                parts[part[field]] = (part,next(iter(hit.get("highlight",{}).values()),[""])[0])
            if len(parts)>=limit:
                break
    if not parts:
        return []
    selected = [ids[k] for k in parts]
    columns = """SELECT f.release_id,f.accession,f.issuer_name,f.issuer_id,f.symbol,f.filed,f.regulator,f.form,
        f.narrative->>'raw_kind' AS raw_kind, f.narrative->>'mirror_url' AS mirror_url,
        f.narrative->>'attribution' AS attribution,f.narrative->>'source_url' AS original_url,
        f.narrative->>'sha256' AS raw_sha """
    if numeric:
        columns += """,v.period_start,v.period_end,v.period_kind,v.metric,v.unit,v.current_period,
               min(v.amount) AS amount,array_agg(DISTINCT v.concept) AS concepts,
               min(v.source_url) AS fact_url,min(v.available_at) AS available_at """
        order = " ORDER BY v.period_start DESC"
    else:
        columns += ",NULL AS amount, NULL AS metric "
        order = ""
    restrict = "(f.release_id,f.accession) IN (SELECT * FROM unnest(%s::text[],%s::text[]))"
    pairs = [[p[i] for p in selected] for i in range(2)]
    rows = defaultdict(list)
    for row in con.execute(columns+base+" WHERE "+restrict+" AND "+filters+grouping+order,pairs+params):
        if opts.get("issuers") and row["symbol"]!=opts["symbol"]:
            row["matched_symbol"]=opts["symbol"]
        rows[row["release_id"],row["accession"]].append(row)
    insights = {}
    if ready and not accounting and not opts.get("through"):
        for row in con.execute("""SELECT f.release_id,f.accession,coalesce((
            SELECT r.insight FROM filing_review r WHERE r.release_id=f.release_id AND r.accession=f.accession
            ORDER BY created_at DESC LIMIT 1),s.insight) AS insight
            FROM filing f LEFT JOIN filing_summary s USING(release_id,accession) WHERE """+restrict,pairs):
            insights[row["release_id"],row["accession"]] = row["insight"]
    results = []
    observed={}
    if opts.get("_cutoff"):
        observed={r["release_id"]:r["stamp"] for r in con.execute("""
            SELECT release_id,max(recorded_at) AS stamp FROM filing_seen
            WHERE release_id=ANY(%s) AND recorded_at<%s GROUP BY release_id""",
            (pairs[0],opts["_cutoff"]))}
    for k,(part,excerpt) in parts.items():
        matches = rows[ids[k]]
        require(matches, "조회 중 자료 변경")
        row = matches[0]
        if opts.get("_cutoff"):
            for fact in matches:
                fact["observed_at"]=observed[fact["release_id"]].isoformat()
        if part:
            require(all(part[f]==str(row[f]) for f in ("issuer_id","symbol","filed","accession")),
                    "색인과 원장 식별자 불일치")
        else:
            part = dict(title="공시 조회",section=None,url=row["original_url"] or row.get("fact_url"),
                        sha256=row["raw_sha"])
        result=dict(facts=matches,title=part["title"],section=part["section"],excerpt=excerpt,
                    url=part["url"],raw_sha256=part["sha256"],insight=insights.get(ids[k]))
        if opts.get("_evidence"):
            result.update(evidence_db.revision(con,row))
        if accounting:
            evidence_db.annotate(con,k,result,opts)
        results.append(result)
    return results


def search(con, version, opts):
    ready = bool(con.execute("SELECT to_regclass('public.market_active') AS t").fetchone()["t"])
    hits = search_one(con,version,opts,ready) if version else []
    if ready:
        hits.extend(search_one(con,NAME,opts,True))
    unique = {}
    for hit in hits:
        f = hit["facts"][0]
        key = f["filed"], f["accession"], f["issuer_id"]
        old=unique.get(key)
        if old and old.get("amendment") is not None and hit.get("amendment") is not None and (
                old["amendment"]!=hit["amendment"]):
            unique[key]=None  # conflicting identification across the pilot and market collections
            continue
        def quality(item):
            return (item.get("amendment") is not None, bool(item.get("original")),
                    bool(item.get("previous")), (item["insight"] or {}).get("method","").startswith("Codex"),
                    bool(item["insight"]))
        if key not in unique or (old and quality(hit)>quality(old)):
            unique[key]=hit
    unique={k:v for k,v in unique.items() if v}
    return [unique[k] for k in sorted(unique,key=lambda k:(-k[0].toordinal(),k[1],k[2]))[:opts["limit"]]]


def worker(con):
    with con.transaction():
        initialize(con)
    with con.transaction():
        state = {r.pop("job"):r for r in con.execute(
            "SELECT job,release_id AS version,fingerprint,counts FROM market_active")}
    print(encode(dict(active=state)),flush=True)
    for line in sys.stdin.buffer:
        req = json.loads(line)
        try:
            with con.transaction():
                if req.get("refresh"):
                    api(NAME+"/_refresh")
                    reply = {"ok":True}
                elif req.get("recount"):
                    per_release,_=count_searchable(con)
                    corrected=0
                    for key,row in state.items():
                        n=per_release[row["version"]]
                        if row["counts"]["joint"]!=n:
                            corrected+=con.execute("""UPDATE market_active
                                SET counts=jsonb_set(counts,'{joint}',to_jsonb(%s::int))
                                WHERE job=%s AND release_id=%s""",(n,key,row["version"])).rowcount
                    reply={"ok":True,"corrected":corrected}
                elif "legacy" in req:
                    for acc, insight in req["legacy"].items():
                        con.execute("""INSERT INTO filing_summary SELECT a.id,f.accession,%s::jsonb
                            FROM active a JOIN filing f ON f.release_id=a.id
                            WHERE f.accession=%s AND f.narrative->>'extract_sha256'=%s
                            ON CONFLICT(release_id,accession) DO UPDATE SET insight=excluded.insight""",
                            (encode(insight["insight"]),acc,insight["extract"]))
                    reply={"ok":True}
                else:
                    reply=ingest(con,req["meta"],req["item"])
            print(encode(reply),flush=True)
        except Exception as e:
            print(encode({"error":type(e).__name__,"reason":str(e).splitlines()[0][:120]}),flush=True)


def passage(row, term):
    """Return only dated public prose to the reviewer, no ledger numbers or private context."""
    doc_key = row["release_id"]+"."+row["accession"]
    results = api(NAME+"/_search",{
        "query":{"term":{"doc_key":doc_key}},"size":min(1000,row["sections"]),
        "sort":[{"section":"asc"}],"_source":["ko","en","title","section","sha256"]})
    needle = term or row["quote"]
    for hit in results["hits"]["hits"]:
        part = hit["_source"]
        text = part.get("ko") or part["en"]
        i=text.lower().find(needle.lower())
        if i<0:
            continue
        start=max(0,i-380)
        quote=text[start:i+len(needle)+570]
        anchor=dict(section=part["section"],title=part["title"],sha256=part["sha256"],
                    start=start,length=len(quote),digest=sha(quote.encode()))
        key=sha(encode([row["release_id"],row["accession"],anchor]).encode())
        return dict(accession=row["accession"],symbol=row["symbol"],form=row["form"],
                    filed=row["filed"],section=part["section"],heading=part["title"],
                    ticket=key,term=term,prose=re.sub(r"\d[\d.,]*","…",quote)),anchor
    return None,None


def public_review(con,opts):
    save=opts.get("drafts")
    con.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ" + ("" if save else ", READ ONLY"))
    if save:
        require(isinstance(save,list) and len(save)<=40,"검토 건수 확인")
    result=[]
    for draft in save or [opts]:
        filters=["f.sections>0", "s.insight->>'summary' NOT LIKE '발췌 보류%%'"]
        if con.execute("SELECT to_regclass('public.filing_header') AS t").fetchone()["t"]:
            filters.append("""EXISTS (SELECT 1 FROM filing_header h WHERE h.release_id=f.release_id
                             AND h.accession=f.accession AND h.exclusion IS NULL)""")
        params=[]
        if draft.get("accession"):
            filters.append("f.accession=%s")
            params.append(draft["accession"])
        if draft.get("symbols"):
            filters.append("f.symbol=ANY(%s)")
            params.append(draft["symbols"])
        if opts.get("regulator"):
            filters.append("f.regulator=%s")
            params.append(opts["regulator"])
        if opts.get("annual"):
            filters.append("f.form IN ('사업보고서','10-K','20-F','40-F')")
        if not draft.get("accession"):
            filters.append("""NOT EXISTS (SELECT 1 FROM filing_review r
                  WHERE r.release_id=f.release_id AND r.accession=f.accession)""")
        sql="""SELECT * FROM (
                SELECT DISTINCT ON (f.issuer_id) f.release_id,f.accession,f.symbol,f.form,f.filed,
                       f.sections,s.insight->>'summary' AS quote,
                       (s.insight->>'anomaly' LIKE '%%부호 전환%%') AS priority
                FROM filing f JOIN filing_summary s USING(release_id,accession)
                JOIN market_active a ON f.release_id=a.release_id
                WHERE """+" AND ".join(filters)+"""
                ORDER BY f.issuer_id,f.filed DESC,f.accession DESC) d
                ORDER BY filed DESC,priority DESC,accession LIMIT %s"""
        rows=con.execute(sql,params+[1 if save else opts.get("limit",8)]).fetchall()
        if save:
            require(len(rows)==1,"해당 보고서 미수집")
        for row in rows:
            packet,anchor=passage(row,draft.get("term"))
            if not save:
                if packet:
                    result.append(packet)
                continue
            require(packet and draft["ticket"]==packet["ticket"],"공시 또는 근거 문단이 변경되었습니다.")
            note={k:draft[k].strip() for k in ("summary","anomaly","review")}
            require(all(5<=len(t)<=500 and not re.search(r"[<>0-9]|https?://|(?<!판)매[수도]|목표주가|승인",t)
                        for t in note.values()),"공시 해설 또는 검토 문구 확인")
            note.update(method="Codex · 공개 본문 문단 해설 · 검토 대기",
                        source=f'{row["filed"]} · {row["accession"]} · 본문 {anchor["section"]} · {anchor["title"]}')
            written=con.execute("""INSERT INTO filing_review(release_id,accession,insight,evidence)
                         SELECT %s,%s,%s::jsonb,%s::jsonb WHERE NOT EXISTS
                         (SELECT 1 FROM filing_review WHERE release_id=%s AND accession=%s)""",
                        (row["release_id"],row["accession"],encode(note),encode(anchor),
                         row["release_id"],row["accession"])).rowcount
            result.append(dict(accession=row["accession"],inserted=written))
    return result


def audit(con,check):
    state=con.execute("""SELECT job,release_id,counts FROM market_active ORDER BY job""").fetchall()
    scope="market-"+sha(encode(state).encode())[:24]
    totals=defaultdict(Counter)
    for r in state:
        c=totals[r["job"][:2]]
        c.update(r["counts"])
        c.update(issuers=1,with_text=int(r["counts"]["text"]>0),with_joint=int(r["counts"]["joint"]>0))
    dates=con.execute("""SELECT f.regulator,min(f.filed) AS first_filed,max(f.filed) AS latest_filed,
        max(f.filed) FILTER(WHERE f.sections>0) AS latest_text,count(s.accession) AS analyzed,
        count(*) FILTER(WHERE s.insight->>'summary' LIKE '발췌 보류%') AS no_sentence,
        count(*) FILTER(WHERE s.insight->>'anomaly' LIKE '전년 동기 비교 보류%') AS no_comparison,
        count(r.accession) AS reviewed
        FROM filing f JOIN market_active a USING(release_id)
        LEFT JOIN filing_summary s USING(release_id,accession)
        LEFT JOIN filing_review r USING(release_id,accession)
        GROUP BY f.regulator ORDER BY f.regulator""").fetchall()
    result=dict(release=scope,totals=totals,disclosures=dates)
    if not check:
        return result
    # The repeatable-read snapshot selects immutable generations, even during imports.
    api(NAME+"/_refresh")
    expected={r["k"]:r["sections"] for r in con.execute("""
        SELECT narrative->>'doc_key' AS k,sections FROM filing JOIN market_active USING(release_id)
        WHERE sections>0""")}
    keys=list(expected)
    for i in range(0,len(keys),3000):
        batch=keys[i:i+3000]
        res=api(NAME+"/_search",{"size":0,"query":{"terms":{"doc_key":batch}},
            "aggs":{"rows":{"terms":{"field":"doc_key","size":len(batch)}}}})
        agg=res["aggregations"]["rows"]
        observed={r["key"]:r["doc_count"] for r in agg["buckets"]}
        require(not agg["sum_other_doc_count"] and observed=={k:expected[k] for k in batch},
                "색인과 공시 원장의 절 개수가 다릅니다.")
    facts=con.execute("""SELECT count(*) AS n,count(*) FILTER(WHERE
        v.period_end>f.filed OR f.filed NOT BETWEEN r.starts AND r.ends
        OR v.amount IS DISTINCT FROM (v.original_fields->>'value')::numeric
        OR v.concept IS DISTINCT FROM v.original_fields->>'concept'
        OR v.accession IS DISTINCT FROM v.original_fields->>'accession'
        OR v.period_start IS DISTINCT FROM (v.original_fields->>'start')::date
        OR v.period_end IS DISTINCT FROM (v.original_fields->>'end')::date
        OR v.unit IS DISTINCT FROM v.original_fields->>'unit') AS mismatches
        FROM fact v JOIN filing f USING(release_id,accession) JOIN market_active a USING(release_id)
        JOIN release r ON r.id=v.release_id""").fetchone()
    require(facts["n"]==sum(t["facts"] for t in totals.values()) and facts["mismatches"]==0,
            "재무 계정 또는 날짜 불일치")
    require(len(keys)==sum(t["text"] for t in totals.values())==sum(d["analyzed"] for d in dates),
            "문서 또는 요약 누락")
    per_release,combined=count_searchable(con)
    require(all(per_release[row["release_id"]]==row["counts"]["joint"] for row in state),
            "통화 및 금액 충돌 제외 후 검색 건수 불일치")
    result.update(checked_text=len(keys),checked_sections=sum(expected.values()),checked_facts=facts,
                  combined=combined,coverage={row["job"]:row["counts"] for row in state})
    return result
