from __future__ import annotations

import mimetypes
import os
from collections.abc import Mapping
from typing import ClassVar
from urllib.parse import urlsplit

from ..core import Rendered, Result
from ..http import call

MB = 1024 * 1024


class Platform:
    name: ClassVar[str]
    label: ClassVar[str]
    required_env: ClassVar[tuple[str, ...]]
    max_chars: ClassVar[int]
    requires_image: ClassVar[bool] = False
    needs_public_url: ClassVar[bool] = False  # the platform downloads the image from a URL
    image_types: ClassVar[frozenset[str]] = frozenset({".jpg", ".jpeg", ".png"})
    max_image_bytes: ClassVar[int] = 5 * MB
    supports_video: ClassVar[bool] = False  # vertical MP4s, posted as Reels
    max_video_bytes: ClassVar[int] = 100 * MB

    def __init__(self, env: Mapping[str, str]):
        self.env = env

    @classmethod
    def missing_env(cls, env: Mapping[str, str]) -> list[str]:
        return [k for k in cls.required_env if not (env.get(k) or "").strip()]

    @classmethod
    def text_length(cls, text: str) -> int:
        return len(text)

    @classmethod
    def problems(cls, r: Rendered) -> list[str]:
        """Reasons this post can't go to this platform. Checked before anything is sent."""
        out = []
        has_image = bool(r.image_path or r.image_url)
        if r.video_path:
            if not cls.supports_video:
                out.append("can't post videos (remove 'video' or use 'overrides' to skip this platform)")
            elif not r.video_path.is_file():
                out.append(f"video not found: {os.path.relpath(r.video_path)}")
            elif r.video_path.suffix.lower() != ".mp4":
                out.append("video must be an .mp4")
            elif r.video_path.stat().st_size > cls.max_video_bytes:
                out.append(f"video is over {cls.max_video_bytes // MB} MB")
            has_image = True  # a Reel needs no picture
        if not r.text and not has_image:
            out.append("has no text and no image")
        n = cls.text_length(r.text)
        if n > cls.max_chars:
            out.append(f"text is {n} characters; the limit is {cls.max_chars}")
        if cls.requires_image and not has_image:
            out.append("needs an image")
        if r.image_path:
            ext = r.image_path.suffix.lower()
            if not r.image_path.is_file():
                out.append(f"image not found: content/{r.image_ref or r.image_path.name}")
            elif ext not in cls.image_types:
                out.append(f"image must be {'/'.join(sorted(cls.image_types))}, not {ext or 'no extension'}")
            elif r.image_path.stat().st_size > cls.max_image_bytes:
                size = r.image_path.stat().st_size / MB
                out.append(f"image is {size:.1f} MB; the limit is {cls.max_image_bytes / MB:g} MB")
        if (
            has_image
            and cls.needs_public_url
            and not r.image_url
            and not r.video_path
            and os.environ.get("GITHUB_ACTIONS") == "true"
        ):
            out.append("needs a public image URL: make the repo public or set media_base_url in config.yml")
        return out + cls.extra_problems(r)

    @classmethod
    def extra_problems(cls, r: Rendered) -> list[str]:
        return []

    def check(self) -> str:
        """Verify the credentials without posting. Returns the account name."""
        raise NotImplementedError

    def publish(self, r: Rendered) -> Result:
        raise NotImplementedError

    # helpers -------------------------------------------------------------

    def image_bytes(self, r: Rendered) -> tuple[bytes, str, str]:
        """(data, filename, mime type) of the post's image."""
        if r.image_path:
            data = r.image_path.read_bytes()
            filename = r.image_path.name
        else:
            assert r.image_url
            data = call("GET", r.image_url).content
            filename = os.path.basename(urlsplit(r.image_url).path) or "image.jpg"
        mime = mimetypes.guess_type(filename)[0] or "image/jpeg"
        return data, filename, mime

