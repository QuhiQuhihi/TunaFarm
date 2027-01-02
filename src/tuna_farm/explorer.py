"""Export a public ETF snapshot or launch Explorer with the local research workspace."""

import argparse
import errno
import getpass
import json
import os
import secrets
import sqlite3
import webbrowser
from pathlib import Path
from uuid import uuid4

from . import (
    explorer_data,
    explorer_quotes,
    explorer_server,
    fund_monitor,
    peer_study,
    periods,
    research_desk,
    workflow_workspace,
)

WEB = Path(__file__).parent / "web" / "explorer"
OUTPUT = Path("runs/explorer/index.html")
EXPLORER_PORT = 7808


class RefreshUnavailable(ValueError):
    """Keep the previously exported dashboard when the source checks fail."""


def render(data):
    def asset(filename):
        return (WEB / filename).read_text(encoding="utf-8")

    payload = json.dumps({"researchDate": peer_study.RESEARCH_DATE, **data, "periodLabels": periods.LABELS,
                          "themeWindows": periods.THEME_PRESETS,
                          "themeLabels": {n: periods.basket_label(n) for n in periods.THEME_WINDOWS}},
                         ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    modules = ("icons", "chart", "comparisons", "views", "examples", "research_cards", "ideas",
               "timing", "launch", "regime_plot", "strategy", "discovery", "workspace", "editor", "dashboard")
    js = "\n".join(asset(name + ".js") for name in modules)
    # The shell contains the interface only. Load dated observations on demand
    # through the session-bound workspace, never from a saved ETF page.
    atlas_js = "\n;\n".join(asset("atlas/" + name + ".js") for name in ("atlas", "terrain", "detail", "controls"))
    js += "\nfunction mountMarketAtlas(root, D, bridge) {\n" + atlas_js + "\n}\n"
    sheets = ("dashboard", "workspace", "research_cards", "editor", "timing", "strategy", "product", "launch")
    css = "\n".join(asset(name + ".css") for name in sheets)
    return (asset("index.html").replace("/*CSS*/", css)
            .replace("/*ATLAS_CSS*/", asset("atlas/atlas.css"))
            .replace("<!--ATLAS_VIEW-->", asset("atlas/view.html"))
            .replace("/*JS*/", js).replace("/*DATA*/", payload.replace("<", "\\u003c")))


def saved_page(path):
    """Reuse verified data only. Never serve scripts or old launch URLs from an export."""
    text = path.read_text(encoding="utf-8")
    _, marker, tail = text.partition('<script type="application/json" id="data">')
    if not marker:
        raise ValueError("저장본에서 ETF 자료를 찾지 못했습니다.")
    data = json.loads(tail.partition("</script>")[0])
    if not isinstance(data, dict) or not data.get("funds"):
        raise ValueError("저장본에 ETF 자료가 없습니다.")
    data.pop("links", None)
    return render(data)


def build():
    data = explorer_data.snapshot()
    if not data["funds"]:
        raise ValueError("확인된 ACE 공시가 없습니다.")
    if data["stale"] or any(f["history_stale"] for f in data["funds"]):
        if OUTPUT.is_file():
            raise RefreshUnavailable("공시 또는 시세를 검증하지 못해 기존 저장본을 유지했습니다. "
                                     "등록 당시의 시세 파일과 공시 버전을 확인하세요.")
    else:
        explorer_quotes.enrich(data["funds"])
    page = render(data)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    temp = OUTPUT.with_suffix("." + uuid4().hex + ".tmp")
    try:
        temp.write_text(page, encoding="utf-8")
        temp.replace(OUTPUT)
    finally:
        temp.unlink(missing_ok=True)
    return OUTPUT.resolve()


def open_page(url):
    if os.name == "nt":
        os.startfile(url)
    elif not webbrowser.open(url):
        raise OSError("Browser launch failed")


def local_workspace(owner):
    from .explorer_workspace import ExplorerWorkspace

    # Keep the development desk independent of managed cases and the decisions journal.
    desk = workflow_workspace.WorkflowDesk(None, research_desk.HOME, workflow_workspace.default_home())
    funds = research_desk.PILOT_HOME / "funds"
    if funds.is_dir():
        # Only public symbols are needed for the brand comparison and exclusion checks.
        try:
            run = fund_monitor.read_run(funds)
            if (run["scope"] == "public" and run["phase"] == "monitor" and run["data_kind"] == "historical"
                    and all(f["fund_id"] == key and "records_sha256" not in f for key, f in run["funds"].items())):
                desk.catalog = {key: {} for key in run["funds"]}
        except (ValueError, OSError, KeyError, TypeError):
            pass
    return ExplorerWorkspace(desk, owner)


def _owner():
    if "TUNA_FARM_OPENBB_KEYS" not in os.environ:
        return "local-analyst"
    keys = research_desk.manager_keys()
    supplied = getpass.getpass("연구 기록에 사용할 본인 관리자 키를 입력하세요. ")
    for name, key in keys.items():
        if supplied.isascii() and secrets.compare_digest(key, supplied):
            return name
    raise ValueError("등록된 관리자 키를 확인하세요.")


def launch(page):
    html = saved_page(page) if page.is_file() else render({"funds": []})
    owner = _owner()

    def workspace():
        return local_workspace(owner)

    # A second launcher must not change the browser origin or take over a session.
    address = f"http://127.0.0.1:{EXPLORER_PORT}/"
    try:
        server = explorer_server.make_server(html, workspace, port=EXPLORER_PORT)
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE or getattr(exc, "winerror", None) == 10048:
            raise SystemExit(
                f"{EXPLORER_PORT} 포트를 이미 사용 중입니다. Explorer가 실행 중이면 기존 탭을 사용하세요. "
                "다시 열려면 작업을 저장하고 기존 Explorer 실행 창에서 Ctrl+C를 누른 뒤 재실행하세요."
            ) from None
        raise SystemExit(f"Explorer를 {address}에서 시작할 수 없습니다. 로컬 포트 설정을 확인하세요.") from None
    with server:
        open_page(server.url)
        print(f"Explorer 실행 중 {address}  이 창을 닫거나 Ctrl+C를 누르면 로컬 연결이 종료됩니다.", flush=True)
        try:
            server.serve_until_idle(8 * 3600)
        except KeyboardInterrupt:
            pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--open", action="store_true", help="저장된 ETF 자료와 로컬 연구 공간을 함께 엽니다.")
    parser.add_argument("--refresh", action="store_true", help="공시와 시세를 다시 검증하고 화면을 갱신합니다.")
    args = parser.parse_args()
    page = OUTPUT.resolve()
    if args.refresh or not args.open or (not page.is_file() and (research_desk.PILOT_HOME / "funds").exists()):
        print("공개 ACE 공시와 로컬 시세를 확인하고 있습니다.", flush=True)
        try:
            page = build()
        except RefreshUnavailable as exc:
            raise SystemExit(str(exc)) from None
        except (ValueError, OSError, KeyError, TypeError, sqlite3.Error) as exc:
            raise SystemExit("화면을 갱신하지 못했습니다. ACE 공시와 등록 시세의 버전, 출력 폴더를 확인하세요."
                             f" ({type(exc).__name__})") from None
    if page.is_file():
        print(page)
    else:
        print("등록된 ETF 자료가 없어 신상품 개발부터 엽니다.")
    if args.open:
        try:
            launch(page)
        except (ValueError, EOFError) as exc:
            raise SystemExit(f"Explorer 저장본과 실행 설정을 확인하세요. {exc}") from None
        except OSError:
            if not page.is_file():
                raise SystemExit("로컬 연구 화면을 열지 못했습니다. 기본 브라우저와 실행 설정을 확인하세요.") from None
            raise SystemExit(f"로컬 화면을 열지 못했습니다. ETF 조회용 저장본은 다음 경로에 있습니다.\n{page}") from None


if __name__ == "__main__":
    main()
