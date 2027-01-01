"""Compatibility entry points for the three former read-only FINOS servers."""

import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

RESEARCH_PORT = 7798


def configure(actions, source, tab):
    parser = actions.add_parser("finos", help="실행 중인 Tuna Farm Research 연결 확인")
    parser.set_defaults(source_home=source, tab=tab)
    parser.add_argument("--local", action="store_true", help="이 PC의 공개 자료 파일럿 확인")
    parser.add_argument("--open", action="store_true", help="연결된 대시보드의 해당 탭 열기")
    parser.add_argument("--port", type=int, default=RESEARCH_PORT, help=f"통합 연결 포트 {RESEARCH_PORT}")
    parser.add_argument("--origin", default="http://localhost:3000")
    parser.add_argument("--out", type=Path, default=source, help=f"기존 원본 폴더 확인 ({source})")


def command(args):
    # A reader shortcut must never create a manager key or initialize a journal.
    from . import research_desk

    if not args.local:
        raise ValueError(
            "개별 조회 서버는 통합됐습니다. 비공개 자료는 담당자 키를 설정하고 "
            "research --funds <펀드> --rebalance <사례> --history <시세> --out <별도 기록 폴더> "
            "--port <전용 포트>로 실행하세요. 공개 파일럿과 자료를 분리하세요."
        )
    origin = urlsplit(args.origin)
    if (origin.scheme not in ("http", "https") or origin.hostname not in ("localhost", "127.0.0.1")
            or origin.username is not None or args.origin != f"{origin.scheme}://{origin.netloc}"
            or origin.port == 0 or not args.origin.isascii() or any(c.isspace() for c in args.origin)):
        raise ValueError("--origin에 이 PC의 FINOS 주소를 입력하세요. 기본 주소는 http://localhost:3000입니다.")
    if args.port != RESEARCH_PORT or args.out.absolute() != args.source_home.absolute():
        raise ValueError(
            f"이 명령은 포트 {RESEARCH_PORT}와 기본 원본 폴더 {args.source_home}만 지원합니다. "
            f"다른 자료나 포트를 쓰려면 research 명령에서 기존 --out 경로를 --{args.action}에 지정하고 "
            "--out에는 별도 기록 폴더를, --port에는 통합 연결 포트를 지정하세요."
        )
    mode = research_desk._running(args.port, args.origin)
    if not mode:
        raise ValueError(
            f"포트 {RESEARCH_PORT}에서 Tuna Farm Research 연결을 확인하지 못했습니다. "
            f"python -m tuna_farm research --local --open --tab {args.tab} --origin {args.origin} 명령으로 시작하세요."
        )
    if args.open:
        options = {"workflow": True} if mode == "workflow" else {}
        url = research_desk._dashboard(research_desk.HOME, args.origin, args.tab, **options)
        if not webbrowser.open(url):
            raise ValueError(f"브라우저에서 {url} 주소를 여세요.")
    print(f"Tuna Farm Research · 포트 {RESEARCH_PORT} 연결 확인")
    return 0
