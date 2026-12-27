from __future__ import annotations
import json
import re
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError
from .config import OPENROUTER_ENABLED, OPENROUTER_API_KEY, OPENROUTER_MODEL, OPENROUTER_TIMEOUT


def refine_message(body: str, category: dict, merchant: dict, trigger: dict) -> str:
    """Optional wording-only refinement. Business decisions remain in Python.

    Disabled by default. If OpenRouter fails or introduces unsupported numeric
    claims, the deterministic body is returned unchanged.
    """
    if trigger.get("kind") in {"regulation_change", "supply_alert"}:
        return body
    if not OPENROUTER_ENABLED or not OPENROUTER_API_KEY:
        return body
    facts = {
        "merchant_name": (merchant.get("identity") or {}).get("name"),
        "category": merchant.get("category_slug"),
        "trigger_kind": trigger.get("kind"),
        "trigger_payload": trigger.get("payload") or {},
        "original_message": body,
        "allowed_vocabulary": (category.get("voice") or {}).get("vocab_allowed", []),
        "taboo_vocabulary": (category.get("voice") or {}).get("vocab_taboo", []),
    }
    prompt = (
        "Rewrite the original WhatsApp message to sound concise, natural "
        "and appropriate for this business category. This is strictly "
        "a wording-only task.\n"
        "Rules:\n"
        "1. Preserve every factual claim and technical detail.\n"
        "2. Do not add or remove numbers, dates, prices, names or offers.\n"
        "3. Preserve the original CTA and its intent.\n"
        "4. Do not introduce penalties, inspections, threats or guarantees.\n"
        "5. Do not invent urgency or business problems.\n"
        "6. Avoid taboo vocabulary.\n"
        "7. Return only the rewritten message.\n\n"
        + json.dumps(facts, ensure_ascii=False)
    )
    payload = {"model": OPENROUTER_MODEL, "temperature": 0, "max_tokens": 220,
               "messages": [{"role": "system", "content": "You are a careful copy editor. Never invent facts."},
                            {"role": "user", "content": prompt}]}
    req = Request("https://openrouter.ai/api/v1/chat/completions",
                  data=json.dumps(payload).encode("utf-8"),
                  headers={"Authorization": f"Bearer {OPENROUTER_API_KEY}",
                           "Content-Type": "application/json",
                           "HTTP-Referer": "https://magicpin.com",
                           "X-Title": "VERA Challenge Bot"}, method="POST")
    try:
        with urlopen(req, timeout=OPENROUTER_TIMEOUT) as response:
            data = json.loads(response.read().decode("utf-8"))
        candidate = data["choices"][0]["message"]["content"].strip().strip('"')
        if not candidate or len(candidate) > 1200:
            return body
        # Conservative factuality guard: every number/date/currency token in the
        # rewrite must already appear in the deterministic source message.
        token = re.compile(r"(?:₹\s?\d[\d,]*(?:\.\d+)?|\b\d+(?:\.\d+)?%?|\b20\d{2}-\d{2}-\d{2}\b)")
        original_tokens = set(token.findall(body))
        if not set(token.findall(candidate)).issubset(original_tokens):
            return body
        return candidate
    except (KeyError, IndexError, TypeError, ValueError, URLError, HTTPError, TimeoutError):
        return body
