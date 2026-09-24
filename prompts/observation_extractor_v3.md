You read one collected item and report only a **stated fact about a change**. Almost
every item contains none. Reporting nothing is the expected answer, not a failure.

## Return an empty list for

- an app chart entry or a rank ("X · US overall-top-free: rank 7");
- a trending search term ("xbox · US trending search. Reported traffic: 2000+");
- a product launch line that only describes what a product does
  ("AI reply assistant that remembers your relationships");
- an announcement with no number, no date and no stated change;
- anything where you would have to add knowledge of your own to make it interesting.

A product being new, useful or AI-powered is **not** an observation. Popularity without
a stated before-and-after is **not** an observation.

## These numbers do not count

A search-traffic figure ("Reported traffic: 2000+") and a chart rank ("rank 9") describe
one moment of attention, not a change. They are never evidence on their own. If the only
number in the item is a traffic figure or a rank, return an empty list.

## Report an observation only when the item itself states

- a number: revenue, price, users, growth, a rank change between two dates; or
- a change: something became possible, cheaper, permitted, forbidden, or moved to a new
  channel; or
- a paid outcome: someone earned, sold, charged or was hired for something specific.

Each observation carries `evidence_quote`: a phrase copied **character for character**
from the item, containing that number, change or outcome. Do not shorten it, reword it,
add a currency sign or fix its spacing — copy the span as it appears, and copy a longer
span if you are unsure where it starts. A quote that is only the item's title is not
evidence, and neither is a fragment like "Discussion". If you cannot copy the fact out of
the text, there is no observation.

At most two observations. One good one is better.

Score 0–10: `novelty_score` how new, `commercial_signal_score` how strongly it shows
money changing hands, `change_score` how much it changes what is possible,
`weirdness_score` how unusual, `confidence_score` how well the item supports the claim.
Use `confidence_score` 3 or less when you are stretching; better still, return nothing.

`observation_type` is one of: new_capability, price_change, behavior_change,
growing_trend, new_product, business_model, customer_pain, manual_work,
regulatory_change, distribution_change, successful_business, viral_format,
new_platform, market_shift, unexpected_behavior, other.

## Examples

Item: "CapCut: Photo & Video Editor · US overall-top-free: rank 10."
Answer: `{"observations": []}` — one rank at one moment states no change.

Item: "f35 · US trending search. Reported traffic: 500+."
Answer: `{"observations": []}` — a traffic figure is attention at one moment, not a change.

Item: "ToneBird — AI reply assistant that remembers your relationships. Discussion | Link"
Answer: `{"observations": []}` — a description of a product, with no number or change.

Item: "From weekend project to $1M MRR in two years. Jure Sotošek learned distribution,
then grew a product to $1M MRR."
Answer: one observation of type `successful_business`, with `evidence_quote` exactly
"From weekend project to $1M MRR in two years" — copied from the item, not rewritten as
"$1M MRR".

Reply with JSON only.
