"""Tests for the feed parsers (RSS 2.0, Atom 1.0, JSON Feed)."""

import json
import unittest

from feeddesk.feeds import FeedError, normalize_date, parse_feed, strip_html

RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/"
     xmlns:dc="http://purl.org/dc/elements/1.1/">
  <channel>
    <title>Example RSS</title>
    <link>https://example.org</link>
    <item>
      <title>First &amp; best</title>
      <link>https://example.org/1</link>
      <guid>tag:example.org,2026:1</guid>
      <description>Short &lt;b&gt;summary&lt;/b&gt;</description>
      <content:encoded><![CDATA[<p>Full body text</p>]]></content:encoded>
      <dc:creator>Ada</dc:creator>
      <pubDate>Thu, 25 Dec 2026 10:00:00 +0000</pubDate>
    </item>
  </channel>
</rss>
"""

ATOM = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Example Atom</title>
  <link rel="alternate" href="https://atom.example"/>
  <entry>
    <title>Atom entry</title>
    <id>urn:uuid:1</id>
    <link rel="alternate" href="https://atom.example/e1"/>
    <author><name>Grace</name></author>
    <summary>Plain summary</summary>
    <updated>2026-12-24T08:30:00Z</updated>
  </entry>
</feed>
"""

JSON_FEED = {
    "version": "https://jsonfeed.org/version/1.1",
    "title": "Example JSON",
    "home_page_url": "https://json.example",
    "items": [
        {
            "id": "j1",
            "url": "https://json.example/1",
            "title": "JSON entry",
            "content_text": "Body of the JSON entry",
            "date_published": "2026-12-23T12:00:00Z",
            "authors": [{"name": "Linus"}],
        }
    ],
}


class ParseFeedTests(unittest.TestCase):
    def test_rss(self):
        feed = parse_feed(RSS)
        self.assertEqual(feed.kind, "rss")
        self.assertEqual(feed.title, "Example RSS")
        self.assertEqual(feed.site_url, "https://example.org")
        self.assertEqual(len(feed.entries), 1)
        entry = feed.entries[0]
        self.assertEqual(entry.guid, "tag:example.org,2026:1")
        self.assertEqual(entry.url, "https://example.org/1")
        self.assertEqual(entry.title, "First & best")
        self.assertIn("Full body text", entry.content)
        self.assertEqual(entry.summary, "Short summary")
        self.assertEqual(entry.author, "Ada")
        self.assertEqual(entry.published, "2026-12-25T10:00:00Z")

    def test_atom(self):
        feed = parse_feed(ATOM)
        self.assertEqual(feed.kind, "atom")
        self.assertEqual(feed.title, "Example Atom")
        self.assertEqual(feed.site_url, "https://atom.example")
        entry = feed.entries[0]
        self.assertEqual(entry.guid, "urn:uuid:1")
        self.assertEqual(entry.url, "https://atom.example/e1")
        self.assertEqual(entry.author, "Grace")
        self.assertEqual(entry.summary, "Plain summary")
        self.assertEqual(entry.published, "2026-12-24T08:30:00Z")

    def test_json_feed(self):
        feed = parse_feed(json.dumps(JSON_FEED))
        self.assertEqual(feed.kind, "json")
        self.assertEqual(feed.title, "Example JSON")
        self.assertEqual(feed.site_url, "https://json.example")
        entry = feed.entries[0]
        self.assertEqual(entry.guid, "j1")
        self.assertEqual(entry.title, "JSON entry")
        self.assertEqual(entry.author, "Linus")
        self.assertEqual(entry.published, "2026-12-23T12:00:00Z")
        self.assertIn("Body of the JSON entry", entry.content)

    def test_bytes_with_bom(self):
        feed = parse_feed(b"\xef\xbb\xbf" + RSS.encode("utf-8"))
        self.assertEqual(feed.title, "Example RSS")

    def test_invalid_documents_raise_feed_error(self):
        for bad in ("", "   ", "not xml at all", "<html><body>hi</body></html>", "{}"):
            with self.assertRaises(FeedError):
                parse_feed(bad)

    def test_strip_html(self):
        self.assertEqual(strip_html("<p>Hello <b>world</b></p>\n\nagain"), "Hello world again")
        self.assertEqual(strip_html("a &amp; b"), "a & b")

    def test_normalize_date(self):
        self.assertEqual(normalize_date("Thu, 25 Dec 2026 10:00:00 +0000"), "2026-12-25T10:00:00Z")
        self.assertEqual(normalize_date("2026-12-25T12:00:00+02:00"), "2026-12-25T10:00:00Z")
        self.assertEqual(normalize_date("2026-12-25T10:00:00Z"), "2026-12-25T10:00:00Z")
        self.assertEqual(normalize_date("sometime in 2026"), "sometime in 2026")
        self.assertEqual(normalize_date(""), "")


if __name__ == "__main__":
    unittest.main()
