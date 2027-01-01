FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

RUN python -m pip install --no-cache-dir "arelle-release==2.44.0" \
    "aniso8601==9.0.1" "holidays==0.101" "tabulate==0.9.0" "pyparsing==3.3.2"
RUN --mount=type=bind,source=xule.zip,target=/tmp/xule.zip python - <<'PY'
import hashlib, pathlib, sysconfig, zipfile
archive = pathlib.Path("/tmp/xule.zip")
assert hashlib.sha256(archive.read_bytes()).hexdigest() == "106742cb2fc1af38a6fd7c4f664d77fad7bd816118f2e0a229824b6807d54f0d"
plugins = pathlib.Path(sysconfig.get_paths()["purelib"]) / "arelle" / "plugin"
with zipfile.ZipFile(archive) as z:
    for name in z.namelist():
        sub = name.removeprefix("xule-30057/plugin/")
        if (sub.startswith("xule/") or sub == "semanticHash.py") and not sub.endswith("/"):
            file = plugins / sub
            file.parent.mkdir(exist_ok=True, parents=True)
            file.write_bytes(z.read(name))
PY
RUN --mount=type=bind,source=EDGAR.zip,target=/tmp/EDGAR.zip python - <<'PY'
import hashlib, pathlib, sysconfig, zipfile
archive = pathlib.Path("/tmp/EDGAR.zip")
assert hashlib.sha256(archive.read_bytes()).hexdigest() == "636f2250914203d946199ac9aa06bae933c0fbeff49adee5d2da53ec1c4edb6b"
plugins = pathlib.Path(sysconfig.get_paths()["purelib"]) / "arelle" / "plugin"
with zipfile.ZipFile(archive) as z:
    for name in ("__init__.py", "text2num.py"):
        file = plugins / "EDGAR" / "transform" / name
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_bytes(z.read("EDGAR-26.1.3/transform/" + name))
PY
WORKDIR /work
ENV HOME=/work PYTHONDONTWRITEBYTECODE=1
ENTRYPOINT ["python", "-m", "arelle.CntlrCmdLine", "--plugins", "xule|EDGAR/transform"]
