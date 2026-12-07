from datetime import UTC, datetime, timedelta

from app.collectors.reddit_pages import fresh_posts, import_item, looks_blocked

NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)


def row(fullname="t3_a1", hours_ago=2, **extra):
    return {
        "fullname": fullname,
        "permalink": f"/r/msp/comments/{fullname[3:]}/slug/",
        "timestamp": (NOW - timedelta(hours=hours_ago)).timestamp() * 1000,
        "title": "Pax8 billing reconciliation is killing us",
        "comments": 7,
        "score": 12,
        "author": "someone",
        "subreddit": "msp",
        "stickied": False,
        "promoted": False,
        **extra,
    }


def test_fresh_posts_drops_seen_old_stickied_and_ads():
    rows = [
        row("t3_new"),
        row("t3_seen"),
        row("t3_old", hours_ago=24 * 8),
        row("t3_pin", stickied=True),
        row("t3_ad", promoted=True),
        row("t3_new"),
    ]
    assert [r["fullname"] for r in fresh_posts(rows, NOW, seen={"t3_seen"})] == ["t3_new"]


def test_import_item_carries_post_and_top_comments():
    item = import_item(
        row(), "We reconcile by hand.", ["Same here, 3 hours a month.", "We built a script."]
    )
    assert item["url"] == "https://www.reddit.com/r/msp/comments/a1/slug/"
    assert item["title"] == "Pax8 billing reconciliation is killing us"
    assert item["content"].startswith("We reconcile by hand.")
    assert "Top comments:\n- Same here, 3 hours a month.\n- We built a script." in item["content"]
    assert item["published_at"] == (NOW - timedelta(hours=2)).isoformat()
    assert item["subreddit"] == "msp" and item["comments"] == 7 and item["score"] == 12


def test_import_item_accepts_full_permalinks_and_caps_length():
    item = import_item(
        row(permalink="https://old.reddit.com/r/sysadmin/comments/b2/x/"), "x" * 30_000, []
    )
    assert item["url"] == "https://www.reddit.com/r/sysadmin/comments/b2/x/"
    assert len(item["content"]) == 20_000


def test_looks_blocked():
    assert looks_blocked(429, "reddit", "", rows=0)
    assert looks_blocked(403, "reddit", "", rows=0)
    assert looks_blocked(200, "Blocked", "whoa there, pardner!", rows=0)
    assert looks_blocked(200, "reddit.com", "Please complete the CAPTCHA to continue", rows=0)
    assert not looks_blocked(200, "MSP", "a post about captcha in our portal", rows=25)
    assert not looks_blocked(200, "MSP", "", rows=0)
