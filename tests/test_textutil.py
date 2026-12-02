from autopost.textutil import bluesky_facets, hashtag_count, linkedin_escape, x_length


def test_x_length_plain_text():
    assert x_length("hello") == 5


def test_x_length_counts_links_as_23():
    assert x_length("see https://example.com/a/very/long/path/indeed.") == len("see ") + 23 + 1


def test_x_length_wide_characters_count_double():
    assert x_length("日本") == 4


def test_bluesky_link_facet_uses_byte_offsets():
    text = "🎉 Read https://example.com/post."
    (facet,) = bluesky_facets(text)
    start, end = facet["index"]["byteStart"], facet["index"]["byteEnd"]
    assert text.encode()[start:end] == b"https://example.com/post"
    assert facet["features"][0]["uri"] == "https://example.com/post"


def test_bluesky_hashtag_facets():
    text = "Big news #launch, and #2026 isn't a tag but #café is"
    facets = bluesky_facets(text)
    tags = [f["features"][0]["tag"] for f in facets]
    assert tags == ["launch", "café"]
    for f in facets:
        start, end = f["index"]["byteStart"], f["index"]["byteEnd"]
        assert text.encode()[start:end].decode() == "#" + f["features"][0]["tag"]


def test_linkedin_escape_keeps_hashtags():
    assert linkedin_escape("Hi (all) @team #news *now*") == r"Hi \(all\) \@team #news \*now\*"


def test_hashtag_count():
    assert hashtag_count("#a #b c#d #e") == 3
