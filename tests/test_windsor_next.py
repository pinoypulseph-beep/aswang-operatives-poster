import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "windsor_next", Path(__file__).resolve().parent.parent / "scripts" / "windsor_next.py")
windsor_next = importlib.util.module_from_spec(spec)
spec.loader.exec_module(windsor_next)

POSTS = """\
posts:
  - {id: photo, at: "2026-12-03 09:00", text: a photo, image: media/a.jpg, platforms: [facebook]}
  - {id: later, at: "2026-12-05 09:00", text: second reel, video: media/b.mp4, platforms: [facebook]}
  - {id: first, at: "2026-12-04 09:00", text: first reel, video: media/a.mp4, platforms: [facebook]}
  - {id: draft, at: "2026-12-01 09:00", text: draft reel, video: media/c.mp4, draft: true}
  - {id: elsewhere, at: "2026-12-01 09:00", text: not for facebook, video: media/d.mp4, platforms: [youtube]}
"""


def test_picks_the_earliest_reel_not_yet_on_facebook(make_project, monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("AUTOPOST_SHA", "abc")
    project = make_project(POSTS)
    out = windsor_next.next_reel(project)
    assert out == {"post_id": "first", "video_url": "https://raw.githubusercontent.com/o/r/abc/content/media/a.mp4",
                   "description": "first reel", "remaining": 2}


def test_record_then_next_and_done(make_project):
    project = make_project(POSTS)
    windsor_next.record(project, "first", "page_1")
    saved = json.loads(project.log.path.read_text())
    assert saved["first"]["facebook"]["id"] == "page_1"
    assert saved["first"]["facebook"]["via"] == "windsor"
    assert windsor_next.next_reel(project)["post_id"] == "later"
    windsor_next.record(project, "later", "page_2")
    assert windsor_next.next_reel(project) == {"done": True}
