import asyncio
from datetime import UTC, datetime

import httpx
import pytest

from app.collectors.base import CollectionContext
from app.collectors.changes import MarketChangesCollector, match_change


@pytest.mark.parametrize(
    "title,body,kind",
    [
        ("Multi-currency payouts now available in France", "", "payment_or_market_access"),
        ("Lower transaction fees", "We reduced transaction fees.", "cost_or_pricing"),
        ("Meta is now an AI channel", "", "distribution"),
        ("Collect WhatsApp marketing consent at checkout", "", "distribution"),
        (
            "Managed Markets is ending DDU support",
            "Duties are now required.",
            "payment_or_market_access",
        ),
        ("Payouts page redesign", "Payouts now available in a new view.", None),
        ("A new look for admin", "Payments settings now have new colors.", None),
        ("Developer interview", "We talk about pricing. We launched a podcast.", None),
        ("New API request tracing", "Faster diagnostics for engineers.", None),
    ],
)
def test_candidate_filter_requires_concrete_topic_and_change(title, body, kind):
    result = match_change(title, body)
    assert (result[0] if result else None) == kind


def test_only_qualifying_recent_feed_items_without_followups():
    payload = b"""<rss version="2.0"><channel><title>Changes</title>
    <item><title>New look for admin</title>
    <description>Payments now available in a new view.</description>
    <link>https://changelog.shopify.com/posts/a</link>
    <pubDate>Fri, 18 Sep 2026 10:00:00 GMT</pubDate></item>
    <item><title>WhatsApp marketing now available</title>
    <description>Merchants can now send campaigns.</description>
    <link>https://changelog.shopify.com/posts/b</link>
    <pubDate>Fri, 18 Sep 2026 10:00:00 GMT</pubDate></item>
    </channel></rss>"""

    async def run():
        calls = []

        def handler(request):
            calls.append(request)
            return httpx.Response(200, content=payload)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            result = await MarketChangesCollector(client).collect(
                CollectionContext(
                    since=datetime(2026, 9, 17, tzinfo=UTC),
                    until=datetime(2026, 9, 19, tzinfo=UTC),
                    max_results=1,
                )
            )
        assert len(calls) == 1
        assert len(result.items) == 1 and result.skipped == 1
        assert result.items[0].metadata["change_kind"] == "distribution"
        assert result.items[0].metadata["matching_evidence"] == "WhatsApp marketing now available"

    asyncio.run(run())
