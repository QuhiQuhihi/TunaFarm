"""Resolve dated equity membership and quarter releases without using a later correction."""
from collections import defaultdict
from datetime import date, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .analysis import instant, number, required
from .feed_archive import open_release
from .theme_financials import _period

METRICS = ("revenue", "operating_income", "net_income")


def fields(row, mandatory, optional=""):
    names = set(mandatory.split())
    if not isinstance(row, dict) or names - row.keys() or row.keys() - names - set(optional.split()):
        raise ValueError("입력 항목과 형식을 확인하세요. 필요한 항목은 " + mandatory)


def clock(value):
    stamp = instant(value)
    if value.endswith("-00:00"):
        raise ValueError("기준 시간대를 확인하세요.")
    return stamp


def _filings(rows, publications, zone):
    """Group metrics from one filing, scope, version and fiscal period. Never sum duplicates."""
    groups = {}
    for r in rows:
        key = (r["issuer_id"], r["accession"], r["source_version"])
        ref = publications.get(key)
        known = r["available_at"]
        if ref:
            if known and clock(known) != clock(ref["available_at"]):
                raise ValueError("최초 공개 시각 근거가 서로 다릅니다.")
            known = ref["available_at"]
        if known and (clock(known).astimezone(zone).date() < date.fromisoformat(r["filed"]) or
                      (r["accepted_at"] and clock(known) < clock(r["accepted_at"]))):
            raise ValueError("공개 시각이 제출 또는 접수 시각보다 빠릅니다.")
        group = (key, r["source"], r["period_start"], r["period_end"])
        item = groups.setdefault(group, {
            "available_at": known, "filed": r["filed"], "period_start": r["period_start"],
            "period_end": r["period_end"], "accession": r["accession"], "source_version": r["source_version"],
            "source_ref": ref["source_ref"] if ref else r["source_version"],
        })
        if item["available_at"] != known or item["filed"] != r["filed"] or r["metric"] in item:
            item["ambiguous"] = True
        item[r["metric"]] = r["value"]
    return list(groups.values())


def _feed_members(workspace, row, currency, publications, zone):
    market = row["market"]
    if (market, currency) not in (("KR", "KRW"), ("US", "USD")):
        raise ValueError("시장과 기준 통화를 일치시켜야 합니다.")
    members = []
    with open_release(workspace, row["feed_version"]) as release:
        roster = [r for r in release.members(row["theme"]) if r["market"] == market]
        if not roster or len({r["source_revision"] for r in roster}) != 1:
            raise ValueError("시장 지도 버전을 확인하세요.")
        if {r["identifier"] for r in roster if r["role"] == "candidate"} != row["sectors"].keys():
            raise ValueError("시장 지도 편입 후보와 업종 목록이 다릅니다.")
        for r in roster:
            if clock(r["source_time"]) > clock(row["available_at"]):
                raise ValueError("시장 지도 편집 이전으로 최초 입수 시각을 소급할 수 없습니다.")
            sid = r["identifier"]
            entry = {"security_id": sid, "role": r["role"], "listing_id": r["listing_id"],
                     "source_revision": r["source_revision"]}
            if r["role"] == "candidate":
                required(r, "issuer_id symbol")
                facts = release.quarters(r["symbol"], r["issuer_id"], currency)
                entry.update(issuer_id=r["issuer_id"], sector=row["sectors"][sid],
                             quarters=_filings(facts, publications, zone))
            members.append(entry)
    return members


def _quarter(rows, start, zone):
    # A later filing of unknown availability may supersede a known, older observation.
    known = [r for r in rows if r["available_at"] and clock(r["available_at"]) <= start]
    if not known:
        raise ValueError("시작 시각까지 공개가 확인된 분기 실적이 없습니다.")

    def rank(r):
        return date.fromisoformat(r["period_end"]), clock(r["available_at"])

    end, when = max(map(rank, known))
    latest = [r for r in known if rank(r) == (end, when)]
    if len(latest) != 1 or latest[0].get("ambiguous"):
        raise ValueError("동일 분기·공개 시각의 중복 또는 상충하는 실적입니다.")
    chosen = latest[0]
    if any(not r["available_at"] and date.fromisoformat(r["filed"]) <= start.astimezone(zone).date()
           and date.fromisoformat(r["period_end"]) >= end for r in rows):
        raise ValueError("같은 분기 또는 이후 공시의 공개 시각을 확인하세요.")
    duration = (end - date.fromisoformat(chosen["period_start"])).days + 1
    if _period(duration) != "quarter" or end >= when.astimezone(zone).date():
        raise ValueError("단일 분기의 시작일·종료일과 공개 시각을 확인하세요.")
    if any(k not in chosen for k in METRICS):
        raise ValueError("동일 제출본에 매출·영업이익·순이익이 모두 필요합니다.")
    for key in METRICS:
        number(chosen[key], -float("inf"))
    if chosen["revenue"] <= 0:
        raise ValueError("영업이익률 계산에는 양수 매출이 필요합니다.")
    return chosen


class Evidence:
    """Each revision is a complete list, including explicitly excluded names."""

    def __init__(self, workspace, data):
        self.snapshots = {}
        try:
            self.zone = (timezone(timedelta(hours=9)) if data["currency"] == "KRW"
                         else ZoneInfo("America/New_York"))
        except ZoneInfoNotFoundError as exc:
            raise ValueError("미국 공시 검증에 필요한 시간대 자료(tzdata)를 확인하세요.") from exc
        quarters = defaultdict(list)
        for item in data.get("quarters", []):
            fields(item, "issuer_id currency period_start period_end available_at source_ref " + " ".join(METRICS))
            required(item, "issuer_id source_ref")
            if item["currency"] != data["currency"]:
                raise ValueError("재무제표 통화 불일치")
            clock(item["available_at"])
            quarters[item["issuer_id"]].append(item)

        publications = {}
        for ref in data.get("publications", []):
            fields(ref, "issuer_id accession source_version available_at source_ref")
            if ref["available_at"] == ref["source_ref"] == "":
                # A blank checklist row supplies no evidence. The fact remains unresolved.
                continue
            required(ref, "issuer_id accession source_version source_ref")
            clock(ref["available_at"])
            key = (ref["issuer_id"], ref["accession"], ref["source_version"])
            if key in publications:
                raise ValueError("제출본별 공개 시각 근거가 중복됩니다.")
            publications[key] = ref

        bindings = {}
        for row in data["universes"]:
            feed = "feed_version" in row
            fields(row, "effective_at available_at source_ref " +
                   ("feed_version theme market sectors" if feed else "members"))
            required(row, "source_ref")
            key = (clock(row["effective_at"]), clock(row["available_at"]))
            if key in self.snapshots:
                raise ValueError("동일 효력·공개 시각의 종목군이 중복됩니다.")
            if feed:
                if data["data_kind"] != "historical":
                    raise ValueError("보관한 시장 지도와 합성 자료를 섞을 수 없습니다.")
                entries = _feed_members(workspace, row, data["currency"], publications, self.zone)
            else:
                entries = row["members"]
            members, excluded = {}, []
            for entry in entries:
                required(entry, "role security_id")
                sid = entry["security_id"]
                if sid in members or sid in excluded:
                    raise ValueError("종목군 식별자가 중복됩니다.")
                if entry["role"] == "comparison":
                    excluded.append(sid)
                    continue
                if entry["role"] != "candidate":
                    raise ValueError("편입 후보와 제외 비교군을 구분하세요.")
                if not feed:
                    fields(entry, "security_id issuer_id role sector")
                required(entry, "issuer_id sector")
                binding = (entry["issuer_id"], entry.get("listing_id"))
                if bindings.setdefault(sid, binding) != binding:
                    raise ValueError("같은 종목 ID의 발행사 또는 상장 구간이 다릅니다.")
                members[sid] = entry if feed else dict(entry, quarters=quarters[entry["issuer_id"]])
            if not members:
                raise ValueError("검증할 편입 후보가 없습니다.")
            self.snapshots[key] = (row, members, sorted(excluded))

    def at(self, start):
        eligible = [key for key in self.snapshots if max(key) <= start]
        if not eligible:
            raise ValueError("시작 시각에 유효하고 이용 가능한 종목군이 없습니다.")
        key = max(eligible)
        row, members, excluded = self.snapshots[key]
        source = {k: row[k] for k in row if k not in ("members", "sectors")}
        source["excluded"] = excluded
        facts = {}
        for sid, member in sorted(members.items()):
            try:
                filing = _quarter(member["quarters"], start, self.zone)
            except ValueError as exc:
                raise ValueError(f"{sid} · {exc}") from exc
            facts[sid] = (member, filing)
        return source, facts
