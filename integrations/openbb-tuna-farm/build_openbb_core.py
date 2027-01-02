# /// script
# requires-python = ">=3.12"
# dependencies = ["hatchling==1.33.0"]
# ///
"""Build the isolated OpenBB client from a pinned PyPI source archive."""

import hashlib
import io
import os
import tarfile
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
WHEELS = HERE.parents[1] / "runs" / "checks" / "obb-wheels"
WHEEL = "openbb_core-2.0.1+tunafarm.1-py3-none-any.whl"
SOURCE = (
    "https://files.pythonhosted.org/packages/a2/af/"
    "5e331eba80b1623df5310001e0107ba60854fec0cf7b254c831c004d4c16/openbb_core-2.0.1.tar.gz"
)
SOURCE_SHA256 = "c656d3c4bb86a689e5f07a295988ad787225707be3552cbb622b4ecef7da0dc8"
WHEEL_SHA256 = "dc39b1c733ecd9dee74b8ce20b18946d467fc36eac83647927d6c043d45a3fe7"

# All HTTP methods, masking and response handling below this block stay upstream.
SESSION = '''class ClientSession:
    """Tuna Farm local build: delegate transport and cleanup to aiohttp."""

    def __init__(self, *args, **kwargs):
        """Initialize the session."""
        if "connector" not in kwargs:
            kwargs["connector"] = aiohttp.TCPConnector(ttl_dns_cache=300)
        kwargs["response_class"] = kwargs.get("response_class", ClientResponse)
        kwargs["auto_decompress"] = kwargs.get("auto_decompress", False)

        self._session = aiohttp.ClientSession(*args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._session, name)

    async def __aenter__(self):
        await self._session.__aenter__()
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return await self._session.__aexit__(exc_type, exc, tb)

'''


def patch_source(root: Path) -> None:
    project = root / "pyproject.toml"
    metadata = project.read_text(encoding="utf-8")
    metadata = metadata.replace('version = "2.0.1"', 'version = "2.0.1+tunafarm.1"')
    metadata = metadata.replace('"aiohttp>=3.14.2"', '"aiohttp==3.14.5"')
    project.write_text(metadata, encoding="utf-8", newline="\n")

    client = root / "openbb_core" / "provider" / "utils" / "client.py"
    code = client.read_text(encoding="utf-8")
    start = code.index("class ClientSession(aiohttp.ClientSession):")
    end = code.index("    async def get(", start)
    code = code[:start] + SESSION + code[end:]
    code = code.replace("import asyncio\n", "").replace("import warnings\n", "")
    code = code.replace("await super().request(", "await self._session.request(")
    client.write_text(code, encoding="utf-8", newline="\r\n")


def build(source: bytes) -> bytes:
    """Patch an ephemeral source tree, never an installed Python package."""
    if hashlib.sha256(source).hexdigest() != SOURCE_SHA256:
        raise ValueError("Unexpected OpenBB source archive")
    from hatchling.build import build_wheel

    with TemporaryDirectory() as work:
        with tarfile.open(fileobj=io.BytesIO(source), mode="r:gz") as archive:
            archive.extractall(work, filter="data")
        root = Path(work) / "openbb_core-2.0.1"
        patch_source(root)
        with chdir(root):
            build_wheel("dist")
        return (root / "dist" / WHEEL).read_bytes()


def verified_wheel() -> Path:
    target = WHEELS / WHEEL
    cached = target.exists()
    if cached:
        content = target.read_bytes()
    else:
        with urlopen(SOURCE, timeout=30) as response:
            content = build(response.read())
    if hashlib.sha256(content).hexdigest() != WHEEL_SHA256:
        raise ValueError(
            f"Unexpected OpenBB wheel. Check the source and build environment: {target}"
        )
    if not cached:
        WHEELS.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as output:
            output.write(content)
    return target


if __name__ == "__main__":
    os.environ["SOURCE_DATE_EPOCH"] = "1580601600"
    print(verified_wheel())
