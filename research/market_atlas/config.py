"""Local-only paths shared by the Market Atlas prototype."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(os.environ.get("TUNA_ATLAS_DATA") or Path.home() / ".tuna-farm" / "market-atlas")


def prepare_data():
    """Create a local output directory outside the repository."""
    if DATA.resolve().is_relative_to(ROOT):
        raise ValueError("TUNA_ATLAS_DATA must point outside the repository.")
    DATA.mkdir(parents=True, exist_ok=True)
