"""Start the synthetic FINOS Workspace desktop pilot. Requires Docker Desktop."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

HERE = Path(__file__).resolve().parent
RUNTIME = HERE.parents[1] / "runs" / "checks" / "finos"
PROJECT = "tuna-farm-finos-check"
COMPOSE = ("compose", "-p", PROJECT, "--project-directory", str(RUNTIME), "-f", str(HERE / "compose.yaml"))
LOGIN = RUNTIME / "test-login.json"
PENDING = RUNTIME / "pending-login.json"
EMAIL = "tuna-farm-demo@example.com"

# Run the release's own secret and seed helpers without network access. Only
# the ignored setup directory is mounted. No secrets go to stdout or argv.
SEED = """
from pathlib import Path
import secrets
from scripts.create_local_env import secrets_for, seed_config
root = Path("/setup")
config = root / "cfgs" / "config.toml"
if not config.exists():
    config.write_text(seed_config("Tuna Farm", "tuna-farm-demo@example.com"))
target = root / "runtime.env"
if not target.exists():
    values = secrets_for(secrets.token_urlsafe(48), secrets.token_urlsafe(32), secrets.token_urlsafe(32))
    with target.open("x") as f:
        for key, value in values.items():
            print(key, "=", value, sep="", file=f)
"""


def docker(*args, stdin=b"", timeout=180, check=True):
    # Docker can include environment details in diagnostics. Keep the output private.
    proc = subprocess.run(["docker", *args], cwd=RUNTIME, input=stdin, capture_output=True, check=False,
                          timeout=timeout, env={**os.environ, "COMPOSE_DISABLE_ENV_FILE": "1"})
    if proc.returncode:
        if not check:
            return None
        raise RuntimeError(f"Docker {args[0]} failed. Check Docker Desktop, ports 3000 and 8000, "
                           "and Docker Hub access for the first launch.")
    return proc.stdout.decode("utf-8").strip()


def engine():
    endpoint = docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
    if not endpoint.startswith(("npipe://", "unix://")) or os.environ.get("DOCKER_HOST"):
        raise RuntimeError("Use a local Docker context without a DOCKER_HOST override.")
    if docker("version", "--format", "{{.Server.Os}}", check=False) is None:
        print("Starting Docker Desktop...", flush=True)
        docker("desktop", "start", "--timeout", "120", timeout=130)
    if docker("version", "--format", "{{.Server.Os}}") != "linux":
        raise RuntimeError("Docker must run Linux containers.")
    dirs = docker("ps", "-a", "--filter", f"label=com.docker.compose.project={PROJECT}",
                  "--format", '{{.Label "com.docker.compose.project.working_dir"}}')
    if any(Path(d).resolve() != RUNTIME.resolve() for d in dirs.splitlines()):
        raise RuntimeError("The FINOS project name already belongs to a different folder.")


def configure():
    volume = docker("volume", "inspect", PROJECT + "_storage", "--format", "{{.Name}}", check=False)
    settings = [RUNTIME / "runtime.env", RUNTIME / "cfgs/config.toml", RUNTIME / "user_create.json"]
    if LOGIN.exists():
        if not volume or not all(f.is_file() for f in settings) or PENDING.exists():
            raise RuntimeError("Existing FINOS setup is incomplete. Restore its files and volume together.")
        return
    if not PENDING.exists():
        if volume or any(f.exists() for f in settings):
            raise RuntimeError("Found an existing FINOS setup without a login file. Refusing to reset it.")
        import secrets
        with PENDING.open("x", encoding="utf-8") as f:
            json.dump({"email": EMAIL, "password": "Qv6!" + secrets.token_urlsafe(20)}, f)
    if not settings[2].exists():
        settings[2].write_text("{}\n", encoding="utf-8")
    if not all(f.is_file() for f in settings[:2]):
        (RUNTIME / "cfgs").mkdir(exist_ok=True)
        image = next(line.split("image:", 1)[1].strip()
                     for line in (HERE / "compose.yaml").read_text(encoding="utf-8").splitlines()
                     if "image: finos/workspace-backend:" in line)
        print("Preparing the pinned FINOS image and private local settings...", flush=True)
        docker("run", "--rm", "--network", "none", "-i", "--mount", f"type=bind,src={RUNTIME},dst=/setup",
               image, "python", "-", stdin=SEED.encode())


def wait_until_ready():
    client = build_opener(ProxyHandler({}))
    for _ in range(45):
        try:
            for path in ("8000/health", "3000/config.js"):
                with client.open("http://127.0.0.1:" + path, timeout=2) as response:
                    if response.status != 200:
                        raise OSError
            return
        except OSError:
            time.sleep(1)
    raise RuntimeError("FINOS API or web frontend did not become ready.")


def refresh_web():
    # Apply web-only config upgrades to existing desktops without rerunning DB initialization.
    docker(*COMPOSE, "up", "-d", "--no-deps", "--no-build", "web")


def main():
    RUNTIME.mkdir(parents=True, exist_ok=True)
    engine()
    configure()
    services = docker(*COMPOSE, "ps", "--status", "running", "--services").splitlines()
    if not {"web", "api", "valkey"}.issubset(services):
        print("Starting local FINOS Workspace...", flush=True)
        docker(*COMPOSE, "up", "-d", "--no-build", "--no-recreate", timeout=300)
    refresh_web()
    wait_until_ready()
    if PENDING.exists():
        password = json.loads(PENDING.read_text(encoding="utf-8"))["password"]
        docker(*COMPOSE, "run", "--rm", "--no-deps", "-T", "init",
               "python", "-m", "scripts.init_users", "--new-password", EMAIL,
               stdin=(password + "\n").encode())
        PENDING.rename(LOGIN)
    print("FINOS Workspace http://localhost:3000")
    print(f"Local demo login file: {LOGIN}")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, subprocess.TimeoutExpired, ValueError, KeyError) as exc:
        print(str(exc) if isinstance(exc, RuntimeError) else "Check Docker and the local FINOS setup.",
              file=sys.stderr)
        sys.exit(1)
