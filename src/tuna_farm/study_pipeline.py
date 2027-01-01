"""Private CLI for feed checks, point-in-time study inputs and explicit batch registration."""
import argparse
import csv
import json
import os
import sqlite3
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from . import feed_archive, feed_quality, lab, lab_log, study_batch
from .analysis import identity
from .study_evidence import fields
from .study_panel import VERSION, compile_study
from .workflow_workspace import default_home
from .workspace import load


def _store(path, value):
    """Publish a complete, immutable UTF-8 document. Retrying never replaces the original."""
    path = study_batch._file(path)
    payload = lab_log.encode(value).encode()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_suffix("." + uuid4().hex + ".tmp")
    try:
        with tmp.open("xb") as f:
            f.write(payload)
        try:
            os.link(tmp, path)
        except FileExistsError:
            if path.read_bytes() != payload:
                raise ValueError("기존 자료와 내용이 다릅니다. 원본과 버전을 확인하세요.") from None
    finally:
        tmp.unlink(missing_ok=True)


def prepare(workspace, plan, *, save=False):
    """Compile with the approved source version and save only on an explicit request."""
    fields(plan, "data spec")
    if type(save) is not bool:
        raise ValueError("저장 여부를 확인하세요.")
    study = compile_study(workspace, plan["data"], plan["spec"])
    provenance = study["provenance"]
    source = "study-" + lab_log.digest(study)
    if save:
        root = Path(workspace)
        _store(root / "research_inputs" / "datasets" / (provenance["data"] + ".json"), plan["data"])
        _store(root / "study_inputs" / (source + ".json"), study)
    return {"status": "saved" if save else "ready", "source": source,
            "data_kind": study["idea"]["data_kind"], "dataset": provenance["data"],
            "methods": len(study["methods"]), "periods": len(study["periods"]),
            "from": study["periods"][0]["start_at"], "through": study["periods"][-1]["at"],
            "late_prices": provenance["late_prices"],
            "excluded_observations": sum(len(p["universe"]["excluded"]) for p in provenance["periods"])}


def template(workspace, version, theme, market, *, save=False):
    """Pre-fill only verified identifiers. Leave dates, sectors and independent approvals to the reviewer."""
    currency = {"KR": "KRW", "US": "USD"}[market]
    sectors, missing, filings = {}, 0, set()
    with feed_archive.open_release(workspace, version) as release:
        rows = [r for r in release.members(identity(theme)) if r["market"] == market]
        for row in rows:
            if row["role"] != "candidate":
                continue
            sid = row["identifier"]
            if not sid or sid in sectors:
                raise ValueError("상장 식별자 누락 또는 중복")
            sectors[sid] = ""
            facts = release.quarters(row["symbol"], row["issuer_id"], currency)
            missing += not facts
            filings.update((r["issuer_id"], r["accession"], r["source_version"])
                           for r in facts if not r["available_at"])
    if not sectors:
        raise ValueError("선택한 테마와 시장의 편입 후보를 확인하세요.")
    universe = {"theme": theme, "market": market, "feed_version": version, "sectors": sectors,
                "effective_at": "", "available_at": "", "source_ref": ""}
    pubs = [{"issuer_id": issuer, "accession": accession, "source_version": revision,
             "available_at": "", "source_ref": ""} for issuer, accession, revision in sorted(filings)]
    data = {"schema": VERSION, "approval_ref": "", "data_kind": "historical", "calendar": [],
            "identity": {"universe_kind": "equity", "universe_id": "", "universe_provider": "",
                         "peer_issuer": "", "benchmark_provider": ""},
            "currency": currency, "basis": "", "hedge_policy": "", "benchmark_id": "", "peer_id": "",
            "rf_id": "", "periods_per_year": None, "universes": [universe], "publications": pubs}
    spec = {"signal": "", "start_at": "", "as_of": "", "adv_days": None, "momentum_days": None,
            "aum": None, "cost_bps": None, "participation": None}
    plan = {"data": data, "spec": spec}
    name = "plan-" + lab_log.digest(plan) + ".json"
    if save:
        _store(Path(workspace) / "research_inputs" / "templates" / name, plan)
    return {"status": "draft", "saved": save, "file": name, "candidates": len(sectors),
            "without_quarter_facts": missing, "publication_evidence_needed": len(filings)}


def _read(file):
    return load(study_batch._file(file).read_text(encoding="utf-8-sig"))


def _rows(file, *, checklist=False):
    """Preserve identifiers (including leading zeroes) and empty fields as missing."""
    numeric = {"level", "traded_value", "market_cap", "revenue", "operating_income", "net_income"}
    with study_batch._file(file).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError("CSV 헤더 누락 또는 중복")
        for row in reader:
            if None in row or None in row.values():
                raise ValueError("CSV 열 수가 헤더와 다릅니다.")
            yield {k: load(v) if k in numeric else v for k, v in row.items() if v != "" or checklist}


def _plan(args):
    plan = _read(args.file)
    for name in ("prices", "quarters", "publications"):
        file = getattr(args, name)
        if file:
            checklist = name == "publications"
            if name in plan["data"] and not (checklist and all(
                    r.get("available_at") == r.get("source_ref") == "" for r in plan["data"][name])):
                raise ValueError("같은 자료를 JSON과 CSV 양쪽에서 지정했습니다.")
            plan["data"][name] = list(_rows(file, checklist=checklist))
    return plan


def _demo():
    from .study_sample import sample

    with TemporaryDirectory() as tmp:
        preview = prepare(tmp, sample(), save=True)
        request = study_batch.read_prepared(tmp, preview["source"])
        request["experiment_id"] = "demo"
        request["idea"].update(idea_id="training", theme="합성 연구", hypothesis="영업이익률 순위 검증",
                               counterargument="비용 민감도", next_check="별도 구간 확인")
        db = Path(tmp) / "training.sqlite"
        result = lab.execute(db, "synthetic", "demo", request)
        trials = lab.research(db, "synthetic")["demo"]["methods"]
        if any("excess" in t for t in trials.values() if t["status"] == "failed"):
            raise ValueError("실패한 후보에 수익률이 있습니다.")
        return {**result, "periods": preview["periods"], "data_kind": "synthetic", "persisted": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description="팀 연구 자료 점검과 전략 실험 준비")
    parser.add_argument("--workspace", type=Path, default=default_home(), help="Git 밖의 비공개 팀 연구 폴더")
    commands = parser.add_subparsers(dest="op", required=True)
    commands.add_parser("audit", help="현재 수집본을 읽기 전용으로 점검")
    commands.add_parser("sync", help="검사 결과와 종목군·재무 원본을 버전별로 보관")
    commands.add_parser("demo", help="임시 폴더에서 합성 실험 실행")
    commands.add_parser("sample", help="합성 입력 JSON을 표준 출력으로 내보내기")
    draft = commands.add_parser("template", help="보관본에서 확인할 자료 목록과 실험 서식 준비")
    draft.add_argument("version", help="보관한 수집본의 SHA-256")
    draft.add_argument("theme", help="시장 지도 번호")
    draft.add_argument("market", choices=["KR", "US"])
    draft.add_argument("--save", action="store_true", help="비공개 서식 저장")
    for op, label in (("prepare", "검증할 자료와 규칙 구성"), ("batch", "실험 등록 목록 점검")):
        command = commands.add_parser(op, help=label)
        command.add_argument("file", type=Path)
        command.add_argument("--save", action="store_true",
                             help="실험 입력 저장" if op == "prepare" else "7798 팀 연구 서버에 실험 등록")
        if op == "prepare":
            for name in ("prices", "quarters", "publications"):
                command.add_argument("--" + name, type=Path, help="비공개 UTF-8 CSV")
    args = parser.parse_args(argv)
    try:
        if args.op in ("audit", "sync"):
            result = (feed_quality.audit if args.op == "audit" else feed_quality.sync)(args.workspace)
            result["messages"] = [feed_quality.MESSAGES[key] for key in result["issues"]]
        elif args.op == "template":
            result = template(args.workspace, args.version, args.theme, args.market, save=args.save)
        elif args.op == "prepare":
            result = prepare(args.workspace, _plan(args), save=args.save)
        elif args.op == "batch":
            result = study_batch.batch(args.workspace, _read(args.file), save=args.save)
        elif args.op == "sample":
            from .study_sample import sample

            result = sample()
        else:
            result = _demo()
    except (OSError, sqlite3.Error):
        result = {"status": "blocked", "reason": "비공개 연구 폴더와 자료 파일을 확인하세요."}
    except (KeyError, AttributeError, ArithmeticError, TypeError, IndexError, RecursionError, UnicodeError):
        result = {"status": "blocked", "reason": "입력 원본의 필드와 자료형·단위·범위를 확인하세요."}
    except ValueError as exc:
        result = {"status": "blocked", "reason": str(exc)}
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    failed = result.get("summary", {}).get("failed_studies", 0)
    return 2 if failed or result.get("status") in ("blocked", "partial", "failed", "design_failed") else 0


if __name__ == "__main__":
    sys.exit(main())
