from __future__ import annotations
import hashlib
import re

AUTO_REPLY_PATTERNS = [
    "thank you for contacting", "thanks for contacting", "our team will respond",
    "we will get back to you", "we'll get back to you", "team tak pahunchati",
    "automated assistant", "office hours", "currently unavailable",
    "your message is important to us", "we have received your message",
]
OPT_OUT_PATTERNS = ["stop messaging", "don't message", "do not message", "unsubscribe", "remove me", "stop this"]
POSITIVE_PATTERNS = ["yes", "ok lets do it", "okay let's do it", "go ahead", "proceed", "sounds good", "do it", "please do"]
NEGATIVE_PATTERNS = ["not interested", "no thanks", "don't need", "not required", "no need"]
QUESTION_PATTERNS = ["how much", "what is", "how does", "can you explain", "details?"]


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", "", (text or "").lower())).strip()


def classify_reply(message: str) -> str:
    m = normalize(message)
    if any(p in m for p in OPT_OUT_PATTERNS): return "opt_out"
    if any(p in m for p in AUTO_REPLY_PATTERNS): return "auto_reply"
    if any(p in m for p in NEGATIVE_PATTERNS): return "negative"
    if any(p in m for p in POSITIVE_PATTERNS): return "positive"
    if any(p in m for p in QUESTION_PATTERNS) or "?" in message: return "question"
    return "other"


def reply_action(message: str, auto_count: int, conversation: dict | None = None) -> dict:
    kind = classify_reply(message)
    if kind == "opt_out":
        return {"action": "end", "rationale": "The merchant explicitly asked to stop outreach; ending the conversation."}
    if kind == "auto_reply":
        if auto_count >= 3:
            return {"action": "end", "rationale": "Repeated automated responses detected within this conversation; waiting for a human response is no longer useful."}
        return {"action": "wait", "wait_seconds": 1800,
                "rationale": "Likely automated acknowledgement; wait for a human response instead of treating it as intent."}
    if kind == "negative":
        return {"action": "end", "rationale": "The merchant declined; gracefully ending without further persuasion."}
    if kind == "positive":
        previous_body = (conversation or {}).get("last_bot_body") or ""
        previous_lower = previous_body.lower()

        if "checklist" in previous_lower and (
            "radiograph" in previous_lower or "compliance" in previous_lower
        ):
            return {
                "action": "send",
                "body": (
                    "Absolutely. I can help you review the radiograph "
                    "compliance requirements. I'll use the available "
                    "regulatory information and flag any details that "
                    "need verification before you act."
                ),
                "cta": "none",
                "rationale": (
                    "The merchant accepted the compliance-checklist offer. "
                    "The response acknowledges that specific request "
                    "without inventing regulatory requirements."
                )
            }

        return {
            "action": "send",
            "body": (
                "Great — I'll prepare the next step now. I'll use the details already available and flag anything that still needs your confirmation."
            ),
            "cta": "none",
            "rationale": (
                "The merchant expressed positive intent; proceeding "
                "without inventing unavailable details."
            )
        }
    if kind == "question":
        return {"action": "send", "body": "Happy to clarify. I’ll keep the recommendation tied to the details available in your account; I won’t assume pricing, availability or results that haven’t been confirmed.",
                "cta": "open_ended", "rationale": "Acknowledges the question without inventing unsupported commercial details."}
    return {"action": "wait", "wait_seconds": 900,
            "rationale": "The reply does not establish clear intent or a safe next action; pausing for clarification."}
