"""Loads the config, the post queue and the log of what has been published."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

POST_FIELDS = {"id", "at", "text", "image", "image_url", "video", "thumb_ms", "alt", "platforms", "overrides", "draft"}
OVERRIDE_FIELDS = {"text", "title", "image", "image_url", "alt", "skip"}


class ConfigError(Exception):
    """config.yml or posts.yml cannot be used at all."""


@dataclass
class Config:
    timezone: ZoneInfo
    default_platforms: list[str]
    max_late_hours: float
    media_base_url: str | None
    video_platforms: list[str] = field(default_factory=list)  # added for posts with a video
    paused_platforms: list[str] = field(default_factory=list)  # nothing is sent to these until removed


@dataclass
class Rendered:
    """One post as it will be sent to one platform."""

    text: str
    image_path: Path | None  # local file under content/
    image_url: str | None  # public URL (Instagram and Threads fetch images themselves)
    alt: str
    image_ref: str | None = None  # the image as written in posts.yml, for messages
    video_path: Path | None = None  # a vertical MP4, posted as a Reel
    video_url: str | None = None
    thumb_ms: int | None = None  # which moment of the video to use as the cover
    title: str | None = None  # platforms with titles (YouTube)


@dataclass
class Result:
    id: str
    url: str | None


@dataclass
class Post:
    id: str
    at: datetime  # timezone-aware, UTC
    text: str = ""
    image: str | None = None
    image_url: str | None = None
    video: str | None = None
    thumb_ms: int | None = None
    alt: str = ""
    platforms: list[str] | None = None  # None = config.default_platforms
    overrides: dict[str, dict] = field(default_factory=dict)
    draft: bool = False


# An issue is (post id or None, message).
Issue = tuple[str | None, str]


def parse_time(value: object, tz: ZoneInfo) -> datetime:
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, date):
        raise ValueError(f"'{value}' has no time of day; write it like 2026-12-03 09:00")
    elif isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value.strip())
        except ValueError:
            raise ValueError(f"'{value}' is not a date and time; write it like 2026-12-03 09:00") from None
    else:
        raise ValueError(f"'{value}' is not a date and time; write it like 2026-12-03 09:00")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt.astimezone(timezone.utc)


def load_config(path: Path) -> Config:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    data = data or {}
    tz_name = str(data.get("timezone") or "UTC")
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ConfigError(f"config.yml: unknown timezone '{tz_name}' (use a name like Europe/London)") from None
    platforms = data.get("default_platforms") or []
    if not isinstance(platforms, list):
        raise ConfigError("config.yml: default_platforms must be a list, e.g. [x, bluesky]")
    base = data.get("media_base_url") or None
    return Config(
        timezone=tz,
        default_platforms=[str(p).strip().lower() for p in platforms],
        max_late_hours=float(data.get("max_late_hours", 24)),
        media_base_url=str(base).rstrip("/") if base else None,
        video_platforms=[str(p).strip().lower() for p in (data.get("video_platforms") or [])],
        paused_platforms=[str(p).strip().lower() for p in (data.get("paused_platforms") or [])],
    )


def _str_list(value: object) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        raise ValueError("platforms must be a list, e.g. [x, linkedin]")
    return [str(v).strip().lower() for v in value]


def load_posts(path: Path, tz: ZoneInfo) -> tuple[list[Post], list[Issue]]:
    if not path.exists():
        return [], []
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise ConfigError(f"{path.name} is not valid YAML: {e}") from None
    items = data.get("posts") if isinstance(data, dict) else data
    if items is None:
        return [], []
    if not isinstance(items, list):
        raise ConfigError(f"{path.name}: expected a list under 'posts:'")

    posts: list[Post] = []
    issues: list[Issue] = []
    seen: set[str] = set()
    for n, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            issues.append((None, f"post #{n} is not a mapping (each post starts with '- id: ...')"))
            continue
        pid = str(item.get("id") or "").strip()
        if not pid:
            issues.append((None, f"post #{n} has no id"))
            continue
        if pid in seen:
            issues.append((pid, f"post id '{pid}' is used more than once; ids must be unique"))
            continue
        seen.add(pid)
        unknown = set(item) - POST_FIELDS
        if unknown:
            issues.append((pid, f"unknown field(s): {', '.join(sorted(unknown))}"))
        try:
            if "at" not in item:
                raise ValueError("missing 'at' (when to publish)")
            at = parse_time(item["at"], tz)
            overrides = item.get("overrides") or {}
            if not isinstance(overrides, dict):
                raise ValueError("overrides must be a mapping of platform -> fields")
            clean: dict[str, dict] = {}
            for name, fields in overrides.items():
                if not isinstance(fields, dict):
                    raise ValueError(f"overrides.{name} must be a mapping, e.g. {{text: ...}}")
                bad = set(fields) - OVERRIDE_FIELDS
                if bad:
                    raise ValueError(f"overrides.{name}: unknown field(s) {', '.join(sorted(bad))}")
                clean[str(name).lower()] = fields
            posts.append(
                Post(
                    id=pid,
                    at=at,
                    text=str(item.get("text") or "").strip(),
                    image=item.get("image") or None,
                    image_url=item.get("image_url") or None,
                    video=item.get("video") or None,
                    thumb_ms=int(item["thumb_ms"]) if item.get("thumb_ms") is not None else None,
                    alt=str(item.get("alt") or ""),
                    platforms=_str_list(item.get("platforms")),
                    overrides=clean,
                    draft=bool(item.get("draft", False)),
                )
            )
        except ValueError as e:
            issues.append((pid, str(e)))
    return posts, issues


class PostLog:
    """content/posted.json: which post went to which platform, so nothing is posted twice."""

    def __init__(self, path: Path):
        self.path = path
        self.data: dict[str, dict[str, dict]] = (
            json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        )

    def get(self, post_id: str, platform: str) -> dict | None:
        return self.data.get(post_id, {}).get(platform)

    def record(self, post_id: str, platform: str, result: Result) -> None:
        self.data.setdefault(post_id, {})[platform] = {
            "id": result.id,
            "url": result.url,
            "posted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        # Save after every post so a crash later in the run can't cause a repost.
        self.path.write_text(json.dumps(self.data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


class Project:
    def __init__(self, root: Path):
        self.root = root
        self.content = root / "content"
        self.config = load_config(root / "config.yml")
        self.posts, self.issues = load_posts(self.content / "posts.yml", self.config.timezone)
        self.log = PostLog(self.content / "posted.json")

    def targets(self, post: Post) -> list[str]:
        if post.platforms is not None:
            return post.platforms
        extra = [p for p in self.config.video_platforms if post.video and p not in self.config.default_platforms]
        return self.config.default_platforms + extra

    def public_url(self, rel: str) -> str | None:
        """A URL the platforms can download an image in content/ from."""
        rel = quote(rel.lstrip("/"))
        if self.config.media_base_url:
            return f"{self.config.media_base_url}/{rel}"
        repo = os.environ.get("GITHUB_REPOSITORY")
        sha = os.environ.get("AUTOPOST_SHA") or os.environ.get("GITHUB_SHA")
        if repo and sha:  # only reachable when the repository is public
            return f"https://raw.githubusercontent.com/{repo}/{sha}/content/{rel}"
        return None

    def render(self, post: Post, platform: str) -> Rendered | None:
        """The post as it goes to one platform, or None if overrides say to skip it."""
        o = post.overrides.get(platform, {})
        if o.get("skip"):
            return None
        image = o.get("image", post.image)
        image_url = o.get("image_url", post.image_url)
        if image and not image_url:
            image_url = self.public_url(str(image))
        return Rendered(
            text=str(o.get("text", post.text) or "").strip(),
            image_path=self.content / str(image) if image else None,
            image_url=image_url or None,
            alt=str(o.get("alt", post.alt) or ""),
            image_ref=str(image) if image else image_url,
            video_path=self.content / post.video if post.video else None,
            video_url=self.public_url(post.video) if post.video else None,
            thumb_ms=post.thumb_ms,
            title=str(o["title"]) if o.get("title") else None,
        )

    def local_time(self, dt: datetime) -> str:
        return dt.astimezone(self.config.timezone).strftime("%Y-%m-%d %H:%M %Z")
