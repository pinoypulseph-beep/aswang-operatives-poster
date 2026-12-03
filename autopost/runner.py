"""The commands: validate, dry-run, post, check and test-video."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta

from . import log
from .core import Issue, Post, Project
from .platforms import REGISTRY, Platform


def find_issues(project: Project) -> tuple[list[Issue], list[Issue]]:
    """(errors, warnings) for the whole queue, without contacting any platform."""
    errors: list[Issue] = list(project.issues)
    warnings: list[Issue] = []
    for name in project.config.default_platforms:
        if name not in REGISTRY:
            errors.append((None, f"config.yml: unknown platform '{name}' (choose from {', '.join(REGISTRY)})"))
    for post in project.posts:
        problems: list[str] = []
        targets = project.targets(post)
        if not targets:
            problems.append("goes to no platforms: list them in config.yml default_platforms or on the post")
        for name in targets:
            cls = REGISTRY.get(name)
            if cls is None:
                problems.append(f"unknown platform '{name}' (choose from {', '.join(REGISTRY)})")
                continue
            rendered = project.render(post, name)
            if rendered is not None:
                problems += [f"{cls.label}: {msg}" for msg in cls.problems(rendered)]
        # A draft won't be posted, so its problems don't need to block anything yet.
        (warnings if post.draft else errors).extend(
            (post.id, f"(draft) {m}" if post.draft else m) for m in problems
        )
        for name in post.overrides:
            if name not in targets:
                warnings.append((post.id, f"has overrides for '{name}' but doesn't go to {name}"))
    return errors, warnings


def _fmt(issue: Issue) -> str:
    post_id, msg = issue
    return f"post '{post_id}': {msg}" if post_id else msg


def validate(project: Project, now: datetime) -> int:
    errors, warnings = find_issues(project)
    offset = now.astimezone(project.config.timezone).strftime("%z")
    log.info(
        f"{len(project.posts)} post(s) in content/posts.yml "
        f"(times in {project.config.timezone.key}, UTC{offset[:3]}:{offset[3:]})\n"
    )
    for post in sorted(project.posts, key=lambda p: p.at):
        paused = project.config.paused_platforms
        done = [n for n in project.targets(post) if project.log.get(post.id, n)]
        todo = [n for n in project.targets(post) if n not in done and project.render(post, n)]
        held = [n for n in todo if n in paused]
        todo = [n for n in todo if n not in paused]
        if post.draft:
            state = "draft"
        elif not todo:
            state = "paused" if held else "published"
        elif post.at <= now:
            state = "due now"
        else:
            state = "scheduled"
        parts = []
        if done:
            parts.append("done: " + ", ".join(done))
        if todo:
            parts.append("to do: " + ", ".join(todo))
        if held:
            parts.append("paused: " + ", ".join(held))
        log.info(f"  {project.local_time(post.at):<22} {state:<10} {post.id:<28} {' | '.join(parts)}")
    log.info("")
    for w in warnings:
        log.warning(_fmt(w))
    for e in errors:
        log.error(_fmt(e))
    if errors:
        log.info(f"\n{len(errors)} problem(s) found.")
        return 1
    log.info("Everything looks good.")
    return 0


def _due(project: Project, now: datetime) -> list[tuple[Post, str]]:
    late = timedelta(hours=project.config.max_late_hours)
    due = []
    for post in sorted(project.posts, key=lambda p: p.at):
        if post.draft or post.at > now:
            continue
        pending = [
            name
            for name in project.targets(post)
            if name not in project.config.paused_platforms
            and not project.log.get(post.id, name)
            and project.render(post, name) is not None
        ]
        if pending and now - post.at > late:
            log.warning(
                f"post '{post.id}' was due at {project.local_time(post.at)} but hasn't gone to "
                f"{', '.join(pending)}; it's more than {project.config.max_late_hours:g}h late, so it won't be "
                "sent (change max_late_hours in config.yml or give the post a new time)"
            )
            continue
        due += [(post, name) for name in pending]
    return due


def publish(project: Project, env: Mapping[str, str], now: datetime, dry_run: bool) -> int:
    errors, warnings = find_issues(project)
    for w in warnings:
        log.warning(_fmt(w))
    for e in errors:
        log.error(_fmt(e))
    broken = {pid for pid, _ in errors}
    if None in broken:  # a problem with the whole config: don't post anything
        return 1

    due = _due(project, now)
    if not due:
        log.info("Nothing is due.")
        return 1 if errors else 0

    failures = len(errors)
    clients: dict[str, Platform] = {}
    for post, name in due:
        cls = REGISTRY[name]
        rendered = project.render(post, name)
        assert rendered is not None
        if post.id in broken:
            log.info(f"Skipping '{post.id}' -> {cls.label}: fix the problems above first.")
            continue
        if dry_run:
            image = f"\n    image: {rendered.image_ref}" if rendered.image_ref else ""
            text = rendered.text.replace("\n", "\n    ")
            log.info(f"[dry run] would post '{post.id}' to {cls.label}:\n    {text}{image}\n")
            continue
        missing = cls.missing_env(env)
        if missing:
            log.error(f"'{post.id}' can't go to {cls.label}: missing secret(s) {', '.join(missing)}")
            failures += 1
            continue
        try:
            client = clients.get(name) or clients.setdefault(name, cls(env))
            result = client.publish(rendered)
        except Exception as e:  # keep going with the other platforms
            log.error(f"'{post.id}' failed on {cls.label}: {e}")
            log.summary(f"- ❌ **{post.id}** → {cls.label}: {e}")
            failures += 1
            continue
        project.log.record(post.id, name, result)
        log.info(f"Posted '{post.id}' to {cls.label}: {result.url or result.id}")
        log.summary(f"- ✅ **{post.id}** → {cls.label}: {result.url or result.id}")
    return 1 if failures else 0


def check(project: Project, env: Mapping[str, str], platform: str | None = None) -> int:
    if platform and platform not in REGISTRY:
        log.error(f"unknown platform '{platform}' (choose from {', '.join(REGISTRY)})")
        return 1
    used = set(project.config.default_platforms)
    for post in project.posts:
        used.update(project.targets(post))
    failures = 0
    for name, cls in REGISTRY.items():
        if platform and name != platform:
            continue
        if name in project.config.paused_platforms and not platform:
            log.info(f"-  {cls.label}: paused in config.yml, not contacted")
            continue
        missing = cls.missing_env(env)
        if missing:
            partly = len(missing) < len(cls.required_env)
            if name in used or partly or platform:
                log.error(f"{cls.label}: missing secret(s) {', '.join(missing)}")
                failures += 1
            else:
                log.info(f"-  {cls.label}: not set up")
            continue
        try:
            who = cls(env).check()
        except Exception as e:
            log.error(f"{cls.label}: credentials didn't work: {e}")
            failures += 1
            continue
        log.info(f"OK {cls.label}: {who}")
    return 1 if failures else 0


def test_video(project: Project, env: Mapping[str, str], post_id: str | None = None,
               platform: str | None = None, keep: bool = False) -> int:
    """Upload the next video post to each video platform (or just `platform`) without publishing it.

    keep=True (YouTube only) leaves the private upload in place instead of deleting it."""
    posts = [p for p in sorted(project.posts, key=lambda p: p.at) if p.video and (post_id in (None, p.id))]
    upcoming = [p for p in posts if any(not project.log.get(p.id, n) for n in project.targets(p))] or posts
    if not upcoming:
        log.error("No video posts found in content/posts.yml")
        return 1
    post = upcoming[0]
    log.info(f"Testing '{post.id}' ({post.video}) without publishing it:")
    if platform and platform not in REGISTRY:
        log.error(f"unknown platform '{platform}' (choose from {', '.join(REGISTRY)})")
        return 1
    names = [platform] if platform else [n for n in project.targets(post) if n not in project.config.paused_platforms]
    failures = 0
    for name in names:
        cls = REGISTRY.get(name)
        rendered = project.render(post, name)
        if cls is None or not cls.supports_video or rendered is None:
            continue
        missing = cls.missing_env(env)
        if missing:
            log.error(f"{cls.label}: missing secret(s) {', '.join(missing)}")
            failures += 1
            continue
        try:
            client = cls(env)
            result = client.test_video(rendered, keep=True) if keep else client.test_video(rendered)
            log.info(f"OK {cls.label}: {result}")
        except Exception as e:
            log.error(f"{cls.label}: video test failed: {e}")
            failures += 1
    return 1 if failures else 0
