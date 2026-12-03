import json
from datetime import datetime, timezone

import pytest

from autopost import runner
from autopost.core import Result
from autopost.platforms import REGISTRY
from autopost.platforms.base import Platform

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
ENV = {"FAKE_TOKEN": "t"}


class Fake(Platform):
    name = "fake"
    label = "Fake"
    required_env = ("FAKE_TOKEN",)
    max_chars = 20
    sent: list = []
    fail_on: set = set()

    def publish(self, r):
        if r.text in self.fail_on:
            raise RuntimeError("boom")
        Fake.sent.append(r.text)
        return Result(f"id-{len(Fake.sent)}", f"https://fake/{len(Fake.sent)}")

    def check(self):
        return "@fake"


@pytest.fixture(autouse=True)
def fake_platform(monkeypatch):
    monkeypatch.setitem(REGISTRY, "fake", Fake)
    Fake.sent = []
    Fake.fail_on = set()


QUEUE = """
    posts:
      - id: past
        at: "2026-12-03 11:00"
        text: one
      - id: future
        at: "2026-12-03 13:00"
        text: two
      - id: draft
        at: "2026-12-03 10:00"
        text: three
        draft: true
      - id: stale
        at: "2026-12-01 10:00"
        text: four
"""


def test_posts_only_due_items_once(make_project):
    project = make_project(QUEUE)
    assert runner.publish(project, ENV, NOW, dry_run=False) == 0
    assert Fake.sent == ["one"]
    saved = json.loads(project.log.path.read_text())
    assert saved["past"]["fake"]["url"] == "https://fake/1"

    # A second run (fresh load from disk) doesn't repost.
    project2 = make_project(QUEUE, log=saved)
    assert runner.publish(project2, ENV, NOW, dry_run=False) == 0
    assert Fake.sent == ["one"]


def test_dry_run_sends_and_records_nothing(make_project, capsys):
    project = make_project(QUEUE)
    assert runner.publish(project, ENV, NOW, dry_run=True) == 0
    assert Fake.sent == []
    assert json.loads(project.log.path.read_text()) == {}
    assert "would post 'past'" in capsys.readouterr().out


def test_failure_is_reported_and_others_continue(make_project):
    project = make_project("""
        posts:
          - {id: a, at: "2026-12-03 09:00", text: bad}
          - {id: b, at: "2026-12-03 10:00", text: good}
    """)
    Fake.fail_on = {"bad"}
    assert runner.publish(project, ENV, NOW, dry_run=False) == 1
    assert Fake.sent == ["good"]
    assert project.log.get("a", "fake") is None  # retried next run


def test_missing_secret_is_an_error(make_project):
    project = make_project(QUEUE)
    assert runner.publish(project, {}, NOW, dry_run=False) == 1
    assert Fake.sent == []


def test_invalid_post_is_skipped_but_others_go(make_project):
    project = make_project("""
        posts:
          - {id: long, at: "2026-12-03 09:00", text: "this text is far too long for fake"}
          - {id: ok, at: "2026-12-03 10:00", text: fine}
    """)
    assert runner.publish(project, ENV, NOW, dry_run=False) == 1
    assert Fake.sent == ["fine"]


def test_bad_config_posts_nothing(make_project):
    project = make_project(QUEUE, config="default_platforms: [fake, myspace]\n")
    assert runner.publish(project, ENV, NOW, dry_run=False) == 1
    assert Fake.sent == []


def test_validate_platform_rules(make_project):
    project = make_project(
        """
        posts:
          - {id: ig-no-image, at: "2026-12-03 09:00", text: hi, platforms: [instagram]}
          - {id: ig-png, at: "2026-12-03 09:00", text: hi, image: media/a.png, platforms: [instagram]}
          - {id: x-long, at: "2026-12-03 09:00", text: "%s", platforms: [x]}
          - {id: missing, at: "2026-12-03 09:00", text: hi, image: media/nope.jpg, platforms: [bluesky]}
          - {id: nowhere, at: "2026-12-03 09:00", text: hi}
        """ % ("a" * 281),
        config="default_platforms: []\n",
        files={"media/a.png": b"png"},
    )
    errors, _ = runner.find_issues(project)
    by_post = {pid: msg for pid, msg in errors}
    assert "needs an image" in by_post["ig-no-image"]
    assert "jpeg/.jpg" in by_post["ig-png"]
    assert "281 characters" in by_post["x-long"]
    assert "image not found" in by_post["missing"]
    assert "no platforms" in by_post["nowhere"]


def test_validate_command_output(make_project, capsys):
    project = make_project(QUEUE, log={"past": {"fake": {"id": "1"}}})
    assert runner.validate(project, NOW) == 0
    out = capsys.readouterr().out
    assert "published" in out and "scheduled" in out and "draft" in out


def test_check(make_project, capsys):
    project = make_project(QUEUE)
    assert runner.check(project, ENV) == 0
    assert "OK Fake: @fake" in capsys.readouterr().out
    assert runner.check(project, {}) == 1  # fake is used but not set up


def test_problems_in_drafts_are_only_warnings(make_project):
    project = make_project("""
        posts:
          - {id: wip, at: "2026-12-03 09:00", text: hi, image: media/nope.jpg, draft: true}
    """)
    errors, warnings = runner.find_issues(project)
    assert errors == []
    assert warnings == [("wip", "(draft) Fake: image not found: content/media/nope.jpg")]


def test_late_warning_once_per_post(make_project, capsys):
    project = make_project(QUEUE, config="default_platforms: [fake, x]\n")
    runner.publish(project, ENV, NOW, dry_run=True)
    out = capsys.readouterr().out
    assert out.count("'stale' was due") == 1
    assert "hasn't gone to fake, x" in out


def _jpeg(w, h, orientation=None):
    import io

    from PIL import Image

    img = Image.new("RGB", (w, h), (200, 100, 50))
    exif = Image.Exif()
    if orientation:
        exif[0x0112] = orientation
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=exif)
    return buf.getvalue()


@pytest.mark.parametrize(
    "size, orientation, ok",
    [
        ((1080, 1080), None, True),  # square
        ((1080, 1350), None, True),  # 4:5 portrait
        ((1080, 566), None, True),  # 1.91:1 landscape
        ((1080, 1920), None, False),  # 9:16 phone story shape
        ((1920, 1080), 6, False),  # landscape pixels, but the camera says it's rotated -> 9:16
        ((2000, 800), None, False),  # too wide
    ],
)
def test_instagram_image_shape(make_project, size, orientation, ok):
    project = make_project(
        """
        posts:
          - {id: p, at: "2026-12-03 09:00", text: hi, image: media/p.jpg, platforms: [instagram]}
        """,
        files={"media/p.jpg": _jpeg(*size, orientation)},
    )
    errors, _ = runner.find_issues(project)
    assert (errors == []) is ok, errors


def test_paused_platform_gets_nothing(make_project, capsys):
    project = make_project(QUEUE, config="timezone: UTC\ndefault_platforms: [fake]\npaused_platforms: [fake]\n")
    assert runner.publish(project, ENV, NOW, dry_run=False) == 0
    assert Fake.sent == []
    assert runner.check(project, {}) == 0  # paused, so missing secrets don't matter and it isn't contacted
    assert "paused in config.yml" in capsys.readouterr().out
    runner.validate(project, NOW)
    assert "paused: fake" in capsys.readouterr().out


def test_check_one_platform_even_if_paused(make_project, capsys):
    project = make_project(QUEUE, config="timezone: UTC\ndefault_platforms: [fake]\npaused_platforms: [fake]\n")
    assert runner.check(project, ENV, "fake") == 0
    out = capsys.readouterr().out
    assert "OK Fake: @fake" in out and "X:" not in out
    assert runner.check(project, {}, "fake") == 1
    assert runner.check(project, ENV, "nope") == 1
