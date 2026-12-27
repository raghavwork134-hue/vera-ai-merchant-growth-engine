from __future__ import annotations
from datetime import datetime, timezone
import json
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from typing import Any, Literal
from .config import APP_VERSION, TEAM_NAME, TEAM_MEMBERS, CONTACT_EMAIL, SUBMITTED_AT
from .store import ContextStore
from .decision_engine import build_actions
from .replies import classify_reply, normalize, reply_action

store = ContextStore()
STARTED_AT = datetime.now(timezone.utc)

class ContextRequest(BaseModel):
    scope: str
    context_id: str = Field(min_length=1, max_length=200)
    version: int = Field(ge=1)
    payload: dict[str, Any]
    delivered_at: str | None = None

class TickRequest(BaseModel):
    now: str | None = None
    available_triggers: list[str] = Field(default_factory=list)

class ReplyRequest(BaseModel):
    conversation_id: str = Field(min_length=1)
    merchant_id: str = Field(min_length=1)
    customer_id: str | None = None
    from_role: Literal["merchant", "customer"] = "merchant"
    message: str = Field(min_length=1, max_length=10000)
    received_at: str | None = None
    turn_number: int = Field(default=1, ge=1)

@asynccontextmanager
async def lifespan(app: FastAPI):
    yield

app = FastAPI(title="VERA Merchant Growth Engine", version=APP_VERSION, lifespan=lifespan)

@app.get("/v1/healthz")
def healthz():
    uptime = (datetime.now(timezone.utc) - STARTED_AT).total_seconds()
    return {"status": "ok", "uptime_seconds": round(uptime, 3), "contexts_loaded": store.counts()}

@app.get("/v1/metadata")
def metadata():
    return {
        "team_name": TEAM_NAME,
        "team_members": TEAM_MEMBERS,
        "model": "openrouter/auto" if __import__("app.config", fromlist=["OPENROUTER_ENABLED"]).OPENROUTER_ENABLED else "deterministic-python (OpenRouter optional)",
        "approach": "Deterministic context-grounded decision engine with category-aware composer, scoped suppression and optional OpenRouter wording refinement",
        "contact_email": CONTACT_EMAIL,
        "version": APP_VERSION,
        "submitted_at": SUBMITTED_AT or None,
    }

@app.post("/v1/context")
def push_context(req: ContextRequest):
    if len(json.dumps(req.payload, ensure_ascii=False).encode("utf-8")) > 500 * 1024:
        raise HTTPException(status_code=413, detail={"accepted": False, "reason": "payload_too_large"})
    accepted, result, extra = store.put_context(req.scope, req.context_id, req.version, req.payload, req.delivered_at)
    if not accepted:
        if result == "stale_version":
            raise HTTPException(status_code=409, detail={"accepted": False, "reason": "stale_version", "current_version": extra})
        raise HTTPException(status_code=400, detail={"accepted": False, "reason": result})
    return {"accepted": True, "ack_id": f"ack_{req.context_id}_v{req.version}_{result}", "stored_at": extra}

@app.post("/v1/tick")
def tick(req: TickRequest):
    actions = build_actions(store, req.available_triggers, req.now, max_actions=20)
    for action in actions:
        store.record_action(action["suppression_key"], action["conversation_id"], action["merchant_id"],
                            action.get("customer_id"), action["trigger_id"], action["body"])
    return {"actions": actions}

@app.post("/v1/reply")
def reply(req: ReplyRequest):
    previous = store.get_conversation(req.conversation_id)

    # Do not reopen a conversation that has already ended.
    if previous and previous.get("status") == "ended":
        return {
            "action": "end",
            "rationale": "This conversation has already ended; no further outreach will be sent."
        }

    kind = classify_reply(req.message)

    # Track automated replies within this conversation only.
    auto_count = int((previous or {}).get("auto_reply_count", 0))

    if kind == "auto_reply":
        auto_count += 1

    result = reply_action(req.message, auto_count, previous)

    if kind == "opt_out":
        store.suppress_recipient(
            req.merchant_id,
            req.customer_id if req.from_role == "customer" else None,
            "customer_opt_out" if req.from_role == "customer" else "merchant_opt_out"
        )

    status = "ended" if result["action"] == "end" else "open"

    store.update_reply(
        req.conversation_id,
        req.merchant_id,
        req.customer_id,
        req.message,
        auto_count,
        status
    )

    return result


@app.post("/v1/teardown")
def teardown():
    """Optional test-only reset endpoint mentioned in the challenge testing brief."""
    with store._connect() as conn:
        conn.execute("DELETE FROM contexts")
        conn.execute("DELETE FROM sent_actions")
        conn.execute("DELETE FROM conversations")
        conn.execute("DELETE FROM auto_reply_patterns")
        conn.execute("DELETE FROM recipient_suppressions")
    return {"cleared": True}
