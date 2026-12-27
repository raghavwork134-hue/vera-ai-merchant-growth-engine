from __future__ import annotations
from datetime import datetime, timezone
import re
from typing import Any

ACTION_KINDS = {
    "perf_dip", "renewal_due", "festival_upcoming", "winback_eligible", "ipl_match_today",
    "review_theme_emerged", "milestone_reached", "active_planning_intent", "seasonal_perf_dip",
    "customer_lapsed_hard", "customer_lapsed_soft", "appointment_tomorrow", "trial_followup", "supply_alert", "chronic_refill_due",
    "category_seasonal", "gbp_unverified", "competitor_opened", "perf_spike", "dormant_with_vera",
    "recall_due", "wedding_package_followup", "research_digest", "regulation_change", "cde_opportunity",
    "curious_ask_due"
}

CUSTOMER_SCOPE_BY_KIND = {
    "recall_due": {"recall_reminders", "appointment_reminders"},
    "wedding_package_followup": {"bridal_package_followup", "appointment_reminders"},
    "customer_lapsed_hard": {"winback_offers"},
    "customer_lapsed_soft": {"recall_reminders", "appointment_reminders", "winback_offers", "promotional_offers"},
    "appointment_tomorrow": {"appointment_reminders"},
    "trial_followup": {"kids_program_updates", "appointment_reminders"},
    "chronic_refill_due": {"refill_reminders"},
}

CATEGORY_OPENERS = {
    "dentists": "Clinical note",
    "salons": "Quick salon opportunity",
    "restaurants": "Quick operations note",
    "gyms": "Quick member-growth note",
    "pharmacies": "Pharmacy operations note",
}


def _fmt_pct(value: Any) -> str:
    try:
        return f"{abs(float(value))*100:.0f}%"
    except (TypeError, ValueError):
        return str(value)


def _active_offer(merchant: dict) -> dict | None:
    offers = merchant.get("offers") or []
    return next((o for o in offers if str(o.get("status", "")).lower() == "active"), None)


def _find_digest(category: dict, item_id: str | None) -> dict | None:
    if not item_id:
        return None
    for item in category.get("digest") or []:
        if item.get("id") == item_id:
            return item
    return None


def _name(merchant: dict) -> str:
    ident = merchant.get("identity") or {}
    return ident.get("owner_first_name") or ident.get("name") or "there"


def _merchant_label(merchant: dict) -> str:
    return (merchant.get("identity") or {}).get("name") or "your business"


def _customer_name(customer: dict) -> str:
    return (customer.get("identity") or {}).get("name") or "there"


def _customer_consent_ok(customer: dict, trigger: dict) -> bool:
    consent = customer.get("consent") or {}
    scopes = set(consent.get("scope") or [])
    required = CUSTOMER_SCOPE_BY_KIND.get(trigger.get("kind"), set())
    opted_in = bool(consent.get("opted_in_at")) and bool(scopes)
    preferences = customer.get("preferences") or {}
    if preferences.get("reminder_opt_in") is False:
        return False
    channel = preferences.get("channel")
    if not channel or channel == "none_recorded":
        return False
    if not opted_in:
        return False
    # Require an exact purpose-compatible consent scope for known customer triggers.
    return bool(scopes.intersection(required)) if required else False


def _trigger_not_expired(trigger: dict, now: str | None) -> bool:
    expires = trigger.get("expires_at")
    if not expires or not now:
        return True
    try:
        e = datetime.fromisoformat(expires.replace("Z", "+00:00"))
        n = datetime.fromisoformat(now.replace("Z", "+00:00"))
        if e.tzinfo is None: e = e.replace(tzinfo=timezone.utc)
        if n.tzinfo is None: n = n.replace(tzinfo=timezone.utc)
        return n <= e
    except ValueError:
        return True


def compose(category: dict, merchant: dict, trigger: dict, customer: dict | None = None, now: str | None = None) -> dict:
    """Deterministic message composer using only supplied context facts."""
    kind = str(trigger.get("kind", "unknown"))
    payload = trigger.get("payload") or {}
    if payload.get("placeholder") is True:
        # A lapsed-customer reminder can still be grounded in the separately
        # supplied customer history; a scheduled curiosity question needs no
        # fabricated metric. All other placeholder triggers are suppressed.
        history_backed_lapse = (trigger.get("kind") == "customer_lapsed_soft" and customer
                                and ((customer.get("relationship") or {}).get("last_visit")
                                     or customer.get("state") in {"lapsed_soft", "lapsed_hard", "churned"}))
        safe_curiosity = trigger.get("kind") == "curious_ask_due"
        if not (history_backed_lapse or safe_curiosity):
            return _no_action("Trigger payload is explicitly marked as placeholder; suppressing rather than inventing missing details.",
                              trigger.get("suppression_key") or f"{merchant.get('merchant_id', 'unknown')}:{trigger.get('id', 'unknown')}",
                              "merchant_on_behalf" if customer else "vera")
    merchant_id = merchant.get("merchant_id") or trigger.get("merchant_id") or "unknown"
    customer_id = customer.get("customer_id") if customer else None
    send_as = "merchant_on_behalf" if customer else "vera"
    suppression_key = trigger.get("suppression_key") or f"{merchant_id}:{customer_id or 'merchant'}:{kind}:{trigger.get('id','unknown')}"
    if kind not in ACTION_KINDS:
        return _no_action("Unsupported trigger kind; no safe composition rule is defined.", suppression_key, send_as)
    if not _trigger_not_expired(trigger, now):
        return _no_action("Trigger has expired relative to the supplied simulation time.", suppression_key, send_as)
    if customer and not _customer_consent_ok(customer, trigger):
        return _no_action("Customer outreach suppressed because recorded consent does not cover this message purpose.", suppression_key, send_as)
    if trigger.get("scope") == "customer" and customer is None:
        return _no_action("Customer-scoped trigger has no matching customer context.", suppression_key, send_as)

    name = _name(merchant)
    biz = _merchant_label(merchant)
    perf = merchant.get("performance") or {}
    offer = _active_offer(merchant)
    offer_title = offer.get("title") if offer else None
    body = ""
    cta = "binary_yes_no"
    rationale = "Selected the trigger because it is actionable and grounded in the supplied merchant context."
    template = f"vera_{kind}_v1"
    params: list[str] = []

    if customer:
        cname = _customer_name(customer)
        rel = customer.get("relationship") or {}
        pref = customer.get("preferences") or {}
        slots = payload.get("available_slots") or payload.get("next_session_options") or []
        slot = slots[0].get("label") if slots else None
        if kind == "recall_due":
            service = payload.get("service_due") or "your follow-up"
            body = f"Hi {cname}, {biz} here. It may be time to plan your {service.replace('_', ' ')}."
            if slot: body += f" One available option is {slot}."
            body += " Would you like us to help arrange it?"
            rationale = "A recall reminder is supported by the trigger's due-service details and the customer's recorded recall/appointment consent."
        elif kind == "wedding_package_followup":
            window = payload.get("next_step_window_open")
            wedding = payload.get("wedding_date")
            body = f"Hi {cname}, following up from your earlier bridal trial at {biz}."
            if window: body += f" The next-step option recorded for you is {window.replace('_', ' ')}."
            if wedding: body += f" Your wedding date on our record is {wedding}."
            body += " Would you like us to share the details?"
            rationale = "Follows up on an existing bridal relationship using recorded wedding timing and explicit bridal-follow-up consent."
        elif kind in {"customer_lapsed_hard", "customer_lapsed_soft"}:
            if kind == "customer_lapsed_soft" and customer.get("state") not in {"lapsed_soft", "lapsed_hard", "churned"}:
                return _no_action("Customer state conflicts with the lapsed-customer trigger; suppressing stale or inconsistent outreach.", suppression_key, send_as)
            days = payload.get("days_since_last_visit")
            last_visit = rel.get("last_visit")
            body = f"Hi {cname}, we would be happy to welcome you back to {biz}."
            if days is not None: body += f" It has been {days} days since your last visit."
            elif last_visit: body += f" Our record shows your last visit was {last_visit}."
            elif customer.get("state"):
                body += f" Your customer record is marked {customer.get('state').replace('_', ' ')}."
            else:
                return _no_action("Lapse trigger has no usable customer-history detail.", suppression_key, send_as)
            body += " Would you like help planning a convenient follow-up?"
            rationale = "Winback/recall uses the recorded customer state or visit history and a matching consent scope."
        elif kind == "appointment_tomorrow":
            if payload.get("placeholder"):
                return _no_action("Appointment trigger contains placeholder data, not a verified booking.", suppression_key, send_as)
            appointment_time = payload.get("appointment_time") or payload.get("starts_at") or payload.get("date_time")
            service = payload.get("service") or payload.get("service_name")
            if not appointment_time:
                return _no_action("Appointment trigger lacks a confirmed appointment time.", suppression_key, send_as)
            body = f"Hi {cname}, a reminder from {biz}: your appointment is scheduled for {appointment_time}"
            if service: body += f" for {service}"
            body += ". Please reply if you need help with the booking."
            cta = "open_ended"
            rationale = "Sends a reminder only when a confirmed appointment time and applicable appointment consent are present."
        elif kind == "trial_followup":
            body = f"Hi {cname}, thanks for trying a session with {biz}."
            if slot: body += f" The next session option on our schedule is {slot}."
            body += " Would you like us to reserve it?"
            rationale = "Follows up on a recorded trial and uses the customer's explicit kids-program or appointment consent."
        elif kind == "chronic_refill_due":
            molecules = payload.get("molecule_list") or []
            body = f"Hi {cname}, this is {biz}."
            if molecules: body += f" Your refill reminder relates to: {', '.join(molecules)}."
            stock = payload.get("stock_runs_out_iso")
            if stock: body += f" The supplied record lists {stock} as the estimated run-out time."
            body += " Would you like us to check availability with the pharmacist?"
            rationale = "A refill reminder is sent only because the customer has recorded refill-reminder consent; no treatment advice is given."
        else:
            return _no_action("No customer-facing rule exists for this trigger kind.", suppression_key, send_as)
        params = [cname, biz]
        return _result(body, cta, send_as, suppression_key, rationale, template, params)

    # Merchant-facing trigger-specific composition.
    if kind == "research_digest":
        item = _find_digest(category, payload.get("top_item_id"))
        if not item:
            return _no_action("Referenced digest item is absent from category context.", suppression_key, send_as)
        source = item.get("source") or "the supplied digest"
        title = item.get("title") or item.get("summary") or "a new research update"
        body = f"{name}, {source}: {title}."
        segment = item.get("patient_segment")
        if segment: body += f" The listed segment is {segment.replace('_', ' ')}."
        body += " Want me to pull out the practical takeaway for your practice?"
        cta = "open_ended"
        rationale = f"Uses the exact category digest item referenced by this research trigger ({item.get('id')}) and connects it to the merchant's category."
    elif kind == "regulation_change":
        item = _find_digest(category, payload.get("top_item_id"))
        if not item:
            return _no_action(
                "Referenced regulatory digest item is missing.",
                suppression_key,
                send_as
            )

        title = item.get("title") or "a regulatory update"
        summary = item.get("summary")
        actionable = item.get("actionable")
        deadline = payload.get("deadline_iso")

        body = f"{name}, important regulatory update: {title}."

        if summary:
            body += f" {summary}"

        if deadline:
            body += f" Effective date: {deadline}."

        if actionable:
            body += f" Recommended next step: {actionable}."

        body += " Would you like me to prepare a short checklist for your team?"

        cta = "binary_yes_no"

        rationale = (
            "Uses the linked category-specific regulatory digest, "
            "including its stated technical details, effective date "
            "and recommended action. Does not assume the merchant's "
            "current equipment or compliance status."
        )
    elif kind in {"perf_dip", "seasonal_perf_dip", "perf_spike"}:
        metric = payload.get("metric", "performance")
        delta = payload.get("delta_pct")
        if delta is None: delta = (perf.get("delta_7d") or {}).get(f"{metric}_pct")
        if delta is None: return _no_action("Performance trigger has no numeric change to substantiate a message.", suppression_key, send_as)
        direction = "up" if float(delta) > 0 else "down"
        value = _fmt_pct(delta)
        if kind == "seasonal_perf_dip" and payload.get("is_expected_seasonal"):
            note = payload.get("season_note")
            body = f"{name}, {metric} are {value} {direction} over {payload.get('window', 'the stated window')}. The trigger marks this as an expected seasonal pattern"
            if note: body += f" ({note.replace('_', ' ')})."
            body += " Want me to suggest a low-effort seasonal plan?"
        else:
            baseline = payload.get("vs_baseline")
            body = f"{name}, your {metric} are {value} {direction} over {payload.get('window', 'the stated window')}"
            if baseline is not None: body += f"; the trigger records a baseline of {baseline}."
            else: body += "."
            body += " Want me to identify one practical next step?"
        rationale = f"Uses the trigger's measured {metric} change and avoids attributing causation not present in the data."
    elif kind == "renewal_due":
        days = payload.get("days_remaining", (merchant.get("subscription") or {}).get("days_remaining"))
        plan = payload.get("plan", (merchant.get("subscription") or {}).get("plan"))
        amount = payload.get("renewal_amount")
        body = f"{name}, your {plan or 'current'} plan is listed with {days} days remaining" if days is not None else f"{name}, your plan is approaching renewal"
        if amount is not None: body += f"; the recorded renewal amount is ₹{amount}"
        body += ". Would you like the renewal details?"
        rationale = "Uses the subscription timing and amount only when supplied by the trigger or merchant record."
    elif kind == "festival_upcoming":
        festival, date = payload.get("festival"), payload.get("date")
        if not festival: return _no_action("Festival trigger has no festival name.", suppression_key, send_as)
        body = f"{name}, {festival} is listed for {date or 'the date in your campaign calendar'}."
        if offer_title: body += f" Your active offer is {offer_title}."
        body += " Want me to draft one category-appropriate campaign idea?"
        rationale = "Connects the named festival to the merchant's actual active offer, without inventing demand or performance."
    elif kind == "curious_ask_due":
        body = f"{name}, quick question for {biz}: which service has customers asking about most this week?"
        cta = "open_ended"
        rationale = "Uses the scheduled merchant-insight prompt to gather first-party demand information rather than pushing an unsupported offer."
    elif kind == "winback_eligible":
        days = payload.get("days_since_expiry")
        lapsed = payload.get("lapsed_customers_added_since_expiry")
        body = f"{name}, your account has been eligible for a winback conversation"
        if days is not None: body += f" for {days} days"
        if lapsed is not None: body += f", with {lapsed} lapsed customers added since expiry"
        body += ". Would you like to review a simple reactivation plan?"
        rationale = "Uses the recorded expiry and lapsed-customer signals to propose a specific reactivation discussion."
    elif kind == "ipl_match_today":
        match, venue, time = payload.get("match"), payload.get("venue"), payload.get("match_time_iso")
        body = f"{name}, {match or 'A match'} is listed today"
        if venue: body += f" near {venue}"
        if time: body += f" ({time})"
        if offer_title: body += f". Your active offer is {offer_title}"
        body += ". Want me to draft a match-night message around your current offer?"
        rationale = "Uses the specific match and venue from the trigger and the merchant's existing offer, without claiming extra footfall."
    elif kind == "review_theme_emerged":
        theme, count = payload.get("theme"), payload.get("occurrences_30d")
        body = f"{name}, your recent review signal shows {count} mentions in 30 days around {str(theme).replace('_',' ')}."
        quote = payload.get("common_quote")
        if quote: body += f" One supplied example: ‘{quote}’."
        body += " Want me to draft a response and an operations checklist?"
        rationale = "Surfaces a repeated review theme using the exact count and supplied customer wording."
    elif kind == "milestone_reached":
        value, target = payload.get("value_now"), payload.get("milestone_value")
        body = f"{name}, your {payload.get('metric', 'business metric')} is at {value}; the next milestone in this trigger is {target}."
        body += " Want a short plan to close the gap?" if value is not None and target is not None and value < target else " Want to share this milestone with your customers?"
        rationale = "Uses the current value and target from the milestone trigger."
    elif kind == "active_planning_intent":
        topic = payload.get("intent_topic", "the plan you were discussing").replace('_', ' ')
        prior = payload.get("merchant_last_message")
        body = f"{name}, picking up your interest in {topic}."
        if prior: body += f" You asked: ‘{prior}’."
        body += " I can put together a first draft now — shall I proceed?"
        rationale = "Recognizes existing merchant planning intent and moves directly to an action instead of asking another discovery question."
    elif kind == "supply_alert":
        molecule, batches = payload.get("molecule"), payload.get("affected_batches") or []
        if not molecule or not batches: return _no_action("Supply alert lacks molecule or affected batch identifiers.", suppression_key, send_as)
        body = f"{name}, the supplied alert identifies {molecule} and affected batches: {', '.join(batches)}. Please verify stock and follow the applicable manufacturer/regulatory instructions. Want me to prepare an internal batch-check list?"
        rationale = "Escalates a specific batch-level supply alert without giving patient-level medical advice or inventing recall instructions."
    elif kind == "chronic_refill_due":
        return _no_action("Customer refill trigger cannot be sent as a merchant broadcast; a matching consented customer context is required.", suppression_key, send_as)
    elif kind == "category_seasonal":
        trends = payload.get("trends") or []
        if not trends: return _no_action("Seasonal trigger has no trend data.", suppression_key, send_as)
        body = f"{name}, the supplied seasonal signal lists: {', '.join(trends)}."
        body += " Want me to turn this into a stock-priority checklist?"
        rationale = "Uses only the demand shifts explicitly present in the trigger payload."
    elif kind == "gbp_unverified":
        path = payload.get("verification_path")
        body = f"{name}, your business profile is marked unverified in the trigger."
        if path: body += f" The listed verification route is {path.replace('_',' ')}."
        body += " Would you like a step-by-step verification checklist?"
        rationale = "Uses the actual verification status and path; omits the estimated uplift because it is not a guaranteed outcome."
    elif kind == "competitor_opened":
        competitor, distance = payload.get("competitor_name"), payload.get("distance_km")
        body = f"{name}, the trigger records {competitor or 'a competitor'} opening"
        if distance is not None: body += f" {distance} km away"
        offer_comp = payload.get("their_offer")
        if offer_comp: body += f" with the listed offer {offer_comp}"
        body += ". Want to review how your own listing and active offer compare?"
        rationale = "Uses the named competitor facts from the trigger and proposes a review rather than unsupported competitive claims."
    elif kind == "dormant_with_vera":
        days = payload.get("days_since_last_merchant_message")
        topic = payload.get("last_topic")
        body = f"{name}, it's been {days} days since our last conversation" if days is not None else f"{name}, checking back in"
        if topic: body += f" about {topic.replace('_',' ')}"
        body += ". Is this still something you'd like help with?"
        cta = "open_ended"
        rationale = "Reopens the previously recorded topic without assuming the merchant still needs the same action."
    elif kind == "cde_opportunity":
        item = _find_digest(category, payload.get("digest_item_id"))
        title = item.get("title") if item else None
        credits, fee = payload.get("credits"), payload.get("fee")
        body = f"{name}, there's a relevant education opportunity"
        if title: body += f": {title}"
        if credits is not None: body += f" ({credits} credits)"
        if fee: body += f"; the trigger lists it as {fee.replace('_',' ')}"
        body += ". Want the registration details?"
        rationale = "Uses the category digest reference and opportunity terms supplied by the trigger."
    else:
        return _no_action("No safe composition rule matched this trigger.", suppression_key, send_as)

    params = [name, body]
    return _result(body, cta, send_as, suppression_key, rationale, template, params)


def _result(body, cta, send_as, key, rationale, template, params):
    return {"send": True, "body": body, "cta": cta, "send_as": send_as,
            "suppression_key": key, "rationale": rationale,
            "template_name": template, "template_params": params}


def _no_action(reason, key, send_as="vera"):
    return {"send": False, "body": "", "cta": "none", "send_as": send_as,
            "suppression_key": key, "rationale": reason,
            "template_name": None, "template_params": []}
