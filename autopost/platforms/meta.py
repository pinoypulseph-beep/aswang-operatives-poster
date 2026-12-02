"""Facebook Pages, Instagram and Threads (all Meta Graph APIs)."""
from __future__ import annotations

import time

from ..core import Rendered, Result
from ..http import ApiError, call
from ..textutil import hashtag_count
from .base import MB, Platform

DEFAULT_GRAPH_VERSION = "v26.0"


def _graph(env) -> str:
    return f"https://graph.facebook.com/{env.get('GRAPH_API_VERSION') or DEFAULT_GRAPH_VERSION}"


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

    def __init__(self, env):
        super().__init__(env)
        self.base = _graph(env)
        self.page = env["FACEBOOK_PAGE_ID"].strip()
        self.token = env["FACEBOOK_PAGE_TOKEN"].strip()

    def check(self) -> str:
        page = call("GET", f"{self.base}/{self.page}", params={"fields": "name", "access_token": self.token})
        return page.json()["name"]

    def publish(self, r: Rendered) -> Result:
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

    def __init__(self, env):
        super().__init__(env)
        self.base = _graph(env)
        self.user = env["INSTAGRAM_USER_ID"].strip()
        self.token = env["INSTAGRAM_TOKEN"].strip()

    @classmethod
    def extra_problems(cls, r: Rendered) -> list[str]:
        n = hashtag_count(r.text)
        return [f"has {n} hashtags; Instagram allows 30"] if n > 30 else []

    def check(self) -> str:
        user = call("GET", f"{self.base}/{self.user}", params={"fields": "username", "access_token": self.token})
        return f"@{user.json()['username']}"

    def publish(self, r: Rendered) -> Result:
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


def _permalink(url: str, token: str) -> str | None:
    try:
        return call("GET", url, params={"fields": "permalink", "access_token": token}).json().get("permalink")
    except ApiError:
        return None  # the post is up; the link is only for the log
