"""Bluesky, via the AT Protocol with an app password."""
from __future__ import annotations

from datetime import datetime, timezone

from ..core import Rendered, Result
from ..http import call
from ..textutil import bluesky_facets
from .base import Platform


class Bluesky(Platform):
    name = "bluesky"
    label = "Bluesky"
    required_env = ("BLUESKY_HANDLE", "BLUESKY_APP_PASSWORD")
    max_chars = 300
    image_types = frozenset({".jpg", ".jpeg", ".png", ".webp"})
    max_image_bytes = 1_000_000

    def __init__(self, env):
        super().__init__(env)
        self.pds = (env.get("BLUESKY_PDS") or "https://bsky.social").rstrip("/")
        self._session: dict | None = None

    def _xrpc(self, method: str, nsid: str, **kwargs):
        headers = kwargs.pop("headers", {})
        if self._session:
            headers["Authorization"] = f"Bearer {self._session['accessJwt']}"
        return call(method, f"{self.pds}/xrpc/{nsid}", headers=headers, **kwargs).json()

    def _login(self) -> dict:
        if not self._session:
            self._session = self._xrpc(
                "POST",
                "com.atproto.server.createSession",
                json={
                    "identifier": self.env["BLUESKY_HANDLE"].lstrip("@"),
                    "password": self.env["BLUESKY_APP_PASSWORD"],
                },
            )
        return self._session

    def check(self) -> str:
        return f"@{self._login()['handle']}"

    def publish(self, r: Rendered) -> Result:
        session = self._login()
        record: dict = {
            "$type": "app.bsky.feed.post",
            "text": r.text,
            "createdAt": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        }
        facets = bluesky_facets(r.text)
        if facets:
            record["facets"] = facets
        if r.image_path or r.image_url:
            data, _, mime = self.image_bytes(r)
            blob = self._xrpc(
                "POST", "com.atproto.repo.uploadBlob", data=data, headers={"Content-Type": mime}
            )["blob"]
            record["embed"] = {
                "$type": "app.bsky.embed.images",
                "images": [{"alt": r.alt, "image": blob}],
            }
        uri = self._xrpc(
            "POST",
            "com.atproto.repo.createRecord",
            json={"repo": session["did"], "collection": "app.bsky.feed.post", "record": record},
        )["uri"]
        rkey = uri.rsplit("/", 1)[-1]
        return Result(uri, f"https://bsky.app/profile/{session['handle']}/post/{rkey}")
