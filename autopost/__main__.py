"""Command line: python -m autopost {validate,dry-run,post,check,test-video,demo-video}"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import runner
from .core import ConfigError, Project, parse_time

COMMANDS = {
    "validate": "check content/posts.yml and show the schedule",
    "dry-run": "show what would be posted now, without posting",
    "post": "publish every post that is due",
    "check": "test each platform's credentials without posting",
    "test-video": "upload the next video post without publishing it",
    "demo-video": "upload the next video post to YouTube as private and keep it (for a screencast)",
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m autopost", description="Scheduled social media posting.")
    parser.add_argument("command", choices=COMMANDS, help="; ".join(f"{k}: {v}" for k, v in COMMANDS.items()))
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="project folder (default: current folder)")
    parser.add_argument("--now", help="pretend it is this time, e.g. '2026-12-03 09:00' (dry-run/validate)")
    parser.add_argument("--post", help="with test-video: the post id to test (default: the next video post)")
    parser.add_argument("--platform", help="with check or test-video: only this platform, e.g. youtube (even if paused)")
    args = parser.parse_args(argv)

    try:
        project = Project(args.root)
        now = datetime.now(timezone.utc)
        if args.now:
            if args.command in ("post", "check", "test-video", "demo-video"):
                parser.error("--now only works with dry-run and validate")
            now = parse_time(args.now, project.config.timezone)
    except (ConfigError, ValueError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1

    if args.command == "validate":
        return runner.validate(project, now)
    if args.command == "check":
        return runner.check(project, os.environ, args.platform)
    if args.command == "test-video":
        return runner.test_video(project, os.environ, args.post, args.platform)
    if args.command == "demo-video":
        return runner.test_video(project, os.environ, args.post, "youtube", keep=True)
    return runner.publish(project, os.environ, now, dry_run=args.command == "dry-run")


if __name__ == "__main__":
    sys.exit(main())
