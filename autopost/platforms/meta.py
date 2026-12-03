"""Facebook Pages, Instagram and Threads (all Meta Graph APIs)."""
from __future__ import annotations

import time

from PIL import Image, UnidentifiedImageError

from .. import log
from ..core import Rendered, Result
from ..http import ApiError, call
from ..textutil import hashtag_count
from .base import MB, Platform

DEFAULT_GRAPH_VERSION = "v26.0"


def _graph(env) -> str:
    return f"https://graph.facebook.com/{env.get('GRAPH_API_VERSION') or DEFAULT_GRAPH_VERSION}"


def _ensure_public(url: str, platform: str) -> None:
    """Fail early and clearly if the platform won't be able to download the image."""
    try:
        call("GET", url, stream=True).close()
    except ApiError as e:
        hint = " (is the repo private? then set media_base_url in config.yml)" if "githubusercontent" in url else ""
        raise ApiError(f"{platform} can't download the image from {url}{hint}: {e}") from None


def _wait_until_ready(get_status, ready: str, failed: set[str], timeout: float = 120) -> None:
    """Meta processes uploaded media in the background; publishing too early fails."""
    deadline = time.monotonic() + timeout
    while True:
        status, detail = get_status()
        if status == ready:
            return
        if status in failed:
            raise ApiError(f"media processing failed ({status}): {detail or 'no details'}")
        if time.monotonic() > deadline:
            raise ApiError(f"media still processing after {timeout:.0f}s (status {status})")
        time.sleep(5)


class Facebook(Platform):
    name = "facebook"
    label = "Facebook Page"
    required_env = ("FACEBOOK_PAGE_ID", "FACEBOOK_PAGE_TOKEN")
    max_chars = 63206
    image_types = frozenset({".jpg", ".jpeg", ".png", ".gif"})
    max_image_bytes = 4 * MB
    supports_video = True
    max_video_bytes = 1000 * MB

    def __init__(self, env):
        super().__init__(env)
        self.base = _graph(env)
        self.version = (env.get("GRAPH_API_VERSION") or DEFAULT_GRAPH_VERSION).strip()
        self.page = env["FACEBOOK_PAGE_ID"].strip()
        self.token = env["FACEBOOK_PAGE_TOKEN"].strip()

    def check(self) -> str:
        page = call("GET", f"{self.base}/{self.page}", params={"fields": "name", "access_token": self.token})
        return page.json()["name"]

    def _reel(self, r: Rendered, state: str = "PUBLISHED") -> Result:
        """Page Reels API: start, upload the bytes, finish."""
        assert r.video_path
        data = r.video_path.read_bytes()
        start = call(
            "POST", f"{self.base}/{self.page}/video_reels", data={"upload_phase": "start", "access_token": self.token}
        ).json()
        vid = start["video_id"]
        upload_url = start.get("upload_url") or f"https://rupload.facebook.com/video-upload/{self.version}/{vid}"
        call("POST", upload_url, data=data,
             headers={"Authorization": f"OAuth {self.token}", "offset": "0", "file_size": str(len(data))})
        call("POST", f"{self.base}/{self.page}/video_reels", data={
            "upload_phase": "finish", "video_id": vid, "video_state": state,
            "description": r.text, "access_token": self.token,
        })
        return Result(vid, f"https://www.facebook.com/reel/{vid}")

    def _plain_video(self, r: Rendered) -> Result:
        assert r.video_path
        resp = call(
            "POST", f"https://graph-video.facebook.com/{self.version}/{self.page}/videos",
            data={"description": r.text, "access_token": self.token},
            files={"source": (r.video_path.name, r.video_path.read_bytes(), "video/mp4")},
        ).json()
        return Result(resp["id"], f"https://www.facebook.com/{self.page}/videos/{resp['id']}")

    def test_video(self, r: Rendered) -> str:
        """Upload as an unpublished draft, check it processes, then delete it."""
        res = self._reel(r, state="DRAFT")
        status = "unknown"
        for _ in range(24):
            info = call("GET", f"{self.base}/{res.id}", params={"fields": "status", "access_token": self.token}).json()
            status = (info.get("status") or {}).get("video_status", "unknown")
            if status in ("ready", "error"):
                break
            time.sleep(5)
        call("DELETE", f"{self.base}/{res.id}", params={"access_token": self.token})
        if status == "error":
            raise ApiError(f"Facebook couldn't process the test reel: {info}")
        return f"draft Reel uploaded (status: {status}) and deleted again"

    def publish(self, r: Rendered) -> Result:
        if r.video_path:
            try:
                return self._reel(r)
            except ApiError as e:
                log.warning(f"Facebook Reels upload failed, posting as a regular video instead: {e}")
                return self._plain_video(r)
        if r.image_path or r.image_url:
            data, filename, mime = self.image_bytes(r)
            resp = call(
                "POST",
                f"{self.base}/{self.page}/photos",
                data={"message": r.text, "access_token": self.token},
                files={"source": (filename, data, mime)},
            ).json()
            post_id = resp.get("post_id") or resp["id"]
        else:
            resp = call(
                "POST", f"{self.base}/{self.page}/feed", data={"message": r.text, "access_token": self.token}
            ).json()
            post_id = resp["id"]
        return Result(post_id, f"https://www.facebook.com/{post_id}")


class Instagram(Platform):
    name = "instagram"
    label = "Instagram"
    required_env = ("INSTAGRAM_USER_ID", "INSTAGRAM_TOKEN")
    max_chars = 2200
    requires_image = True
    needs_public_url = True
    image_types = frozenset({".jpg", ".jpeg"})  # the API accepts JPEG only
    max_image_bytes = 8 * MB
    supports_video = True
    max_video_bytes = 300 * MB

    def __init__(self, env):
        super().__init__(env)
        self.base = _graph(env)
        self.version = (env.get("GRAPH_API_VERSION") or DEFAULT_GRAPH_VERSION).strip()
        self.user = env["INSTAGRAM_USER_ID"].strip()
        self.token = env["INSTAGRAM_TOKEN"].strip()

    # Feed images must be between 4:5 (portrait) and 1.91:1 (landscape).
    MIN_RATIO, MAX_RATIO = 4 / 5, 1.91

    @classmethod
    def extra_problems(cls, r: Rendered) -> list[str]:
        out = []
        n = hashtag_count(r.text)
        if n > 30:
            out.append(f"has {n} hashtags; Instagram allows 30")
        if r.image_path and r.image_path.is_file() and r.image_path.suffix.lower() in cls.image_types:
            size = image_size(r.image_path)
            if size is None:
                out.append(f"content/{r.image_ref} isn't a readable JPEG")
            else:
                w, h = size
                if not cls.MIN_RATIO - 0.005 <= w / h <= cls.MAX_RATIO + 0.005:
                    out.append(
                        f"image is {w}x{h}; Instagram only accepts shapes from 4:5 portrait "
                        "(e.g. 1080x1350) to 1.91:1 landscape (e.g. 1080x566). Crop it first"
                    )
        return out

    def check(self) -> str:
        user = call("GET", f"{self.base}/{self.user}", params={"fields": "username", "access_token": self.token})
        return f"@{user.json()['username']}"

    def _wait(self, container: str, timeout: float) -> None:
        def status():
            info = call(
                "GET", f"{self.base}/{container}", params={"fields": "status_code,status", "access_token": self.token}
            ).json()
            return info.get("status_code"), info.get("status")

        _wait_until_ready(status, ready="FINISHED", failed={"ERROR", "EXPIRED"}, timeout=timeout)

    def _reel_container(self, r: Rendered) -> str:
        """A processed, unpublished Reel container: by link first, direct upload as a fallback."""
        params = {"media_type": "REELS", "caption": r.text, "share_to_feed": "true", "access_token": self.token}
        if r.thumb_ms is not None:
            params["thumb_offset"] = str(r.thumb_ms)
        if r.video_url:
            try:
                _ensure_public(r.video_url, "Instagram")
                cid = call("POST", f"{self.base}/{self.user}/media", data={**params, "video_url": r.video_url}).json()["id"]
                self._wait(cid, timeout=300)
                return cid
            except ApiError as e:
                log.warning(f"Instagram couldn't use the video link, uploading the file directly instead: {e}")
        assert r.video_path
        data = r.video_path.read_bytes()
        start = call("POST", f"{self.base}/{self.user}/media", data={**params, "upload_type": "resumable"}).json()
        cid = start["id"]
        call("POST", start.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{self.version}/{cid}", data=data,
             headers={"Authorization": f"OAuth {self.token}", "offset": "0", "file_size": str(len(data))})
        self._wait(cid, timeout=300)
        return cid

    def test_video(self, r: Rendered) -> str:
        cid = self._reel_container(r)
        return f"Reel container {cid} processed and left unpublished (it expires on its own in 24 hours)"

    def publish(self, r: Rendered) -> Result:
        if r.video_path:
            cid = self._reel_container(r)
            media_id = call(
                "POST", f"{self.base}/{self.user}/media_publish", data={"creation_id": cid, "access_token": self.token}
            ).json()["id"]
            return Result(media_id, _permalink(f"{self.base}/{media_id}", self.token))
        _ensure_public(r.image_url, "Instagram")
        container = call(
            "POST",
            f"{self.base}/{self.user}/media",
            data={"image_url": r.image_url, "caption": r.text, "access_token": self.token},
        ).json()["id"]

        def status():
            info = call(
                "GET", f"{self.base}/{container}", params={"fields": "status_code,status", "access_token": self.token}
            ).json()
            return info.get("status_code"), info.get("status")

        _wait_until_ready(status, ready="FINISHED", failed={"ERROR", "EXPIRED"})
        media_id = call(
            "POST",
            f"{self.base}/{self.user}/media_publish",
            data={"creation_id": container, "access_token": self.token},
        ).json()["id"]
        return Result(media_id, _permalink(f"{self.base}/{media_id}", self.token))


class Threads(Platform):
    name = "threads"
    label = "Threads"
    required_env = ("THREADS_TOKEN",)  # THREADS_USER_ID is optional
    max_chars = 500
    needs_public_url = True
    image_types = frozenset({".jpg", ".jpeg", ".png"})
    max_image_bytes = 8 * MB
    base = "https://graph.threads.net/v1.0"

    def __init__(self, env):
        super().__init__(env)
        self.token = env["THREADS_TOKEN"].strip()
        self._user = (env.get("THREADS_USER_ID") or "").strip()

    def _me(self) -> dict:
        return call("GET", f"{self.base}/me", params={"fields": "id,username", "access_token": self.token}).json()

    def check(self) -> str:
        me = self._me()
        return f"@{me['username']} (user id {me['id']})"

    def publish(self, r: Rendered) -> Result:
        user = self._user or self._me()["id"]
        params = {"access_token": self.token, "media_type": "TEXT"}
        if r.text:
            params["text"] = r.text
        if r.image_url:
            _ensure_public(r.image_url, "Threads")
            params.update(media_type="IMAGE", image_url=r.image_url)
        container = call("POST", f"{self.base}/{user}/threads", data=params).json()["id"]

        def status():
            info = call(
                "GET", f"{self.base}/{container}", params={"fields": "status,error_message", "access_token": self.token}
            ).json()
            return info.get("status"), info.get("error_message")

        _wait_until_ready(status, ready="FINISHED", failed={"ERROR", "EXPIRED"})
        post_id = call(
            "POST", f"{self.base}/{user}/threads_publish", data={"creation_id": container, "access_token": self.token}
        ).json()["id"]
        return Result(post_id, _permalink(f"{self.base}/{post_id}", self.token))


def image_size(path) -> tuple[int, int] | None:
    """Width and height as displayed, taking phone-camera rotation into account."""
    try:
        with Image.open(path) as img:
            w, h = img.size
            if img.getexif().get(0x0112) in (5, 6, 7, 8):  # EXIF orientation: rotated 90 degrees
                w, h = h, w
            return w, h
    except (UnidentifiedImageError, OSError):
        return None


def _permalink(url: str, token: str) -> str | None:
    try:
        return call("GET", url, params={"fields": "permalink", "access_token": token}).json().get("permalink")
    except ApiError:
        return None  # the post is up; the link is only for the log
