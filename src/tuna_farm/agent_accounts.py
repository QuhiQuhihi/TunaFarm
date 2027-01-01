"""One local Windows user. Let each official CLI manage its own account and browser sign-in."""

import json
import os
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, Thread

from .agent_settings import AgentSettings

LABELS = {"codex": "Codex", "claude": "Claude", "agy": "agy"}
_STATUS = {"codex": ["login", "status"], "claude": ["auth", "status", "--json"], "agy": ["login", "--status"]}
_LOGIN = {"codex": ["login"], "claude": ["auth", "login", "--claudeai"], "agy": ["login"]}
_LOCKS = {p: Lock() for p in LABELS}
_DISABLED = ("shell_tool", "apps", "plugins", "hooks", "multi_agent", "multi_agent_v2", "browser_use", "computer_use",
             "image_generation", "skill_mcp_dependency_install", "skill_env_var_dependency_prompt")
_ASK = {
    "codex": ["exec", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only",
              *(arg for flag in _DISABLED for arg in ("--disable", flag)),
              "--enable", "skip_host_skill_discovery", "-c", 'approval_policy="never"', "-"],
    "claude": ["-p", "--tools", "", "--strict-mcp-config", "--setting-sources", "project", "--settings",
               '{"disableAllHooks":true,"autoMemoryEnabled":false}', "--disable-slash-commands", "--no-chrome",
               "--no-session-persistence", "--permission-mode", "dontAsk", "--output-format", "json"],
    "agy": ["--no-server", "--disable-slash-commands", "--sandbox", "--settings",
            '{"agentMode":"","toolPermission":"strict"}', "--input-format", "stream-json",
            "--output-format", "stream-json"],
}
_ENV = {"APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOME", "HOMEDRIVE", "HOMEPATH", "USERNAME", "USERDOMAIN",
        "TEMP", "TMP", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATH", "PATHEXT", "PROGRAMDATA", "PROGRAMFILES",
        "PROGRAMFILES(X86)", "PROGRAMW6432", "SYSTEMDRIVE", "PROCESSOR_ARCHITECTURE", "LANG"}


def _exe(provider):
    if provider not in LABELS:
        raise ValueError("지원하지 않는 계정입니다.")
    if provider == "codex":
        # Explorer-launched sessions can have only npm's .cmd shim on PATH. Run its bundled binary directly.
        if binary := shutil.which("codex.exe"):
            return binary
        npm = Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming") / "npm/node_modules/@openai"
        path = npm / "codex/node_modules/@openai/codex-win32-x64/vendor/x86_64-pc-windows-msvc/bin/codex.exe"
    elif provider == "claude":
        local = Path(__file__).resolve().parents[2] / "runs/checks/claude-runtime"
        path = local / "node_modules/@anthropic-ai/claude-code/bin/claude.exe"
        if not path.is_file():
            path = Path.home() / ".local/bin/claude.exe"
    else:
        path = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "agy/bin/agy.exe"
    return str(path) if path.is_file() else None


def _options():
    return {"env": {k: v for k, v in os.environ.items() if k.upper() in _ENV},
            "stderr": subprocess.DEVNULL, "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}


def _run(exe, args, data=b"", timeout=10):
    with TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        return subprocess.run([exe, *args], check=False, cwd=folder, input=data, timeout=timeout,
                              stdout=subprocess.PIPE, **_options())


@lru_cache(maxsize=4)
def _codex_native_flags(exe, modified):
    """Check the installed binary once per revision. Never retry a paid prompt."""
    help_text = _run(exe, ["exec", "--help"])
    return help_text.returncode == 0 and all(
        flag in help_text.stdout.split()
        for flag in (b"--effort", b"--service-tier", b"--web-search", b"--no-read-memories")
    )


def status(provider):
    exe = _exe(provider)
    if not exe:
        return "missing"
    try:
        result = _run(exe, _STATUS[provider])
        if result.returncode == 1:
            return "login"
        if result.returncode:
            return "error"
        if provider == "claude" and json.loads(result.stdout).get("loggedIn") is not True:
            return "login"
        return "connected"
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        return "error"


def _wait_for_login(process, folder, lock):
    try:
        try:
            process.wait(timeout=180)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    finally:
        lock.release()
        folder.cleanup()


def login(provider):
    """Start the provider's own browser flow once, without returning any sign-in URL or token."""
    exe = _exe(provider)
    if not exe:
        raise ValueError("공식 CLI를 먼저 설치하세요.")
    lock = _LOCKS[provider]
    if not lock.acquire(blocking=False):
        return
    folder = None
    try:
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        process = subprocess.Popen([exe, *_LOGIN[provider]], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   cwd=folder.name, **_options())
    except (OSError, subprocess.SubprocessError):
        lock.release()
        if folder:
            folder.cleanup()
        raise ValueError("로그인 창을 열지 못했습니다.") from None
    Thread(target=_wait_for_login, args=(process, folder, lock), daemon=True).start()


def _answer(provider, output):
    if provider == "codex":
        return output
    if provider == "claude":
        obj = json.loads(output)
        return None if obj.get("is_error") else obj.get("result")
    result = {}
    for line in output.splitlines():
        if line.strip():
            obj = json.loads(line)
            if obj.get("event") == "result":
                result = obj["result"]
    return result.get("response") if result.get("status") == "SUCCESS" else None


def ask(provider, prompt, *, settings=None):
    exe = _exe(provider)
    if not exe:
        raise ValueError("공식 CLI를 먼저 설치하세요.")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("질문을 입력하세요.")
    if settings is not None and (not isinstance(settings, AgentSettings) or settings.provider != provider):
        raise ValueError("선택한 서비스에 맞는 모델 설정을 확인하세요.")
    if provider == "agy":
        prompt = json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n"
    try:
        args = _ASK[provider]
        if provider == "codex":
            native = _codex_native_flags(exe, Path(exe).stat().st_mtime_ns)
            args = (settings or AgentSettings(provider)).arguments(args, native_codex=native)
        elif settings is not None:
            args = settings.arguments(args)
        result = _run(exe, args, prompt.encode("utf-8"), timeout=90)
        if not result.returncode:
            response = _answer(provider, result.stdout.decode("utf-8"))
            if isinstance(response, str) and response.strip():
                return response.strip()
    except subprocess.TimeoutExpired:
        raise ValueError("모델 응답 시간이 초과됐습니다.") from None
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError, KeyError, TypeError):
        pass
    raise ValueError("모델이 응답하지 않았습니다. 계정 연결과 사용 한도를 확인하세요.")
