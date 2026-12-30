import unittest
import tempfile
import json
from unittest.mock import patch
import requests
import generate
from pathlib import Path
import xml.etree.ElementTree as ET
from generate import extract_html, merge_items, write_feed, load_existing

CFG = {"name":"測試","url":"https://bunnyann.tw/","selector":{"xpath":"//h2//a[@href]"},"exclude_url":"/category/","limit":50}
HTML = b'<html><main><article><h2><a href="/post-1/">Example article title one</a></h2><time datetime="2025-01-01">Jan 1</time></article><article><h2><a href="/post-2/">Example article title two</a></h2></article><h2><a href="/category/food/">Category food title</a></h2><h2><a href="/post-1/">Example article title one</a></h2></main></html>'

class GeneratorTests(unittest.TestCase):
    def test_extract(self):
        data = extract_html(HTML, CFG["url"], CFG)
        self.assertEqual(len(data), 2)
        self.assertTrue(data[0]["link"].endswith("/post-1/"))
        self.assertIn("Dec 2024", data[0]["pubDate"])
        self.assertEqual(data[1]["pubDate"], "")
    def test_merge_stable_and_xml(self):
        data = extract_html(HTML, CFG["url"], CFG)
        now = "Thu, 02 Jan 2025 00:00:00 GMT"
        items = merge_items(data, [], 50, now)
        newer = merge_items(data, items, 50, "Fri, 03 Jan 2025 00:00:00 GMT")
        self.assertEqual(items, newer)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "example.xml"
            write_feed(path, CFG, items)
            root = ET.parse(path).getroot()
            self.assertEqual(root.attrib["version"], "2.0")
            self.assertEqual(len(root.findall("./channel/item/guid")), 2)
            self.assertEqual(load_existing(path), items)

    def test_pixnet_catalog_date(self):
        date = generate.parse_date("Dec 28 Sun 2025 10:18")
        self.assertEqual(date, "Sun, 28 Dec 2025 02:18:00 GMT")
        cfg = dict(CFG, url="https://bajenny.com/blog", selector={"css":"h2 a"},
                   include_url=r"/blog/posts/[0-9]+", min_title_length=4)
        data = b'<main><article><span>Dec 28 Sun 2025 10:18</span><h2><a href="/blog/posts/123456">A current travel article</a></h2></article><h2><a href="/blog/categories/99">Category navigation</a></h2></main>'
        items = extract_html(data,cfg["url"],cfg)
        self.assertEqual(len(items),1)
        self.assertEqual(items[0]["pubDate"],date)

    def test_bounded_retry_and_denial(self):
        ok=requests.Response();ok.status_code=200
        denied=requests.Response();denied.status_code=403
        with patch.object(generate.session,"get",side_effect=[requests.exceptions.ConnectTimeout("connect"),ok]) as fetch, patch.object(generate.time,"sleep"):
            self.assertIs(generate.get_with_retry("https://example.org/",(15,30)),ok)
            self.assertEqual(fetch.call_count,2)
        with patch.object(generate.session,"get",return_value=denied) as fetch, patch.object(generate.time,"sleep") as sleep:
            self.assertIs(generate.get_with_retry("https://example.org/",(15,30)),denied)
            fetch.assert_called_once()
            sleep.assert_not_called()
        with patch.object(generate.session,"get",side_effect=requests.exceptions.SSLError("TLS")) as fetch, patch.object(generate.time,"sleep"):
            with self.assertRaises(requests.exceptions.SSLError):
                generate.get_with_retry("https://example.org/",(15,30))
            fetch.assert_called_once()

    def test_denied_source_cooldown(self):
        cfg=dict(CFG,id="example")
        denied=requests.Response();denied.status_code=403;denied.url=cfg["url"]
        with tempfile.TemporaryDirectory() as d, patch.object(generate,"ROOT",Path(d)):
            with patch.object(generate,"fetch_page",side_effect=requests.exceptions.HTTPError("denied",response=denied)):
                self.assertTrue(generate.run([cfg]))
            status=json.loads((Path(d)/"status.json").read_text(encoding="utf-8"))["sources"][0]
            self.assertEqual(status["error"],"HTTP 403")
            self.assertTrue(status["next_retry"])
            self.assertFalse(status["available"])
            with patch.object(generate,"fetch_page") as fetch:
                self.assertTrue(generate.run([cfg]))
                fetch.assert_not_called()

if __name__ == "__main__":
    unittest.main()
