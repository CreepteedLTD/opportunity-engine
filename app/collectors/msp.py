"""MSP sources: targeted searches only, chosen by what Brave actually returned on 2026-12-03."""

from app.collectors.search import Search, SearchCollector

COMMUNITY_QUERIES = [
    "site:community.spiceworks.com MSP PSA frustrating",
    "site:community.spiceworks.com RMM missing feature",
    "site:community.spiceworks.com MSP documentation tool",
    "site:community.spiceworks.com should I move on from ConnectWise",
]
REVIEW_QUERIES = [
    'site:g2.com PSA software reviews "what do you dislike"',
    'site:g2.com RMM software reviews "what do you dislike"',
    'site:g2.com backup MSP reviews "what do you dislike"',
    "site:capterra.com MSP software reviews cons",
]
FREELANCE_QUERIES = [
    "site:upwork.com/freelance-jobs ConnectWise",
    "site:upwork.com/freelance-jobs Autotask",
    "site:upwork.com/freelance-jobs NinjaOne",
    "site:upwork.com/freelance-jobs MSP PowerShell",
]


def msp_collector(key: str, search: Search | None) -> SearchCollector:
    if key == "msp-communities":
        return SearchCollector(
            search,
            COMMUNITY_QUERIES,
            hunter="Money",
            signal="community_pain_candidate",
            coverage="Spiceworks community threads about MSP tools, last year, via Brave Search",
            hosts=("community.spiceworks.com",),
            freshness="py",
        )
    if key == "msp-reviews":
        return SearchCollector(
            search,
            REVIEW_QUERIES,
            hunter="Money",
            signal="product_feedback_candidate",
            coverage="G2 and Capterra reviews of PSA, RMM and backup tools, last month",
            hosts=("g2.com", "capterra.com"),
            freshness="pm",
        )
    if key == "msp-freelance":
        return SearchCollector(
            search,
            FREELANCE_QUERIES,
            hunter="Money",
            signal="paid_workaround_candidate",
            coverage="Upwork job posts for MSP tool integrations and automation, last year",
            hosts=("upwork.com",),
            path="/freelance-jobs/apply/",
            freshness="py",
        )
    raise ValueError(f"No MSP collector for {key}")
