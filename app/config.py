from __future__ import annotations
import os

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

APP_VERSION = "0.1.0"
DB_PATH = os.getenv("VERA_DB_PATH", "./vera_state.sqlite3")
TEAM_NAME = os.getenv("VERA_TEAM_NAME", "VERA Challenge Entry")
TEAM_MEMBERS = [x.strip() for x in os.getenv("VERA_TEAM_MEMBERS", "").split(",") if x.strip()]
CONTACT_EMAIL = os.getenv("VERA_CONTACT_EMAIL", "")
SUBMITTED_AT = os.getenv("VERA_SUBMITTED_AT", "")

# OpenRouter is optional. Keep disabled until deterministic baseline tests pass.
OPENROUTER_ENABLED = os.getenv("OPENROUTER_ENABLED", "false").lower() == "true"
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "openrouter/auto")
OPENROUTER_TIMEOUT = float(os.getenv("OPENROUTER_TIMEOUT", "8"))
