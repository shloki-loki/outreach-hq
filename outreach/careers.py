"""Confirm a job on the company's own careers page when the posting itself cannot be opened.

Shlok, 2026-11-29: "when I couldn't [open the posting] or when I want to confirm something, I also go through
their own career pages". The live check uses this for postings it could not open (LinkedIn rate limits,
Instahyre and Naukri blocking robots). It looks in two places, both public and free:

1. The company's job board on Greenhouse, Lever or Ashby (tried by name and by web domain).
2. The careers page on the company's own site (/careers, /jobs, careers.<domain>), read as plain HTML.

Finding the role there counts as "live". Not finding it proves nothing (titles differ, pages are drawn by
JavaScript), so it never moves a lead to the Bin.
"""

from __future__ import annotations

import html
import re

from .util import HttpError, http_get, http_json

STOP = {"the", "a", "an", "and", "of", "for", "to", "in", "at", "with", "on", "-", "&", "i", "ii", "iii",
        "india", "bengaluru", "bangalore", "remote", "hybrid", "onsite", "full", "time", "fulltime", "role", "job"}


def _words(text: str) -> set[str]:
    text = (text or "").lower()
    return {w for w in re.findall(r"[a-z0-9']+", text) if w not in STOP and len(w) > 1}


def same_role(wanted: str, listed: str) -> bool:
    """Two job titles name the same role: most of the wanted title's words are in the listed one."""
    want, have = _words(wanted), _words(listed)
    if not want or not have:
        return False
    return len(want & have) / len(want) >= 0.75 and len(want & have) / len(have) >= 0.5


def _slugs(lead: dict) -> list[str]:
    name = re.sub(r"\b(pvt|private|ltd|limited|inc|llp|technologies|technology|labs|solutions|india)\b\.?", " ",
                  (lead.get("company") or "").lower())
    name = re.sub(r"\(.*?\)", " ", name).strip()
    domain = (lead.get("company_domain") or "").lower().removeprefix("www.").split(".")[0]
    return [s for s in dict.fromkeys([re.sub(r"[^a-z0-9]", "", name), re.sub(r"[^a-z0-9]+", "-", name).strip("-"), domain]) if s]


def board_titles(lead: dict) -> tuple[str, list[str]] | None:
    """(where, titles) from the company's Greenhouse, Lever or Ashby board, or None if it has none."""
    for slug in _slugs(lead):
        for where, url, pick in (
                ("Greenhouse", f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs",
                 lambda d: [j.get("title", "") for j in d.get("jobs", [])]),
                ("Lever", f"https://api.lever.co/v0/postings/{slug}?mode=json",
                 lambda d: [j.get("text", "") for j in d] if isinstance(d, list) else []),
                ("Ashby", f"https://api.ashbyhq.com/posting-api/job-board/{slug}",
                 lambda d: [j.get("title", "") for j in d.get("jobs", [])])):
            try:
                titles = pick(http_json(url, retries=0, timeout=15))
            except (HttpError, ValueError, AttributeError):
                continue
            if titles:
                return f"{where} board '{slug}'", titles
    return None


def site_pages(lead: dict) -> list[str]:
    domain = (lead.get("company_domain") or "").lower().removeprefix("www.")
    if not domain and lead.get("company_url"):
        domain = re.sub(r"^https?://(www\.)?", "", lead["company_url"].lower()).split("/")[0]
    if not domain or re.search(r"linkedin|instahyre|naukri|wellfound|ycombinator|lever\.co|greenhouse|ashby", domain):
        return []
    return [f"https://{domain}/careers", f"https://{domain}/jobs", f"https://careers.{domain}"]


def confirm(lead: dict) -> str:
    """Where the role was found on the company's own pages, or "" if it was not found."""
    title = lead.get("title") or ""
    if not title:
        return ""
    board = board_titles(lead)
    if board:
        where, titles = board
        match = next((t for t in titles if same_role(title, t)), "")
        if match:
            return f"listed on the company's {where} as \"{match}\""
    for url in site_pages(lead):
        try:
            page = http_get(url, retries=0, timeout=15).decode("utf-8", "replace")
        except HttpError:
            continue
        text = html.unescape(re.sub(r"<[^>]+>", "\n", page))
        if any(same_role(title, line) for line in text.splitlines() if 3 <= len(line.strip()) <= 120):
            return f"listed on the company's careers page {url}"
    return ""
