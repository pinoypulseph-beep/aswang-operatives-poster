"""Each platform's request flow, against a fake HTTP layer."""
import json
import re

import pytest

from autopost.core import Rendered
from autopost.platforms import bluesky, linkedin, meta, x


class FakeResponse:
    def __init__(self, body=None, headers=None):
        self._body = body or {}
        self.headers = headers or {}
        self.content = b"img"

    def json(self):
        return self._body

    def close(self):
        pass


class FakeHTTP:
    """Answers requests from a list of (method, url regex, response) rules and records them."""

    def __init__(self, rules):
        self.rules = rules
        self.calls = []

    def __call__(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        for m, pattern, resp in self.rules:
            if m == method and re.search(pattern, url):
                return resp if isinstance(resp, FakeResponse) else FakeResponse(resp)
        raise AssertionError(f"unexpected request {method} {url}")

    def find(self, method, pattern):
        return next(kw for m, u, kw in self.calls if m == method and re.search(pattern, u))


@pytest.fixture
def image(tmp_path):
    path = tmp_path / "content" / "media" / "pic.jpg"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\xff\xd8jpeg")
    return path


def patch(monkeypatch, module, rules):
    http = FakeHTTP(rules)
    monkeypatch.setattr(module, "call", http)
    monkeypatch.setattr("autopost.platforms.base.call", http)
    monkeypatch.setattr(meta.time, "sleep", lambda s: None)
    monkeypatch.setattr(linkedin.time, "sleep", lambda s: None)
    return http


X_ENV = {"X_API_KEY": "k", "X_API_SECRET": "s", "X_ACCESS_TOKEN": "t", "X_ACCESS_TOKEN_SECRET": "ts"}


def test_x_text_and_image(monkeypatch, image):
    http = patch(monkeypatch, x, [
        ("POST", r"/2/media/upload$", {"data": {"id": "m1"}}),
        ("POST", r"/2/media/metadata$", {}),
        ("POST", r"/2/tweets$", {"data": {"id": "123"}}),
    ])
    result = x.X(X_ENV).publish(Rendered("hello", image, None, "a cat"))
    assert result.url == "https://x.com/i/web/status/123"
    assert http.find("POST", r"/tweets")["json"] == {"text": "hello", "media": {"media_ids": ["m1"]}}
    upload = http.find("POST", r"/media/upload")
    assert upload["data"] == {"media_category": "tweet_image"}
    assert upload["files"]["media"][2] == "image/jpeg"
    assert http.find("POST", r"/metadata")["json"]["metadata"]["alt_text"]["text"] == "a cat"


def test_bluesky_post_with_image(monkeypatch, image):
    http = patch(monkeypatch, bluesky, [
        ("POST", r"createSession$", {"accessJwt": "jwt", "did": "did:plc:me", "handle": "me.bsky.social"}),
        ("POST", r"uploadBlob$", {"blob": {"$type": "blob", "ref": {"$link": "b"}}}),
        ("POST", r"createRecord$", {"uri": "at://did:plc:me/app.bsky.feed.post/3abc"}),
    ])
    client = bluesky.Bluesky({"BLUESKY_HANDLE": "@me.bsky.social", "BLUESKY_APP_PASSWORD": "pw"})
    result = client.publish(Rendered("hi https://example.com", image, None, "alt"))
    assert result.url == "https://bsky.app/profile/me.bsky.social/post/3abc"
    assert http.find("POST", "createSession")["json"]["identifier"] == "me.bsky.social"
    record = http.find("POST", "createRecord")["json"]["record"]
    assert record["embed"]["images"][0]["alt"] == "alt"
    assert record["facets"][0]["features"][0]["uri"] == "https://example.com"
    assert record["createdAt"].endswith("Z")
    assert http.find("POST", "createRecord")["headers"]["Authorization"] == "Bearer jwt"


def test_facebook_text_and_photo(monkeypatch, image):
    http = patch(monkeypatch, meta, [
        ("POST", r"/v26.0/42/feed$", {"id": "42_1"}),
        ("POST", r"/v26.0/42/photos$", {"id": "9", "post_id": "42_2"}),
    ])
    client = meta.Facebook({"FACEBOOK_PAGE_ID": "42", "FACEBOOK_PAGE_TOKEN": "tok"})
    assert client.publish(Rendered("hi", None, None, "")).url == "https://www.facebook.com/42_1"
    assert client.publish(Rendered("pic", image, None, "")).id == "42_2"
    assert http.find("POST", "photos")["data"]["message"] == "pic"


def test_instagram_waits_for_processing(monkeypatch):
    statuses = iter([{"status_code": "IN_PROGRESS"}, {"status_code": "FINISHED"}])
    http = FakeHTTP([
        ("GET", r"^https://img/a.jpg$", {}),
        ("POST", r"/7/media$", {"id": "c1"}),
        ("POST", r"/7/media_publish$", {"id": "p1"}),
        ("GET", r"/p1$", {"permalink": "https://instagram.com/p/x"}),
    ])

    def call(method, url, **kw):
        if method == "GET" and url.endswith("/c1"):
            return FakeResponse(next(statuses))
        return http(method, url, **kw)

    monkeypatch.setattr(meta, "call", call)
    monkeypatch.setattr(meta.time, "sleep", lambda s: None)
    client = meta.Instagram({"INSTAGRAM_USER_ID": "7", "INSTAGRAM_TOKEN": "tok"})
    result = client.publish(Rendered("cap", None, "https://img/a.jpg", ""))
    assert result.url == "https://instagram.com/p/x"
    assert http.find("POST", r"/media$")["data"]["image_url"] == "https://img/a.jpg"


def test_instagram_processing_error(monkeypatch):
    patch(monkeypatch, meta, [
        ("GET", r"^https://img/a.jpg$", {}),
        ("POST", r"/media$", {"id": "c1"}),
        ("GET", r"/c1$", {"status_code": "ERROR", "status": "bad image"}),
    ])
    client = meta.Instagram({"INSTAGRAM_USER_ID": "7", "INSTAGRAM_TOKEN": "tok"})
    with pytest.raises(Exception, match="bad image"):
        client.publish(Rendered("cap", None, "https://img/a.jpg", ""))


def test_threads_looks_up_user_id(monkeypatch):
    http = patch(monkeypatch, meta, [
        ("GET", r"/me$", {"id": "55", "username": "me"}),
        ("POST", r"/55/threads$", {"id": "c1"}),
        ("GET", r"/c1$", {"status": "FINISHED"}),
        ("POST", r"/55/threads_publish$", {"id": "t1"}),
        ("GET", r"/t1$", {"permalink": "https://threads.net/@me/post/x"}),
    ])
    result = meta.Threads({"THREADS_TOKEN": "tok"}).publish(Rendered("hello", None, None, ""))
    assert result.url == "https://threads.net/@me/post/x"
    assert http.find("POST", r"/threads$")["data"]["media_type"] == "TEXT"


def test_linkedin_image_post(monkeypatch, image):
    http = patch(monkeypatch, linkedin, [
        ("POST", r"/rest/images\?action=initializeUpload$",
         {"value": {"uploadUrl": "https://upload.example/u", "image": "urn:li:image:1"}}),
        ("PUT", r"upload\.example", {}),
        ("GET", r"/rest/images/urn%3Ali%3Aimage%3A1$", {"status": "AVAILABLE"}),
        ("POST", r"/rest/posts$", FakeResponse({}, {"x-restli-id": "urn:li:share:9"})),
    ])
    client = linkedin.LinkedIn({"LINKEDIN_TOKEN": "tok", "LINKEDIN_AUTHOR": "urn:li:person:abc"})
    result = client.publish(Rendered("Hi (all) #news", image, None, "alt"))
    assert result.url == "https://www.linkedin.com/feed/update/urn:li:share:9/"
    post = http.find("POST", r"/rest/posts$")
    assert post["json"]["commentary"] == r"Hi \(all\) #news"
    assert post["json"]["content"] == {"media": {"id": "urn:li:image:1", "altText": "alt"}}
    assert post["headers"]["LinkedIn-Version"] == linkedin.DEFAULT_VERSION
    json.dumps(post["json"])  # serialisable


def test_linkedin_author_defaults_to_token_owner(monkeypatch):
    http = patch(monkeypatch, linkedin, [
        ("GET", r"/v2/userinfo$", {"sub": "abc", "name": "Pat"}),
        ("POST", r"/rest/posts$", FakeResponse({}, {"x-restli-id": "urn:li:share:9"})),
    ])
    client = linkedin.LinkedIn({"LINKEDIN_TOKEN": "tok"})
    client.publish(Rendered("hello", None, None, ""))
    assert http.find("POST", r"/rest/posts$")["json"]["author"] == "urn:li:person:abc"
    assert client.check() == "Pat, posting as urn:li:person:abc"


def test_instagram_explains_private_repo_images(monkeypatch):
    from autopost.http import ApiError

    def call(method, url, **kw):
        raise ApiError(f"GET {url} returned HTTP 404: Not Found")

    monkeypatch.setattr(meta, "call", call)
    client = meta.Instagram({"INSTAGRAM_USER_ID": "7", "INSTAGRAM_TOKEN": "tok"})
    url = "https://raw.githubusercontent.com/me/repo/abc/content/media/a.jpg"
    with pytest.raises(ApiError, match="is the repo private"):
        client.publish(Rendered("cap", None, url, ""))
