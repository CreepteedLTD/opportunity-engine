"""Read new r/msp and r/sysadmin posts in a browser and send them to the MSP engine.

Runs on the Mac, not in Docker:
    uv sync --group browser   (uses the installed Google Chrome)
    .venv/bin/python scripts/reddit_browser.py --dry-run
Stops on a CAPTCHA, block page, 403 or 429; it never tries to get past one.
"""

import argparse
import json
import logging
import random
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

from app.collectors.reddit_pages import fresh_posts, import_item, looks_blocked

FEEDS = (
    "https://old.reddit.com/r/msp/new/",
    "https://old.reddit.com/r/sysadmin/search?q=MSP&restrict_sr=on&sort=new&t=week",
)
HOME = Path.home()
CONTENT = "#siteTable .thing, .search-result, .search-result-listing, #noresults"
LISTING_JS = """() => {
  const num = s => Number(String(s || '').replace(/[^0-9-]/g, '')) || 0;
  const things = [...document.querySelectorAll('#siteTable > .thing.link')].map(t => ({
    fullname: t.dataset.fullname,
    permalink: t.dataset.permalink,
    timestamp: Number(t.dataset.timestamp),
    title: (t.querySelector('a.title')?.textContent || '').trim(),
    comments: num(t.dataset.commentsCount),
    score: num(t.dataset.score),
    author: t.dataset.author || null,
    subreddit: t.dataset.subreddit || null,
    stickied: t.classList.contains('stickied'),
    promoted: t.classList.contains('promoted') || t.dataset.promoted === 'true',
  }));
  const results = [...document.querySelectorAll('.search-result-link')].map(r => ({
    fullname: r.dataset.fullname,
    permalink: r.querySelector('a.search-title')?.getAttribute('href') || '',
    timestamp: Date.parse(r.querySelector('time')?.getAttribute('datetime') || ''),
    title: (r.querySelector('a.search-title')?.textContent || '').trim(),
    comments: num(r.querySelector('a.search-comments')?.textContent),
    score: num(r.querySelector('.search-score')?.textContent),
    author: r.querySelector('.search-author a')?.textContent || null,
    subreddit: (r.querySelector('a.search-subreddit-link')?.textContent || '').replace(/^r\\//, '')
      || null,
    stickied: false,
    promoted: false,
  }));
  const next = document.querySelector('.next-button a, .nextprev a[rel~="next"]');
  return {rows: [...things, ...results].filter(r => r.fullname && r.permalink && r.timestamp),
          next: next ? next.href : null};
}"""
POST_JS = """() => {
  const post = document.querySelector('#siteTable .thing.link');
  const body = post?.querySelector('.usertext-body .md')?.innerText || '';
  const comments = [...document.querySelectorAll(
      '.commentarea > .sitetable > .thing.comment:not(.deleted)')]
    .map(c => c.querySelector(':scope > .entry .usertext-body .md')?.innerText?.trim())
    .filter(Boolean).slice(0, 10);
  return {found: Boolean(post), body, comments};
}"""


class Blocked(Exception):
    pass


class PageLimit(Exception):
    pass


class LoggedOut(Exception):
    pass


class Browser:
    def __init__(self, page, max_pages, debug_dir=None):
        self.page = page
        self.left = max_pages
        self.debug_dir = debug_dir

    def open(self, url, script):
        if self.left <= 0:
            raise PageLimit
        self.left -= 1
        time.sleep(random.uniform(5, 10))
        response = self.page.goto(url, wait_until="domcontentloaded", timeout=45_000)
        if "/login" in self.page.url:
            try:
                self.page.wait_for_url(lambda u: "/login" not in u, timeout=15_000)
                self.page.wait_for_load_state("domcontentloaded")
            except PlaywrightTimeout:
                pass
        if "/login" in self.page.url:
            if self.debug_dir:
                self.save_debug(url)
            raise LoggedOut
        try:
            self.page.wait_for_selector(CONTENT, timeout=15_000)
        except PlaywrightTimeout:
            pass
        data = self.page.evaluate(script)
        rows = len(data.get("rows", [])) or int(bool(data.get("found")))
        text = self.page.evaluate("() => document.body ? document.body.innerText : ''")
        if looks_blocked(response.status if response else 0, self.page.title(), text, rows=rows):
            raise Blocked(f"{response.status if response else '?'} on {url}")
        if not rows and self.debug_dir:
            self.save_debug(url)
        return data

    def save_debug(self, url):
        self.debug_dir.mkdir(parents=True, exist_ok=True)
        name = f"{datetime.now(UTC):%Y%m%d-%H%M%S}-{len(list(self.debug_dir.iterdir()))}"
        self.page.screenshot(path=self.debug_dir / f"{name}.png", full_page=False)
        (self.debug_dir / f"{name}.html").write_text(self.page.content())
        logging.warning("nothing found on %s (now at %s); saved %s", url, self.page.url, name)


def load_seen(path: Path) -> list[str]:
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, ValueError):
        return []


def send(api: str, items: list[dict]) -> None:
    for start in range(0, len(items), 25):
        response = httpx.post(
            f"{api}/api/import",
            json={"source": "msp-browser-reddit", "items": items[start : start + 25]},
            headers={"X-Requested-With": "OpportunityEngine"},
            timeout=30,
        )
        response.raise_for_status()
        logging.info("sent %s", response.json())


def collect(browser: Browser, seen: set[str], pages_per_feed: int):
    now = datetime.now(UTC)
    for feed in FEEDS:
        url, rows = feed, []
        for _ in range(pages_per_feed):
            listing = browser.open(url, LISTING_JS)
            rows += listing["rows"]
            if not listing["next"]:
                break
            url = listing["next"]
        posts = fresh_posts(rows, now, seen)
        logging.info("%s: %d listed, %d new", feed, len(rows), len(posts))
        items, names = [], []
        for row in posts:
            permalink = row["permalink"]
            if permalink.startswith("/"):
                permalink = f"https://old.reddit.com{permalink}"
            try:
                detail = browser.open(permalink, POST_JS)
            except PageLimit:
                yield items, names
                raise
            items.append(import_item(row, detail["body"], detail["comments"]))
            names.append(row["fullname"])
        yield items, names


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--login", action="store_true", help="open Reddit to sign in by hand, then exit"
    )
    parser.add_argument("--dry-run", action="store_true", help="print items, send nothing")
    parser.add_argument("--headless", action="store_true", help="hide the browser window")
    parser.add_argument("--max-pages", type=int, default=60, help="page loads per run")
    parser.add_argument("--pages-per-feed", type=int, default=2)
    parser.add_argument("--api", default="http://localhost:8002")
    parser.add_argument("--timezone", default="Europe/Madrid", help="browser timezone ID")
    parser.add_argument("--profile-dir", type=Path, default=HOME / ".opportunity-reddit-profile")
    parser.add_argument(
        "--debug-dir",
        type=Path,
        default=HOME / ".opportunity-reddit-debug",
        help="where to save a screenshot of pages with no posts",
    )
    parser.add_argument("--state", type=Path, default=HOME / ".opportunity-reddit-seen.json")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    seen_list = load_seen(args.state)
    seen = set(seen_list)
    code = 0
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            str(args.profile_dir),
            channel="chrome",
            headless=args.headless,
            args=["--disable-blink-features=AutomationControlled"],
            ignore_default_args=["--enable-automation"],
            viewport={"width": 1366, "height": 768},
            locale="en-US",
            timezone_id=args.timezone,
        )
        context.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
        """)
        if args.login:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto("https://old.reddit.com/login/")
            print("Sign in to Reddit in that Chrome window, then quit it with Cmd+Q.")
            context.wait_for_event("close", timeout=0)
            return 0
        browser = Browser(
            context.pages[0] if context.pages else context.new_page(),
            args.max_pages,
            args.debug_dir,
        )
        try:
            for items, names in collect(browser, seen, args.pages_per_feed):
                if args.dry_run:
                    for item in items:
                        print(json.dumps(item, ensure_ascii=False)[:400])
                elif items:
                    send(args.api, items)
                seen.update(names)
                seen_list += names
        except PageLimit:
            logging.info("page limit reached")
        except LoggedOut:
            logging.error("Reddit wants a login; run with --login once, then try again")
            code = 3
        except Blocked as exc:
            logging.error("Reddit blocked the browser (%s); stopping this run", exc)
            code = 2
        except httpx.HTTPError as exc:
            logging.error("engine did not accept the items: %s", exc)
            code = 1
        finally:
            context.close()
    if not args.dry_run:
        args.state.write_text(json.dumps(seen_list[-5000:]))
    return code


if __name__ == "__main__":
    sys.exit(main())
