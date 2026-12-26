"""Tests for the store, refresh logic and OPML round trip."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from feeddesk import opml, store
from feeddesk.db import ReaderDB
from feeddesk.fetch import FetchResult

RSS_TWO = """<?xml version="1.0"?>
<rss version="2.0"><channel>
<title>Blog</title><link>https://blog.example</link>
<item><title>Alpha post</title><link>https://blog.example/a</link><guid>a</guid>
<description>All about alpha</description><pubDate>Thu, 25 Dec 2026 10:00:00 +0000</pubDate></item>
<item><title>Beta post</title><link>https://blog.example/b</link><guid>b</guid>
<description>All about beta</description><pubDate>Fri, 26 Dec 2026 10:00:00 +0000</pubDate></item>
</channel></rss>
"""

RSS_ONE_NEW = """<?xml version="1.0"?>
<rss version="2.0"><channel>
<title>Blog</title><link>https://blog.example</link>
<item><title>Alpha post</title><link>https://blog.example/a</link><guid>a</guid>
<description>All about alpha</description></item>
<item><title>Gamma post</title><link>https://blog.example/g</link><guid>g</guid>
<description>All about gamma</description></item>
</channel></rss>
"""


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = ReaderDB(Path(self.tmp.name) / "test.db")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def fake_fetch_ok(self, url, **kwargs):
        return FetchResult(status=200, body=RSS_TWO.encode("utf-8"), etag='"v1"', last_modified="Thu, 25 Dec 2026 10:00:00 GMT")

    def fake_fetch_304(self, url, **kwargs):
        return FetchResult(status=304)

    def fake_fetch_error(self, url, **kwargs):
        return FetchResult(status=0, error="network error: boom")

    def seed(self):
        feed_id, created = store.add_feed(self.db, "https://blog.example/feed.xml", "Blog")
        self.assertTrue(created)
        report = store.refresh_feed(self.db, store.get_feed(self.db, feed_id), fetcher=self.fake_fetch_ok)
        return feed_id, report

    def test_add_feed_is_idempotent(self):
        first, created = store.add_feed(self.db, "https://x.example/feed")
        second, created2 = store.add_feed(self.db, "https://x.example/feed", "X")
        self.assertEqual(first, second)
        self.assertTrue(created)
        self.assertFalse(created2)
        self.assertEqual(store.get_feed(self.db, first)["title"], "X")

    def test_refresh_stores_entries_once(self):
        feed_id, report = self.seed()
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["new_entries"], 2)
        feed = store.get_feed(self.db, feed_id)
        self.assertEqual(feed["title"], "Blog")
        self.assertEqual(feed["site_url"], "https://blog.example")
        self.assertEqual(feed["etag"], '"v1"')
        self.assertEqual(feed["last_status"], "ok")
        again = store.refresh_feed(self.db, feed, fetcher=self.fake_fetch_ok)
        self.assertEqual(again["new_entries"], 0)
        self.assertEqual(store.stats(self.db)["entries"], 2)

    def test_refresh_not_modified_and_error(self):
        feed_id, _ = self.seed()
        feed = store.get_feed(self.db, feed_id)
        rep = store.refresh_feed(self.db, feed, fetcher=self.fake_fetch_304)
        self.assertEqual(rep["status"], "not-modified")
        self.assertEqual(store.get_feed(self.db, feed_id)["last_status"], "not-modified")
        rep = store.refresh_feed(self.db, feed, fetcher=self.fake_fetch_error)
        self.assertEqual(rep["status"], "error")
        self.assertIn("boom", rep["error"])
        self.assertEqual(store.get_feed(self.db, feed_id)["last_status"], "error")

    def test_refresh_rejects_invalid_feed(self):
        feed_id, _ = store.add_feed(self.db, "https://bad.example/feed")
        feed = store.get_feed(self.db, feed_id)
        rep = store.refresh_feed(
            self.db, feed, fetcher=lambda url, **k: FetchResult(status=200, body=b"<html>nope</html>")
        )
        self.assertEqual(rep["status"], "error")
        self.assertEqual(store.get_feed(self.db, feed_id)["last_status"], "error")

    def test_list_filters_and_order(self):
        self.seed()
        rows = store.list_entries(self.db)
        self.assertEqual([r["title"] for r in rows], ["Beta post", "Alpha post"])
        alpha = rows[1]
        store.set_read(self.db, alpha["id"], True)
        self.assertEqual([r["title"] for r in store.list_entries(self.db, unread=True)], ["Beta post"])
        store.set_star(self.db, alpha["id"], True)
        self.assertEqual([r["title"] for r in store.list_entries(self.db, starred=True)], ["Alpha post"])
        feed_id = alpha["feed_id"]
        self.assertEqual(len(store.list_entries(self.db, feed_id=feed_id, limit=1)), 1)
        self.assertFalse(store.set_read(self.db, 9999))

    def test_search_finds_words(self):
        self.seed()
        hits = store.search_entries(self.db, "gamma")
        self.assertEqual(hits, [])
        hits = store.search_entries(self.db, "alpha")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["title"], "Alpha post")
        self.assertEqual(store.search_entries(self.db, "   "), [])
        # LIKE fallback path must agree with FTS
        like_hits = store._like_search(self.db, "beta", 10)
        self.assertEqual(len(like_hits), 1)
        self.assertEqual(len(store._like_search(self.db, "alpha post", 10)), 1)
        self.assertEqual(len(store._like_search(self.db, "alpha beta", 10)), 0)

    def test_get_entry_and_digest(self):
        self.seed()
        row = store.list_entries(self.db, limit=1)[0]
        entry = store.get_entry(self.db, row["id"])
        self.assertEqual(entry["title"], row["title"])
        self.assertIsNone(store.get_entry(self.db, 9999))
        rows = store.digest(self.db, hours=24)
        self.assertEqual(len(rows), 2)
        future = datetime.now(timezone.utc) + timedelta(hours=48)
        self.assertEqual(store.digest(self.db, hours=24, now=future), [])

    def test_opml_round_trip(self):
        feed_id, _ = self.seed()
        text = opml.export_opml(store.list_feeds(self.db))
        self.assertIn("<opml version=\"2.0\">", text)
        self.assertIn("https://blog.example/feed.xml", text)
        parsed = opml.parse_opml(text)
        self.assertEqual(parsed, [("Blog", "https://blog.example/feed.xml")])
        with self.assertRaises(ValueError):
            opml.parse_opml("not xml")

    def test_stats(self):
        self.seed()
        data = store.stats(self.db)
        self.assertEqual(data["feeds"], 1)
        self.assertEqual(data["entries"], 2)
        self.assertEqual(data["unread"], 2)
        self.assertEqual(data["starred"], 0)
        self.assertIn("fts", data)


if __name__ == "__main__":
    unittest.main()
