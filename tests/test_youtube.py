"""YouTube Shorts: token refresh, resumable upload, playlist, and validation."""
import pytest

from autopost import runner
from autopost.core import Rendered
from autopost.platforms import youtube
from test_platforms import FakeHTTP, FakeResponse

ENV = {"YOUTUBE_CLIENT_ID": "cid", "YOUTUBE_CLIENT_SECRET": "sec", "YOUTUBE_REFRESH_TOKEN": "1//r",
       "YOUTUBE_PLAYLIST_ID": "PL123"}


@pytest.fixture
def video(tmp_path):
    p = tmp_path / "content" / "media" / "r.mp4"
    p.parent.mkdir(parents=True)
    p.write_bytes(b"mp4data")
    return p


def fake(monkeypatch, privacy="public"):
    http = FakeHTTP([
        ("POST", r"oauth2\.googleapis\.com/token$", {"access_token": "at"}),
        ("POST", r"upload/youtube/v3/videos$", FakeResponse({}, {"Location": "https://upload.example/session1"})),
        ("PUT", r"upload\.example/session1$", {"id": "vid9", "status": {"privacyStatus": privacy}}),
        ("POST", r"youtube/v3/playlistItems$", {"id": "pi1"}),
        ("DELETE", r"youtube/v3/videos$", {}),
    ])
    monkeypatch.setattr(youtube, "call", http)
    return http


def test_upload_to_playlist(monkeypatch, video):
    http = fake(monkeypatch)
    r = Rendered("Line one\nmore text", None, None, "", video_path=video, title="Why Filipinos never pass a balete tree")
    result = youtube.YouTube(ENV).publish(r)
    assert result.url == "https://youtube.com/shorts/vid9"
    token = http.find("POST", "token")["data"]
    assert token["grant_type"] == "refresh_token" and token["refresh_token"] == "1//r"
    start = http.find("POST", "upload/youtube")
    assert start["json"]["snippet"]["title"] == "Why Filipinos never pass a balete tree"
    assert start["json"]["status"]["privacyStatus"] == "public"
    assert start["headers"]["X-Upload-Content-Length"] == str(len(b"mp4data"))
    assert http.find("PUT", "session1")["data"] == b"mp4data"
    assert http.find("POST", "playlistItems")["json"]["snippet"]["playlistId"] == "PL123"


def test_warns_when_youtube_keeps_it_private(monkeypatch, video, capsys):
    fake(monkeypatch, privacy="private")
    youtube.YouTube(ENV).publish(Rendered("Title line", None, None, "", video_path=video))
    assert "stay private until" in capsys.readouterr().out


def test_test_video_uploads_private_and_deletes(monkeypatch, video):
    http = fake(monkeypatch, privacy="private")
    youtube.YouTube(ENV).test_video(Rendered("t", None, None, "", video_path=video))
    assert http.find("POST", "upload/youtube")["json"]["status"]["privacyStatus"] == "private"
    assert http.find("DELETE", "youtube/v3/videos")["params"] == {"id": "vid9"}
    assert http.find("POST", "playlistItems")["json"]["snippet"]["resourceId"]["videoId"] == "vid9"


def test_demo_video_keeps_the_private_upload(monkeypatch, video):
    http = fake(monkeypatch, privacy="private")
    result = youtube.YouTube(ENV).test_video(Rendered("t", None, None, "", video_path=video), keep=True)
    assert http.find("POST", "upload/youtube")["json"]["status"]["privacyStatus"] == "private"
    assert http.find("POST", "playlistItems")
    assert not [m for m, _, _ in http.calls if m == "DELETE"]
    assert "kept" in result


def test_title_defaults_to_first_line():
    r = Rendered("\nFirst line here\nSecond", None, None, "")
    assert youtube.YouTube.title_for(r) == "First line here"


def test_validation_and_video_platforms(make_project):
    project = make_project(
        """
        posts:
          - {id: photo, at: "2026-12-03 09:00", text: hi, platforms: [youtube]}
          - {id: long, at: "2026-12-03 09:00", text: hi, video: media/r.mp4, platforms: [youtube],
             overrides: {youtube: {title: "%s"}}}
          - {id: auto, at: "2026-12-03 09:00", text: hi, video: media/r.mp4}
          - {id: pic, at: "2026-12-03 09:00", text: hi}
        """ % ("x" * 101),
        config="default_platforms: [facebook]\nvideo_platforms: [youtube]\n",
        files={"media/r.mp4": b"mp4"},
    )
    errors = dict(runner.find_issues(project)[0])
    assert "only takes videos" in errors["photo"]
    assert "101 characters" in errors["long"]
    posts = {p.id: p for p in project.posts}
    assert project.targets(posts["auto"]) == ["facebook", "youtube"]
    assert project.targets(posts["pic"]) == ["facebook"]
