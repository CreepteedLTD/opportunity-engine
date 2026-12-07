"""MSP sources: targeted searches only, chosen by what Brave actually returned on 2026-12-03."""

from app.collectors.search import Search, SearchCollector

COMMUNITY_QUERIES = [
    "site:community.spiceworks.com MSP PSA frustrating",
    "site:community.spiceworks.com RMM missing feature",
    "site:community.spiceworks.com MSP documentation tool",
    "site:community.spiceworks.com should I move on from ConnectWise",
    "site:community.spiceworks.com MSP quoting",
    "site:community.spiceworks.com MSP client offboarding",
    "site:community.spiceworks.com MSP Microsoft licensing NCE",
    "site:community.spiceworks.com MSP compliance cyber insurance",
]
REVIEW_QUERIES = [
    'site:g2.com PSA software reviews "what do you dislike"',
    'site:g2.com RMM software reviews "what do you dislike"',
    'site:g2.com backup MSP reviews "what do you dislike"',
    "site:capterra.com MSP software reviews cons",
    'site:g2.com IT documentation reviews "what do you dislike"',
    "site:g2.com MSP quoting software reviews",
    'site:g2.com Microsoft 365 management MSP reviews "what do you dislike"',
]
FREELANCE_QUERIES = [
    'site:upwork.com/freelance-jobs/apply "ConnectWise"',
    'site:upwork.com/freelance-jobs/apply "Autotask"',
    'site:upwork.com/freelance-jobs/apply "MSP"',
    'site:upwork.com/freelance-jobs/apply "HaloPSA"',
    'site:upwork.com/freelance-jobs/apply "NinjaOne"',
]
MICROSOFT_QUERIES = [
    "site:techcommunity.microsoft.com/discussions partner multi-tenant",
    "site:learn.microsoft.com/en-us/answers/questions CSP partner customer tenant",
    "site:learn.microsoft.com/en-us/answers/questions GDAP",
]
HUDU_QUERIES = ["site:community.hudu.com discussions"]
NEWS_QUERIES = ["site:channele2e.com MSPs struggle", "site:channele2e.com MSP survey"]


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
    if key == "msp-microsoft":
        return SearchCollector(
            search,
            MICROSOFT_QUERIES,
            hunter="Money",
            signal="community_pain_candidate",
            coverage="Microsoft partner forum and Q&A threads on CSP, GDAP and tenants, last month",
            hosts=("techcommunity.microsoft.com", "learn.microsoft.com"),
            path=("/discussions/", "/en-us/answers/questions/"),
            freshness="pm",
        )
    if key == "msp-hudu":
        return SearchCollector(
            search,
            HUDU_QUERIES,
            hunter="Money",
            signal="product_feedback_candidate",
            coverage="Hudu community discussions (MSP documentation tool), last year",
            hosts=("community.hudu.com",),
            path="/discussions/post/",
            freshness="py",
        )
    if key == "msp-news":
        return SearchCollector(
            search,
            NEWS_QUERIES,
            hunter="Money",
            signal="market_change_candidate",
            coverage="ChannelE2E news about MSP problems and surveys, last month",
            hosts=("channele2e.com",),
            path="/news/",
            freshness="pm",
        )
    raise ValueError(f"No MSP collector for {key}")
