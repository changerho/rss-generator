"""Generate RSS 2.0 from public article-list pages. Run from repository root."""
import argparse
import hashlib
import html
import json
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import format_datetime, parsedate_to_datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import requests
from lxml import html as LH

UA = "PersonalRSSGenerator/1.0 (public headlines; hourly)"
TZ = timezone(timedelta(hours=8))
ROOT = Path("public")
MAX_BYTES = 12_000_000
session = requests.Session()
session.headers.update({"User-Agent": UA, "Accept": "text/html,application/xml,application/rss+xml;q=0.9,*/*;q=0.5"})


def clean(value):
    return " ".join(re.sub(r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "", str(value)).split())


def absolute(base, link):
    u = urlsplit(urljoin(base, link))
    if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password:
        return ""
    return urlunsplit((u.scheme, u.netloc, u.path, u.query, ""))


def read_url(url, check_robots=True):
    if not absolute(url, url):
        raise ValueError("Invalid HTTP URL")
    if check_robots:
        p = urlsplit(url)
        robots_url = urlunsplit((p.scheme, p.netloc, "/robots.txt", "", ""))
        res = session.get(robots_url, timeout=(10, 25))
        if res.status_code == 200:
            parser = RobotFileParser()
            parser.parse(res.text.splitlines())
            if not parser.can_fetch(UA, url):
                raise PermissionError("robots.txt disallows this page")
            delay = parser.crawl_delay(UA)
            if delay:
                time.sleep(min(delay, 60))
        elif res.status_code not in (404, 410):
            res.raise_for_status()
    with session.get(url, timeout=(10, 40), stream=True) as res:
        res.raise_for_status()
        body = bytearray()
        for part in res.iter_content(65536):
            body.extend(part)
            if len(body) > MAX_BYTES:
                raise ValueError("Response too large")
        return bytes(body), res.url


def parse_date(value):
    value = clean(value)
    if not value:
        return ""
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            dt = parsedate_to_datetime(value)
        except (ValueError, TypeError):
            match = re.search(r"(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})", value)
            if not match:
                return ""
            try:
                dt = datetime(*map(int, match.groups()))
            except ValueError:
                return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=TZ)
    if dt > datetime.now(timezone.utc) + timedelta(days=1):
        return ""
    return format_datetime(dt.astimezone(timezone.utc), usegmt=True)


def select(doc, rule):
    if "xpath" in rule:
        return doc.xpath(rule["xpath"])
    return doc.cssselect(rule["css"])


def extract_html(body, final_url, config):
    doc = LH.fromstring(body)
    nodes = select(doc, config["selector"])
    result = []
    seen = set()
    host = urlsplit(config["url"]).hostname
    for node in nodes:
        if node.tag != "a":
            links = node.xpath(".//a[@href]")
            if not links:
                continue
            node = links[0]
        link = absolute(final_url, node.get("href", ""))
        title = clean(node.text_content())
        if not link or urlsplit(link).hostname != host or not title or len(title) < 8:
            continue
        if link in seen or (config.get("exclude_url") and re.search(config["exclude_url"], link, re.I)):
            continue
        if config.get("include_url") and not re.search(config["include_url"], link, re.I):
            continue
        date = ""
        # Prefer an article-specific time element. Never search the whole document.
        for container in list(node.iterancestors())[:5]:
            if container.tag in ("body", "html", "main"):
                break
            headings = container.xpath(".//h2")
            if len(headings) > 1:
                break
            for value in container.xpath(".//time/@datetime | .//time/text() | .//*[@itemprop='datePublished']/@content"):
                date = parse_date(value)
                if date:
                    break
            if not date:
                date = parse_date(container.text_content()) if re.search(r"20\d{2}[-/.年]\d{1,2}[-/.月]\d{1,2}", container.text_content()) else ""
            if date:
                break
        seen.add(link)
        result.append({"title": title, "link": link, "pubDate": date, "description": ""})
        if len(result) >= int(config.get("limit", 50)):
            break
    return result


def load_existing(path):
    if not path.exists():
        return []
    root = ET.parse(path).getroot()
    return [{k: item.findtext(k, "") for k in ("title", "link", "pubDate", "description")}
            for item in root.findall("./channel/item") if item.findtext("link")]


def merge_items(fresh, older, limit, now):
    old_by_link = {entry["link"]: entry for entry in older}
    result = []
    seen = set()
    for item in fresh + older:
        link = item["link"]
        if link in seen:
            continue
        seen.add(link)
        entry = item.copy()
        # Keep previously known dates; fallback to first discovery time, not every fetch.
        entry["pubDate"] = entry.get("pubDate") or old_by_link.get(link, {}).get("pubDate") or now
        result.append(entry)
    def key(item):
        try:
            return parsedate_to_datetime(item["pubDate"]).timestamp()
        except (ValueError, TypeError):
            return 0
    return sorted(result, key=key, reverse=True)[:limit]


def write_feed(path, config, items):
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    for k, v in {"title": config["name"], "link": config["url"], "description": "Public article headlines and original links", "language": "zh-tw"}.items():
        ET.SubElement(channel, k).text = v
    for entry in items:
        element = ET.SubElement(channel, "item")
        for field in ("title", "link", "pubDate"):
            ET.SubElement(element, field).text = entry[field]
        ET.SubElement(element, "guid", {"isPermaLink": "true"}).text = entry["link"]
        if entry.get("description"):
            ET.SubElement(element, "description").text = entry["description"]
    ET.indent(rss)
    data = ET.tostring(rss, encoding="utf-8", xml_declaration=True)
    ET.fromstring(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def run(configs, preview=False):
    published = []
    failures = []
    for config in configs:
        slug = config["id"]
        if not re.fullmatch(r"[a-z0-9_-]+", slug):
            raise ValueError("Invalid feed ID")
        path = ROOT / "feeds" / (slug + ".xml")
        try:
            body, final_url = read_url(config["url"])
            if config.get("render_js"):
                # Respect the initial HTTP/robots check; no authentication or bypass.
                from playwright.sync_api import sync_playwright
                with sync_playwright() as p:
                    browser = p.chromium.launch()
                    page = browser.new_page(user_agent=UA)
                    page.goto(final_url, wait_until="domcontentloaded", timeout=40000)
                    page.wait_for_timeout(1500)
                    body = page.content().encode("utf-8")
                    final_url = page.url
                    browser.close()
            fresh = extract_html(body, final_url, config)
            if len(fresh) < int(config.get("minimum_items", 2)):
                raise RuntimeError(f"Too few matching items: {len(fresh)}")
            print(f"{slug}: {len(fresh)} current headlines")
            if preview:
                for item in fresh[:5]:
                    print(item["title"], item["link"])
                continue
            now = format_datetime(datetime.now(timezone.utc), usegmt=True)
            items = merge_items(fresh, load_existing(path), int(config.get("limit", 50)), now)
            write_feed(path, config, items)
        except Exception as e:
            print(f"{slug}: ERROR {e}", file=sys.stderr)
            failures.append(slug)
        if path.exists():
            published.append(config)
    if preview:
        return not failures
    if not published:
        print("No valid existing or new feeds; deployment cancelled", file=sys.stderr)
        return False
    ROOT.mkdir(exist_ok=True)
    links = "".join(f'<li><a href="feeds/{html.escape(c["id"])}.xml">{html.escape(c["name"])}</a></li>' for c in published)
    (ROOT / "index.html").write_text('<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><title>RSS 訂閱</title><h1>RSS 訂閱</h1><p>複製連結至 RSS 閱讀器。</p><ul>'+links+'</ul></html>', encoding="utf-8")
    (ROOT / ".nojekyll").touch()
    if failures:
        print("Retained any previously generated feed for: " + ", ".join(failures), file=sys.stderr)
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--preview", action="store_true")
    args = parser.parse_args()
    configs = json.loads(Path("sources.json").read_text(encoding="utf-8"))
    sys.exit(0 if run(configs, args.preview) else 1)
