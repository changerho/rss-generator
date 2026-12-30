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

# Direct Windows CLI execution uses the native CA store; importers manage their own TLS.
if __name__ == "__main__" and sys.platform == "win32":
    import truststore
    truststore.inject_into_ssl()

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


def get_with_retry(url, timeout, stream=False):
    """Bounded retries for transport errors/temporary 5xx only; never retry a denial."""
    for attempt in range(3):
        response = None
        try:
            response = session.get(url, timeout=timeout, stream=stream)
            if response.status_code in (500, 502, 503, 504) and not response.headers.get("Retry-After") and attempt < 2:
                response.close()
                time.sleep(2 ** (attempt + 1))
                continue
            return response
        except requests.exceptions.SSLError:
            raise
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError):
            if attempt == 2:
                raise
            print(f"Temporary connection failure; retry {attempt + 1}/2", file=sys.stderr)
            time.sleep(2 ** (attempt + 1))


def read_url(url, check_robots=True):
    if not absolute(url, url):
        raise ValueError("Invalid HTTP URL")
    if check_robots:
        p = urlsplit(url)
        robots_url = urlunsplit((p.scheme, p.netloc, "/robots.txt", "", ""))
        with get_with_retry(robots_url, timeout=(15, 30)) as res:
            if res.status_code == 200:
                parser = RobotFileParser()
                parser.parse(res.text.splitlines())
                if not parser.can_fetch(UA, url):
                    raise PermissionError("robots.txt disallows this page")
                delay = parser.crawl_delay(UA)
                if delay:
                    if delay > 60:
                        raise PermissionError("robots.txt crawl delay exceeds run budget")
                    time.sleep(delay)
            elif res.status_code not in (404, 410):
                res.raise_for_status()
    with get_with_retry(url, timeout=(15, 45), stream=True) as res:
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
        # PIXNET's visible list date; match before numeric dates in article text.
        eng = re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(\d{1,2})\s+(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+(20\d{2})\s+(\d{1,2}):(\d{2})\b", value, re.I)
        if eng:
            try:
                month = "jan feb mar apr may jun jul aug sep oct nov dec".split().index(eng[1].lower()) + 1
                dt = datetime(int(eng[3]), month, int(eng[2]), int(eng[4]), int(eng[5]))
            except ValueError:
                return ""
        else:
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
        if not hasattr(node, "tag") or not isinstance(node.tag, str):
            continue
        if node.tag != "a":
            links = node.xpath(".//a[@href]")
            if not links:
                continue
            node = links[0]
        link = absolute(final_url, node.get("href", ""))
        title = clean(node.text_content())
        if not link or urlsplit(link).hostname != host or not title or len(title) < int(config.get("min_title_length", 8)):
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
                text_content = " ".join(container.itertext())
                if re.search(r"20\d{2}[-/.年]\d{1,2}[-/.月]\d{1,2}|\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2}\s+(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+20\d{2}", text_content, re.I):
                    date = parse_date(text_content)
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


def fetch_page(config):
    body, final_url = read_url(config["url"])
    if config.get("render_js"):
        # Respect initial HTTP and robots check; no authentication or bypass.
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch()
            try:
                page = browser.new_page(user_agent=UA)
                response = page.goto(final_url, wait_until="domcontentloaded", timeout=40000)
                if response and response.status >= 400:
                    denied = requests.Response()
                    denied.status_code = response.status
                    denied.url = response.url
                    denied.raise_for_status()
                page.wait_for_timeout(1500)
                body = page.content().encode("utf-8")
                final_url = page.url
            finally:
                browser.close()
    return body, final_url


def run(configs, preview=False):
    published = []
    failures = []
    status_path = ROOT / "status.json"
    try:
        old_status = {x["id"]: x for x in json.loads(status_path.read_text(encoding="utf-8"))["sources"]}
    except (OSError, ValueError, KeyError, TypeError):
        old_status = {}
    records = []
    for config in configs:
        slug = config["id"]
        if not re.fullmatch(r"[a-z0-9_-]+", slug):
            raise ValueError("Invalid feed ID")
        path = ROOT / "feeds" / (slug + ".xml")
        record = dict(old_status.get(slug, {}))
        record.update(id=slug, name=config["name"], url=config["url"], available=path.exists())
        if not config.get("enabled", True):
            record.update(state="disabled", added=0)
            records.append(record)
            if path.exists():
                published.append(config)
            continue
        config_key = hashlib.sha256(json.dumps(config, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
        now_utc = datetime.now(timezone.utc)
        if not preview and record.get("config_key") == config_key and record.get("next_retry"):
            try:
                cooling_down = datetime.fromisoformat(record["next_retry"]) > now_utc
            except (ValueError, TypeError):
                cooling_down = False
            if cooling_down:
                print(f"{slug}: access denied/rate limited; waiting until {record['next_retry']}", file=sys.stderr)
                records.append(record)
                if path.exists():
                    published.append(config)
                continue
        record["config_key"] = config_key
        record["last_attempt"] = now_utc.isoformat(timespec="seconds")
        try:
            body, final_url = fetch_page(config)
            fresh = extract_html(body, final_url, config)
            if len(fresh) < int(config.get("minimum_items", 2)):
                raise RuntimeError(f"Too few matching items: {len(fresh)}")
            print(f"{slug}: {len(fresh)} current headlines")
            if preview:
                for item in fresh[:5]:
                    print(item["title"], item["link"])
                continue
            now = format_datetime(datetime.now(timezone.utc), usegmt=True)
            older = load_existing(path)
            items = merge_items(fresh, older, int(config.get("limit", 50)), now)
            write_feed(path, config, items)
            record.update(state="ok", last_success=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                          count=len(items), added=len({x["link"] for x in fresh} - {x["link"] for x in older}),
                          newest=items[0]["title"] if items else "", failures=0, error="", available=True)
            record.pop("next_retry", None)
        except Exception as e:
            print(f"{slug}: ERROR {e}", file=sys.stderr)
            failures.append(slug)
            http_status = e.response.status_code if isinstance(e, requests.exceptions.HTTPError) and e.response is not None else None
            label = f"HTTP {http_status}" if http_status is not None else type(e).__name__
            record.update(state="error", added=0, failures=int(record.get("failures", 0))+1,
                          error=label, available=path.exists())
            record.pop("next_retry", None)
            until = None
            now = datetime.now(timezone.utc)
            if http_status in (401, 403, 429) or isinstance(e, PermissionError):
                until = now + timedelta(hours=24)
            if http_status is not None and e.response.headers.get("Retry-After"):
                raw = e.response.headers["Retry-After"].strip()
                try:
                    advised = now + timedelta(seconds=int(raw)) if raw.isdigit() else parsedate_to_datetime(raw)
                    if advised.tzinfo is None:
                        advised = advised.replace(tzinfo=timezone.utc)
                    if advised > now:
                        until = max(until or now, advised)
                except (ValueError, TypeError, OverflowError):
                    pass
            if until:
                record["next_retry"] = until.isoformat(timespec="seconds")
        records.append(record)
        if path.exists():
            published.append(config)
    if preview:
        return not failures
    ROOT.mkdir(exist_ok=True)
    # Publish status even if a new source has failed; keep any existing feed intact.
    status_path.write_text(json.dumps({"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                     "sources": records}, ensure_ascii=False, indent=2), encoding="utf-8")
    links = []
    for r in records:
        name, slug = html.escape(r["name"]), html.escape(r["id"])
        link = f'<a href="feeds/{slug}.xml">{name}</a>' if r.get("available") else name
        state = {"ok":"正常", "disabled":"停用", "error":"擷取異常"}.get(r["state"], r["state"])
        stamp = html.escape(r.get("last_success", "尚無"))
        detail = html.escape(r.get("error", "") or "—")
        if r.get("next_retry"):
            detail += " / " + html.escape(r["next_retry"])
        links.append(f'<tr><td>{link}</td><td>{state}</td><td>{r.get("count", 0)}</td><td>{r.get("added", 0)}</td><td>{stamp}</td><td>{detail}</td></tr>')
    (ROOT / "index.html").write_text('<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RSS 訂閱</title><style>body{font:16px system-ui,sans-serif;color:#17324d;background:#f4f7fa;margin:0}main{max-width:960px;margin:40px auto;padding:24px}table{background:white;width:100%;border-collapse:collapse}th,td{padding:12px;text-align:left;border-bottom:1px solid #dce4ec}a{color:#1268bb}h1{margin:0 0 15px}small{color:#567}</style><main><h1>RSS 訂閱</h1><p>將下列來源連結加入 Inoreader。時間為 UTC。</p><table><thead><tr><th>來源</th><th>狀態</th><th>篇數</th><th>新增</th><th>最後成功</th><th>異常 / 下次可重試（UTC）</th></tr></thead><tbody>'+''.join(links)+'</tbody></table><p><small><a href="status.json">JSON 狀態</a> · <a href="https://github.com/changerho/rss-generator/actions">執行紀錄</a></small></p></main></html>', encoding="utf-8")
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
