"""Standalone composition entry point matching the challenge's compose contract."""
from datetime import datetime, timezone
from app.composer import compose as _compose


def compose(category: dict, merchant: dict, trigger: dict, customer: dict | None = None) -> dict:
    result = _compose(category, merchant, trigger, customer, now=datetime.now(timezone.utc).isoformat())
    # Keep the public function aligned with challenge-brief.md §7.1.
    return {key: result[key] for key in ("body", "cta", "send_as", "suppression_key", "rationale")}
