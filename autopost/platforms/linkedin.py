"""LinkedIn, via the versioned Posts API (personal profile or company page)."""
from __future__ import annotations

import time
from urllib.parse import quote

from ..core import Rendered, Result
from ..http import ApiError, call
from ..textutil import linkedin_escape
from .base import MB, Platform

API = "https://api.linkedin.com/rest"
# LinkedIn retires each monthly API version after about a year; override with the
# LINKEDIN_VERSION repository variable when this one gets old.
DEFAULT_VERSION = "202608"


class LinkedIn(Platform):
    name = "linkedin"
    label = "LinkedIn"
    required_env = ("LINKEDIN_TOKEN",)  # LINKEDIN_AUTHOR is optional for personal profiles
    max_chars = 3000
    image_types = frozenset({".jpg", ".jpeg", ".png", ".gif"})
    max_image_bytes = 8 * MB

    def __init__(self, env):
        super().__init__(env)
        self.token = env["LINKEDIN_TOKEN"].strip()
        self._author = (env.get("LINKEDIN_AUTHOR") or "").strip()
        self.headers = {
            "Authorization": f"Bearer {self.token}",
            "LinkedIn-Version": (env.get("LINKEDIN_VERSION") or DEFAULT_VERSION).strip(),
            "X-Restli-Protocol-Version": "2.0.0",
        }

    def _userinfo(self) -> dict:
        return call(
            "GET", "https://api.linkedin.com/v2/userinfo", headers={"Authorization": f"Bearer {self.token}"}
        ).json()

    @property
    def author(self) -> str:
        """urn:li:organization:<id> for a company page, else the token owner's own profile."""
        if not self._author:
            self._author = f"urn:li:person:{self._userinfo()['sub']}"
        return self._author

    def check(self) -> str:
        if self._author and not self._author.startswith(("urn:li:person:", "urn:li:organization:")):
            raise ApiError("LINKEDIN_AUTHOR must look like urn:li:organization:<id> (or be left unset)")
        try:
            me = self._userinfo()
        except ApiError as e:
            if "HTTP 403" in str(e) and self._author:  # token works but lacks the openid/profile scopes
                return f"posting as {self._author} (token accepted; profile details not available)"
            if "HTTP 403" in str(e):
                raise ApiError("the token needs the openid and profile scopes, or set LINKEDIN_AUTHOR") from None
            raise
        if not self._author:
            self._author = f"urn:li:person:{me['sub']}"
        return f"{me.get('name', 'unknown')}, posting as {self._author}"

    def publish(self, r: Rendered) -> Result:
        body: dict = {
            "author": self.author,
            "commentary": linkedin_escape(r.text),
            "visibility": "PUBLIC",
            "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [], "thirdPartyDistributionChannels": []},
            "lifecycleState": "PUBLISHED",
            "isReshareDisabledByAuthor": False,
        }
        if r.image_path or r.image_url:
            media: dict = {"id": self._upload(r)}
            if r.alt:
                media["altText"] = r.alt[:4086]
            body["content"] = {"media": media}
        resp = call("POST", f"{API}/posts", headers=self.headers, json=body)
        urn = resp.headers.get("x-restli-id", "")
        return Result(urn, f"https://www.linkedin.com/feed/update/{urn}/" if urn else None)

    def _upload(self, r: Rendered) -> str:
        data, _, _ = self.image_bytes(r)
        init = call(
            "POST",
            f"{API}/images?action=initializeUpload",
            headers=self.headers,
            json={"initializeUploadRequest": {"owner": self.author}},
        ).json()["value"]
        call("PUT", init["uploadUrl"], headers={"Authorization": f"Bearer {self.token}"}, data=data)
        image = init["image"]
        # Wait (briefly) for LinkedIn to finish processing the image.
        for _ in range(12):
            try:
                status = call("GET", f"{API}/images/{quote(image, safe='')}", headers=self.headers).json().get("status")
            except ApiError:
                break
            if status == "AVAILABLE":
                break
            if status == "PROCESSING_FAILED":
                raise ApiError("LinkedIn could not process the image")
            time.sleep(5)
        return image
