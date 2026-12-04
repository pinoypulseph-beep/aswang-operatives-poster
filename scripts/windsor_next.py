"""Helper for posting Facebook Reels by hand through Windsor.ai.

Windsor can schedule photo posts but not Reels, so Reels are posted one at a
time when they're due. This picks the next one and records it afterwards, so
content/posted.json stays the single record of what went out.

    python3 scripts/windsor_next.py reel
        Prints the next video post not yet on Facebook, in posts.yml date
        order, as JSON: post_id, video_url, description, remaining.
        Only a Reel whose time in posts.yml is at most 30 minutes away counts
        as due; otherwise it prints {"due": false, "next_at": ...}.
        Prints {"done": true} when there are none left.

    python3 scripts/windsor_next.py record <post_id> <facebook_post_id>
        Logs a Reel posted through Windsor in content/posted.json.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from autopost.core import Project  # noqa: E402

REPO = "pinoypulseph-beep/aswang-operatives-poster"
DUE_WINDOW = timedelta(minutes=30)


def _pending_reels(project: Project) -> list:
    return [
        p for p in sorted(project.posts, key=lambda p: p.at)
        if p.video and not p.draft
        and "facebook" in project.targets(p)
        and not project.log.get(p.id, "facebook")
        and project.render(p, "facebook") is not None
    ]


def next_reel(project: Project) -> dict:
    pending = _pending_reels(project)
    if not pending:
        return {"done": True}
    post = pending[0]
    if post.at > datetime.now(timezone.utc) + DUE_WINDOW:
        return {"due": False, "next_at": post.at.isoformat(), "remaining": len(pending)}
    r = project.render(post, "facebook")
    return {
        "post_id": post.id,
        "video_url": r.video_url,
        "description": r.text,
        "remaining": len(pending),
    }


def record(project: Project, post_id: str, fb_id: str) -> dict:
    if not any(p.id == post_id for p in project.posts):
        raise SystemExit(f"no post with id {post_id!r} in posts.yml")
    entry = {
        "id": fb_id,
        "kind": "reel",
        "posted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "url": f"https://www.facebook.com/{fb_id}",
        "via": "windsor",
    }
    log = project.log
    log.data.setdefault(post_id, {})["facebook"] = entry
    log.path.write_text(json.dumps(log.data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return entry


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in ("reel", "record"):
        print(__doc__)
        return 2
    # Media links point at the pushed main branch, never at a local commit
    # GitHub hasn't seen yet. Media files are never changed once committed.
    os.environ.setdefault("AUTOPOST_SHA", "main")
    os.environ.setdefault("GITHUB_REPOSITORY", REPO)
    project = Project(ROOT)
    if argv[0] == "reel":
        out = next_reel(project)
    else:
        if len(argv) != 3:
            print(__doc__)
            return 2
        out = record(project, argv[1], argv[2])
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
