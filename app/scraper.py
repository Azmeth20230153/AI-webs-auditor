"""Extract factual, measurable signals from a web page (no LLM)."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup


def _visible_text_and_word_count(soup: BeautifulSoup) -> tuple[str, int]:
    # Omit script/style/noscript/template so word count approximates visible copy.
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    raw = soup.get_text(separator=" ", strip=True)
    words = re.findall(r"\S+", raw)
    return raw, len(words)


def _count_ctas(soup: BeautifulSoup) -> int:
    """Heuristic: native controls plus links that read as primary actions (class/role)."""
    # Deduplicate by object identity: one node must not increment the count twice.
    seen: set[int] = set()
    n = 0

    def add(el: Any) -> None:
        nonlocal n
        i = id(el)
        if i in seen:
            return
        seen.add(i)
        n += 1

    for el in soup.find_all("button"):
        add(el)
    for inp in soup.find_all("input"):
        t = (inp.get("type") or "").lower()
        if t in ("submit", "button", "image"):
            add(inp)
    cta_class = re.compile(r"\b(btn|cta|button|call-to-action|primary)\b", re.I)
    for a in soup.find_all("a", href=True):
        if (a.get("role") or "").lower() == "button":
            add(a)
            continue
        classes = a.get("class") or []
        cls = " ".join(classes) if isinstance(classes, list) else str(classes)
        ident = f"{a.get('id', '')} {cls}"
        if cta_class.search(ident):
            add(a)
    return n


def _excerpt(text: str, max_chars: int = 12000) -> str:
    t = " ".join(text.split())
    if len(t) <= max_chars:
        return t
    return t[: max_chars - 3] + "..."


@dataclass
class ScrapeResult:
    url: str
    final_url: str
    status_code: int | None
    elapsed_ms: float
    content_type: str | None
    meta_title: str | None
    meta_description: str | None
    canonical: str | None
    word_count: int
    h1_count: int
    h2_count: int
    h3_count: int
    cta_count: int
    internal_links: int
    external_links: int
    image_count: int
    images_missing_alt: int
    pct_images_missing_alt: float
    html_length_chars: int
    page_content_excerpt: str
    errors: list[str] = field(default_factory=list)

    def factual_metrics(self) -> dict[str, Any]:
        """Structured facts only (for prompts and display)."""
        return {
            "meta_title": self.meta_title,
            "meta_description": self.meta_description,
            "word_count": self.word_count,
            "heading_counts": {"h1": self.h1_count, "h2": self.h2_count, "h3": self.h3_count},
            "cta_count": self.cta_count,
            "internal_links": self.internal_links,
            "external_links": self.external_links,
            "image_count": self.image_count,
            "images_missing_alt": self.images_missing_alt,
            "pct_images_missing_alt": round(self.pct_images_missing_alt, 1),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "final_url": self.final_url,
            "status_code": self.status_code,
            "elapsed_ms": round(self.elapsed_ms, 2),
            "content_type": self.content_type,
            "canonical": self.canonical,
            "html_length_chars": self.html_length_chars,
            "factual_metrics": self.factual_metrics(),
            "page_content_excerpt": self.page_content_excerpt,
            "errors": self.errors,
        }


def _empty_result(
    url: str,
    final_url: str,
    status_code: int | None,
    elapsed_ms: float,
    content_type: str | None,
    errors: list[str],
) -> ScrapeResult:
    return ScrapeResult(
        url=url,
        final_url=final_url,
        status_code=status_code,
        elapsed_ms=elapsed_ms,
        content_type=content_type,
        meta_title=None,
        meta_description=None,
        canonical=None,
        word_count=0,
        h1_count=0,
        h2_count=0,
        h3_count=0,
        cta_count=0,
        internal_links=0,
        external_links=0,
        image_count=0,
        images_missing_alt=0,
        pct_images_missing_alt=0.0,
        html_length_chars=0,
        page_content_excerpt="",
        errors=errors,
    )


def scrape_url(
    url: str,
    timeout: float = 20.0,
    user_agent: str = "AIWebsiteAudit/0.1 (+https://example.com)",
    excerpt_max_chars: int = 12000,
) -> ScrapeResult:
    errors: list[str] = []
    parsed = urlparse(url)
    if not parsed.scheme or not parsed.netloc:
        errors.append("Invalid URL: need scheme and host (e.g. https://example.com).")
        return _empty_result(url, url, None, 0.0, None, errors)

    headers = {"User-Agent": user_agent}
    t0 = time.perf_counter()
    try:
        resp = requests.get(url, timeout=timeout, headers=headers, allow_redirects=True)
    except requests.RequestException as e:
        errors.append(str(e))
        elapsed = (time.perf_counter() - t0) * 1000
        return _empty_result(url, url, None, elapsed, None, errors)

    elapsed = (time.perf_counter() - t0) * 1000
    final = str(resp.url)
    ctype = resp.headers.get("Content-Type", "").split(";")[0].strip() or None
    text = resp.text or ""
    html_len = len(text)

    meta_title = None
    meta_desc = None
    canonical = None
    word_count = 0
    h1_count = h2_count = h3_count = 0
    cta_count = 0
    internal = external = 0
    imgs_total = imgs_no_alt = 0
    pct_missing = 0.0
    excerpt = ""

    if "html" in (ctype or "").lower() or text.lstrip().lower().startswith("<!doctype html"):
        soup = BeautifulSoup(text, "html.parser")
        if soup.title and soup.title.string:
            meta_title = soup.title.string.strip()
        meta = soup.find("meta", attrs={"name": "description"})
        if meta and meta.get("content"):
            meta_desc = meta["content"].strip()
        og = soup.find("meta", attrs={"property": "og:title"})
        if og and og.get("content") and not meta_title:
            meta_title = og["content"].strip()
        for link in soup.find_all("link", href=True):
            rel = link.get("rel")
            if not rel:
                continue
            parts = rel if isinstance(rel, list) else [rel]
            if any(str(p).lower() == "canonical" for p in parts):
                canonical = link["href"].strip()
                break
        h1_count = len(soup.find_all("h1"))
        h2_count = len(soup.find_all("h2"))
        h3_count = len(soup.find_all("h3"))
        cta_count = _count_ctas(soup)
        base_host = urlparse(final).netloc.lower()
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if href.startswith("#") or href.lower().startswith("javascript:"):
                continue
            p = urlparse(href)
            if not p.netloc or p.netloc.lower() == base_host:
                internal += 1
            else:
                external += 1
        for img in soup.find_all("img"):
            imgs_total += 1
            alt = img.get("alt")
            if alt is None or (isinstance(alt, str) and not alt.strip()):
                imgs_no_alt += 1
        if imgs_total:
            pct_missing = (imgs_no_alt / imgs_total) * 100.0
        # Second parse: word count strips script/style via decompose(); keep separate from `soup`
        # so heading/link counts above remain defined on an unmutated tree.
        visible, word_count = _visible_text_and_word_count(BeautifulSoup(text, "html.parser"))
        excerpt = _excerpt(visible, excerpt_max_chars)
    else:
        errors.append(f"Non-HTML or unrecognized content; limited parsing. content_type={ctype!r}")

    return ScrapeResult(
        url=url,
        final_url=final,
        status_code=resp.status_code,
        elapsed_ms=elapsed,
        content_type=ctype,
        meta_title=meta_title,
        meta_description=meta_desc,
        canonical=canonical,
        word_count=word_count,
        h1_count=h1_count,
        h2_count=h2_count,
        h3_count=h3_count,
        cta_count=cta_count,
        internal_links=internal,
        external_links=external,
        image_count=imgs_total,
        images_missing_alt=imgs_no_alt,
        pct_images_missing_alt=pct_missing,
        html_length_chars=html_len,
        page_content_excerpt=excerpt,
        errors=errors,
    )
