"""YouTube Shorts, via the YouTube Data API v3 with an OAuth refresh token."""
from __future__ import annotations

from ..core import Rendered, Result
from .. import log
from ..http import ApiError, call
from .base import MB, Platform

TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"


class YouTube(Platform):
    name = "youtube"
    label = "YouTube"
    required_env = ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN")
    max_chars = 5000  # description
    supports_video = True
    max_video_bytes = 256 * MB

    def __init__(self, env):
        super().__init__(env)
        self.playlist = (env.get("YOUTUBE_PLAYLIST_ID") or "").strip()
        self.privacy = (env.get("YOUTUBE_PRIVACY") or "public").strip()
        self._token: str | None = None

    @classmethod
    def extra_problems(cls, r: Rendered) -> list[str]:
        out = []
        if not r.video_path:
            out.append("YouTube only takes videos (add a video, or skip YouTube for this post)")
        title = cls.title_for(r)
        if len(title) > 100:
            out.append(f"title is {len(title)} characters; YouTube allows 100")
        if "<" in title or ">" in title:
            out.append("YouTube titles can't contain < or >")
        return out

    @staticmethod
    def title_for(r: Rendered) -> str:
        if r.title:
            return r.title.strip()
        first = next((line for line in r.text.splitlines() if line.strip()), "Aswang Operatives")
        return (first[:92] + "…") if len(first) > 93 else first

    def _auth(self) -> dict:
        if not self._token:
            self._token = call("POST", TOKEN_URL, data={
                "client_id": self.env["YOUTUBE_CLIENT_ID"].strip(),
                "client_secret": self.env["YOUTUBE_CLIENT_SECRET"].strip(),
                "refresh_token": self.env["YOUTUBE_REFRESH_TOKEN"].strip(),
                "grant_type": "refresh_token",
            }).json()["access_token"]
        return {"Authorization": f"Bearer {self._token}"}

    def check(self) -> str:
        items = call("GET", f"{API}/channels", params={"part": "snippet", "mine": "true"}, headers=self._auth()).json().get("items") or []
        if not items:
            raise ApiError("signed in, but this Google account has no YouTube channel selected")
        msg = items[0]["snippet"]["title"]
        if self.playlist:
            found = call("GET", f"{API}/playlists", params={"part": "snippet", "id": self.playlist}, headers=self._auth()).json().get("items")
            msg += f", playlist: {found[0]['snippet']['title']}" if found else ", playlist NOT found (check YOUTUBE_PLAYLIST_ID)"
        return msg

    def _upload(self, r: Rendered, privacy: str) -> dict:
        assert r.video_path
        data = r.video_path.read_bytes()
        meta = {
            "snippet": {"title": self.title_for(r), "description": r.text, "categoryId": "24"},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
        }
        start = call("POST", UPLOAD, params={"uploadType": "resumable", "part": "snippet,status"}, json=meta,
                     headers={**self._auth(), "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(len(data))})
        location = start.headers.get("Location") or start.headers.get("location")
        if not location:
            raise ApiError("YouTube didn't return an upload address")
        return call("PUT", location, data=data, headers={**self._auth(), "Content-Type": "video/mp4"}).json()

    def publish(self, r: Rendered) -> Result:
        video = self._upload(r, self.privacy)
        vid = video["id"]
        got = (video.get("status") or {}).get("privacyStatus")
        if got and got != self.privacy:
            log.warning(f"YouTube kept '{vid}' {got}: uploads stay private until the Google project passes YouTube's API audit")
        if self.playlist:
            try:
                self._add_to_playlist(vid)
            except ApiError as e:
                log.warning(f"YouTube: uploaded, but couldn't add it to the playlist: {e}")
        return Result(vid, f"https://youtube.com/shorts/{vid}")

    def _add_to_playlist(self, vid: str) -> None:
        call("POST", f"{API}/playlistItems", params={"part": "snippet"}, headers=self._auth(), json={
            "snippet": {"playlistId": self.playlist, "resourceId": {"kind": "youtube#video", "videoId": vid}}})

    def test_video(self, r: Rendered, keep: bool = False) -> str:
        """The whole publishing flow on a private copy, which is then deleted (deleting also removes it from the playlist).

        With keep=True the private copy stays, so it can be shown in YouTube Studio (e.g. for a screencast)."""
        title = self.title_for(r)
        video = self._upload(r, "private")
        vid = video["id"]
        steps = [f"uploaded '{title}' as video {vid} (privacy: {(video.get('status') or {}).get('privacyStatus', '?')})"]
        if self.playlist:
            self._add_to_playlist(vid)
            steps.append(f"added it to playlist {self.playlist}")
        if keep:
            steps.append(f"kept it as private: https://studio.youtube.com/video/{vid}/edit")
            log.info("   " + "\n   ".join(steps))
            return "full upload flow works (private demo video kept; delete it in YouTube Studio when done)"
        call("DELETE", f"{API}/videos", params={"id": vid}, headers=self._auth())
        steps.append("deleted it again")
        log.info("   " + "\n   ".join(steps))
        return "full upload flow works (test video removed)"
