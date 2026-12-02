"""X (Twitter), via API v2 with OAuth 1.0a user keys."""
from __future__ import annotations

from requests_oauthlib import OAuth1

from .. import log
from ..core import Rendered, Result
from ..http import ApiError, call
from ..textutil import x_length
from .base import MB, Platform

API = "https://api.x.com/2"


class X(Platform):
    name = "x"
    label = "X"
    required_env = ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET")
    max_chars = 280
    image_types = frozenset({".jpg", ".jpeg", ".png", ".gif", ".webp"})
    max_image_bytes = 5 * MB

    def __init__(self, env):
        super().__init__(env)
        self.auth = OAuth1(
            env["X_API_KEY"], env["X_API_SECRET"], env["X_ACCESS_TOKEN"], env["X_ACCESS_TOKEN_SECRET"]
        )

    @classmethod
    def text_length(cls, text: str) -> int:
        return x_length(text)

    def check(self) -> str:
        user = call("GET", f"{API}/users/me", auth=self.auth).json()["data"]
        return f"@{user['username']}"

    def publish(self, r: Rendered) -> Result:
        body: dict = {"text": r.text} if r.text else {}
        if r.image_path or r.image_url:
            body["media"] = {"media_ids": [self._upload(r)]}
        data = call("POST", f"{API}/tweets", json=body, auth=self.auth).json()["data"]
        return Result(data["id"], f"https://x.com/i/web/status/{data['id']}")

    def _upload(self, r: Rendered) -> str:
        data, filename, mime = self.image_bytes(r)
        resp = call(
            "POST",
            f"{API}/media/upload",
            auth=self.auth,
            files={"media": (filename, data, mime)},
            data={"media_category": "tweet_image"},
        ).json()
        info = resp.get("data", resp)
        media_id = str(info.get("id") or info.get("media_id_string") or "")
        if not media_id:
            raise ApiError(f"X media upload returned no media id: {resp}")
        if r.alt:
            try:
                call(
                    "POST",
                    f"{API}/media/metadata",
                    auth=self.auth,
                    json={"id": media_id, "metadata": {"alt_text": {"text": r.alt[:1000]}}},
                )
            except ApiError as e:  # alt text is nice to have; don't lose the post over it
                log.warning(f"X: couldn't set alt text: {e}")
        return media_id
