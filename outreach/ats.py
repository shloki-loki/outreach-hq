"""An ATS match score for a resume against one job description (Shlok, 2026-11-29).

Built on what Jobscan, Teal and Resume Worded publish about their scanners: hard skills and tools weigh
most, then the job title, then the JD's own frequent terms, then soft skills, then whether a parser can
read the file at all. It scores the text a parser gets out of the PDF (pdftotext), not the LaTeX, so a
broken glyph ("Oﬀice", "|200 Cr") costs points the way it would in a real ATS.

The number is this app's estimate. Calibrate it against a few free Jobscan scans before trusting it.
"""

from __future__ import annotations

import re
import tomllib
import unicodedata
from collections import Counter
from functools import lru_cache
from typing import Any

from .util import ROOT

KEYWORDS = ROOT / "config" / "resume" / "keywords.toml"
WEIGHTS = {"hard": 45, "title": 15, "terms": 15, "soft": 10, "format": 15}
STOP = set("""a an and are as at be been being but by can could do does for from had has have how i if in into is it
its may might more most must not of on or our ours out over per so such than that the their them then there these
they this those through to under up us very was we were what when where which while who will with within without
would you your yours also across all any both each etc via e.g eg ie well able ability using use used work working
experience experiences years year team teams role roles job company companies candidate candidates join looking
strong good great excellent including include includes based new other others plus preferred required requirements
responsibilities responsible about own owning help helping make making build building ensure day days week weeks""".split())


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").lower()  # glyph damage is scored by format_checks instead
    text = text.replace("\u2019", "'").replace("\u2018", "'").replace("&", " & ").replace("/", " / ")
    return re.sub(r"[^a-z0-9&/+#.'\-]+", " ", text)


def _has(text: str, phrase: str) -> bool:
    phrase = normalise(phrase).strip()
    if not phrase:
        return False
    pattern = r"(?<![a-z0-9])" + re.escape(phrase).replace(r"\ ", r"[\s\-]+") + r"(?:s|es)?(?![a-z0-9])"
    return re.search(pattern, text) is not None


@lru_cache(maxsize=1)
def dictionary() -> dict[str, dict[str, list[str]]]:
    data = tomllib.loads(KEYWORDS.read_text(encoding="utf-8"))
    return {kind: {name: [name, *aliases] for name, aliases in terms.items()} for kind, terms in data.items()}


def jd_terms(jd: str) -> dict[str, list[str]]:
    """The dictionary terms a JD asks for, by kind (hard skills and tools count together as 'hard')."""
    text = normalise(jd)
    found: dict[str, list[str]] = {"hard": [], "soft": []}
    for kind, terms in dictionary().items():
        bucket = "soft" if kind == "soft" else "hard"
        for name, names in terms.items():
            if any(_has(text, n) for n in names):
                found[bucket].append(name)
    return found


GENERIC = set("""world down need needs different support data things everything everyone people best fast high clear
across today time times way ways part full every across deep make sure want get go going take like just one two three
first next large small big real right able etc business company client clients customer customers product products
opportunity opportunities growth environment culture mission impact level levels process processes""".split())


def frequent_terms(jd: str, limit: int = 12) -> list[str]:
    """Two-word phrases the JD repeats (2+ times), then single words it repeats (3+ times), that the dictionary
    does not already cover. Names (words only ever written with a capital, like the company's) are left out."""
    jd = re.sub(r"\S+@\S+|https?://\S+", " ", jd or "")
    raw = [re.sub(r"'s$", "", w) for w in re.findall(r"[A-Za-z][A-Za-z'&+-]*", jd)]
    names = {w.lower() for w in raw if w[0].isupper()} - {w.lower() for w in raw if w[0].islower()}
    tokens = [w.strip(".'-") for w in normalise(jd).split()]
    kept = [w if len(w) > 2 and w not in STOP and w not in GENERIC and w not in names and not w.isdigit() else None
            for w in tokens]  # None breaks a phrase: "cost of moving" is not the phrase "cost moving"
    words = [w for w in kept if w]
    covered = {normalise(n).strip() for terms in dictionary().values() for names_ in terms.values() for n in names_}
    pairs = Counter(f"{a} {b}" for a, b in zip(kept, kept[1:]) if a and b)
    singles = Counter(words)
    picked: list[str] = []
    for counts, least in ((pairs, 2), (singles, 3)):
        for term, n in counts.most_common():
            if n < least or len(picked) >= limit:
                break
            if term in covered or all(w in covered for w in term.split()) or any(term in p or p in term for p in picked):
                continue
            picked.append(term)
    return picked


def title_words(title: str) -> list[str]:
    words = [w for w in normalise(re.sub(r"\(.*?\)|[-|,].*$", " ", title or "")).split() if w not in STOP]
    return [w for w in words if w not in {"sr", "senior", "jr", "junior", "i", "ii", "iii", "lead", "associate"}] or words


def format_checks(raw_text: str, pages: int | None) -> dict[str, bool]:
    raw = raw_text or ""
    return {
        "one page": pages in (None, 1),
        "no broken glyphs": not re.search(r"[ﬀ-ﬆ]|\|\d", raw),
        "standard headings": all(h in raw.lower() for h in ("experience", "education", "skills")),
        "email and phone": bool(re.search(r"@\S+\.\w+", raw)) and bool(re.search(r"\+?\d[\d\s-]{8,}", raw)),
    }


def score(resume_text: str, jd: str, title: str = "", pages: int | None = None) -> dict[str, Any]:
    """{'score': 0-100, 'parts': {...}, 'matched': [...], 'missing': [...]}; missing is most important first."""
    text = normalise(resume_text)
    asked = jd_terms(jd)
    terms = frequent_terms(jd)
    title_ws = title_words(title)
    names = {k: v for terms_ in dictionary().values() for k, v in terms_.items()}

    def present(term: str) -> bool:
        return any(_has(text, n) for n in names.get(term, [term]))

    parts: dict[str, float | None] = {}
    matched: list[str] = []
    missing: list[str] = []
    for part, items in (("hard", asked["hard"]), ("soft", asked["soft"]), ("terms", terms), ("title", title_ws)):
        if not items:
            parts[part] = None
            continue
        hits = [t for t in items if present(t)]
        parts[part] = len(hits) / len(items)
        if part != "title":
            matched += hits
            missing += [t for t in items if t not in hits]
    checks = format_checks(resume_text, pages)
    parts["format"] = sum(checks.values()) / len(checks)
    live = {k: w for k, w in WEIGHTS.items() if parts.get(k) is not None}
    total = sum(parts[k] * w for k, w in live.items()) / sum(live.values()) * 100
    return {"score": round(total), "parts": {k: (round(v * 100) if v is not None else None) for k, v in parts.items()},
            "matched": matched, "missing": missing, "format": checks}
