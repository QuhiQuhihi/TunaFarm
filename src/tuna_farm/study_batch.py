"""Preview prepared studies offline or submit only the team's study registration form."""
import hashlib
import json
import os
import re
from collections import Counter
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from pathlib import Path

from . import idea_inbox
from .analysis import identity
from .finos_shortcut import RESEARCH_PORT
from .workspace import load

_STUDY = "/tuna-farm/desk/study"
_FIELDS = ("idea_id", "version", "experiment_id", "source")
_STUDY_FIELDS = {"action", "experiment_id", "identity", "idea", "periods", "methods", "provenance"}
_COUNTS = ("methods", "scored", "failed", "rejected")
_RECORDED = ("completed", "failed", "design_failed")


def _file(path):
    if str(path).startswith(("\\\\", "//")):
        raise ValueError("로컬 연구 폴더를 지정하세요.")
    path = path.absolute()
    if any(p.is_symlink() or p.is_junction() for p in (*reversed(path.parents), path)):
        raise ValueError("연결된 연구 폴더나 파일을 사용할 수 없습니다.")
    return idea_inbox._private_path(path)


def read_prepared(workspace, source):
    """Parse the exact bytes covered by a content-addressed study name."""
    if not isinstance(source, str) or not re.fullmatch("study-[0-9a-f]{64}", source):
        raise ValueError("준비한 자료의 이름과 SHA-256을 확인하세요.")
    try:
        raw = _file(Path(workspace) / "study_inputs" / (source + ".json")).read_bytes()
    except (OSError, ValueError, TypeError, RuntimeError):
        raise ValueError("비공개 study_inputs 원본 파일과 경로를 확인하세요.") from None
    if source != "study-" + hashlib.sha256(raw).hexdigest():
        raise ValueError("원본 파일의 SHA-256이 자료 이름과 다릅니다.")
    try:
        data = load(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError):
        raise ValueError("중복 필드가 없는 UTF-8 JSON 자료를 지정하세요.") from None
    if (not isinstance(data, dict) or data.get("action") != "study"
            or not isinstance(data.get("idea"), dict)
            or data["idea"].get("data_kind") not in ("historical", "synthetic")):
        raise ValueError("합성 자료나 과거 자료의 실험 등록만 지원합니다.")
    if (data.keys() - _STUDY_FIELDS or not isinstance(data.get("identity"), dict)
            or not isinstance(data.get("periods"), list) or not data["periods"]
            or not all(isinstance(period, dict) and isinstance(period.get("stocks"), list)
                       and period["stocks"] for period in data["periods"])):
        raise ValueError("실험 등록 항목과 자료 출처, 구간별 종목 목록을 확인하세요.")
    return data


def _preview(workspace, index, job, counts):
    row = {"index": index, "status": "withheld"}
    if not isinstance(job, dict) or job.keys() != set(_FIELDS):
        return {**row, "reason": "아이디어 ID, 버전, 실험 ID, 자료 이름 네 항목만 지정하세요."}
    try:
        row["experiment_id"] = identity(job["experiment_id"])
        row["idea_id"] = identity(job["idea_id"])
    except ValueError:
        return {**row, "reason": "아이디어 ID와 실험 ID의 형식을 확인하세요."}
    if counts[row["experiment_id"]] > 1:
        return {**row, "reason": "일괄 등록 목록에 같은 실험 ID가 두 번 이상 있습니다."}
    if type(job["version"]) is not int or not 1 <= job["version"] <= 999_999_999:
        return {**row, "reason": "제안 버전은 1~9자리 양의 정수로 지정하세요."}
    try:
        data = read_prepared(workspace, job["source"])
    except ValueError as exc:
        return {**row, "reason": str(exc)}
    return {**row, **job, "data_kind": data["idea"]["data_kind"], "status": "ready"}


def _key(workspace):
    key = os.environ.get("TUNA_FARM_RESEARCH_MANAGER_KEY")
    if key is None:
        try:
            key = _file(Path(workspace) / "workspace-manager.key").read_text(encoding="ascii").rstrip("\r\n")
        except (OSError, ValueError, RuntimeError):
            raise ValueError("연구 환경의 담당자 키를 확인하세요.") from None
    if (key in (os.environ.get("TUNA_FARM_RESEARCH_READER_KEY"), os.environ.get("TUNA_FARM_OPENBB_KEY"))
            or len(key) < 32 or not key.isascii() or not key.isprintable() or key != key.strip()):
        raise ValueError("조회용 키와 OpenBB 기록용 키에서 분리한 연구 담당자 키를 지정하세요.")
    return key


def _request(port, key, payload=None):
    headers = {"X-API-KEY": key, "Content-Type": "application/json"}
    body = json.dumps(payload).encode() if payload else None
    try:
        with closing(HTTPConnection("127.0.0.1", port, timeout=120 if payload else 5)) as conn:
            conn.request("POST" if payload else "GET", _STUDY if payload else "/", body=body, headers=headers)
            response = conn.getresponse()
            if response.status in (401, 403):
                raise ValueError("담당자 키와 등록 권한을 확인하세요.")
            if response.status != 200:
                raise ValueError(f"등록 보류(HTTP {response.status}) · 제안 버전, 기존 실험 ID와 등록 자료를 확인하세요.")
            if response.getheader("Content-Type", "").split(";")[0] == "application/json":
                raw = response.read(65537)
                if len(raw) > 65536:
                    raise ValueError("실험 등록 응답 크기를 확인하세요.")
                result = load(raw.decode("utf-8"))
                if isinstance(result, dict):
                    return result
    except (OSError, HTTPException, UnicodeError, json.JSONDecodeError, RecursionError):
        pass
    raise ValueError("응답 확인 보류 · 연구 서버와 해당 실험 ID의 등록 이력을 확인하세요.")


def _connect(workspace, port):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("로컬 연구 서버의 포트를 확인하세요.")
    key = _key(workspace)
    # Do not send a manager key to an unrelated service on the selected port.
    try:
        with closing(HTTPConnection("127.0.0.1", port, timeout=5)) as conn:
            conn.request("OPTIONS", _STUDY)
            response = conn.getresponse()
            if response.status != 204 or response.getheader("X-Tuna-Workspace") != "workflow":
                raise ValueError("팀 연구 서버에서 실험 등록을 사용할 수 없습니다.")
    except (OSError, HTTPException):
        raise ValueError("로컬 팀 연구 서버 연결을 확인하세요.") from None
    if _request(port, key).get("scope") != "workspace":
        raise ValueError("팀 연구 환경을 확인하세요.")
    return key


def _register(port, key, row):
    form = {k: row[k] for k in _FIELDS}
    result = _request(port, key, {**form, "version": str(row["version"]), "save_record": True})
    status = result.get("status")
    counts = {k: result[k] for k in _COUNTS if k in result}
    if (result.get("experiment_id") != row["experiment_id"] or status not in _RECORDED
            or (status != "design_failed" and len(counts) != len(_COUNTS))
            or any(type(v) is not int or v < 0 for v in counts.values())
            or len(counts) == len(_COUNTS) and counts["methods"] != sum(counts[k] for k in _COUNTS[1:])):
        raise ValueError("서버 응답과 등록한 실험 ID, 후보 수를 대조하세요.")
    row.update(status=status, **counts)
    if status in ("failed", "design_failed"):
        row["reason"] = "실패 이력을 기록했습니다. 전략 검증에서 해당 실험 ID의 원인을 확인하세요."


def batch(workspace, jobs, *, save=False, port=RESEARCH_PORT):
    """Return one result per job, preserving independent registrations and recorded failures."""
    if not isinstance(jobs, list) or not jobs or type(save) is not bool:
        return {"status": "blocked", "results": [], "reason": "실험 목록과 저장 여부를 확인하세요."}
    counts = Counter(j["experiment_id"] for j in jobs
                     if isinstance(j, dict) and isinstance(j.get("experiment_id"), str))
    results = [_preview(workspace, i, job, counts) for i, job in enumerate(jobs, 1)]
    ready = [row for row in results if row["status"] == "ready"]
    if save and ready:
        try:
            key = _connect(workspace, port)
        except ValueError as exc:
            for row in ready:
                row.update(status="withheld", reason=str(exc))
        else:
            for row in ready:
                try:
                    _register(port, key, row)
                except ValueError as exc:
                    row.update(status="withheld", reason=str(exc))
    done = sum(row["status"] != "withheld" for row in results)
    status = "completed" if save else "ready"
    if done < len(results):
        status = "partial" if done else "blocked"
    statuses = Counter(row["status"] for row in results)
    return {"status": status, "results": results, "summary": {
        "registered": sum(statuses[k] for k in _RECORDED), "withheld": statuses["withheld"],
        "failed_studies": statuses["design_failed"] + statuses["failed"],
        "methods": {k: sum(row.get(k, 0) for row in results) for k in _COUNTS[1:]},
    }}
