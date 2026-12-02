from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from autopost.core import parse_time


def test_parse_time_uses_config_timezone():
    dt = parse_time("2026-12-03 09:00", ZoneInfo("America/New_York"))
    assert dt == datetime(2026, 12, 3, 14, 0, tzinfo=timezone.utc)


def test_parse_time_keeps_explicit_offset():
    dt = parse_time("2026-12-03T09:00+08:00", ZoneInfo("UTC"))
    assert dt == datetime(2026, 12, 3, 1, 0, tzinfo=timezone.utc)


def test_parse_time_accepts_yaml_datetime():
    assert parse_time(datetime(2026, 12, 3, 9, 0), ZoneInfo("UTC")).hour == 9


@pytest.mark.parametrize("bad", ["tomorrow", "2026-13-01 09:00", 42])
def test_parse_time_rejects_garbage(bad):
    with pytest.raises(ValueError, match="write it like"):
        parse_time(bad, ZoneInfo("UTC"))


def test_parse_time_needs_a_time():
    from datetime import date

    with pytest.raises(ValueError, match="no time of day"):
        parse_time(date(2026, 12, 3), ZoneInfo("UTC"))


def test_load_reports_problems(make_project):
    project = make_project("""
        posts:
          - id: a
            at: "2026-12-03 09:00"
            text: hi
          - id: a
            at: "2026-12-03 10:00"
            text: duplicate
          - id: b
            text: no time
          - id: c
            at: "2026-12-03 09:00"
            txt: typo
          - text: no id
    """)
    assert [p.id for p in project.posts] == ["a", "c"]
    messages = [m for _, m in project.issues]
    assert any("more than once" in m for m in messages)
    assert any("missing 'at'" in m for m in messages)
    assert any("unknown field(s): txt" in m for m in messages)
    assert any("has no id" in m for m in messages)


def test_render_applies_overrides(make_project):
    project = make_project("""
        posts:
          - id: a
            at: "2026-12-03 09:00"
            text: long version
            image: media/a.jpg
            overrides:
              x: {text: short}
              linkedin: {image: null}
              bluesky: {skip: true}
    """)
    post = project.posts[0]
    assert project.render(post, "x").text == "short"
    assert project.render(post, "x").image_path.name == "a.jpg"
    assert project.render(post, "linkedin").image_path is None
    assert project.render(post, "linkedin").text == "long version"
    assert project.render(post, "bluesky") is None


def test_public_url_from_github(make_project, monkeypatch):
    project = make_project("posts: []\n")
    assert project.public_url("media/a.jpg") is None
    monkeypatch.setenv("GITHUB_REPOSITORY", "me/social")
    monkeypatch.setenv("GITHUB_SHA", "abc123")
    assert project.public_url("media/my pic.jpg") == (
        "https://raw.githubusercontent.com/me/social/abc123/content/media/my%20pic.jpg"
    )


def test_public_url_from_config(make_project):
    project = make_project("posts: []\n", config="media_base_url: https://cdn.example.com/s/\n")
    assert project.public_url("media/a.jpg") == "https://cdn.example.com/s/media/a.jpg"
