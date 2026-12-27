from app.store import ContextStore


def test_context_versioning(tmp_path):
    store = ContextStore(str(tmp_path / "test.sqlite3"))
    ok, _, _ = store.put_context("merchant", "m1", 1, {"name": "A"}, None)
    assert ok
    ok, reason, current = store.put_context("merchant", "m1", 1, {"name": "B"}, None)
    assert not ok and reason == "stale_version" and current == 1
    ok, _, _ = store.put_context("merchant", "m1", 2, {"name": "B"}, None)
    assert ok
    assert store.get("merchant", "m1")["name"] == "B"


def test_invalid_scope_rejected(tmp_path):
    store = ContextStore(str(tmp_path / "test.sqlite3"))
    ok, reason, _ = store.put_context("unknown", "x", 1, {}, None)
    assert not ok and reason == "invalid_scope"


def test_recipient_opt_out_is_scoped(tmp_path):
    store = ContextStore(str(tmp_path / "test.sqlite3"))
    store.suppress_recipient("m1", "c1", "customer_opt_out")
    assert store.is_recipient_suppressed("m1", "c1") is True
    assert store.is_recipient_suppressed("m1", "c2") is False
    assert store.is_recipient_suppressed("m2", "c1") is False
    store.suppress_recipient("m1", None, "merchant_opt_out")
    assert store.is_recipient_suppressed("m1", "c2") is True
