import json
import textwrap
from pathlib import Path

import pytest

from autopost.core import Project


@pytest.fixture
def make_project(tmp_path, monkeypatch):
    """Build a project folder from a config and a posts.yml string."""
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    monkeypatch.delenv("GITHUB_SHA", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)

    def make(posts: str, config: str = "timezone: UTC\ndefault_platforms: [fake]\n", log: dict | None = None,
             files: dict[str, bytes] | None = None) -> Project:
        (tmp_path / "content" / "media").mkdir(parents=True, exist_ok=True)
        (tmp_path / "config.yml").write_text(textwrap.dedent(config))
        (tmp_path / "content" / "posts.yml").write_text(textwrap.dedent(posts))
        (tmp_path / "content" / "posted.json").write_text(json.dumps(log or {}))
        for name, data in (files or {}).items():
            (tmp_path / "content" / name).write_bytes(data)
        return Project(Path(tmp_path))

    return make
