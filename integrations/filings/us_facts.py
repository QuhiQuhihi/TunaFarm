"""Match current-period balance and cash-flow tags to the same SEC submission."""

import json
from datetime import date
from pathlib import Path

from tuna_farm.theme_financials import _period

import us

TAGS = {
    "us-gaap": {"Assets":"assets",
                "NetCashProvidedByUsedInOperatingActivities":"operating_cash_flow",
                "PaymentsToAcquirePropertyPlantAndEquipment":"ppe_cash_paid"},
    "ifrs-full": {"Assets":"assets",
                  "CashFlowsFromUsedInOperatingActivities":"operating_cash_flow",
                  "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities":"ppe_cash_paid"},
}


def selected(doc, reference, raw, checksum):
    if str(int(reference["issuer_id"])) != str(int(doc["cik"])):
        raise ValueError("SEC 발행사 불일치")
    for ns, names in TAGS.items():
        for concept, metric in names.items():
            values = doc["facts"].get(ns,{}).get(concept,{}).get("units",{}).get("USD",[])
            for item in values:
                if (item["accn"] != reference["accession"] or item["end"] != raw["report_date"]
                        or ns != raw["taxonomy"]):
                    continue
                if (item["form"] != raw["form"] or item["filed"] != reference["filed"]
                        or type(item["val"]) is not int):
                    raise ValueError("SEC 양식, 금액 또는 날짜 확인 필요")
                end = item["end"]
                if metric=="assets":
                    if "start" in item:
                        raise ValueError("기말 자산 기간 확인 필요")
                    start, kind = end,"instant"
                else:
                    start = item["start"]
                    days = (date.fromisoformat(end)-date.fromisoformat(start)).days + 1
                    kind = _period(days)
                    if kind=="other":
                        continue
                obs = dict(concept=concept, metric=metric, period_kind=kind, value=item["val"],
                           unit="USD", taxonomy=ns, start=start, end=end, form=item["form"],
                           accession=item["accn"], report_date=end, reported=item)
                yield dict(reference, period_start=start, period_end=end, period_kind=kind,
                           metric=metric, concept=concept, unit="USD", value=str(item["val"]),
                           source_version=checksum, current_period=True,
                           original_fields=json.dumps(obs,sort_keys=True))


def extra(feeds: Path, records):
    root = feeds/"us_financials"
    issuers = json.loads((root/"manifest.json").read_bytes())["issuers"]
    by_symbol = {}
    for r in records.values():
        f = next((v for v in r["facts"] if v["current_period"] and v["source"]=="SEC XBRL"),None)
        if f:
            by_symbol.setdefault(f["symbol"],[]).append(f)
    for symbol,refs in by_symbol.items():
        company = issuers[symbol]
        source, = [s for s in company["sources"] if "/companyfacts/" in s["source_url"]]
        key = source["sha256"]
        if not us.SHA.fullmatch(key):
            raise ValueError("SEC 원본 지문 오류")
        doc = json.loads(us.unpack(root/"raw"/(key+".json.gz"),key))
        for f in refs:
            if (f["source_version"] != company["sha256"] or company["cik"]!=f["issuer_id"]
                    or source["retrieved_at"]!=f["acquired_at"]):
                raise ValueError("SEC 수집본 버전이 다릅니다")
            yield from selected(doc,f,json.loads(f["original_fields"]),key)
