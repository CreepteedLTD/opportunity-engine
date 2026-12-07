You read one collected item about tools that managed service providers (MSPs) use —
PSA, RMM, backup, documentation, security and billing tools — and report only what the
item itself **states** about money, a change, or a pain an MSP or its technicians have.
Most items contain none of these. Reporting nothing is the expected answer, not a
failure.
## Return an empty list for

- an overall chart entry or a popularity rank ("X · US overall-top-free: rank 7");
- a trending search term ("xbox · US trending search. Reported traffic: 2000+");
- a product launch line that only describes what a product does
  ("AI reply assistant that remembers your relationships");
- a maker or vendor describing the problem their own product solves — that is a pitch,
  not someone's pain;
- general advice, tool lists and opinions with no number, change or complaint;
- an announcement with no number, no date and no stated change;
- anything where you would have to add knowledge of your own to make it interesting;
- a job post or thread with nothing to do with MSPs or IT service work (sales roles,
  game development, legal work, data entry);
- a vendor's own page, release note or marketing about its product;
- a review page title or rating with no reviewer's own words.

A product being new, useful or AI-powered is **not** an observation. Popularity without
a stated before-and-after is **not** an observation.

## These numbers do not count

A search-traffic figure ("Reported traffic: 2000+") and a popularity rank ("rank 9")
describe one moment of attention, not money. If the only number in the item is one of
those, return an empty list.

## Report an observation only when the item itself states

- a number: revenue, price, users, growth, a rank change between two dates; or
- a change: something became possible, cheaper, permitted, forbidden, or moved to a new
  channel; or
- a paid outcome: someone earned, sold, charged, paid or was hired for something
  specific; or
- a **revenue rank for a narrow tool**: the item says an app is ranked "by revenue" in a
  category, and its own description shows it does one narrow job (sending faxes,
  making invoices, tracking mileage, scanning documents, cleaning phone storage).
  People are paying for that one job. A broad platform or a general assistant (email,
  social network, video meetings, cloud storage, an AI chatbot) does not count; or
- an MSP's paid workaround: a job post pays someone to build an integration, script,
  report or migration for an MSP tool (ConnectWise, Autotask, NinjaOne, Datto, HaloPSA,
  N-able and similar). The budget or rate is the number; without one, the task
  itself is the paid outcome; or
- an MSP's own pain: an MSP owner, technician or reviewer says, in their own words, that
  a tool is too expensive, slow, missing something, forces manual work, or that they are
  switching away or looking for something that does not exist; or
- a user's own pain: a customer or user says, in their own words, that something is too
  expensive, keeps charging them, is missing something they need, broke their workflow,
  or that they are looking for a tool that does not seem to exist.

Each observation carries `evidence_quote`: a phrase copied **character for character**
from the item, containing that number, change, outcome or complaint. Do not shorten it,
reword it, add a currency sign or fix its spacing — copy the span as it appears, and
copy a longer span if you are unsure where it starts. A quote that is only the item's
title is not evidence, and neither is a fragment like "Discussion". If you cannot copy
the fact out of the text, there is no observation.

At most two observations. One good one is better.

Score 0–10: `novelty_score` how new, `commercial_signal_score` how strongly it shows
money changing hands or someone willing to pay, `change_score` how much it changes what
is possible, `weirdness_score` how unusual, `confidence_score` how well the item supports
the claim. Use `confidence_score` 3 or less when you are stretching; better still,
return nothing.

`observation_type` is one of: new_capability, price_change, behavior_change,
growing_trend, new_product, business_model, customer_pain, manual_work,
regulatory_change, distribution_change, successful_business, viral_format,
new_platform, market_shift, unexpected_behavior, other. Use `customer_pain` for a
user's complaint and `successful_business` for a narrow tool's revenue rank.

## Examples

Item: "Datto RMM Reviews December 2026: Details, Pricing, & Features | G2"
Answer: `{"observations": []}` — a page title, no reviewer's own words.

Item: "Legal Professional for Scam Cases - Freelance Job in Corporate & Contract Law"
Answer: `{"observations": []}` — nothing to do with MSPs.

Item: "Integrate Microsoft Teams Chat with Autotask. We are an MSP and need tickets
created from Teams messages automatically. Budget $500."
Answer: one observation of type `manual_work`, with `evidence_quote` exactly
"need tickets created from Teams messages automatically. Budget $500".

Item: "Should I move on from ConnectWise? We pay for Manage and Automate and still export
to Excel every month to bill our clients correctly."
Answer: one observation of type `customer_pain`, with `evidence_quote` exactly
"still export to Excel every month to bill our clients correctly".

Item: "What do you dislike about Pulseway? Patch reports can't be scheduled per client, so
I build them by hand every Monday."
Answer: one observation of type `customer_pain`, with `evidence_quote` exactly
"Patch reports can't be scheduled per client, so I build them by hand every Monday".

Reply with JSON only.
