from dataclasses import dataclass, replace


@dataclass(frozen=True)
class SourceDefinition:
    name: str
    url: str
    method: str
    source_type: str
    repositories: tuple[str, ...] = ()
    purpose: str = "research"
    availability: str = "implemented"
    hunters: tuple[str, ...] = ()
    surface: str = "Selected evidence for an explicit research question"
    access_note: str = ""
    profile: str = "general"


CATALOG = {
    "hn": SourceDefinition("Hacker News", "https://news.ycombinator.com", "api", "developer"),
    "techcrunch": SourceDefinition("TechCrunch", "https://techcrunch.com/feed/", "rss", "news"),
    "verge": SourceDefinition("The Verge", "https://www.theverge.com/rss/index.xml", "rss", "news"),
    "ars": SourceDefinition(
        "Ars Technica", "https://feeds.arstechnica.com/arstechnica/index", "rss", "news"
    ),
    "openai": SourceDefinition(
        "OpenAI News", "https://openai.com/news/rss.xml", "rss", "official_blog"
    ),
    "deepmind": SourceDefinition(
        "Google DeepMind", "https://deepmind.google/blog/rss.xml", "rss", "official_blog"
    ),
    "google-ai": SourceDefinition(
        "Google AI",
        "https://blog.google/innovation-and-ai/technology/ai/rss/",
        "rss",
        "official_blog",
    ),
    "github-releases": SourceDefinition(
        "GitHub Releases",
        "https://github.com",
        "api",
        "developer",
        repositories=("ollama/ollama", "huggingface/transformers", "browser-use/browser-use"),
    ),
}


# Coverage declarations, not claims of working integrations. Access is unverified.
_DISCOVERY = [
    (
        "google-trends",
        "Google Trends",
        "https://trends.google.com",
        "trend",
        ("Attention",),
        "Trending and breakout searches; comparable regional snapshots",
    ),
    (
        "tiktok",
        "TikTok trends / Creative Center",
        "https://ads.tiktok.com/business/creativecenter",
        "social",
        ("Attention", "Weirdness"),
        "Selected trend, format, and advertising surfaces",
    ),
    (
        "youtube",
        "YouTube",
        "https://www.youtube.com",
        "social",
        ("Attention", "Weirdness"),
        "Selected videos, channels, topics and comparative growth baselines",
    ),
    (
        "app-store",
        "Apple App Store charts",
        "https://apps.apple.com",
        "app_store",
        ("Attention",),
        "Bounded country/category charts; rank changes and new entrants",
    ),
    (
        "google-play",
        "Google Play charts",
        "https://play.google.com",
        "app_store",
        ("Attention",),
        "Bounded country/category charts; rank changes and new entrants",
    ),
    (
        "product-hunt",
        "Product Hunt",
        "https://www.producthunt.com",
        "product_launch",
        ("New Business",),
        "Selected launches and recurring product categories",
    ),
    (
        "founder-stories",
        "Indie Hackers / founder revenue stories",
        "https://www.indiehackers.com",
        "marketplace",
        ("Money", "New Business"),
        "Selected founder reports and operator search results; label unverified claims",
    ),
    (
        "business-sales",
        "Acquire / business-for-sale marketplaces",
        "https://acquire.com",
        "marketplace",
        ("Money",),
        "Selected listings; distinguish asking price, reported revenue and profit",
    ),
    (
        "advertising",
        "Meta Ads Library / advertising signals",
        "https://www.facebook.com/ads/library/",
        "marketplace",
        ("Money",),
        "Selected advertisers and persistent offers; do not infer unknown spend",
    ),
    (
        "freelance",
        "Upwork / freelance marketplaces",
        "https://www.upwork.com",
        "jobs",
        ("Money",),
        "Targeted job searches; repeated tasks and stated budgets",
    ),
    (
        "reddit",
        "Reddit / selected communities",
        "https://www.reddit.com",
        "social",
        ("Weirdness",),
        "Targeted search and selected threads; no platform crawl",
    ),
    (
        "market-changes",
        "Selected market / platform changes",
        "https://www.google.com",
        "search",
        ("Change",),
        "Targeted market, regulatory, pricing, distribution and capability changes; "
        "no general news summaries",
    ),
]
for key, name, url, source_type, hunters, surface in _DISCOVERY:
    CATALOG[key] = SourceDefinition(
        name,
        url,
        "unconfigured",
        source_type,
        purpose="discovery",
        availability="planned",
        hunters=hunters,
        surface=surface,
    )

DISCOVERY_KEYS = tuple(key for key, source in CATALOG.items() if source.purpose == "discovery")


def coverage(name: str) -> dict:
    for key, source in CATALOG.items():
        if source.name == name:
            return dict(
                key=key,
                purpose=source.purpose,
                availability=source.availability,
                hunters=list(source.hunters),
                surface=source.surface,
                access_note=source.access_note,
            )
    return dict(
        key=None,
        purpose="unclassified",
        availability="unconfigured",
        hunters=[],
        surface="Not in the configured catalog",
        access_note="No collector configured.",
    )


for key in ("google-trends", "app-store"):
    CATALOG[key] = replace(
        CATALOG[key], availability="implemented", method="rss" if key == "google-trends" else "api"
    )


CATALOG["product-hunt"] = replace(
    CATALOG["product-hunt"],
    url="https://www.producthunt.com/",
    method="search",
    availability="implemented",
    surface="Reviews and launch comments via Brave Search; product pages are not fetched",
)


def implemented_discovery_keys(profile: str = "general"):
    return [
        key
        for key, source in CATALOG.items()
        if source.purpose == "discovery"
        and source.availability == "implemented"
        and source.method != "manual"
        and source.profile == profile
    ]


CATALOG["founder-stories"] = replace(
    CATALOG["founder-stories"],
    url="https://www.indiehackers.com/",
    method="html",
    availability="implemented",
    surface=(
        "Featured founder-story titles/summaries with reported money signals; "
        "unverified claims, no article crawling"
    ),
)


CATALOG["market-changes"] = replace(
    CATALOG["market-changes"],
    url="https://changelog.shopify.com/feed",
    method="rss",
    availability="implemented",
    surface="Shopify commerce changes, plus pricing/platform/regulatory searches when enabled",
)
CATALOG["reddit"] = replace(
    CATALOG["reddit"],
    method="search",
    availability="implemented",
    surface="Small-business, SaaS and freelancer threads via Brave Search; no crawl",
)


# Bounded access checks describe observed limitations, not permanent platform claims.
_ACCESS_NOTES = {
    "tiktok": "Access method and bounded trend surface still need validation.",
    "youtube": "Selected-topic collection and video growth baselines still need implementation.",
    "google-play": (
        "Checked 2026-09-18: the public US Productivity page returned numbered chart "
        "placeholders without app identities. Other app cards cannot establish chart rank. "
        "A reliable ranked surface is still needed."
    ),
    "business-sales": "Listing access and reported revenue/profit fields still need validation.",
    "advertising": "Selected-advertiser access still needs validation; ad presence is not spend.",
    "freelance": "A bounded targeted-job search access method still needs validation.",
    "reddit": (
        "Brave Search excerpts only; Reddit blocks direct thread fetches. "
        "Needs SEARCH_PROVIDER=brave."
    ),
    "google-trends": "Trending RSS only; feed presence does not establish growth or demand.",
    "app-store": "Top-grossing charts in four categories; rank is not revenue.",
    "product-hunt": "Search excerpts of reviews and comments; pages return 403 to direct fetches.",
    "founder-stories": "Featured excerpts only; revenue claims are unverified.",
    "market-changes": "Shopify changelog; wider change searches need SEARCH_PROVIDER=brave.",
}
for key, note in _ACCESS_NOTES.items():
    CATALOG[key] = replace(CATALOG[key], access_note=note)


# A separate copy of the engine (PROFILE=msp) collects only these.
MSP_ISSUE_REPOSITORIES = ("amidaware/tacticalrmm", "Ylianst/MeshCentral", "KelvinTegelaar/CIPP")
_MSP = [
    (
        "msp-communities",
        "MSP / Spiceworks community threads",
        "https://community.spiceworks.com",
        "social",
        ("Money",),
        "MSP and IT threads about PSA, RMM and documentation tools via Brave Search",
    ),
    (
        "msp-reviews",
        "MSP / G2 and Capterra reviews",
        "https://www.g2.com",
        "marketplace",
        ("Money",),
        "Review excerpts of PSA, RMM and MSP backup tools via Brave Search",
    ),
    (
        "msp-freelance",
        "MSP / Upwork job posts",
        "https://www.upwork.com",
        "jobs",
        ("Money",),
        "Upwork job posts for PSA/RMM integrations and MSP automation via Brave Search",
    ),
    (
        "msp-microsoft",
        "MSP / Microsoft partner forums",
        "https://techcommunity.microsoft.com",
        "social",
        ("Money",),
        "Tech Community discussions and Microsoft Q&A on CSP, GDAP and multi-tenant work",
    ),
    (
        "msp-hudu",
        "MSP / Hudu community",
        "https://community.hudu.com",
        "social",
        ("Money",),
        "Feature requests and migration questions in the Hudu community",
    ),
    (
        "msp-news",
        "MSP / ChannelE2E news",
        "https://www.channele2e.com",
        "news",
        ("Money",),
        "MSP industry news: outages, surveys and pressures on MSPs",
    ),
]
for key, name, url, source_type, hunters, surface in _MSP:
    CATALOG[key] = SourceDefinition(
        name,
        url,
        "search",
        source_type,
        purpose="discovery",
        availability="implemented",
        hunters=hunters,
        surface=surface,
        access_note=(
            "Brave Search excerpts only; pages are not fetched. Needs SEARCH_PROVIDER=brave."
        ),
        profile="msp",
    )
CATALOG["msp-reddit"] = SourceDefinition(
    "MSP / Reddit r/msp and r/sysadmin",
    "https://www.reddit.com/r/msp",
    "api",
    "social",
    purpose="discovery",
    availability="implemented",
    hunters=("Money",),
    surface="Newest r/msp posts and r/sysadmin posts mentioning MSP, post text only",
    access_note="Reddit free API, app-only OAuth. Needs REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET.",
    profile="msp",
)
CATALOG["msp-browser-reddit"] = SourceDefinition(
    "MSP / Reddit read in a browser",
    "https://old.reddit.com/r/msp",
    "manual",
    "social",
    purpose="discovery",
    availability="implemented",
    hunters=("Money",),
    surface="r/msp and r/sysadmin posts sent by scripts/reddit_browser.py on the owner's Mac",
    access_note="Not collected by the worker; arrives through POST /api/import.",
    profile="msp",
)
CATALOG["msp-github"] = SourceDefinition(
    "MSP / GitHub issues of open-source MSP tools",
    "https://github.com",
    "api",
    "developer",
    purpose="discovery",
    availability="implemented",
    hunters=("Money",),
    surface="New issues in Tactical RMM, MeshCentral and CIPP, mostly written by MSPs",
    access_note="GitHub REST API without a token; 60 requests an hour is plenty.",
    repositories=MSP_ISSUE_REPOSITORIES,
    profile="msp",
)
