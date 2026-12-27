from __future__ import annotations
import hashlib
from .composer import compose
from .llm import refine_message

KIND_PRIORITY = {
    "supply_alert": 100, "regulation_change": 95, "active_planning_intent": 92,
    "chronic_refill_due": 88, "recall_due": 85, "trial_followup": 80,
    "wedding_package_followup": 78, "review_theme_emerged": 75,
    "perf_dip": 72, "seasonal_perf_dip": 68, "renewal_due": 65,
    "research_digest": 62, "ipl_match_today": 60, "competitor_opened": 58,
    "gbp_unverified": 55, "winback_eligible": 52, "customer_lapsed_hard": 50,
    "milestone_reached": 48, "perf_spike": 45, "category_seasonal": 42,
    "festival_upcoming": 40, "cde_opportunity": 38, "curious_ask_due": 30,
    "dormant_with_vera": 20,
}


def _stable_conversation_id(merchant_id: str, customer_id: str | None, trigger_id: str) -> str:
    raw = f"{merchant_id}|{customer_id or ''}|{trigger_id}"
    return "conv_" + hashlib.sha256(raw.encode()).hexdigest()[:18]


def _scoped_suppression_key(base: str, merchant_id: str, customer_id: str | None) -> str:
    # Dataset keys can be category-wide; scope them to the actual recipient so
    # one merchant's send does not suppress another merchant's opportunity.
    return f"{base}|{merchant_id}|{customer_id or 'merchant'}"


def build_actions(store, trigger_ids: list[str], now: str | None, max_actions: int = 20) -> list[dict]:
    candidates = []
    for tid in dict.fromkeys(trigger_ids or []):
        trigger = store.get("trigger", tid)
        if not trigger:
            continue
        merchant_id = trigger.get("merchant_id") or (trigger.get("payload") or {}).get("merchant_id")
        if not merchant_id:
            continue
        merchant = store.get("merchant", merchant_id)
        if not merchant:
            continue
        category_slug = merchant.get("category_slug") or (trigger.get("payload") or {}).get("category")
        category = store.get("category", category_slug) if category_slug else None
        if not category:
            continue
        customer_id = trigger.get("customer_id") or (trigger.get("payload") or {}).get("customer_id")
        customer = store.get("customer", customer_id) if customer_id else None
        if trigger.get("scope") == "customer" and not customer:
            continue
        if customer and customer.get("merchant_id") != merchant_id:
            continue
        if store.is_recipient_suppressed(merchant_id, customer_id):
            continue
        base_key = trigger.get("suppression_key") or f"{merchant_id}:{tid}"
        suppression_key = _scoped_suppression_key(base_key, merchant_id, customer_id)
        trigger_for_compose = dict(trigger)
        trigger_for_compose["suppression_key"] = suppression_key
        if store.already_sent(suppression_key):
            continue
        result = compose(category, merchant, trigger_for_compose, customer, now=now)
        if not result.get("send"):
            continue
        # A stable ID makes retries idempotent at the conversation layer.
        conv_id = _stable_conversation_id(merchant_id, customer_id, tid)
        body = refine_message(result["body"], category, merchant, trigger)
        result["body"] = body
        result.update({"conversation_id": conv_id, "merchant_id": merchant_id,
                       "customer_id": customer_id, "trigger_id": tid})
        score = KIND_PRIORITY.get(trigger.get("kind", ""), 0) + int(trigger.get("urgency") or 0) * 2
        candidates.append((score, tid, result))

    # Highest-value candidates first, stable tie-break by trigger id.
    candidates.sort(key=lambda item: (-item[0], item[1]))
    actions = []
    used_pairs = set()
    for _, _, action in candidates:
        pair = (action["merchant_id"], action.get("customer_id"))
        if pair in used_pairs:
            continue
        used_pairs.add(pair)
        action.pop("send", None)
        actions.append(action)
        if len(actions) >= min(max_actions, 20):
            break
    return actions
