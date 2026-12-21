"""SAST-driven hardening tests for the vendor HTTP/XML boundary."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from tradingagents.dataflows.net import require_https_url
from tradingagents.dataflows.vendors import reddit


class _Response:
    def __init__(self, payload: bytes):
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, limit: int = -1) -> bytes:
        return self._payload if limit < 0 else self._payload[:limit]


@pytest.mark.parametrize(
    "url",
    [
        "http://api.stocktwits.com/stream.json",
        "file:///etc/passwd",
        "ftp://example.com/feed.xml",
        "//example.com/feed.xml",
        "relative/path",
        "https://",
        "",
    ],
)
def test_non_https_urls_are_rejected(url):
    with pytest.raises(ValueError):
        require_https_url(url)


def test_https_url_is_accepted():
    url = "https://www.reddit.com/search.rss?q=NVDA"
    assert require_https_url(url) == url


def test_reddit_feed_rejects_xml_entity_expansion():
    payload = (
        b'<?xml version="1.0"?>'
        b'<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;">]>'
        b"<feed><entry><title>&lol2;</title></entry></feed>"
    )
    with patch.object(reddit, "urlopen", return_value=_Response(payload)):
        assert reddit._fetch_subreddit_rss("NVDA", "stocks", limit=5, timeout=5.0) is None


def test_reddit_feed_still_parses_benign_atom():
    payload = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<feed xmlns="http://www.w3.org/2005/Atom">'
        b"<entry><title>NVDA outlook</title><published>2026-11-18T10:00:00Z</published>"
        b"<content>Strong demand</content></entry></feed>"
    )
    with patch.object(reddit, "urlopen", return_value=_Response(payload)):
        posts = reddit._fetch_subreddit_rss("NVDA", "stocks", limit=5, timeout=5.0)
    assert posts is not None
    assert posts[0]["title"] == "NVDA outlook"
