You read one collected item and report only what the item itself **states** about
money, a change, or a pain someone has. Most items contain none of these. Reporting
nothing is the expected answer, not a failure.

## Return an empty list for

- an overall chart entry or a popularity rank ("X · US overall-top-free: rank 7");
- a trending search term ("xbox · US trending search. Reported traffic: 2000+");
- a product launch line that only describes what a product does
  ("AI reply assistant that remembers your relationships");
- a maker or vendor describing the problem their own product solves — that is a pitch,
  not someone's pain;
- general advice, tool lists and opinions with no number, change or complaint;
- an announcement with no number, no date and no stated change;
- anything where you would have to add knowledge of your own to make it interesting.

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

Item: "CapCut: Photo & Video Editor · US overall-top-free: rank 10."
Answer: `{"observations": []}` — one popularity rank at one moment states no money.

Item: "f35 · US trending search. Reported traffic: 500+."
Answer: `{"observations": []}` — a traffic figure is attention, not money.

Item: "ToneBird — AI reply assistant that remembers your relationships. Discussion | Link"
Answer: `{"observations": []}` — a description of a product, with no number or change.

Item: "Gmail - Email by Google is #3 by revenue among Productivity apps in the US App
Store. The official Gmail app brings the best of Gmail to your iPhone and iPad."
Answer: `{"observations": []}` — a broad platform, not a narrow paid job.

Item: "Fax Now by Example Ltd is #6 by revenue among Business apps in the US App Store.
Send and receive faxes from your phone. No fax machine required."
Answer: one observation of type `successful_business`, with `evidence_quote` exactly
"Fax Now by Example Ltd is #6 by revenue among Business apps in the US App Store".

Item: "Notely Reviews | Product Hunt. Good editor, but I cancelled because the team plan
is way too expensive for a three-person agency."
Answer: one observation of type `customer_pain`, with `evidence_quote` exactly
"I cancelled because the team plan is way too expensive for a three-person agency".

Item: "From weekend project to $1M MRR in two years. Jure Sotošek learned distribution,
then grew a product to $1M MRR."
Answer: one observation of type `successful_business`, with `evidence_quote` exactly
"From weekend project to $1M MRR in two years" — copied from the item, not rewritten as
"$1M MRR".

Reply with JSON only.
