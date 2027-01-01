"""Reconstruct a dated research funnel from retained evidence. No tradeable portfolio is inferred."""

import hashlib
import html
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import theme_investigator as search
from . import theme_us_peers
from .idea_inbox import _private_path
from .theme_universe import archive, read, save

_KST = timezone(timedelta(hours=9))


def _plain(text):
    return html.unescape(re.sub(r"<[^>]+>", "", text)).replace("\\", "").strip()


def _add(rows, symbol, name, stage, initial, final, reason):
    if symbol in rows or not re.fullmatch(r"[A-Z0-9.]{1,16}", symbol):
        raise ValueError("명단 중복 또는 식별자 확인")
    rows[symbol] = {
        "symbol": symbol,
        "name": name,
        "stage": stage,
        "initial": initial,
        "final": final,
        "evidence": _plain(reason),
    }


def reconstruct(source):
    """Read row provenance, not the complement of the later selection."""
    rows = {}
    main, changes = source["map_rows"]
    total = int(re.search(r"전체:?\s*(\d+)개", source["screen"])[1])
    notes = []
    if "시장·티커" in main[0]:
        pure = set(re.findall(r"\b\d{6}\b", source["screen"]))
        if len(pure) != int(re.search(r"국내 순수군:\s*(\d+)개", source["screen"])[1]):
            raise ValueError("초기 국내 순수군 불일치")
        for layer, name, ticker, *_ in main[1:]:
            sym = ticker.split(" / ")[1]
            _add(
                rows,
                sym,
                name,
                "유지" if sym in pure else "최종 · 초기 여부 미상",
                sym in pure,
                True,
                "검증 메모 국내 순수군과 최종표 일치"
                if sym in pure
                else "시장 지도 최종표 · " + layer,
            )
        for name, ticker, label, reason in changes[1:]:
            if " / " not in ticker:
                notes.append(
                    "추가 검토만 확인 · "
                    + name
                    + " ("
                    + ticker
                    + ", 원문에 상장 코드 없음)"
                )
                continue
            sym = ticker.split(" / ")[1]
            early = label in ("2단계 순수", "2단계 인접")
            if not early and label != "이번 추가 검토":
                raise ValueError("제외 단계 확인")
            _add(rows, sym, name, label + " · 제외", early, False, reason)
        if not pure <= {s for s, r in rows.items() if r["initial"]}:
            raise ValueError("초기 명단 누락")
        count = sum(r["initial"] for r in rows.values())
        if count > total:
            raise ValueError("초기 모수 초과")
        kept = sum(r["initial"] and r["final"] for r in rows.values())
        headline = f"발굴 {total}개 중 {count}개 확인 · {total - count}개 미확인"
        notes[:0] = [
            f"검증 메모와 제외표에서 유지 {kept}개와 제외 {count - kept}개를 확인했습니다. 최종 후보 중 나머지 {len(source['final_names']) - kept}개는 초기 포함 여부가 불명확합니다.",
            "초기 순수군과 최종 순도 분류는 기준이 다릅니다. 추가 검토한 이름으로 빠진 자리를 채우지 않았습니다.",
        ]
    else:
        target = int(re.search(r"(\d+)개\s*→", source["map_note"])[1])
        action = None
        for label, names, reason in changes[1:]:
            if label:
                action = _plain(label)
            if action.startswith("유지"):
                tickers = [(s.strip(), s.strip()) for s in names.split(",")]
                phase = "유지"
            elif action.startswith("추가"):
                tickers = [(names, names)]
                phase = "신규 추가"
            elif action.startswith("제외"):
                if "국내" in action:
                    tickers = [
                        (sym, name.strip())
                        for name, sym in re.findall(r"([^,()]+)\((\d{6})\)", names)
                    ]
                else:
                    s = names.split(" ")[0].strip("[").split("]")[0]
                    tickers = [(s, s)]
                phase = "제외 · " + action.split("—")[-1].strip()
            elif action == "검토 후 미추가":
                tickers = [(names, names)]
                phase = action
            else:
                raise ValueError("조정 단계 미확인")
            for sym, name in tickers:
                _add(
                    rows,
                    sym,
                    name,
                    phase,
                    phase == "유지" or phase.startswith("제외"),
                    phase in ("유지", "신규 추가"),
                    reason,
                )
        count = sum(r["initial"] for r in rows.values())
        kept = sum(r["initial"] and r["final"] for r in rows.values())
        if count != target:
            raise ValueError("후보 조정표 수와 원문 불일치")
        headline = f"조정표 {count}개 복원 · 검증 메모 {total}개와 차이"
        notes = [
            f"유지 {kept}개와 제외 {count - kept}개가 초기 명단입니다. 추가 {len(source['final_names']) - kept}개와 검토 후 미추가 종목은 따로 두었습니다.",
            "독일 SAP 원주는 유로화 환산 문제로 제외됐습니다. 검증 메모의 수가 다른 이유는 집계 원본이 없어 단정할 수 없습니다.",
        ]
    if {s for s, r in rows.items() if r["final"]} != set(source["final_names"]):
        raise ValueError("제안서와 시장 지도의 최종 후보 불일치")
    return rows, total, headline, notes


def _older_notes(meta, cross):
    found = []
    for file, day, line, group in cross["file_notes"]:
        if Path(file).name != file:
            continue
        path = Path(meta["archive"]) / file
        if not path.is_file() or path.is_symlink():
            continue
        raw = path.read_bytes()
        content = raw.decode("utf-8-sig")
        lines = content.splitlines()
        if day not in content or len(lines) < group:
            continue
        title = _plain(lines[line - 1])
        if "데이터센터" not in title and "AI전력인프라" not in title:
            continue
        names = re.findall(r"<span[^>]*>([^<]+)</span>", lines[group - 1])
        if "추천" in _plain(lines[group - 1]) and len(names) != 5:
            names = [
                s.strip()
                for part in re.findall(r"\(([^()]+)\)", _plain(lines[group - 1]))
                for s in part.split(",")
            ]
        if not names:
            names = [_plain(lines[group - 1])]
        found.append(
            {
                "date": day,
                "title": title + " · 별도 제안",
                "names": names,
                "source": file + f" {line}·{group}행",
                "sha256": hashlib.sha256(raw).hexdigest(),
            }
        )
    return found


def _attach(row, market, filing, aliases, day, de):
    item = market.get(row["symbol"], {})
    sym = row["symbol"]
    name = aliases.get(sym, row["name"])
    if name == sym:
        name = item.get("name") or name
    point = item.get("points", {}).get(day, {})
    valid = (
        point.get("listed")
        and point.get("close_usable")
        and point.get("close") is not None
    )
    remark = "종가 확인" if valid else "해당일 종가 미확인"
    if item.get("range_end", "9999") < day:
        remark = "거래 종료 · 마지막 상장일 " + item["range_end"]
    if sym == de.get("symbol") and de.get("date") == day and de.get("traded"):
        item = de
        remark = "독일 원주 · 거래는 사후 공시로 확인, 종가 보류"
    row.update(
        name=name,
        filing=filing,
        market=item.get("country", "—"),
        identifier=item.get("identifier"),
        quote_date=day if valid else None,
        close=point["close"] if valid else None,
        currency=item.get("currency"),
        quote_note=remark,
        price_source=point.get("source_ref"),
    )


def _peer(
    code,
    name,
    day,
    kind,
    basis,
    entries,
    url,
    links,
    roster,
    *,
    filed=None,
    remark="",
    revision=None,
):
    # An overlapping issuer is not proof that the team selected the security.
    matches = set()
    for r in entries:
        key = r.get("security_id") or r.get("isin") or ""
        m = re.fullmatch(r"([A-Z0-9.]+) US EQUITY", key.upper())
        sym = m[1] if m else links.get(key)
        if sym and sym in roster:
            matches.add(sym)
    observed = [roster[s]["name"] for s in sorted(matches) if roster[s]["initial"]]
    extra = "초기 명단과 식별자 일치 · " + ", ".join(observed) if observed else ""
    return {
        "code": code,
        "name": name,
        "date": day,
        "kind": kind,
        "basis": basis,
        "filed": filed,
        "count": len(entries),
        "names": [e["name"] for e in entries],
        "url": url,
        "version": revision,
        "note": " / ".join(x for x in (remark, extra) if x),
        "matched": sorted(matches),
    }


def peers(root, case, roster, cross, us_records, peer_codes):
    out = []
    links = {v: k for k, v in cross["links"].items()}
    if len(links) != len(cross["links"]):
        raise ValueError("주식 종류 구분 필요")
    folder = root / "kr_dates"
    domestic = (
        read(folder / "current.json")["funds"]
        if (folder / "current.json").exists()
        else {}
    )
    for sym, f in domestic.items():
        if sym not in peer_codes:
            continue
        for snap in f["baskets"]:
            sha = snap["sha256"]
            if (
                not re.fullmatch("[a-f0-9]{64}", sha)
                or hashlib.sha256(
                    (folder / "raw" / (sha + ".body")).read_bytes()
                ).hexdigest()
                != sha
            ):
                raise ValueError("외부 설정 바스켓 원문 불일치")
            note = "설정·환매 바스켓 · 공개 시각 미확인"
            if snap["date_basis"] == "requested":
                note = "조회 요청일만 확인 · 적용일 보류"
                if snap.get("valuation_date"):
                    note += " · 평가 " + snap["valuation_date"]
            rows = [r for r in snap["rows"] if r["kind"] == "security"]
            out.append(
                _peer(
                    sym,
                    f["name"],
                    snap["date"],
                    "pcf",
                    snap["date_basis"],
                    rows,
                    f["url"] if snap.get("method") == "POST" else snap["source"],
                    links,
                    roster,
                    remark=note,
                    revision=sha,
                )
            )
    for h in us_records:
        if h["ticker"] != case["us"] or h["filed_on"] >= "2026-10-13":
            continue
        equities = [
            r
            for r in h["rows"]
            if r["asset_cat"] == "EC" and not r.get("derivative_cat")
        ]
        legacy = (
            "VPN · 명칭 변경 전"
            if h["ticker"] == "DTCR" and h["as_of"] < "2024-04-01"
            else ""
        )
        if any(not r.get("isin") for r in equities):
            legacy += " · 일부 ISIN 미확인"
        out.append(
            _peer(
                h.get("ticker_as_of", h["ticker"]),
                case["us_name"],
                h["as_of"],
                "holdings",
                "reported",
                equities,
                h["url"],
                links,
                roster,
                filed=h["filed_on"],
                revision=h["accession"],
                remark="N-PORT · 주식 분류(EC) · " + h["form"] + " " + legacy,
            )
        )
    return sorted(
        out, key=lambda item: (item["date"], item["filed"] or ""), reverse=True
    )


def build(root, batch, *, online=False):
    meta = read(root / "sources.json")
    cross = read(root / "crosscheck.json")
    seeds = {s["code"]: s for s in read(root.parent / "universe" / "seed.json")}
    original = {c["code"]: c for c in batch["cases"]}
    parsed = {}
    for code, source in meta["cases"].items():
        if (
            source["map_rows"] != seeds[code]["tables"]
            or source["map"]["url"] != seeds[code]["url"]
            or source["discovery"] != "2026-10-13"
        ):
            raise ValueError("시장 지도 원본 버전 확인")
        for key in ("proposal", "memo", "map"):
            if not any(
                ref["url"] == source[key]["url"]
                and ref["edited_at"][:19] == source[key]["last_edited"][:19]
                for ref in original[code]["references"]
            ):
                raise ValueError("근거 문서가 검토 버전과 다릅니다.")
        parsed[code] = reconstruct(source)
    found = search.match_local(root, meta)
    symbols = {s for roster, *_ in parsed.values() for s in roster}
    # Newly arrived drafts can be checked against the local market archive only.
    # Never send their names to a remote service or insert them in an earlier cohort.
    possible = {
        s
        for file in found
        for match in file["matches"].values()
        for s in match["unique"]
    }
    if len(possible) > 500:
        possible = set()
    market, cached = search.market(
        root, {s for s in (symbols | possible) if "." not in s}
    )
    reports, searches = search.company_reports(root, symbols, online=online)
    steps = [
        "노션 시장 지도와 검증 메모, 제안서의 명단·단계 대조",
        "새 원본 후보 발견 · 일치 여부 검토 필요"
        if found
        else "확인한 로컬 연구 경로에 발굴 원본 파일 없음",
        "시세 원본·보관본 미확인"
        if not market["items"]
        else "이전 검증 시세 보관본 사용"
        if cached
        else "상장 기간·발굴일 종가 대조",
        "연결 손익계산서 미확인 기업은 개별 재무제표를 확인",
        *searches,
        "미국 제출일과 국내 구성표의 적용일·요청일 분리",
    ]
    de = (
        read(root / "de" / "current.json")
        if (root / "de" / "current.json").is_file()
        else {}
    )
    us_records = [
        *theme_us_peers.snapshots(root.parent / "us_peers"),
        *theme_us_peers.snapshots(root / "early_us"),
    ]
    doc = {
        "batch": batch["id"],
        "generated_at": datetime.now(_KST).isoformat(timespec="seconds"),
        "audit": market["audit"],
        "steps": steps,
        "new_files": [r["file"] for r in found],
        "cases": {},
    }
    for code, (rows, total, headline, notes) in parsed.items():
        source = meta["cases"][code]
        refs = [
            {"title": source[k]["title"], "url": source[k]["url"]}
            for k in ("parent", "memo", "map", "proposal")
        ]
        for s, row in rows.items():
            _attach(
                row,
                market["items"],
                reports.get(s),
                cross["names"],
                source["discovery"],
                de,
            )
        related = []
        event = meta["event"]
        if event["symbol"] in rows:
            refs.append({"title": "디지털브리지 8-K · 항목 3.01", "url": event["url"]})
            notes.insert(
                1,
                "디지털브리지는 9월 30일 개장 전 거래가 종료됐습니다. 발굴 기록에는 남기고 10월 거래 가능 종목에서 제외합니다.",
            )
            related = _older_notes(meta, cross)
            notes.append(
                "글로벌엑스의 옛 코드 VPN과 현재 코드 DTCR은 같은 상품입니다. 당시 코드로 표시했습니다."
            )
            refs.append(
                {
                    "title": "글로벌엑스의 상품명 변경 공시",
                    "url": "https://www.sec.gov/Archives/edgar/data/1432353/000143235324000221/ck0001432353-20231130.htm",
                }
            )
            for path in (root / "early_us" / "withheld").glob("*.json"):
                problem = read(path)["problem"]
                if (
                    problem.get("ticker") == original[code]["us"]
                    and problem["reason"] == "equities_exceed_reported_assets"
                ):
                    notes.append(
                        problem["as_of"]
                        + " 미국 비교 ETF 공시는 주식 평가액 합계가 총자산을 넘어 제외했습니다."
                    )
                    refs.append(
                        {
                            "title": "비교에서 제외한 "
                            + problem["as_of"]
                            + " 보유 공시",
                            "url": "https://www.sec.gov/Archives/edgar/data/1432353/"
                            + problem["accession"].replace("-", "")
                            + "/xslFormNPORT-P_X01/primary_doc.xml",
                        }
                    )
        else:
            if de:
                refs.append(
                    {
                        "title": "SAP 독일 원주 · 10월 20일 사후 공시",
                        "url": de["source_url"],
                    }
                )
            for r in meta["related"]:
                names = r.get("names") or [
                    part.strip()
                    for line in r["notes"]
                    for part in line.split(": ")[1].split(",")
                ]
                related.append(
                    {
                        "date": r["recorded"],
                        "title": r["category"] + " · 별도 기록",
                        "names": names,
                        "source": r["title"]
                        + (
                            " · 행사 " + r["event_date"]
                            if r.get("event_date")
                            else " · 편집일 기준"
                        ),
                    }
                )
                refs.append({"title": r["title"], "url": r["url"]})
        peers_data = peers(
            root, original[code], rows, cross, us_records, seeds[code]["peer_codes"]
        )
        for file in found:
            if code in file["matches"]:
                new = file["matches"][code]
                confirmed = {s for s, r in rows.items() if r["initial"]}
                missing = sorted(set(new["unique"]) - confirmed)
                if missing:
                    related.append(
                        {
                            "title": "새 원본 후보 · 초기 명단 반영 보류",
                            "date": doc["generated_at"][:10],
                            "source": file["file"] + " · 발견일 기준",
                            "names": [
                                market["items"].get(s, {}).get("name", s)
                                + " ("
                                + s
                                + ")"
                                for s in missing[:100]
                            ],
                        }
                    )
                notes.insert(
                    0,
                    f"새 파일 {file['file']}에 {new['rows']}행이 있습니다. 기존 확인분 외 {len(missing)}개 코드와 중복·미식별 {new['unresolved']}건은 대조가 필요합니다.",
                )
        main = next((p for p in peers_data if p["kind"] == "holdings"), None)
        if main:
            notes.append(
                f"발굴 직전까지 제출된 {main['code']} 최신 보유 내역은 {main['date']} 기준입니다. 비교 상품의 편입으로 팀의 선택을 추정하지 않았습니다."
            )
        doc["cases"][code] = {
            "title": original[code]["title"],
            "headline": headline,
            "notes": notes,
            "next_check": (
                "새 파일과 당시 검토본의 생성 시각, 행별 식별자와 제외 사유를 대조해야 합니다."
                if any(code in file["matches"] for file in found)
                else "남은 이름은 10월 13일 발굴 원본(candidates.json)이나 이전 노션의 종목별 이력이 있어야 확인할 수 있습니다."
                if sum(r["initial"] for r in rows.values()) < total
                else "10월 13일 후보 파일(candidates.json)과 집계 기록(screen.md)을 대조해야 한 종목 차이를 설명할 수 있습니다."
            ),
            "discovery": source["discovery"],
            "map_date": source["map"]["last_edited"][:10],
            "documented": sum(r["initial"] for r in rows.values()),
            "screen_count": total,
            "final_count": sum(r["final"] for r in rows.values()),
            "roster": list(rows.values()),
            "references": refs,
            "related": related,
            "peers": peers_data,
        }
    return doc


def publish(root, doc):
    from . import theme_recovery_report

    output = _private_path(root / "report.html")
    temp = _private_path(root / "report.part")
    temp.write_text(theme_recovery_report.render(doc), encoding="utf8")
    temp.replace(output)
    version = archive(root / "versions", doc)
    save(root / "current.json", doc)
    save(root / "published.json", {"version": version})
    return version


def investigate(workspace, batch, *, online=True):
    root = workspace / "feeds" / "reconstruction"
    if not (root / "sources.json").exists():
        return None
    live = root / "investigation.json"
    state = {
        "started_at": datetime.now(_KST).isoformat(timespec="seconds"),
        "state": "working",
    }
    save(live, state)
    try:
        doc = build(root, batch, online=online)
        state.update(version=publish(root, doc), state="ok")
        return state
    except Exception as exc:
        state.update(state="failed", error=type(exc).__name__)
        raise
    finally:
        state["finished_at"] = datetime.now(_KST).isoformat(timespec="seconds")
        save(live, state)
        archive(root / "runs", state)


def load_checked(root, batch_id):
    key = read(root / "published.json")["version"]
    if not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("조사 버전 확인")
    path = _private_path(root / "versions" / (key + ".json"))
    if not path.is_relative_to(root.resolve()):
        raise ValueError("조사 경로 확인")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != key:
        raise ValueError("조사 자료 불일치")
    doc = json.loads(raw)
    if doc["batch"] != batch_id:
        raise ValueError("검토본 불일치")
    return doc
