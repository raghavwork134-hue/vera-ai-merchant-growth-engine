# VERA AI — magicpin Challenge Bot

A FastAPI implementation of the VERA merchant-growth message engine. The first version prioritizes deterministic decisions, context-grounded composition, customer consent checks, scoped suppression and reply handling. OpenRouter is optional and disabled by default.

## 1. Requirements

- Python 3.11+
- pip
- Optional: OpenRouter API key for wording-only refinement

## 2. Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate       # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
cp .env.example .env            # edit only if needed
uvicorn app.main:app --host 0.0.0.0 --port 8080 --reload
```

The API is available at `http://localhost:8080`.

## 3. Endpoints

- `GET /v1/healthz`
- `GET /v1/metadata`
- `POST /v1/context`
- `POST /v1/tick`
- `POST /v1/reply`
- `POST /v1/teardown` (optional test reset)

## 4. Test

```bash
pytest -q
```

Generate the expanded dataset:

```bash
python3 dataset/generate_dataset.py --seed-dir dataset --out expanded
```

The standalone `bot.py` also exposes the challenge's `compose(category, merchant, trigger, customer=None)` function. To produce a 30-row JSONL diagnostic from the generated test pairs:

```bash
python3 scripts_generate_submission.py --expanded expanded --out submission.jsonl
```

This helper is for local inspection; it is not a substitute for the hosted API or official judge run.

Run the official simulator after starting the API. Open `judge_simulator.py` and edit its CONFIGURATION section near the top:

```python
BOT_URL = "http://localhost:8080"
LLM_PROVIDER = "openrouter"
LLM_API_KEY = "YOUR_OPENROUTER_KEY"
LLM_MODEL = "openrouter/auto"
TEST_SCENARIO = "all"
```

The simulator has its own LLM judge key/configuration; it is separate from the bot's optional OpenRouter configuration. The simulator source provided by magicpin uses constants in its configuration block rather than loading these values from environment variables. Do not alter its scoring logic.

Useful simulator modes (as defined in the supplied script): `warmup`, `phase2_short`, `auto_reply_hell`, `intent_transition`, `hostile`, `all`, and `full_evaluation`.

## 5. Optional OpenRouter refinement

Set the following in your environment only after the deterministic baseline passes tests:

```bash
OPENROUTER_ENABLED=true
OPENROUTER_API_KEY=...
OPENROUTER_MODEL=openrouter/auto
```

The Python decision engine still selects whether to send, the recipient, CTA, suppression key and rationale. OpenRouter receives a constrained wording-only request. If the call fails or adds unsupported numeric claims, the original deterministic message is retained.

**Important:** `openrouter/auto` can select different underlying models, so wording is not guaranteed to be identical across runs. Keep it disabled when strict reproducibility is more important than stylistic refinement.

## 6. Deployment

Build and run with Docker:

```bash
docker build -t vera-ai .
docker run --rm -p 8080:8080 -v vera-data:/app/data \\
  -e VERA_DB_PATH=/app/data/vera.sqlite3 vera-ai
```

Use a hosting provider that supports a persistent disk/volume. The SQLite database contains context, suppression and conversation state; ephemeral filesystems can lose that state on restart. For multi-instance deployments, replace SQLite with a shared transactional database before scaling horizontally.

## 7. Current limitations / next work

- The local judge simulator supplied in the package loads the seed datasets; the generator's expanded 50/200/100 dataset is not automatically loaded by that simulator. Use generated data for our own broader tests as well.
- The first version uses explicit Python rules and a lightweight keyword reply classifier. It is a baseline, not a claim of a 45+/50 score.
- Customer outreach is suppressed unless the supplied consent scopes explicitly match the trigger purpose.
- The bot does not send WhatsApp messages or perform merchant-side operations; it returns actions for the judge harness.
- Add more scenario-specific tests and tune category-specific composition based on actual judge feedback before submission.

## 8. Privacy

Do not send phone numbers, addresses, or unnecessary personal data to an LLM. Keep OpenRouter disabled unless you have reviewed the applicable provider data policies and the challenge's data-handling rules.
