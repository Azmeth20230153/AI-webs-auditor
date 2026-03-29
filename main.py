"""CLI: fetch one URL, emit deterministic metrics, then optional Gemini audit (structured JSON)."""

from __future__ import annotations

import argparse
import sys

from app.analyzer import run_llm_audit
from app.scraper import scrape_url
from app.utils import pretty_json


def main() -> int:
    p = argparse.ArgumentParser(
        description="AI Website Audit — single-page factual metrics + structured LLM insights."
    )
    p.add_argument("url", help="Page to audit (e.g. https://example.com)")
    p.add_argument(
        "--no-llm",
        action="store_true",
        help="Only print factual metrics (no Gemini call).",
    )
    p.add_argument(
        "--model",
        default=None,
        help="Gemini model override (default: env GEMINI_MODEL or gemini-2.0-flash).",
    )
    p.add_argument(
        "--json",
        action="store_true",
        help="Print full result as one JSON object (metrics + audit when LLM runs).",
    )
    args = p.parse_args()

    result = scrape_url(args.url)
    payload = result.to_dict()

    if args.json and args.no_llm:
        print(pretty_json({"scrape": payload}))
        return 1 if result.status_code is None else 0

    if not args.json:
        print("=" * 60)
        print("FACTUAL METRICS (automated scrape — not AI-generated)")
        print("=" * 60)
        fm = result.factual_metrics()
        print(pretty_json(fm))
        if payload.get("errors"):
            print("\nScrape notes:")
            for e in payload["errors"]:
                print(f"  - {e}")
        print("\nTransport / page shell:")
        print(
            pretty_json(
                {
                    "url": payload["url"],
                    "final_url": payload["final_url"],
                    "status_code": payload["status_code"],
                    "elapsed_ms": payload["elapsed_ms"],
                    "canonical": payload["canonical"],
                }
            )
        )

    if args.no_llm:
        return 1 if result.status_code is None else 0

    structured_inputs = {
        "factual_metrics": result.factual_metrics(),
        "page_content_excerpt": result.page_content_excerpt,
        "scrape_errors": result.errors,
    }

    try:
        audit = run_llm_audit(structured_inputs, model=args.model)
    except RuntimeError as e:
        print(f"\n--- LLM error ---\n{e}", file=sys.stderr)
        return 2

    if args.json:
        print(pretty_json({"scrape": payload, "structured_inputs": structured_inputs, "audit": audit}))
    else:
        print("\n" + "=" * 60)
        print("AI-GENERATED INSIGHTS & RECOMMENDATIONS")
        print("(Grounded in factual metrics and excerpt; verify on the live page.)")
        print("=" * 60)
        print(pretty_json(audit))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
