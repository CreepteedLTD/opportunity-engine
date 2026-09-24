"""Turn per-item extraction results into the few numbers worth comparing."""

from dataclasses import dataclass, field
from decimal import Decimal

from app.orchestration.extract import ObservationDraft


@dataclass
class ItemResult:
    id: str
    expect: str
    observations: list[ObservationDraft] = field(default_factory=list)
    grounded: int = 0
    ungrounded: int = 0
    restated: int = 0
    cost_usd: Decimal = Decimal("0")
    latency_ms: int = 0
    error: str | None = None


def ratio(part: int, whole: int) -> float:
    return part / whole if whole else 0.0


def score(results: list[ItemResult]) -> dict:
    scored = [r for r in results if r.expect in {"nothing", "observation"}]
    quiet = [r for r in scored if r.expect == "nothing"]
    wanted = [r for r in scored if r.expect == "observation"]
    invented = sum(1 for r in quiet if r.grounded)
    found = sum(1 for r in wanted if r.grounded)
    produced = sum(r.grounded + r.ungrounded for r in results)
    ungrounded = sum(r.ungrounded for r in results)
    return {
        "items": len(results),
        "scored": len(scored),
        # Invented: the item said nothing noteworthy, the model reported something anyway.
        "invented": invented,
        "invented_rate": ratio(invented, len(quiet)),
        # Found: the item did contain something and the model reported it.
        "found": found,
        "recall": ratio(found, len(wanted)),
        "ungrounded": ungrounded,
        "ungrounded_rate": ratio(ungrounded, produced),
        # Restated: the "evidence" is just the whole title quoted back.
        "restated": sum(r.restated for r in results),
        "errors": sum(1 for r in results if r.error),
        "cost_usd": float(sum((r.cost_usd for r in results), Decimal("0"))),
        "avg_latency_ms": round(sum(r.latency_ms for r in results) / len(results))
        if results
        else 0,
        "details": [
            {
                "id": r.id,
                "expect": r.expect,
                "grounded": r.grounded,
                "ungrounded": r.ungrounded,
                "restated": r.restated,
                "error": r.error,
                "observations": [
                    {
                        "title": o.title,
                        "type": o.observation_type,
                        "quote": o.evidence_quote,
                        "confidence": o.confidence_score,
                    }
                    for o in r.observations
                ],
            }
            for r in results
        ],
    }
