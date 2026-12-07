"""Pure helpers for scripts/reddit_browser.py: what to keep from old.reddit pages."""

from datetime import UTC, datetime, timedelta

BLOCK_MARKERS = ("whoa there", "you've been blocked", "you have been blocked", "captcha")
MAX_CONTENT = 20_000


def fresh_posts(rows: list[dict], now: datetime, seen: set[str], max_age_days: int = 7):
    kept, taken = [], set(seen)
    for row in rows:
        published = datetime.fromtimestamp(row["timestamp"] / 1000, tz=UTC)
        if (
            row["fullname"] in taken
            or row.get("stickied")
            or row.get("promoted")
            or now - published > timedelta(days=max_age_days)
        ):
            continue
        taken.add(row["fullname"])
        kept.append(row)
    return kept


def import_item(row: dict, body: str, comments: list[str]) -> dict:
    path = row["permalink"].split("reddit.com", 1)[-1]
    content = body.strip()
    if comments:
        content += "\n\nTop comments:\n" + "\n".join(f"- {c.strip()}" for c in comments)
    return {
        "url": f"https://www.reddit.com{path}",
        "title": row["title"],
        "content": content[:MAX_CONTENT],
        "author": row.get("author"),
        "published_at": datetime.fromtimestamp(row["timestamp"] / 1000, tz=UTC).isoformat(),
        "subreddit": row.get("subreddit"),
        "comments": row.get("comments"),
        "score": row.get("score"),
    }


def looks_blocked(status: int, title: str, text: str, *, rows: int) -> bool:
    if status in (403, 429):
        return True
    if rows:
        return False
    page = f"{title}\n{text[:3000]}".lower()
    return any(marker in page for marker in BLOCK_MARKERS)
