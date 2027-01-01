"""Local CLI and human-readable checks for the standalone historical release."""
from pathlib import Path

from . import finos_shortcut
from .history import DEFAULT_HOME, _save, register, screen
from .workspace import save


def configure(commands):
    parser = commands.add_parser("history", help="audit and screen local US/KR history, read-only")
    actions = parser.add_subparsers(dest="operation", required=True)
    finos_shortcut.configure(actions, DEFAULT_HOME, "market")
    check = actions.add_parser("audit", help="check a closed SQLite release and register it if valid")
    check.add_argument("--db", type=Path, required=True, help="SQLite file or folder with one .sqlite file")
    view = actions.add_parser("screen", help="review ETF or stock volume from a registered release")
    for command in (check, view):
        command.add_argument("--out", type=Path, default=DEFAULT_HOME, help="private history folder")
    view.add_argument("--listing-id", type=int, nargs="+", default=[])
    view.add_argument("--identifier", nargs="+", default=[], help="exact SYMBOL.MIC identifiers")
    view.add_argument("--market", choices=("KR", "US"), help="all periods covering the selected session")
    view.add_argument("--asset", choices=("ETF", "Stock"), default="ETF", help="for --market")
    view.add_argument("--date", help="local exchange date YYYY-MM-DD, default last session per market")
    view.add_argument("--lookback", type=int, default=20)
    view.add_argument("--audit-id", help="pin an earlier accepted audit")
    view.add_argument("--db", type=Path, help="alternate location of the identical audited SQLite file")
    view.add_argument("--as-of", help="require the selected release to have been seen by this ISO timestamp")


def _cell(value):
    return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace(
        "|", "&#124;").replace("[", "&#91;").replace("]", "&#93;").replace("\n", " ").replace("\r", " ")


def audit_note(result):
    lines = ["# 시세 DB 검증", "", f"**{result['status']}** · {result['checked_at']} · 검토 대기",
             "", f"검증 ID `{result['audit_id']}`"]
    if "release" in result:
        release = result["release"]
        checks = result["source_validation"]
        priced = sum(row["priced_listings"] for row in result["coverage"])
        listings = sum(row["listings"] for row in result["coverage"])
        lines += [
            "", f"자료 ID `{release['snapshot_id']}` · 원본 갱신 {release['updated_utc']}",
            "", (f"시세 {result['daily_price_count']:,}건 · 제공처 기록 {checks['passed']}/{checks['current']} 통과"
                 f" · 다른 버전 {checks['other_releases']}건 제외"),
            "", (f"시세가 있는 상장 구간 {priced:,}/{listings:,}개 · SQLite 무결성 오류 {result['checks']['integrity_check']}건"
                 f" · 외래 키 오류 {result['checks']['foreign_key_check']}건"),
            "", "제공처 검증 기록과 별도로 거래일, 종목, 가격, 수량과 주식·ETF의 분할 및 현금 분배 자료를 대조했습니다.",
            "구간 내 누락은 첫 시세와 마지막 시세 사이의 빈 거래일입니다. 한 관측치에 여러 경고가 있을 수 있습니다.",
            "JSON의 `coverage_exceptions`에서 상장 ID별 누락일과 수정 자료 불일치를, "
            + "`actions`의 `withheld_cash_days`에서 현금 합계 보류일을 확인하세요.",
            "",
        ]
        for market in result["markets"]:
            lines.append(f"- {market['country']} · {market['first_date']} ~ {market['last_date']} · "
                         f"{market['sessions']:,}거래일 · 마지막 거래일 시세 {market['final_session_quotes']:,}건")
        lines += [
            "", "| 시장 | 유형 | 상장 구간 | 시세 보유 | 관측 건수 | 구간 내 누락 | 거래량 0 | 거래량 미상 | 수정종가 누락 |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for row in result["coverage"]:
            lines.append(f"| {row['country']} | {_cell(row['asset_type'])} | {row['listings']:,} | "
                         f"{row['priced_listings']:,} | {row['prices']:,} | {row['missing_internal_sessions']:,} | "
                         f"{row['zero_volume']:,} | {row['missing_volume']:,} | {row['missing_adjusted_close']:,} |")
    for title, issues in (("등록 보류", result["failures"]), ("별도 확인 사항", result["warnings"])):
        if issues:
            lines += ["", "## " + title, ""] + ["- " + _cell(x) for x in issues]
    return "\n".join(lines) + "\n"


def _ratio(value):
    return "—" if value is None else f"{value:.2f}×"


def screen_note(result):
    n = result["lookback"]
    counts = result["counts"]
    lines = [
        "# 주식·ETF 거래량 점검", "", f"**{result['status']}** · 과거 자료 · 검토 대기",
        "", f"자료 ID `{result['snapshot_id']}` · 검증 ID `{result['audit_id']}`",
        "", f"원본 갱신 {result['updated_utc']} · 최초 수집 {result['first_seen_at']}",
        "", (f"전체 {len(result['items']):,}개 · 판단 보류 {counts.get('unresolved', 0):,}개 · "
             f"확인 필요 {counts.get('review', 0):,}개 · 이상 없음 {counts.get('ok', 0):,}개"),
        "", (f"거래량 0인 날은 기준일 포함 최근 {n}거래일에서 셉니다. "
             f"비율은 기준일 수량을 직전 {n}거래일의 평균과 중앙값으로 각각 나눈 값입니다."),
        "", "‘—’는 판단 보류입니다. 상장 구간별 점검이며 투자 적격성, NAV 성과, 자금 유출입과 체결 비용은 평가하지 않습니다.",
    ]
    if result["warnings"]:
        lines += ["", *["- " + _cell(x) for x in result["warnings"]]]
    lines += [
        "",
        "| 기준일 | 종목 | 상장 ID | 상태 | 최근 자료 | 거래량 0 | 마지막 양수 거래일 | 직전 자료 | 평균 대비 | 중앙값 대비 | 확인 사유 |",
        "|---|---|---:|---|---:|---:|---|---:|---:|---:|---|",
    ]
    priority = {"unresolved": 0, "review": 1, "ok": 2}
    for row in sorted(result["items"], key=lambda x: priority[x["status"]]):
        valid = row.get("valid_sessions", 0)
        prior = row.get("valid_prior_sessions", 0)
        zeros = row["zero_volume_days"] if valid else "—"
        lines.append(f"| {row['as_of_date'] or '—'} | {_cell(row.get('identifier', '—'))} | "
                     f"{row.get('listing_id', '—')} | {row['status']} | {valid}/{n} | {zeros} | "
                     f"{row.get('last_positive_date') or '—'} | {prior}/{n} | {_ratio(row['vs_prior_mean'])} | "
                     f"{_ratio(row['vs_prior_median'])} | {_cell(', '.join(row['issues']))} |")
    return "\n".join(lines) + "\n"


def command(args):
    if args.operation == "finos":
        return finos_shortcut.command(args)
    if args.operation == "audit":
        result = register(args.db, args.out)
        path = args.out / "audits" / result["audit_id"]
        note = audit_note(result)
        print(f"Audit {result['status']}. Warnings: {len(result['warnings'])}")
        for failure in result["failures"]:
            print(f"Withheld: {failure}")
    else:
        result = screen(home=args.out, listing_ids=args.listing_id, identifiers=args.identifier,
                        market=args.market, asset=args.asset, day=args.date, lookback=args.lookback,
                        audit_id=args.audit_id, as_of=args.as_of, source=args.db)
        path = args.out / "screens" / result["screen_id"]
        note = screen_note(result)
        _save(path.with_suffix(".json"), result)
        print(f"Retrospective {result['snapshot_id']}. Listing counts: {result['counts']}")
        for warning in result["warnings"]:
            print(f"Warning: {warning}")
    save(path.with_suffix(".md"), note)
    print(path.with_suffix(".md"))
    print(path.with_suffix(".json"))
    return 2 if result["status"] in ("failed", "unresolved") else 0
