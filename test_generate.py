import unittest
import tempfile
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

if __name__ == "__main__":
    unittest.main()
