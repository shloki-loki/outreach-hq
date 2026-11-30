"""A resume tailored to one job description (Shlok, 2026-11-29).

Shlok's own LaTeX resume (config/resume/base.tex) is the only source. For each job a model writes a *plan*:
bullets reworded in the JD's language, bullets and projects reordered, a one-line headline, and the skills
lines picked from config/resume/skills.toml. This module never trusts the plan: `check_plan` throws out any
rewrite that adds a number, a tool or a claim the original bullet does not have, so the tailored resume says
nothing the base resume does not. Then `build` renders the LaTeX, compiles it with tectonic, keeps it to one
page, and scores base and tailored against the JD (outreach/ats.py).

Who writes the plan:
- GitHub worker: `resume-run`, the free model chain in settings [llm].judge_models (Gemini, then Groq).
- Claude in a session: the `resume-tailor` skill writes the plan itself and runs `resume build`.

Fixed, never touched: names, titles, companies, dates, education, achievements, contact line.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import tomllib
from pathlib import Path
from typing import Any

from . import ats, store
from .util import ROOT, load_config, now_iso

BASE = ROOT / "config" / "resume" / "base.tex"
SKILLS = ROOT / "config" / "resume" / "skills.toml"
PROMPT = ROOT / "config" / "prompts" / "resume.md"
FILE_NAME = "Shlok_Agrawal_Resume.pdf"  # what the attachment and download are called
REWRITABLE = ("Experience", "Freelance and Independent Projects", "Positions of Responsibility")
# Acronyms any bullet may use without the original having them: they describe, they do not claim a tool.
COMMON_ACRONYMS = {"KPI", "KPIS", "ROI", "SKU", "SKUS", "SLA", "SLAS", "OKR", "OKRS", "AI", "ML", "LLM", "LLMS",
                   "API", "APIS", "CEO", "COO", "CXO", "B2B", "B2C", "GTM", "INR", "CR", "PAN", "FM", "YOY", "US"}
NEVER = re.compile(r"\b(MBA|MBB|consult(?:ant|ing)|McKinsey|BCG|Bain|P&L owner(?:ship)?|owned (?:the )?P&L|"
                   r"people manager|direct reports|managed a team of)\b", re.I)


def base_tex() -> str:
    return BASE.read_text(encoding="utf-8")


def base_hash() -> str:
    return hashlib.sha1((base_tex() + SKILLS.read_text(encoding="utf-8")).encode()).hexdigest()[:10]


# ---- LaTeX <-> plain text ------------------------------------------------------------------------------

def to_plain(latex: str) -> str:
    text = latex.replace(r"$\times$", "×").replace("$|$", "|").replace(r"\rupee", "₹")
    text = text.replace("---", "—").replace("--", "–")
    text = re.sub(r"\\([%&$#_])", r"\1", text)
    for _ in range(2):
        text = re.sub(r"\\textbf\{([^{}]*)\}", r"**\1**", text)
    text = re.sub(r"\\[a-zA-Z]+\s?", "", text).replace("{", "").replace("}", "").replace("~", " ")
    return re.sub(r"\s+", " ", text).strip()


def to_latex(plain: str) -> str:
    text = re.sub(r"[\\{}^~]", "", plain or "").strip()
    text = re.sub(r"([%&$#_])", r"\\\1", text)
    text = text.replace("—", "---").replace("–", "--").replace("₹", "INR~").replace("|", "$|$").replace("×", r"$\times$")
    return re.sub(r"\*\*(.+?)\*\*", r"\\textbf{\1}", text).replace("*", "")


def fix_glyphs(line: str) -> str:
    """What an ATS reads: the rupee sign extracts as '|' and the 'ff' ligature as one odd character."""
    line = line.replace(r"\rupee", "INR~")
    pieces = re.split(r"(\\[A-Za-z]+|https?://[^}\s]+)", line)
    return "".join(p if i % 2 else p.replace("ff", r"f\kern0pt f") for i, p in enumerate(pieces))


def _slug(header: str) -> str:
    word = re.sub(r"[^a-z0-9]", "", to_plain(header).split()[0].lower()) if header.strip() else "x"
    return word or "x"


# ---- reading the base resume ---------------------------------------------------------------------------

def parse(tex: str | None = None) -> dict[str, Any]:
    """Blocks of bullets (with ids) and the skills lines, as plain text."""
    tex = tex if tex is not None else base_tex()
    blocks: list[dict] = []
    skills: list[dict] = []
    section = header = ""
    kind = ""
    current: dict | None = None
    for line in tex.splitlines():
        s = line.strip()
        if m := re.match(r"\\section\{(.+?)\}", s):
            section, header, kind = m.group(1), m.group(1), "section"
        elif m := re.match(r"\\(entry|project)\{(.+?)\}", s):
            header, kind = m.group(2), m.group(1)
        elif s.startswith(r"\begin{bullets}"):
            current = {"slug": _slug(header), "header": to_plain(header), "kind": kind, "section": section,
                       "editable": section in REWRITABLE, "bullets": []}
        elif s.startswith(r"\end{bullets}") and current is not None:
            blocks.append(current)
            current = None
        elif current is not None and s.startswith(r"\item"):
            text = s[len(r"\item"):].strip()
            current["bullets"].append({"id": f"{current['slug']}-{len(current['bullets']) + 1}", "latex": text,
                                       "text": to_plain(text)})
        if section == "Technical Skills" and (m := re.search(r"\\textbf\{([^{}:]+):\}\s*(.*?)\s*(\\\\|\\par\})?\s*$", s)):
            skills.append({"label": m.group(1), "items": [i.strip() for i in re.split(r",(?![^()]*\))", to_plain(m.group(2)))
                                                                if i.strip()]})
    return {"blocks": blocks, "skills": skills}


def confirmed_skills() -> list[str]:
    """Skills Shlok confirmed in chat but that are not on his resume: one per resume, only when the JD names it."""
    data = tomllib.loads(SKILLS.read_text(encoding="utf-8"))
    return [s for line in data["line"] for s in line.get("confirmed", [])]


def skill_bank() -> dict[str, list[str]]:
    data = tomllib.loads(SKILLS.read_text(encoding="utf-8"))
    return {line["label"]: [*line.get("have", []), *line.get("confirmed", []), *line.get("stretch", [])]
            for line in data["line"]}


# ---- checking a plan -----------------------------------------------------------------------------------

def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


def _named(text: str) -> set[str]:
    """Acronyms and product-like names (SQL, Power BI, JIRA, SAP): the things a rewrite must not invent."""
    names = set(re.findall(r"\b[A-Z][A-Z0-9&/+.]{1,}\b", text))
    names |= {w.upper() for w in re.findall(r"\b[a-z]+[A-Z][A-Za-z]+\b", text)}  # camelCase brands
    return {n.strip(".").upper() for n in names}


GENERIC_TOOL_WORDS = {"presentations", "decks", "spreadsheets", "ppt", "git", "advanced excel", "google sheets"}


def _tool_terms() -> set[str]:
    return {n for names in ats.dictionary().get("tools", {}).values() for n in names} - GENERIC_TOOL_WORDS


def check_bullet(original: str, rewrite: str, allowed_names: set[str]) -> str:
    """'' when the rewrite says nothing the original does not; otherwise why it was refused."""
    if rewrite.count("**") % 2:
        return "unbalanced bold markers"
    new_numbers, old_numbers = _numbers(rewrite), _numbers(original)
    if new_numbers - old_numbers:
        return f"adds numbers {sorted(new_numbers - old_numbers)}"
    if old_numbers and len(new_numbers) < max(1, round(len(old_numbers) * 0.6)):
        return "drops most of the original's numbers"
    if len(rewrite) > len(original) * 1.12 + 12:
        return "longer than the original (the page must stay one page)"
    invented = _named(rewrite) - _named(original) - COMMON_ACRONYMS - allowed_names
    if invented:
        return f"names something the original does not: {', '.join(sorted(invented))}"
    plain_new, plain_old = ats.normalise(rewrite), ats.normalise(original)
    tools = [t for t in _tool_terms() if ats._has(plain_new, t) and not ats._has(plain_old, t)]
    if tools:
        return f"adds a tool the original does not use: {', '.join(sorted(tools))}"
    if NEVER.search(rewrite) and not NEVER.search(original):
        return "claims something Shlok never did (consulting, MBA, P&L ownership, people management)"
    return ""


def check_plan(plan: dict, parsed: dict | None = None, jd: str = "") -> tuple[dict, list[str]]:
    """The plan with every unsafe part removed, and a note for each removal."""
    parsed = parsed or parse()
    notes: list[str] = []
    bank = skill_bank()
    confirmed = {s.lower() for s in confirmed_skills()}
    # a confirmed tool may sit on a skills line, never inside a bullet: the bullet's work did not use it
    bank_names = {n for items in bank.values() for i in items if i.lower() not in confirmed for n in _named(i)}
    jd_text = ats.normalise(jd)
    used_confirmed: list[str] = []
    clean: dict[str, Any] = {"bullets": {}, "order": {}, "projects": [], "skills": {}, "headline": ""}
    by_id = {b["id"]: (block, b) for block in parsed["blocks"] for b in block["bullets"]}
    for bid, text in (plan.get("bullets") or {}).items():
        if bid not in by_id or not isinstance(text, str) or not text.strip():
            continue
        block, bullet = by_id[bid]
        if not block["editable"]:
            notes.append(f"{bid}: not an editable section, kept")
            continue
        allowed = _named(" ".join(b["text"] for b in block["bullets"])) | bank_names
        why = check_bullet(bullet["text"], text.strip(), allowed)
        if why:
            notes.append(f"{bid}: kept the original ({why})")
        elif text.strip() != bullet["text"]:
            clean["bullets"][bid] = text.strip()
    for block in parsed["blocks"]:
        ids = [b["id"] for b in block["bullets"]]
        wanted = (plan.get("order") or {}).get(block["slug"]) or []
        if block["editable"] and sorted(wanted) == sorted(ids) and wanted != ids:
            clean["order"][block["slug"]] = wanted
    projects = [b["slug"] for b in parsed["blocks"] if b["kind"] == "project"]
    if sorted(plan.get("projects") or []) == sorted(projects):
        clean["projects"] = plan["projects"]
    for line in parsed["skills"]:
        wanted = (plan.get("skills") or {}).get(line["label"])
        if not wanted:
            continue
        lookup = {s.lower(): s for s in bank.get(line["label"], [])}
        picked = [lookup[w.lower()] for w in wanted if isinstance(w, str) and w.lower() in lookup]
        refused = [w for w in wanted if isinstance(w, str) and w.lower() not in lookup]
        if refused:
            notes.append(f"skills '{line['label']}': not in the skills bank, left out: {', '.join(refused)}")
        picked = list(dict.fromkeys(picked))
        for skill in [p for p in picked if p.lower() in confirmed]:
            names = ats.dictionary().get("tools", {}).get(skill.lower(), [skill])
            if used_confirmed or not any(ats._has(jd_text, n) for n in names):
                picked.remove(skill)
                notes.append(f"skills: left out {skill} (a confirmed skill goes on only when the JD names it, "
                             f"one per resume{', already used ' + used_confirmed[0] if used_confirmed else ''})")
            else:
                used_confirmed.append(skill)
        while picked and len(line["label"]) + len(", ".join(picked)) > 104:
            picked.pop()
        if picked:
            clean["skills"][line["label"]] = picked
    headline = (plan.get("headline") or "").strip()
    if headline:
        vocab = ats.normalise(" ".join([b["text"] for blk in parsed["blocks"] for b in blk["bullets"]]
                                       + [blk["header"] for blk in parsed["blocks"]]
                                       + [i for items in bank.values() for i in items]
                                       + ["Founder's Office Strategy Operations IIT Guwahati Product Program Business "
                                          "Analyst Analytics Manager Management Planning Growth"])).split()
        stray = [w for w in ats.normalise(headline).split() if w not in vocab and w not in "|&/·-"]
        if len(headline) > 95 or _numbers(headline) or NEVER.search(headline) or stray:
            notes.append(f"headline refused ({'words not on the resume: ' + ', '.join(stray) if stray else 'too long or claims too much'})")
        else:
            clean["headline"] = headline
    return clean, notes


# ---- rendering and compiling ---------------------------------------------------------------------------

SQUEEZE = [  # tectonic's fonts set the page a little longer than Overleaf's pdflatex; each level is a bit tighter
    {"top=0.65cm, bottom=0.4cm": "top=0.5cm, bottom=0.25cm"},
    {"top=0.65cm, bottom=0.4cm": "top=0.45cm, bottom=0.2cm", "itemsep=0.7pt": "itemsep=0.3pt"},
    {"top=0.65cm, bottom=0.4cm": "top=0.4cm, bottom=0.15cm", "itemsep=0.7pt": "itemsep=0pt",
     r"\titlespacing*{\section}{0pt}{5pt}{3pt}": r"\titlespacing*{\section}{0pt}{3pt}{2pt}"},
    {"top=0.65cm, bottom=0.4cm": "top=0.35cm, bottom=0.12cm", "itemsep=0.7pt": "itemsep=0pt",
     r"\titlespacing*{\section}{0pt}{5pt}{3pt}": r"\titlespacing*{\section}{0pt}{2.5pt}{1.5pt}",
     r"\end{itemize}\vspace{2.6pt}": r"\end{itemize}\vspace{1.2pt}"},
    {"top=0.65cm, bottom=0.4cm": "top=0.3cm, bottom=0.1cm", "itemsep=0.7pt": "itemsep=0pt",
     "left=0.85cm, right=0.85cm": "left=0.75cm, right=0.75cm",
     r"\titlespacing*{\section}{0pt}{5pt}{3pt}": r"\titlespacing*{\section}{0pt}{2pt}{1pt}",
     r"\end{itemize}\vspace{2.6pt}": r"\end{itemize}\vspace{0.8pt}"},
]


def render(plan: dict, squeeze: int = 0, tex: str | None = None) -> str:
    tex = tex if tex is not None else base_tex()
    parsed = parse(tex)
    blocks = iter(parsed["blocks"])
    out: list[str] = []
    in_block = False
    in_body = False
    for line in tex.splitlines():
        s = line.strip()
        if s.startswith(r"\begin{document}"):
            in_body = True
        if s.startswith(r"\begin{bullets}"):
            block = next(blocks)
            out.append(line)
            by_id = {b["id"]: b for b in block["bullets"]}
            for bid in plan.get("order", {}).get(block["slug"]) or list(by_id):
                new = plan.get("bullets", {}).get(bid)
                out.append(fix_glyphs(r"\item " + (to_latex(new) if new else by_id[bid]["latex"])))
            in_block = True
            continue
        if in_block:
            if s.startswith(r"\end{bullets}"):
                in_block = False
                out.append(line)
            continue
        if (m := re.search(r"\\textbf\{([^{}:]+):\}", s)) and m.group(1) in plan.get("skills", {}):
            items = ", ".join(to_latex(i) for i in plan["skills"][m.group(1)])
            line = re.sub(r"(\\textbf\{[^{}:]+:\}\s*).*?(\s*(?:\\\\|\\par\})?\s*)$",
                          lambda mm: mm.group(1) + items + mm.group(2), line)
        if plan.get("headline") and s.startswith(r"\end{center}") and out and "faPhone" in out[-1]:
            out.append(fix_glyphs(r"  \\[0.7mm]{\small " + to_latex(plan["headline"]) + "}"))
        out.append(fix_glyphs(line) if in_body else line)
    tex_out = "\n".join(out) + "\n"
    if plan.get("projects"):
        tex_out = _reorder_projects(tex_out, plan["projects"])
    # Under tectonic (XeTeX) this line switches to a family with no bold or small caps: every \\textbf and
    # section title came out regular. Without it XeTeX's Latin Modern has both, as on Overleaf.
    tex_out = tex_out.replace(r"\fontfamily{cmr}\selectfont", "")
    for old, new in SQUEEZE[min(squeeze, len(SQUEEZE) - 1)].items():
        tex_out = tex_out.replace(old, new)
    return tex_out


def _reorder_projects(tex: str, order: list[str]) -> str:
    lines = tex.split("\n")
    starts = [i for i, l in enumerate(lines) if l.strip().startswith(r"\project{")]
    if not starts:
        return tex
    end = next(i for i in range(starts[-1], len(lines)) if lines[i].strip().startswith((r"\vspace{-2mm}", r"\section")))
    chunks = {}
    for n, start in enumerate(starts):
        stop = starts[n + 1] if n + 1 < len(starts) else end
        header = re.match(r"\s*\\project\{(.+?)\}", lines[start]).group(1)
        body = lines[start:stop]
        while body and not body[-1].strip():
            body.pop()
        chunks[_slug(header)] = body
    if sorted(chunks) != sorted(order):
        return tex
    middle: list[str] = []
    for slug in order:
        middle += chunks[slug] + [""]
    return "\n".join(lines[:starts[0]] + middle + lines[end:])


def compile_pdf(tex: str) -> tuple[bytes, int | None, str]:
    """(pdf bytes, page count, text a parser reads). Needs tectonic; pdfinfo/pdftotext when present."""
    tectonic = shutil.which("tectonic")
    if not tectonic:
        raise RuntimeError("tectonic is not installed (brew install tectonic; the GitHub workflow installs it)")
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "resume.tex"
        src.write_text(tex, encoding="utf-8")
        done = subprocess.run([tectonic, "-X", "compile", "--outdir", tmp, str(src)], capture_output=True,
                              text=True, timeout=300)
        pdf = Path(tmp) / "resume.pdf"
        if done.returncode != 0 or not pdf.exists():
            raise RuntimeError("LaTeX did not compile: " + (done.stderr or done.stdout)[-600:])
        data = pdf.read_bytes()
        pages: int | None = None
        if shutil.which("pdfinfo"):
            info = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
            found = re.search(r"Pages:\s+(\d+)", info)
            pages = int(found.group(1)) if found else None
        text = ""
        if shutil.which("pdftotext"):
            text = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True).stdout
    return data, pages, text


def _topic(text: str, words: int = 6) -> str:
    plain = re.sub(r"\*\*", "", text).split()
    return " ".join(plain[:words]) + ("..." if len(plain) > words else "")


def describe_changes(parsed: dict, plan: dict, base: dict, tailored: dict) -> list[str]:
    """What the tailored resume changed, in plain words, for the top of the job's page (Shlok, 2026-11-30:
    "highlight the changes you made to the resume in the opening itself as bullet points")."""
    out: list[str] = []
    if plan.get("headline"):
        out.append(f"Headline added under your name: \"{plan['headline']}\"")
    by_id = {b["id"]: (blk, b) for blk in parsed["blocks"] for b in blk["bullets"]}
    for bid, new in (plan.get("bullets") or {}).items():
        blk, old = by_id[bid]
        old_n, new_n = ats.normalise(to_plain(old["text"])), ats.normalise(to_plain(new))
        old_words = set(old_n.split())
        added = [w for w in dict.fromkeys(new_n.split()) if w not in old_words and w not in ats.STOP and len(w) > 2]
        gained = [t for t in tailored.get("matched", []) if not ats._has(old_n, t) and ats._has(new_n, t)]
        what = (f", now says {', '.join(gained[:4])}" if gained else
                f", new words: {', '.join(added[:6])}" if added else ", same words in a new order")
        out.append(f"{blk['header'].split()[0]}: reworded \"{_topic(old['text'])}\"{what}")
    for blk in parsed["blocks"]:
        order = (plan.get("order") or {}).get(blk["slug"])
        if order and order[0] != blk["bullets"][0]["id"]:
            out.append(f"{blk['header'].split()[0]}: \"{_topic(by_id[order[0]][1]['text'])}\" moved to the top")
    projects = [b for b in parsed["blocks"] if b["kind"] == "project"]
    if plan.get("projects") and projects and plan["projects"][0] != projects[0]["slug"]:
        first = next(b for b in projects if b["slug"] == plan["projects"][0])
        out.append(f"Projects: {first['header'].split(' (')[0]} moved to the top")
    before = {line["label"]: line["items"] for line in parsed["skills"]}
    confirmed = {s.lower() for s in confirmed_skills()}
    for label, items in (plan.get("skills") or {}).items():
        added = [i for i in items if i not in before.get(label, [])]
        dropped = [i for i in before.get(label, []) if i not in items]
        if added or dropped:
            parts = [f"added {', '.join(added)}" if added else "", f"left out {', '.join(dropped)}" if dropped else ""]
            out.append(f"Skills, {label}: " + "; ".join(p for p in parts if p))
        for item in added:
            if item.lower() in confirmed:
                out.append(f"New skill you confirmed: {item} (the JD asks for it)")
    gained = [t for t in tailored.get("matched", []) if t not in base.get("matched", [])]
    if gained:
        out.append(f"Keywords the ATS now finds: {', '.join(gained[:10])}")
    return out or ["No changes: your base resume already fits this job best."]


def fit(plan: dict) -> tuple[bytes, int | None, str]:
    """Compile at the loosest spacing that still gives one page (the last level if none does)."""
    for squeeze in range(len(SQUEEZE)):
        pdf, pages, text = compile_pdf(render(plan, squeeze))
        if pages in (None, 1):
            break
    return pdf, pages, text


def build(plan: dict, jd: str, title: str = "") -> dict[str, Any]:
    """Check, render, compile to one page and score. Returns pdf bytes, scores and notes."""
    parsed = parse()
    clean, notes = check_plan(plan, parsed, jd)
    base_pdf, base_pages, base_text = fit({})
    base = ats.score(base_text or "\n".join(b["text"] for blk in parsed["blocks"] for b in blk["bullets"]), jd,
                     title, base_pages)
    attempt = dict(clean)
    for step in range(len(SQUEEZE) + 1 + len(clean["bullets"])):
        squeeze = min(step, len(SQUEEZE) - 1)
        if step == len(SQUEEZE) and attempt.get("headline"):
            attempt = {**attempt, "headline": ""}
            notes.append("headline left out to keep one page")
        elif step > len(SQUEEZE) and attempt["bullets"]:
            longest = max(attempt["bullets"], key=lambda b: len(attempt["bullets"][b]))
            attempt = {**attempt, "bullets": {k: v for k, v in attempt["bullets"].items() if k != longest}}
            notes.append(f"{longest}: kept the original to keep one page")
        pdf, pages, text = compile_pdf(render(attempt, squeeze))
        if pages in (None, 1):
            break
    else:
        pdf, pages, text, attempt = base_pdf, base_pages, base_text, {}
        notes.append("could not fit the tailored version on one page; this is the base resume")
    tailored = ats.score(text or json.dumps(attempt), jd, title, pages)
    return {"pdf": pdf, "pages": pages, "text": text, "plan": attempt, "notes": notes,
            "score": tailored["score"], "base_score": base["score"], "parts": tailored["parts"],
            "matched": tailored["matched"], "missing": tailored["missing"], "format": tailored["format"],
            "changes": len(attempt.get("bullets", {})),
            "change_list": describe_changes(parsed, attempt, base, tailored)}


# ---- writing the plan with the free model --------------------------------------------------------------

def prompt(jd: str, title: str, company: str) -> str:
    parsed = parse()
    blocks = [{"slug": b["slug"], "header": b["header"], "editable": b["editable"],
               "bullets": [{"id": x["id"], "text": x["text"]} for x in b["bullets"]]}
              for b in parsed["blocks"] if b["editable"]]
    base_text = " ".join(x["text"] for b in parsed["blocks"] for x in b["bullets"])
    gaps = ats.score(base_text, jd, title)["missing"]
    profile = tomllib.loads((ROOT / "config" / "profile.toml").read_text(encoding="utf-8"))
    return PROMPT.read_text(encoding="utf-8").format(
        title=title or "(not given)", company=company or "(not given)", jd=jd[:9000],
        blocks=json.dumps(blocks, ensure_ascii=False, indent=1),
        skills=json.dumps(skill_bank(), ensure_ascii=False, indent=1),
        confirmed=", ".join(confirmed_skills()) or "(none)",
        gaps=", ".join(gaps) or "(none)", never=", ".join(profile["positioning"]["never_claim"]))


def write_plan(jd: str, title: str, company: str) -> tuple[dict, str]:
    from . import llm
    settings = load_config("settings")["llm"]
    reply = llm.generate(prompt(jd, title, company), model=llm.chain(settings["judge_models"]), json_mode=True,
                         temperature=0.2, max_tokens=6000)
    plan = llm.parse_json(reply.text)
    if not isinstance(plan, dict):
        raise ValueError("the model did not return a JSON object")
    return plan, reply.model


def pdf_path(lead_id: str) -> Path:
    return store.DATA_DIR / "resumes" / f"{lead_id}.pdf"


def save(lead_id: str, result: dict, by: str) -> dict:
    """Store the PDF on the data branch and a summary on the lead, in one transaction."""
    summary = {"made_at": now_iso(), "by": by, "base": base_hash(), "score": result["score"],
               "base_score": result["base_score"], "missing": result["missing"][:10], "changes": result["changes"],
               "change_list": result.get("change_list", [])[:14], "pages": result["pages"], "pdf": f"resumes/{lead_id}.pdf", "notes": result["notes"][:12],
               "headline": result["plan"].get("headline", "")}

    def change() -> dict:
        leads = store.load("leads")
        lead = store.find(leads["leads"], lead_id)
        if not lead:
            raise KeyError(lead_id)
        target = pdf_path(lead_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(result["pdf"])
        lead["resume"] = summary
        store.add_timeline(lead, by, "resume tailored", f"ATS {result['base_score']} -> {result['score']}")
        store.save("leads", leads)
        return summary

    return store.transact(change, f"resume: tailored for {lead_id}")


def queue(limit: int) -> list[dict]:
    current = base_hash()
    leads = [l for l in store.load("leads")["leads"]
             if l.get("type") == "job" and l.get("stage") == "qualified" and l.get("open") is not False
             and not l.get("applied_at") and ((l.get("resume") or {}).get("base") != current
                                              or "change_list" not in l["resume"])]  # made before 2026-11-30
    leads.sort(key=lambda l: -((l.get("score") or {}).get("total") or 0))
    return leads[:limit]


def run(limit: int = 15) -> dict[str, Any]:
    """GitHub worker: tailor resumes for the best qualified jobs that do not have one for this base yet."""
    from . import llm
    from .research import posting_text
    stats = {"tailored": 0, "no_posting": 0, "failed": 0, "out_of_quota": 0}
    for lead in queue(limit):
        jd, url = posting_text(lead)
        if not jd:
            jd = lead.get("jd") or ""
        if len(jd) < 300:
            stats["no_posting"] += 1
            continue
        try:
            plan, model = write_plan(jd, lead.get("title", ""), lead.get("company", ""))
            result = build(plan, jd, lead.get("title", ""))
            save(lead["id"], result, f"resume-tailor ({model})")
            stats["tailored"] += 1
        except llm.LlmUnavailable:
            stats["out_of_quota"] += 1
            break
        except (llm.LlmError, ValueError, RuntimeError, KeyError) as exc:
            stats["failed"] += 1
            store.open_issue("resume-tailor", f"could not tailor the resume for {lead['id']}", str(exc)[:400],
                             key=f"resume-fail:{lead['id']}")
    store.log_run("resume-tailor", stats["failed"] == 0,
                  f"tailored {stats['tailored']} resumes; {stats['no_posting']} without a readable posting; "
                  f"{stats['failed']} failed" + ("; free models out of quota" if stats["out_of_quota"] else ""), stats)
    return stats
