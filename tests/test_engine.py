from app.composer import compose
from app.replies import classify_reply, reply_action


def test_customer_without_consent_is_suppressed():
    category = {"slug": "dentists"}
    merchant = {"merchant_id": "m1", "identity": {"name": "Clinic"}}
    trigger = {"id": "t1", "kind": "recall_due", "scope": "customer", "payload": {"service_due": "cleaning"}}
    customer = {"customer_id": "c1", "identity": {"name": "A"}, "consent": {"scope": []}}
    result = compose(category, merchant, trigger, customer, now="2026-04-01T00:00:00Z")
    assert result["send"] is False


def test_customer_recall_with_consent_composes():
    category = {"slug": "dentists"}
    merchant = {"merchant_id": "m1", "identity": {"name": "Clinic"}}
    trigger = {"id": "t1", "kind": "recall_due", "scope": "customer", "payload": {"service_due": "6_month_cleaning", "available_slots": [{"label": "Friday 5pm"}]}}
    customer = {"customer_id": "c1", "identity": {"name": "A"}, "consent": {"opted_in_at": "2025-01-01", "scope": ["recall_reminders"]}, "preferences": {"reminder_opt_in": True, "channel": "whatsapp"}}
    result = compose(category, merchant, trigger, customer, now="2026-04-01T00:00:00Z")
    assert result["send"] is True
    assert "Friday 5pm" in result["body"]
    assert result["send_as"] == "merchant_on_behalf"


def test_expired_trigger_is_suppressed():
    result = compose({"slug": "gyms"}, {"merchant_id": "m1", "identity": {"name": "Gym"}},
                     {"id": "t", "kind": "curious_ask_due", "expires_at": "2026-01-01T00:00:00Z"},
                     now="2026-02-01T00:00:00Z")
    assert result["send"] is False


def test_intent_transition_does_not_ask_qualifying_question():
    result = reply_action("Ok lets do it. Whats next?", 0)
    assert result["action"] == "send"
    assert "prepare the next step" in result["body"].lower()
    assert "would you" not in result["body"].lower()


def test_opt_out_ends():
    assert reply_action("Stop messaging me", 0)["action"] == "end"


def test_auto_reply_detected():
    assert classify_reply("Thank you for contacting us. Our team will respond shortly.") == "auto_reply"
    assert reply_action("Thank you for contacting us", 3)["action"] == "end"


def test_placeholder_trigger_is_suppressed():
    result = compose({"slug": "gyms"}, {"merchant_id": "m1", "identity": {"name": "Gym"}},
                     {"id": "t", "kind": "perf_spike", "payload": {"placeholder": True}},
                     now="2026-04-29T00:00:00Z")
    assert result["send"] is False
    assert "placeholder" in result["rationale"]
