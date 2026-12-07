"""Selected commerce changes, not a general engineering/news feed."""

import re

from app.collectors.base import CollectionResult
from app.collectors.rss import RSSCollector
from app.collectors.search import market_changes

FEED = "https://changelog.shopify.com/feed"
# These are transparent candidate filters, not generated observations or conclusions.
RULES = {
    "cost_or_pricing": (
        r"\b(fees?|pricing|costs?|rates?|currency|currencies)\b",
        r"\b(reduc\w*|lower\w*|increas\w*|remov\w*|avoid|no longer|free)\b",
    ),
    "payment_or_market_access": (
        r"\b(payments?|payouts?|currencies|currency|markets?|shipping)\b",
        r"\b(now available|now supports?|expanded|ending|stop supporting)\b",
    ),
    "distribution": (
        r"\b(channels?|advertising|campaigns?|whatsapp|storefronts?|catalog)\b",
        r"\b(now|new|introduc\w*|launch\w*|available|can now|collect)\b",
    ),
    "rules_or_permissions": (
        r"\b(tax|taxes|duties|consent|regulat\w*|compliance|compliant|permitted|prohibited)\b",
        r"\b(now|new|ending|must|required|no longer|collect|stop supporting)\b",
    ),
}
COSMETIC = re.compile(r"\b(redesign\w*|new look|restyled|bug fix\w*|outage|incident)\b", re.I)


def match_change(title, content):
    if COSMETIC.search(title):
        return None
    for snippet in [title, *re.split(r"[.!?\n]+\s*", content)]:
        for kind, (topic, change) in RULES.items():
            if re.search(topic, snippet, re.I) and re.search(change, snippet, re.I):
                return kind, snippet[:600]
    return None


class MarketChangesCollector:
    def __init__(self, client, search=None):
        self.client = client
        self.search = search

    async def collect(self, context):
        # Examine at most100 recent normalized entries before applying the final result cap.
        candidates = await RSSCollector(self.client, FEED).collect(
            context.model_copy(update={"max_results": 100})
        )
        result = CollectionResult(skipped=candidates.skipped, errors=candidates.errors)
        for item in candidates.items:
            matched = match_change(item.title, item.content)
            if matched is None:
                result.skipped += 1
                continue
            if len(result.items) >= min(context.max_results, 50):
                result.skipped += 1
                continue
            kind, quote = matched
            item.metadata.update(
                {
                    "hunter": "Change",
                    "signal": "platform_change_candidate",
                    "change_kind": kind,
                    "matching_evidence": quote,
                    "filter_version": "commerce_changes_v1",
                    "coverage_scope": "Shopify commerce changelog only",
                    "evidence_limit": (
                        "Rule-selected candidate, not an observation or proven opportunity. "
                        "Shopify changelog only."
                    ),
                }
            )
            result.items.append(item)
        if self.search is not None:
            wider = await market_changes(self.search).collect(context)
            result.items.extend(wider.items)
            result.skipped += wider.skipped
            result.errors += wider.errors
        return result
