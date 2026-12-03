"""Reels: validation and the Facebook / Instagram upload flows, against a fake HTTP layer."""
import pytest

from autopost import runner
from autopost.core import Rendered
from autopost.http import ApiError
from autopost.platforms import meta
from test_platforms import FakeHTTP, FakeResponse, patch

FB_ENV = {"FACEBOOK_PAGE_ID": "42", "FACEBOOK_PAGE_TOKEN": "tok"}
IG_ENV = {"INSTAGRAM_USER_ID": "7", "INSTAGRAM_TOKEN": "tok"}


@pytest.fixture
def video(tmp_path):
    path = tmp_path / "content" / "media" / "r.mp4"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"0" * 100)
    return path


def reel(video, url=None, thumb=None):
    return Rendered("caption", None, None, "", video_path=video, video_url=url, thumb_ms=thumb)


def test_facebook_reel_flow(monkeypatch, video):
    http = patch(monkeypatch, meta, [
        ("POST", r"/42/video_reels$", FakeResponse({"video_id": "v1", "upload_url": "https://rupload.example/v1"})),
        ("POST", r"rupload\.example/v1$", {"success": True}),
    ])
    result = meta.Facebook(FB_ENV).publish(reel(video))
    assert result.url == "https://www.facebook.com/reel/v1"
    calls = [(m, u, kw) for m, u, kw in http.calls if u.endswith("video_reels")]
    assert calls[0][2]["data"]["upload_phase"] == "start"
    assert calls[1][2]["data"] == {"upload_phase": "finish", "video_id": "v1", "video_state": "PUBLISHED",
                                   "description": "caption", "access_token": "tok"}
    upload = http.find("POST", "rupload")
    assert upload["headers"]["file_size"] == str(video.stat().st_size)
    assert upload["data"] == video.read_bytes()


def test_facebook_falls_back_to_plain_video(monkeypatch, video):
    def call(method, url, **kw):
        if url.endswith("video_reels"):
            raise ApiError("reels not allowed")
        assert "graph-video.facebook.com" in url and url.endswith("/42/videos")
        assert kw["files"]["source"][2] == "video/mp4"
        return FakeResponse({"id": "777"})

    monkeypatch.setattr(meta, "call", call)
    result = meta.Facebook(FB_ENV).publish(reel(video))
    assert result.id == "777"


def test_instagram_reel_by_link(monkeypatch, video):
    http = patch(monkeypatch, meta, [
        ("GET", r"^https://cdn/r.mp4$", {}),
        ("POST", r"/7/media$", {"id": "c1"}),
        ("GET", r"/c1$", {"status_code": "FINISHED"}),
        ("POST", r"/7/media_publish$", {"id": "m1"}),
        ("GET", r"/m1$", {"permalink": "https://instagram.com/reel/x"}),
    ])
    result = meta.Instagram(IG_ENV).publish(reel(video, "https://cdn/r.mp4", thumb=9600))
    assert result.url == "https://instagram.com/reel/x"
    sent = http.find("POST", r"/7/media$")["data"]
    assert sent["media_type"] == "REELS" and sent["video_url"] == "https://cdn/r.mp4" and sent["thumb_offset"] == "9600"


def test_instagram_falls_back_to_direct_upload(monkeypatch, video):
    statuses = {"c1": "ERROR", "c2": "FINISHED"}
    made = []

    def call(method, url, **kw):
        if url == "https://cdn/r.mp4":
            return FakeResponse({})
        if url.endswith("/7/media") and method == "POST":
            cid = "c1" if not made else "c2"
            made.append(kw["data"])
            return FakeResponse({"id": cid, "uri": "https://rupload.example/ig/c2"} if cid == "c2" else {"id": cid})
        if url.startswith("https://rupload.example/ig/"):
            assert kw["data"] == video.read_bytes()
            return FakeResponse({"success": True})
        cid = url.rsplit("/", 1)[-1]
        if method == "GET" and cid in statuses:
            return FakeResponse({"status_code": statuses[cid], "status": "boom"})
        if url.endswith("/7/media_publish"):
            return FakeResponse({"id": "m2"})
        return FakeResponse({"permalink": "https://instagram.com/reel/y"})

    monkeypatch.setattr(meta, "call", call)
    monkeypatch.setattr(meta.time, "sleep", lambda s: None)
    result = meta.Instagram(IG_ENV).publish(reel(video, "https://cdn/r.mp4"))
    assert result.id == "m2"
    assert made[1]["upload_type"] == "resumable" and "video_url" not in made[1]


def test_video_validation(make_project):
    project = make_project(
        """
        posts:
          - {id: ok, at: "2026-12-03 09:00", text: hi, video: media/r.mp4, platforms: [facebook, instagram]}
          - {id: missing, at: "2026-12-03 09:00", text: hi, video: media/nope.mp4, platforms: [facebook]}
          - {id: wrong-type, at: "2026-12-03 09:00", text: hi, video: media/r.mov, platforms: [facebook]}
          - {id: no-video-support, at: "2026-12-03 09:00", text: hi, video: media/r.mp4, platforms: [bluesky]}
        """,
        config="default_platforms: []\n",
        files={"media/r.mp4": b"mp4", "media/r.mov": b"mov"},
    )
    errors = dict(runner.find_issues(project)[0])
    assert "ok" not in errors
    assert "video not found" in errors["missing"]
    assert ".mp4" in errors["wrong-type"]
    assert "can't post videos" in errors["no-video-support"]
