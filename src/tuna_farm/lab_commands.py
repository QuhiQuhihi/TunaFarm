"""Research CLI and paper portfolio file inbox. Never move or edit input files."""
import json
import sqlite3
import sys
import time

from . import lab_demo
from .analysis import identity
from .lab import ERRORS, execute, research
from .lab_log import history
from .workspace import load


def _print(data):
    print(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2), flush=True)


def _failed(reply):
    return reply["status"].endswith("failed") or bool(reply.get("failed"))


def seed(path):
    """Pre-specified choices exercise the full lifecycle, with no real market history."""
    replies = []
    past = history(path, "synthetic")
    for signal, title in (("quality", "수익성 상위 기업"), ("value", "저평가 우량주"),
                          ("momentum", "가격 모멘텀")):
        exp = "sample-" + signal
        end = "statistics" if signal == "momentum" else "assessment"
        if any(e["experiment_id"] == exp and e["event"] == end for e in past):
            continue
        requests = [lab_demo.study(exp, title, signal)]
        if signal != "momentum":
            requests.extend([
                {"action": "freeze", "experiment_id": exp, "method_id": signal+"-6-equal-c30-b0-r1-a0",
                 "reason": "검증 예시로 사전 지정한 6종목 동일가중. 다른 후보와 거래비용 비교 필요."},
                lab_demo.sample_step(exp, "oos", lab_demo.TRAIN, lab_demo.OOS),
                lab_demo.sample_step(exp, "forward", lab_demo.TRAIN+lab_demo.OOS, 35),
            ])
            cutoff = requests[-1]["as_of"]
            requests.append({"action": "assess", "experiment_id": exp, "as_of": cutoff,
                             "history_ref": "synthetic-no-launches", "history": [],
                             "market": lab_demo.market(cutoff)})
        for request in requests:
            reply = execute(path, "synthetic", "demo-manager", request)
            if reply["status"].endswith("failed"):
                raise ValueError(reply["reason"] if "reason" in reply else str(reply))
            replies.append(reply)
    return replies


def poll(path, kind, actor, inbox, seen):
    """A bad file blocks later observations for its experiment, never other experiments."""
    if not inbox.is_dir():
        raise ValueError("모의 운용 입력 폴더를 확인하세요.")
    blocked = set()
    errors = 0
    for file in sorted(inbox.glob("*.json")):
        if file.is_symlink() or not file.is_file():
            continue
        exp = None
        try:
            stamp = file.stat().st_mtime_ns
            if seen.get(file) == stamp:
                continue
            request = load(file.read_text(encoding="utf-8-sig"))
            exp = identity(request["experiment_id"])
            if exp in blocked:
                continue
            if request["action"] != "forward":
                raise ValueError("전용 폴더는 forward만 지원합니다.")
            reply = execute(path, kind, actor, request)
            _print(reply)
            if _failed(reply):
                blocked.add(exp)
                errors += 1
            else:
                seen[file] = stamp
        except (*ERRORS, OSError, sqlite3.Error) as exc:
            if isinstance(exp, str):
                blocked.add(exp)
            print(f"{file.name} · {exc}", file=sys.stderr, flush=True)
            errors += 1
    return errors


def command(args):
    if args.action == "lab-demo":
        _print(seed(args.db))
        return 0
    kind = args.data_kind
    if args.action == "lab":
        reply = execute(args.db, kind, args.owner, load(args.input.read_text(encoding="utf-8-sig")))
        _print(reply)
        return 2 if _failed(reply) else 0
    if not args.db.is_file():
        raise ValueError("연구 DB가 없습니다.")
    if args.action == "lab-log":
        if args.events:
            _print(history(args.db, kind, args.experiment_id))
        else:
            studies = research(args.db, kind)
            _print([{k: v for k, v in s.items() if k != "events"} for exp, s in studies.items()
                    if not args.experiment_id or args.experiment_id == exp])
        return 0
    if args.interval < 0:
        raise ValueError("대기 간격은 0 이상이어야 합니다.")
    seen = {}
    try:
        while True:
            errors = poll(args.db, kind, args.owner, args.inbox, seen)
            if not args.interval:
                return 2 if errors else 0
            time.sleep(args.interval)
    except KeyboardInterrupt:
        return 0
