# AI-Native Website Auditor

A lightweight CLI tool designed to perform **rapid SEO and UX-oriented audits** by **grounding AI insights in factual, scraped metrics**. The design goal is explicit separation: numbers come from deterministic code; interpretation comes from the model—so reviewers can see **engineering clarity** (why each layer exists) and **thoughtful trade-offs** (what was deliberately not built).

---

## Engineering clarity (deliberate architecture)

This project is not a single script that “calls an API.” It uses a **modular pipeline** so each concern has one place to change:

| Concern | Where it lives | Why separate |
|--------|----------------|--------------|
| HTTP + HTML + metrics | `app/scraper.py` | Auditable, reproducible facts without model drift. |
| Prompting + LLM + traces | `app/analyzer.py` | Prompt design and provider calls stay isolated from parsing. |
| I/O and UX of the tool | `main.py` | Clear CLI boundaries; metrics vs AI blocks never mixed in output. |

That split is the main architectural choice: **scraper and AI are intentionally decoupled** so you can swap the model or tighten metrics without rewriting the other half.

---

## Architecture overview

This project follows a **modular engine** pattern (scraping vs AI): clean separation between **data extraction** and **AI analysis**.

- **Scraper layer (`app/scraper.py`)** — Uses **BeautifulSoup** plus `requests` for deterministic extraction: word counts, H1–H3 distribution, CTA heuristic, internal/external links, image counts, **alt-text coverage %**, meta title/description, and a bounded text excerpt for the model.

- **AI layer (`app/analyzer.py`)** — Orchestrates structured inputs to **Google Gemini**: a fixed system instruction, a schema-bound user prompt, JSON-only responses (`response_mime_type: application/json`), and append-only **prompt traces** for transparency.

- **CLI entry point (`main.py`)** — Parses arguments, runs the scrape, prints **FACTUAL METRICS** and transport (status, latency, canonical) separately from **AI-GENERATED** output, and handles errors without conflating layers.

**Data flow:** `URL → ScrapeResult → factual_metrics + excerpt → structured_inputs → Gemini → parsed JSON audit`.

---

## Setup instructions

**Environment:** Use a virtual environment so dependencies stay isolated.

```bash
cd ai-website-audit
python -m venv .venv
# Windows:
.venv\Scripts\activate
pip install -r requirements.txt
```

**Configuration:** API keys live in **`.env`** (not committed). Set `GEMINI_API_KEY` and optionally `GEMINI_MODEL` (default in code: `gemini-2.0-flash`), `PROMPT_TRACE_PATH`.

**Execution:**

```bash
python main.py https://example.com
python main.py https://example.com --no-llm
python main.py https://example.com --json
```

`--json` emits a single JSON object: scrape payload, structured inputs, and parsed audit.

---

## Thoughtful trade-offs and decisions

These are the main **deliberate** choices—not afterthoughts:

### Scraper: BeautifulSoup vs a headless browser

**Choice:** BeautifulSoup on the **initial HTML response** (no browser automation).

**Trade-off:** Pages that rely heavily on client-side rendering may look thin or incomplete in metrics, because the tool does not execute JavaScript. **Benefit:** Much faster, lower resource use, and simpler operation—appropriate for a scoped, single-URL audit tool. A headless path (e.g. Playwright) would be the natural extension if JS fidelity became a requirement.

### LLM provider: Gemini (via `google-generativeai`)

**Choice:** **Google Gemini** instead of OpenAI for this codebase.

**Reasoning:** Gemini’s API fits a **prototype / iterative** workflow well: strong multimodal stack, Flash-class models tuned for latency, and a **developer-friendly free tier** on Google AI Studio for experimentation (subject to Google’s current terms and quotas—**not** a guarantee of “zero cost” at any scale). The default model is **`gemini-2.0-flash`** (override with `GEMINI_MODEL`, e.g. `gemini-1.5-flash` if needed).

### Logging: `logs/prompt_trace.txt`

**Choice:** Mandatory append-only traces for each run: system prompt, user prompt, structured inputs, **raw** model output, parsed audit.

**Trade-off:** Disk growth over time; redact or rotate in production. **Benefit:** Full visibility into how the AI layer is orchestrated—aligned with “prompt logs / reasoning traces” style requirements and debugging.

### Other scoped trade-offs

- **Single URL only** — No crawl; misses site-wide context on purpose.
- **CTA count** — Heuristic (buttons, inputs, styled links); may not match human “primary CTA” judgment on every design system.
- **Word count** — Includes chrome (nav/footer); measures on-page copy volume, not “article body only.”
- **JSON output** — Relies on the model returning valid JSON; parse failures are logged and surfaced.

---

## AI design decisions (grounding and structure)

1. **Grounding** — The model receives `factual_metrics` JSON plus a **truncated excerpt** so claims can cite numbers and phrases from the scrape.
2. **Structured output** — User prompt defines a JSON schema for `insights` (SEO, messaging, CTA, depth, UX) and `recommendations` (3–5 items with priorities and `tied_to_metrics`).
3. **Traceability** — `AUDIT_SYSTEM_PROMPT` is a module constant; each run logs prompts and raw output before parsing.
4. **Epistemic limit** — System text states the model did not browse the site; reasoning must follow supplied data.

---

## Prompt logs / reasoning traces

**File:** `logs/prompt_trace.txt` (override with `PROMPT_TRACE_PATH`).

Events include `prompt_bundle`, `raw_model_output`, `parsed_audit`, and errors. API keys are **not** written to this file.

---

## Project deliverables (what this repo contains)

| Deliverable | Location / behavior |
|-------------|---------------------|
| **Factual metrics** | Extracted in `app/scraper.py`; printed under FACTUAL METRICS. |
| **AI insights** | SEO, messaging, CTA, depth, UX + prioritized recommendations via `app/analyzer.py`. |
| **Prompt logs** | `logs/prompt_trace.txt` for audit and review. |

---

## Possible extensions

- Main-content extraction to improve word count and excerpt quality.  
- Optional Playwright (or similar) behind a flag for JS-heavy pages.  
- Schema validation (e.g. Pydantic) for audit JSON with retry.  
- Small HTTP API and persistence for repeated audits.


## Technical Limitations (API Quotas (Free Tier))

This tool is designed for production-grade logic, but is currently subject to the constraints of the **Google Gemini Free Tier** and local environment configurations. On large enterprise sites, the Google Gemini Free Tier may trigger a ResourceExhausted (429) error due to "Input Tokens per Minute" limits. This is a provider-side constraint

If this occurs, wait 60 seconds before retrying, or use the `--no-llm` flag to verify the scraper logic independently of the AI provider.

