"""CLI tests using a temporary database."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from feeddesk import cli
from feeddesk.fetch import FetchResult

RSS = """<?xml version="1.0"?>
<rss version="2.0"><channel>
<title>CLI Blog</title><link>https://cli.example</link>
<item><title>Hello CLI</title><link>https://cli.example/1</link><guid>one</guid>
<description>Body of hello</description><pubDate>Thu, 25 Dec 2026 10:00:00 +0000</pubDate></item>
</channel></rss>
"""


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "cli.db")

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--db", self.db, *args])
        return code, out.getvalue(), err.getvalue()

    def test_init_stats_and_empty_list(self):
        code, out, _ = self.run_cli("init")
        self.assertEqual(code, 0)
        self.assertIn("initialised", out)
        code, out, _ = self.run_cli("stats", "--format", "json")
        data = json.loads(out)
        self.assertEqual(data["stats"]["feeds"], 0)
        code, out, _ = self.run_cli("list")
        self.assertIn("no entries", out)
        self.assertIn("llnzfr", out)

    def test_add_refresh_list_read_search_star(self):
        code, out, _ = self.run_cli("add", "https://cli.example/feed.xml", "--title", "CLI Blog")
        self.assertEqual(code, 0)
        self.assertIn("added", out)
        with mock.patch("feeddesk.fetch.fetch", return_value=FetchResult(status=200, body=RSS.encode())):
            code, out, _ = self.run_cli("refresh")
        self.assertEqual(code, 0)
        self.assertIn("1 new", out)
        code, out, _ = self.run_cli("list", "--format", "json")
        entries = json.loads(out)["entries"]
        self.assertEqual(entries[0]["title"], "Hello CLI")
        entry_id = entries[0]["id"]
        code, out, _ = self.run_cli("read", str(entry_id))
        self.assertEqual(code, 0)
        self.assertIn("Hello CLI", out)
        self.assertIn("Body of hello", out)
        code, out, _ = self.run_cli("list", "--unread", "--format", "json")
        self.assertEqual(json.loads(out)["count"], 0)
        code, out, _ = self.run_cli("search", "hello", "--format", "json")
        self.assertEqual(json.loads(out)["count"], 1)
        code, out, _ = self.run_cli("star", str(entry_id))
        self.assertEqual(code, 0)
        code, out, _ = self.run_cli("list", "--starred", "--format", "json")
        self.assertEqual(json.loads(out)["count"], 1)

    def test_read_missing_entry_fails(self):
        code, out, err = self.run_cli("read", "42")
        self.assertEqual(code, 1)
        self.assertIn("no entry", err)
        code, out, _ = self.run_cli("read", "42", "--format", "json")
        self.assertEqual(json.loads(out)["ok"], False)

    def test_export_and_import(self):
        self.run_cli("add", "https://a.example/feed", "--title", "A")
        opml_path = str(Path(self.tmp.name) / "subs.opml")
        code, out, _ = self.run_cli("export", opml_path)
        self.assertEqual(code, 0)
        self.assertIn("1 feeds", out)
        self.db = str(Path(self.tmp.name) / "other.db")
        code, out, _ = self.run_cli("import", opml_path)
        self.assertEqual(code, 0)
        self.assertIn("1 new", out)
        code, out, _ = self.run_cli("import", opml_path)
        self.assertIn("0 new", out)

    def test_discover_adds_advertised_feed(self):
        page = b'<html><head><link rel="alternate" type="application/rss+xml" title="Feed" href="/rss.xml"></head></html>'
        with mock.patch("feeddesk.fetch.fetch", return_value=FetchResult(status=200, body=page)):
            code, out, _ = self.run_cli("add", "https://site.example/", "--discover")
        self.assertEqual(code, 0)
        self.assertIn("https://site.example/rss.xml", out)


if __name__ == "__main__":
    unittest.main()
