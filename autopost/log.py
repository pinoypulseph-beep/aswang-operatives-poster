"""Console output. On GitHub Actions, errors and warnings become annotations on the run page."""
from __future__ import annotations

import os

_IN_ACTIONS = os.environ.get("GITHUB_ACTIONS") == "true"


def _escape(msg: str) -> str:
    return msg.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def info(msg: str) -> None:
    print(msg, flush=True)


def warning(msg: str) -> None:
    print(f"::warning::{_escape(msg)}" if _IN_ACTIONS else f"WARNING: {msg}", flush=True)


def error(msg: str) -> None:
    print(f"::error::{_escape(msg)}" if _IN_ACTIONS else f"ERROR: {msg}", flush=True)


def summary(line: str) -> None:
    """Add a line to the run's summary page on GitHub."""
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
