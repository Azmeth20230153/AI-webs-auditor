"""Build prompts, call Gemini, and append traces to logs/prompt_trace.txt."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from app.utils import pretty_json, truncate, utc_now_iso

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
# Resolve .env relative to the package root so imports work regardless of cwd
load_dotenv(_PROJECT_ROOT / ".env")

DEFAULT_TRACE_PATH = _PROJECT_ROOT / "logs" / "prompt_trace.txt"

# System instruction: role and constraints are fixed here so runs are comparable and traceable.
AUDIT_SYSTEM_PROMPT = """You are an expert webpage auditor. Evaluate the page with attention to SEO, conversion-oriented structure, content clarity, and user experience. You receive only structured scrape data and a text excerpt from a single page—you did not browse the live site.

Rules:
- Ground every claim in the provided factual_metrics and/or the excerpt. Quote or paraphrase numbers (e.g. word_count, heading_counts, cta_count, link counts, image alt %) when you reason.
- If the excerpt is thin or metrics are incomplete, state what is missing and do not invent page content.
- Output must be a single JSON object matching the schema described in the user message. No markdown fences, no prose outside JSON.
- Recommendations: 3–5 items, prioritized (priority 1 = highest). Each must tie reasoning to specific metric keys or observable excerpt patterns."""


def _trace_path() -> Path:
    raw = os.environ.get("PROMPT_TRACE_PATH")
    return Path(raw).expanduser() if raw else DEFAULT_TRACE_PATH


def append_prompt_trace(entry: dict[str, Any]) -> None:
    path = _trace_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    line = pretty_json({**entry, "logged_at": utc_now_iso()}) + "\n---\n"
    with open(path, "a", encoding="utf-8") as f:
        f.write(line)


def build_user_prompt(structured_inputs: dict[str, Any]) -> str:
    """Assemble the user message: output schema plus structured inputs as JSON."""
    return f"""Return a JSON object with exactly these keys:
- "insights": object with string values for:
  - "seo_structure" — headings, meta title/description presence/length vs word_count; internal/external links as relevant.
  - "messaging_clarity" — clarity of main message from excerpt; support with word_count and heading structure.
  - "cta_usage" — whether CTAs seem proportional to page length; use cta_count and excerpt.
  - "content_depth" — depth vs word_count; thin pages flagged with numbers.
  - "ux_or_structural_concerns" — alt text %, link patterns, obvious structural issues inferable from metrics/excerpt.
- "recommendations": array of 3–5 objects, each with:
  - "priority" (integer, 1 = highest)
  - "title" (short)
  - "reasoning" (1–3 sentences; must reference factual metrics by name or value)
  - "tied_to_metrics" (array of strings: metric keys you relied on, e.g. "word_count", "pct_images_missing_alt")

Structured inputs (JSON):
{pretty_json(structured_inputs)}

Respond with JSON only."""


def run_llm_audit(
    structured_inputs: dict[str, Any],
    model: str | None = None,
) -> dict[str, Any]:
    """Call Gemini with JSON-only response; parse and return the audit object."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        msg = "GEMINI_API_KEY is not set. Add it to .env or your environment."
        append_prompt_trace(
            {
                "event": "error",
                "error": msg,
                "model": model or os.environ.get("GEMINI_MODEL", "gemini-2.0-flash"),
            }
        )
        raise RuntimeError(msg)

    try:
        import google.generativeai as genai
    except ImportError as e:
        raise RuntimeError("Install Gemini SDK: pip install google-generativeai") from e

    m = model or os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")
    user_prompt = build_user_prompt(structured_inputs)

    append_prompt_trace(
        {
            "event": "prompt_bundle",
            "provider": "google_gemini",
            "model": m,
            "system_prompt": AUDIT_SYSTEM_PROMPT,
            "user_prompt": user_prompt,
            "structured_inputs": structured_inputs,
        }
    )

    genai.configure(api_key=api_key)
    gemini_model = genai.GenerativeModel(
        m,
        system_instruction=AUDIT_SYSTEM_PROMPT,
    )
    # response_mime_type forces string content to be valid JSON, easing downstream parsing.
    response = gemini_model.generate_content(
        user_prompt,
        generation_config={
            "temperature": 0.35,
            "response_mime_type": "application/json",
        },
    )
    raw_text = (response.text or "").strip()

    usage: dict[str, Any] | None = None
    um = getattr(response, "usage_metadata", None)
    if um is not None:
        usage = {
            "prompt_token_count": getattr(um, "prompt_token_count", None),
            "candidates_token_count": getattr(um, "candidates_token_count", None),
            "total_token_count": getattr(um, "total_token_count", None),
        }

    append_prompt_trace(
        {
            "event": "raw_model_output",
            "model": m,
            "raw_text": raw_text,
            "usage": usage,
        }
    )

    try:
        parsed: dict[str, Any] = json.loads(raw_text)
    except json.JSONDecodeError as e:
        append_prompt_trace({"event": "parse_error", "error": str(e), "raw_text": truncate(raw_text, 8000)})
        raise RuntimeError(f"Model returned invalid JSON: {e}") from e

    append_prompt_trace({"event": "parsed_audit", "audit": parsed})
    return parsed
