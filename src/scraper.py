from __future__ import annotations
import hashlib, json, logging, os, re, sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urldefrag

import fitz
import requests
import yaml
from bs4 import BeautifulSoup
from feedgen.feed import FeedGenerator

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "organizations.yml"
STATE = ROOT / "data" / "seen_jobs.json"
OUTPUT = ROOT / "docs" / "feed.xml"
LOG = logging.getLogger("job_radar")
HEADERS = {"User-Agent": "JobRadarRSS/1.0 (+https://github.com; respectful daily job-page monitor)"}
TIMEOUT = 30
JOB_WORDS = re.compile(r"\b(job|career|careers|employment|position|opening|hiring|intern(ship)?|clerk(ship)?|technician|biologist|director|manager|coordinator|analyst|specialist|assistant|officer|editor|producer|writer|engineer|administrator|seasonal|staff)\b", re.I)
NEGATIVE = re.compile(r"\b(application closed|no openings|no open positions|currently no openings|volunteer|donate|membership|privacy policy|terms of service)\b", re.I)


def clean(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def stable_id(org: str, title: str, url: str) -> str:
    return hashlib.sha256(f"{org}|{title}|{urldefrag(url)[0]}".encode()).hexdigest()


def fetch(url: str):
    r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
    r.raise_for_status()
    ctype = r.headers.get("content-type", "").lower()
    if "pdf" in ctype or url.lower().endswith(".pdf"):
        doc = fitz.open(stream=r.content, filetype="pdf")
        return "\n".join(page.get_text() for page in doc), None
    return r.text, BeautifulSoup(r.text, "html.parser")


def jsonld_jobs(soup, base_url):
    out = []
    for node in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(node.string or node.get_text())
        except Exception:
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            item = stack.pop()
            if isinstance(item, list):
                stack.extend(item); continue
            if not isinstance(item, dict):
                continue
            if isinstance(item.get("@graph"), list): stack.extend(item["@graph"])
            typ = item.get("@type", [])
            if typ == "JobPosting" or (isinstance(typ, list) and "JobPosting" in typ):
                title = clean(item.get("title", ""))
                link = item.get("url") or base_url
                if title:
                    out.append({"title": title, "url": urljoin(base_url, link), "summary": clean(item.get("description", ""))[:1000]})
    return out


def page_jobs(org, url, html, soup):
    found = []
    if soup is None:
        # For a linked PDF job description, use the first meaningful heading/line as its title.
        lines = [clean(x) for x in html.splitlines() if clean(x)]
        title = next((x for x in lines[:20] if re.search(r"job title|position", x, re.I)), "")
        if title:
            found.append({"title": title[:180], "url": url, "summary": "PDF job description"})
        return found

    found.extend(jsonld_jobs(soup, url))

    # Idaho Fish & Game and many public agencies publish jobs as table rows.
    for row in soup.select("tr"):
        cells = [clean(c.get_text(" ", strip=True)) for c in row.select("th,td")]
        if not cells:
            continue
        link = row.find("a", href=True)
        title = clean(link.get_text(" ", strip=True)) if link else (cells[0] if len(cells) > 1 else "")
        if title and JOB_WORDS.search(title) and not NEGATIVE.search(title):
            href = urljoin(url, link["href"]) if link else url
            found.append({"title": title, "url": href, "summary": " | ".join(cells[1:])[:700]})

    # Links with job-like titles, using nearby text to capture location or short details.
    for a in soup.find_all("a", href=True):
        title = clean(a.get_text(" ", strip=True))
        if not title or len(title) < 3 or len(title) > 180:
            continue
        if not JOB_WORDS.search(title) or NEGATIVE.search(title):
            continue
        href = urljoin(url, a["href"])
        if href.startswith(("mailto:", "tel:", "javascript:")):
            continue
        parent = a.find_parent(["li", "tr", "article", "section", "div"]) or a.parent
        context = clean(parent.get_text(" ", strip=True))[:900]
        if NEGATIVE.search(context) and not re.search(r"currently hiring|open position|apply now|job title", context, re.I):
            continue
        found.append({"title": title, "url": href, "summary": context})

    # A career page can itself be a single posting (e.g. a role described in page headings).
    text = clean(soup.get_text(" ", strip=True))
    if re.search(r"currently hiring|open positions|open position|now hiring|internships? will remain open until filled", text, re.I):
        for h in soup.select("h1,h2,h3,h4"):
            title = clean(h.get_text(" ", strip=True))
            if title and title.lower() not in {"careers", "job opportunities", "open positions", "employment opportunities", "work for us"} and JOB_WORDS.search(title):
                found.append({"title": title, "url": url, "summary": clean(h.parent.get_text(" ", strip=True))[:700]})

    # De-duplicate within page while preserving order.
    unique, seen = [], set()
    for item in found:
        key = (item["title"].casefold(), urldefrag(item["url"])[0])
        if key not in seen:
            seen.add(key); unique.append(item)
    return unique


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    config = yaml.safe_load(CONFIG.read_text())
    STATE.parent.mkdir(exist_ok=True)
    prior = json.loads(STATE.read_text()) if STATE.exists() else {"items": {}}
    known = prior.get("items", {})
    discovered = {}
    failures = []

    for org in config["organizations"]:
        name = org["name"]
        urls = [org["url"], *org.get("extra_urls", [])]
        for page_url in urls:
            try:
                html, soup = fetch(page_url)
                items = page_jobs(name, page_url, html, soup)
                LOG.info("%s: %d candidate listing(s) from %s", name, len(items), page_url)
                for item in items:
                    key = stable_id(name, item["title"], item["url"])
                    discovered[key] = {"id": key, "organization": name, "title": item["title"], "url": item["url"], "source": page_url, "summary": item.get("summary", ""), "first_seen": known.get(key, {}).get("first_seen", datetime.now(timezone.utc).isoformat()), "last_seen": datetime.now(timezone.utc).isoformat()}
            except Exception as exc:
                LOG.warning("Could not check %s (%s): %s", name, page_url, exc)
                failures.append({"organization": name, "url": page_url, "error": str(exc)})

    # Preserve prior discoveries so feed entries remain stable even after pages change.
    all_items = {**known, **discovered}
    now = datetime.now(timezone.utc)
    fg = FeedGenerator()
    fg.id("https://YOUR-GITHUB-USERNAME.github.io/YOUR-REPOSITORY/feed.xml")
    fg.title("Organization Job Radar")
    fg.subtitle("Daily job and opportunity postings from selected organizations")
    fg.link(href="https://YOUR-GITHUB-USERNAME.github.io/YOUR-REPOSITORY/", rel="alternate")
    fg.language("en-us")
    fg.updated(now)

    # Publish only listings found in this run; keep the full history in JSON for deduplication/auditing.
    for item in sorted(discovered.values(), key=lambda x: x.get("first_seen", ""), reverse=True):
        fe = fg.add_entry()
        fe.id(item["id"])
        fe.title(f"{item['organization']}: {item['title']}")
        fe.link(href=item["url"])
        fe.description((item.get("summary") or "Job or opportunity listing detected on the organization's monitored page.") + f"<p><strong>Organization:</strong> {item['organization']}<br><strong>Source page:</strong> <a href='{item['source']}'>{item['source']}</a></p>")
        try: fe.published(datetime.fromisoformat(item["first_seen"].replace("Z", "+00:00")))
        except Exception: fe.published(now)

    OUTPUT.parent.mkdir(exist_ok=True)
    fg.rss_file(str(OUTPUT), pretty=True)
    STATE.write_text(json.dumps({"items": all_items, "last_checked": now.isoformat(), "failures": failures}, indent=2))
    LOG.info("Wrote %d feed entries; %d page(s) failed", len(all_items), len(failures))
    if failures:
        print("Pages with errors:", json.dumps(failures, indent=2))

if __name__ == "__main__":
    main()
