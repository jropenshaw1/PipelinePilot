# fit_analysis_engine.py — PipelinePilot fit analysis engine
#
# Three actions, each started by the owner (ADR-017):
#   - Run Fit Analysis: one Claude API call returns the fit analysis. Writes
#       - _review/fit_result.json     (the parsed result, read by the two actions below)
#       - fit_analysis.md             (YAML → SQLite index)
#       - FitAnalysis_{Company}.docx
#   - Tailor Resume: one call tailors the resume from the master and the
#     approved pool; Python checks every line against its sources (ADR-015). Writes
#       - {owner}_resume_{Company}.docx
#       - _review/TRACE_DO-NOT-UPLOAD-{owner}_resume_{Company}.md  (ADR-015 review
#         trace; in a subfolder so a file picker never offers it beside the resume)
#   - Write Cover Letter: one call writes the letter from the tailored resume
#     in the folder; with none there it stops (ADR-017 Amendment 1). Writes
#       - {owner}_coverletter_{Company}.docx
#   The two upload files use short names because some ATS upload forms reject
#   long file names (ADR-015 amendment, 2026-11-04). {owner} is the file_owner
#   config value; blank gives resume_{Company}.docx and coverletter_{Company}.docx.
#
# Each action runs in a background thread. Never blocks the UI.

import copy
import json
import math
import os
import re
import shutil
import threading
import yaml
from datetime import date, datetime, timezone
from pathlib import Path

import database
import vault
from models import DEFAULT_JFA_MODEL
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor


# ─────────────────────────────────────────────
# Filename sanitization
# Mirrors filesystem.py sanitize_component():
# strips spaces, commas, periods, slashes,
# ampersands, and any non-alphanumeric chars.
# ─────────────────────────────────────────────

_STRIP_CHARS = re.compile(r"[&,./\\]")
_KEEP_CHARS  = re.compile(r"[^A-Za-z0-9\-]")


def _sanitize(text: str) -> str:
    text = text.strip().replace(" ", "")
    text = _STRIP_CHARS.sub("", text)
    text = _KEEP_CHARS.sub("", text)
    return text


# Longest company and owner parts in an upload file name. At both caps the
# longest name is 12 + 1 + 11 + 1 + 20 + 5 = 50 characters (cover letter);
# with an 8-character owner, 46.
COMPANY_NAME_CAP = 20
OWNER_NAME_CAP = 12


def upload_file_name(kind: str, company: str, owner: str = "") -> str:
    """{owner}_{kind}_{Company}.docx for the files uploaded to applications
    (kind is "resume" or "coverletter"). The company part is sanitized and cut
    to COMPANY_NAME_CAP characters and the owner to OWNER_NAME_CAP; a blank
    owner drops the prefix. Any owner value is read as text, so a number in
    the config cannot stop a run partway through."""
    owner = _sanitize(str(owner or "")).lower()[:OWNER_NAME_CAP]
    stem = f"{kind}_{_sanitize(company)[:COMPANY_NAME_CAP]}"
    return f"{owner}_{stem}.docx" if owner else f"{stem}.docx"


def upload_file_dates(folder_path, company: str, owner: str = "") -> dict:
    """ADR-018: when the tailored resume and the cover letter in this folder
    were last written. {"resume": "YYYY-MM-DD" or None, "coverletter": the same},
    read from the files under their upload names, local time. The folder is the
    source of truth, so nothing is stored. A missing folder or file gives None."""
    dates = {}
    for kind in ("resume", "coverletter"):
        try:
            path = Path(folder_path) / upload_file_name(kind, company, owner)
            dates[kind] = (date.fromtimestamp(path.stat().st_mtime).isoformat()
                           if path.is_file() else None)
        except (OSError, TypeError, ValueError, AttributeError, OverflowError):
            dates[kind] = None
    return dates


# ─────────────────────────────────────────────
# Config
# ─────────────────────────────────────────────

# Output ceiling per call. With Opus 5.5 it covers thinking plus the JSON
# (ADR-016 Decision 5); tokens are billed only as used.
MAX_TOKENS = 32000


def resolve_model(value) -> str:
    """The one model resolution point (ADR-016): blank means the default."""
    text = (value or "").strip() if isinstance(value, str) else ""
    return text or DEFAULT_JFA_MODEL


def _create_message(client, **kwargs):
    """Send one request as a stream and return the final Message. The SDK
    refuses non-streaming requests whose max_tokens could run past ten
    minutes, and MAX_TOKENS (thinking plus JSON) is in that range."""
    with client.messages.stream(**kwargs) as stream:
        return stream.get_final_message()


def _response_text(message) -> str:
    """Text of an API response, selected by block type (thinking blocks may
    come first, ADR-016 Decision 5). A response cut off by max_tokens is
    reported as such, not as invalid JSON."""
    if getattr(message, "stop_reason", None) == "max_tokens":
        raise RuntimeError(
            "The model ran out of output tokens before finishing its response.\n\n"
            "Run the analysis again. If it happens again, the output limit needs raising."
        )
    text = "".join(b.text for b in (message.content or [])
                   if getattr(b, "type", None) == "text")
    if not text.strip():
        raise RuntimeError("The API response contained no text.")
    return text

# Input caps (ADR-015 §9, Amendment 3). Neither input is ever truncated: a
# longer master or a longer JD stops the run before any API call, so every
# assessment that completes saw the whole JD.
# The JD limit is an operational guardrail against a mis-pasted file, sized to
# the JD lengths seen in practice; it is not a model-capacity or token bound.
# Provider request-size errors are still reported as ordinary API errors.
RESUME_MAX_CHARS = 20000
JD_MAX_CHARS = 40000


class InputLimitError(RuntimeError):
    """An input over its ADR-015 §9 cap. Raised before any API call or file
    write; the message names the size and the limit. Neither input is truncated."""

# Stage definitions for the progress dialog, one list per action (ADR-017).
# Each tuple: (stage_id, display_label, subtitle)
FIT_STAGES = [
    ("read_inputs",     "Read Inputs",      "JD + Resume"),
    ("api_call",        "AI Analysis",      "Fit analysis (single call)"),
    ("fit_summary",     "Fit Summary",      "Score + alignment report"),
]
RESUME_STAGES = [
    ("read_inputs",     "Read Inputs",      "JD + Resume + saved fit result"),
    ("resume",          "Tailored Resume",  "Tailor, check, publish"),
]
COVER_LETTER_STAGES = [
    ("read_inputs",       "Read Inputs",           "JD + Resume + saved fit result"),
    ("cover_letter_call", "Cover Letter Call",     "One model call"),
    ("cover_letter",      "Cover Letter Document", "Write the letter"),
]

# ─────────────────────────────────────────────
# Personal context skill loader
# Reads a SKILL.md from disk and strips YAML
# frontmatter, returning only the body text.
# Returns empty string silently if path is
# not configured, missing, or unreadable.
# ─────────────────────────────────────────────

def _load_context_skill(skill_path: str) -> str:
    """Load personal context from a SKILL.md file if path is configured."""
    if not skill_path or not skill_path.strip():
        return ""
    path = Path(skill_path.strip())
    if not path.exists():
        return ""
    try:
        content = path.read_text(encoding="utf-8")
        # Strip YAML frontmatter block (--- ... ---)
        if content.startswith("---"):
            parts = content.split("---", 2)
            if len(parts) >= 3:
                content = parts[2].strip()
        return content
    except Exception:
        return ""


# ─────────────────────────────────────────────
# Prompts — single call returns full JSON
# ─────────────────────────────────────────────

SYSTEM_PROMPT = """You are a senior career fit analyst using a dual-voice framework.

You hold two perspectives simultaneously:
- Advocate: Finds the best honest case for the candidacy. Highlights transferable skills, reframes experience positively.
- Auditor: Tells the hard truth. Where gaps are real, where the candidate would be stretching credibility.

Scoring scale:
0.0–0.3: Significant gaps. Long shot.
0.4–0.6: Partial fit. Gaps exist but may be addressable.
0.7–0.8: Strong fit. Minor gaps or growth areas.
0.9–1.0: Near-perfect alignment. (Be suspicious — recheck.)

Never inflate a score to be encouraging. Use 0.05 increments only (0.55, 0.70, 0.80 — never 0.67 or 0.83).

IMPORTANT — Degree requirements: Many JDs state "Bachelor's degree OR equivalent combination of education and experience."
This is NOT a hard degree requirement.
Treat "equivalent combination" language as satisfied by extensive relevant experience.
Only flag degree_required as a genuine gap if the JD explicitly states the degree is mandatory with no equivalency option.

You must respond with a JSON object and nothing else. No markdown, no preamble.
The JSON must have exactly this structure:
{
  "role_summary": "2-3 sentence summary of the role",
  "fit_score": 0.00,
  "score_justification": "One sentence explaining the score",
  "alignment": [
    {"area": "area name", "detail": "how experience maps"}
  ],
  "gaps": [
    {"area": "gap area", "severity": "minor|moderate|significant", "detail": "specific gap description"}
  ],
  "advocate_case": "Best honest argument for applying",
  "auditor_case": "Honest risks and concerns",
  "next_steps": ["step 1", "step 2", "step 3"]
}"""

# ─────────────────────────────────────────────
# Cover letter prompt (ADR-017 Decision 4). The cover letter instructions, the
# voice bans, the job title rule, the self-check and the contact rule are the
# text that used to sit in SYSTEM_PROMPT, unchanged. The SOURCE RULE is new:
# the letter is written from the resume the owner will submit.
# ─────────────────────────────────────────────

COVER_LETTER_SOURCE_RULE = (
    "The RESUME in this request is the only source for the candidate's experience, "
    "accomplishments, numbers and tools. The fit analysis notes show where to place "
    "emphasis. If they mention something the resume does not contain, leave it out. "
    "The personal context governs voice and contact details and does not add "
    "accomplishments the resume lacks."
)

COVER_LETTER_PROMPT = """You write a cover letter for one job application. The user message gives the
candidate's resume, the company and role, notes from a fit analysis, and the job description.

SOURCE RULE: """ + COVER_LETTER_SOURCE_RULE + """

Cover letter: Write a full, specific, professional cover letter (3-4 paragraphs). No placeholders.
Reference actual accomplishments from the resume.

HARD VOICE BANS — these are enforcement rules, not style suggestions. A violation means rewrite the sentence before returning the JSON.

1. No generic openers. Banned phrases: "I am writing to express my interest in," "I am excited to apply for," "I am pleased to submit my application for," and any variant that announces the act of applying. Open with substance — a specific accomplishment or a concrete claim the candidate brings. The opening sentence must contain a fact about the candidate, not a fact about the application.

2. No superlative matching. Do NOT write any sentence whose purpose is to claim alignment between the candidate and the role, company, or stated needs. Banned patterns include: "aligns with," "aligns directly with," "aligns perfectly with," "represents exactly," "is an ideal match for," "uniquely positioned to," "precisely the kind of," "is a natural fit for," "essential for," "required to," "needed for," "proven track record of," and all synonym variations. The rule is structural: any sentence that tells the reader the candidate matches, fits, maps to, demonstrates, or proves readiness for the role is a violation. State the accomplishment. Stop. Let the reader draw the connection.

3. Stay in the candidate's lane. Write what the candidate brings, not what the company needs. Do NOT speculate about what the company "requires," "needs," "is looking for," or "seeks." Do NOT invent a gap and frame the candidate as filling it. Do NOT write "[Company] seeks..." or "[Company]'s need for..." or "to address your..." — the hiring team wrote the JD; they know their needs. If a documented JD requirement is directly relevant, reference it once with tentative framing ("the JD notes...," "the role calls for...") rather than confident framing. Default to silence on company needs.

4. No generic closers. Banned: "contribute to [Company]'s continued growth," "contribute to your operational excellence," "help [Company] achieve its goals," "be a valuable addition to your team," and any variant that promises vague future contribution. Close with something specific the candidate wants to discuss or a direct statement of interest — not a platitude about the company's future.

5. No em dashes anywhere in the cover letter. Use commas, colons, or new sentences.

CRITICAL — Job title accuracy: The authoritative job title is provided at the top of the user message as COMPANY and ROLE. Use the ROLE value verbatim when referencing the position in the cover letter. Do not paraphrase, shorten, reword, or infer a different title from the JD text.

Self-check before returning JSON: Scan the generated cover_letter field for violations of bans 1-5 above. Specifically check:
1. Does the opening sentence contain a fact about the candidate (not "I am writing to express...")?  
2. Are there any superlative matching phrases ("aligns with," "demonstrates," "uniquely positioned to")?  
3. Does any sentence speculate about what the company needs or is looking for?  
4. Does the closing avoid generic promises ("contribute to your growth," "be a valuable addition")?  
5. Are there any em dashes in the letter?

If any violation is found, rewrite the affected sentence before returning the JSON. A violation that survives to the response is a failure of this task.

Candidate contact: If the PERSONAL CONTEXT section below contains contact details (full name,
email, phone, location, LinkedIn), extract them and populate the candidate_contact object in
the JSON response. The personal context is the authoritative source for these values — do NOT
parse them from the resume. If personal context is absent or a specific field is missing,
return an empty string for that field.

You must respond with a JSON object and nothing else. No markdown, no preamble.
The JSON must have exactly this structure:
{
  "cover_letter": "Full cover letter text, professional, 3-4 paragraphs, no placeholders",
  "candidate_contact": {
    "name": "Full name from personal context, or empty string",
    "email": "Email from personal context, or empty string",
    "phone": "Phone from personal context, or empty string",
    "location": "City and state from personal context, or empty string",
    "linkedin": "LinkedIn URL from personal context, or empty string"
  }
}"""


# ─────────────────────────────────────────────
# Text extraction
# ─────────────────────────────────────────────

def _read_text_file(path: Path) -> str:
    """Read a text file, falling back to latin-1 if UTF-8 decoding fails.
    Handles Windows-1252 characters common in LinkedIn/browser copy-paste.
    """
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_text(encoding="latin-1")


def extract_docx_text(path: Path) -> str:
    doc = Document(str(path))
    parts = []
    for para in doc.paragraphs:
        if para.text.strip():
            parts.append(para.text.strip())
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                if cell.text.strip():
                    parts.append(cell.text.strip())
    return "\n".join(parts)


def find_jd_file(folder_path: Path) -> Path:
    name = folder_path.name
    skip = ("resume", "cover", "interview", "fitanalysis", "interviewguide")

    candidates = [
        folder_path / f"JD_{name}.docx",
        *folder_path.glob("JD_*.docx"),
        *[f for f in folder_path.glob("*.docx")
          if not any(s in f.name.lower().replace("_", "") for s in skip)],
        *folder_path.glob("*.txt"),
    ]
    for c in candidates:
        if c.exists():
            return c

    raise FileNotFoundError(
        f"No job description file found in {name}.\n\n"
        "Paste the job description into the JD document in the opportunity folder, then try again."
    )


# ─────────────────────────────────────────────
# API call
# company and role are passed explicitly so the model has the authoritative
# values as named facts — not something it must infer from JD text.
# ─────────────────────────────────────────────

def _call_api(client, jd_text: str, resume_text: str, company: str, role: str,
              personal_context: str = "", *, model: str) -> dict:
    effective_prompt = SYSTEM_PROMPT
    if personal_context:
        effective_prompt = (
            SYSTEM_PROMPT
            + "\n\n---\n\n# PERSONAL CONTEXT\n\n"
            + personal_context
            + "\n\n---"
        )
    # Prompt caching: system prompt + personal context cached via explicit
    # breakpoint. Resume cached as a separate user message so back-to-back
    # JFA runs (same resume, different JDs) get cache hits on the stable
    # prefix. Only the final user message (company/role/JD) is processed
    # fresh on runs 2+. 5-minute TTL refreshes on each hit.
    message = _create_message(
        client,
        model=model,
        max_tokens=MAX_TOKENS,
        system=[{
            "type": "text",
            "text": effective_prompt,
            "cache_control": {"type": "ephemeral"}
        }],
        messages=[
            {"role": "user", "content": [{
                "type": "text",
                "text": f"RESUME:\n{resume_text}",
                "cache_control": {"type": "ephemeral"}
            }]},
            {"role": "assistant", "content": "Resume and context received. Provide the company, role, and job description."},
            {"role": "user", "content": (
                f"COMPANY: {company}\n"
                f"ROLE: {role}\n\n"
                f"JOB DESCRIPTION:\n{jd_text}"
            )}
        ]
    )
    raw = _response_text(message).strip()
    raw = re.sub(r"^```json\s*", "", raw)
    raw = re.sub(r"```$", "", raw.strip())
    try:
        result = json.loads(raw.strip())
    except json.JSONDecodeError as e:
        raise RuntimeError(f"API returned invalid JSON: {e}\n\nFirst 500 chars:\n{raw[:500]}")

    # Snap fit_score to 0.05 increments. A missing or non-numeric score is left
    # as it is, so require_fit_fields() reports it instead of a default hiding it.
    if isinstance(result, dict) and not fit_result_problems(result, {"fit_score": (int, float)}):
        result["fit_score"] = round(round(float(result["fit_score"]) / 0.05) * 0.05, 2)

    return result


# ─────────────────────────────────────────────
# Saved fit result (ADR-017 Decision 2)
# _review/fit_result.json holds the parsed fit analysis so Tailor Resume and
# Write Cover Letter can run later without a second fit call. Readers check
# the fields they use before the vault is touched; extra keys are ignored and
# there is no version field.
# ─────────────────────────────────────────────

FIT_RESULT_NAME = "fit_result.json"

# field -> accepted type(s). The fit files read all of them; the later actions
# read the subsets below.
FIT_FIELDS = {
    "fit_score": (int, float),
    "role_summary": str,
    "score_justification": str,
    "advocate_case": str,
    "auditor_case": str,
    "alignment": list,
    "gaps": list,
}
TAILORING_FIELDS = {k: FIT_FIELDS[k] for k in ("alignment", "gaps")}
COVER_LETTER_FIELDS = {k: FIT_FIELDS[k] for k in ("alignment", "gaps", "advocate_case")}

NO_FIT_RESULT = "Run Fit Analysis first. This opportunity has no saved fit result."
BAD_FIT_RESULT = ("The saved fit result for this opportunity is damaged or incomplete. "
                  "Run Fit Analysis again.")


def fit_result_problems(result, fields: dict) -> list[str]:
    """Why `result` cannot be used: [] when it is an object holding every field
    in `fields` with the right type. Empty lists are valid; extra keys are ignored."""
    if not isinstance(result, dict):
        return ["the result is not a JSON object"]
    problems = []
    for name, kind in fields.items():
        if name not in result:
            problems.append(f"{name} is missing")
        elif isinstance(result[name], bool) or not isinstance(result[name], kind):
            want = "a list" if kind is list else "text" if kind is str else "a number"
            problems.append(f"{name} is not {want}")
    return problems


def require_fit_fields(result) -> None:
    """ADR-017 Decision 1: the fit response is checked before anything is
    written, so a response that parses but lacks a field never replaces a saved
    result or reaches SQLite."""
    problems = fit_result_problems(result, FIT_FIELDS)
    if problems:
        raise RuntimeError(
            "The fit analysis response is missing required fields or has the wrong "
            "type for them: " + "; ".join(problems) + ".\n\nNothing was written and "
            "nothing from an earlier run was replaced. Run Fit Analysis again."
        )


def fit_result_path(folder_path) -> Path:
    return Path(folder_path) / TRACE_DIR / FIT_RESULT_NAME


def write_fit_result(folder_path, result: dict, *, model: str) -> Path:
    """Stage the result as fit_result.json.new, then replace the file in one
    step. The caller has already created _review/."""
    out = fit_result_path(folder_path)
    saved = dict(result)
    saved["model"] = model
    saved["generated_date"] = date.today().isoformat()
    _write_replacing(out, json.dumps(saved, ensure_ascii=False, indent=1))
    return out


def load_fit_result(folder_path, fields: dict) -> dict:
    """The saved fit result, checked for the fields the calling action reads.
    Raises RuntimeError with the owner-facing message; called before the vault."""
    path = fit_result_path(folder_path)
    if not path.exists():
        raise RuntimeError(NO_FIT_RESULT)
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise RuntimeError(f"{BAD_FIT_RESULT}\n\n({path.name}: {e})")
    problems = fit_result_problems(result, fields)
    if problems:
        raise RuntimeError(f"{BAD_FIT_RESULT}\n\n({path.name}: {'; '.join(problems)})")
    return result


def _write_replacing(out: Path, text: str) -> None:
    """Write text to {name}.new, then replace the file in one step. On failure
    the staging file is removed and the earlier file, if any, is untouched."""
    out = Path(out)
    new = out.with_name(out.name + ".new")
    try:
        new.write_text(text, encoding="utf-8")
        _replace(new, out)
    except OSError:
        _safe_unlink(new)
        raise


# ─────────────────────────────────────────────
# Cover letter call (ADR-017 Decision 4)
# ─────────────────────────────────────────────

def _cover_letter_request(jd_text: str, resume_text: str, company: str, role: str,
                          saved: dict) -> str:
    notes = {k: saved.get(k) for k in COVER_LETTER_FIELDS}
    return (
        f"COMPANY: {company}\n"
        f"ROLE: {role}\n\n"
        f"RESUME:\n{resume_text}\n\n"
        "FIT ANALYSIS NOTES (emphasis only; the RESUME above is the source for "
        "every claim about the candidate):\n"
        f"{json.dumps(notes, ensure_ascii=False)}\n\n"
        f"JOB DESCRIPTION:\n{jd_text}"
    )


def _call_cover_letter_api(client, jd_text: str, resume_text: str, company: str, role: str,
                           saved: dict, personal_context: str = "", *, model: str) -> dict:
    """One call that returns {"cover_letter", "candidate_contact"}. Raises
    before anything is written when the response has no letter text."""
    system = COVER_LETTER_PROMPT
    if personal_context:
        system += "\n\n---\n\n# PERSONAL CONTEXT\n\n" + personal_context + "\n\n---"
    message = _create_message(
        client,
        model=model,
        max_tokens=MAX_TOKENS,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user",
                   "content": _cover_letter_request(jd_text, resume_text, company, role, saved)}],
    )
    raw = _response_text(message).strip()
    raw = re.sub(r"^```json\s*", "", raw)
    raw = re.sub(r"```$", "", raw.strip())
    try:
        letter = json.loads(raw.strip())
    except json.JSONDecodeError as e:
        raise RuntimeError(f"API returned invalid JSON: {e}\n\nFirst 500 chars:\n{raw[:500]}")
    text = letter.get("cover_letter") if isinstance(letter, dict) else None
    if not isinstance(text, str) or not text.strip():
        raise RuntimeError(
            "The cover letter response had no letter text.\n\nNothing was written; "
            "an earlier cover letter, if there is one, is unchanged. Run Write Cover "
            "Letter again."
        )
    if not isinstance(letter.get("candidate_contact"), dict):
        letter["candidate_contact"] = {}
    return letter


# ─────────────────────────────────────────────
# Document helpers (match Streamlit styling)
# ─────────────────────────────────────────────

def _heading(doc, text, level=1, color=None):
    p = doc.add_paragraph()
    p.style = f"Heading {level}"
    run = p.add_run(text)
    if color:
        run.font.color.rgb = RGBColor(*color)
    return p


def _body(doc, text):
    p = doc.add_paragraph(text)
    p.style = "Normal"
    return p


def _bullet(doc, text):
    return doc.add_paragraph(text, style="List Bullet")


# ─────────────────────────────────────────────
# Document properties (ADR-015 Amendment 6 E1)
# ─────────────────────────────────────────────

_CLEARED_PROPERTIES = ("comments", "title", "subject", "keywords", "category",
                       "content_status", "identifier", "version")


def clean_properties(doc, author: str) -> None:
    """Document (core) properties of a generated file: the owner as Author and
    Last Modified By, created and modified now, revision 1, and no comment,
    title, tags or status. No tool name or run_id is left in them."""
    cp = doc.core_properties
    cp.author = author
    cp.last_modified_by = author
    for field in _CLEARED_PROPERTIES:
        setattr(cp, field, "")
    now = datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)
    cp.created = now          # python-docx's template says 2013-12-23
    cp.modified = now
    cp.revision = 1


# Never the owner: python-docx's default Author and Word's placeholders.
_PLACEHOLDER_AUTHORS = {"python-docx", "un-named", "unnamed", "unknown", "user", "author"}


def _owner_from(cp) -> str:
    """The owner's name from a master's properties: Author, which the owner sets,
    else Last Modified By, which is whoever saved last. Placeholders are skipped;
    blank when neither field holds a name."""
    for name in (cp.author, cp.last_modified_by):
        name = (name or "").strip()
        if name and name.lower() not in _PLACEHOLDER_AUTHORS:
            return name
    return ""


def document_author(resume_path: str) -> str:
    """The owner's name for generated files, read from the master resume .docx."""
    try:
        return _owner_from(Document(str(_master_docx_path(resume_path))).core_properties)
    except Exception:
        return ""


class OutputNotReplaced(Exception):
    """A generated file could not be put in place. `locked` is True only when
    save_replacing() wrote the new file and replacing an existing one was refused."""
    locked = False


def save_replacing(doc, out: Path) -> Path:
    """ADR-015 Amendment 6 E2b: save to {name}.new, then replace the file in one
    step. A file open in Word cannot be replaced; the previous one is kept."""
    out = Path(out)
    new = out.with_name(out.name + ".new")
    replacing = False
    try:
        doc.save(str(new))       # a failed or partial staging write is removed below
        replacing = True
        _replace(new, out)
    except OSError as e:
        left = "" if _safe_unlink(new) else f"; staging file left: {new.name}"
        kept = ("previous file kept (is it open in Word?)" if out.exists()
                else "no file written")
        error = OutputNotReplaced(f"{out.name} not replaced ({e}); {kept}{left}")
        # Locked means one thing only: the new file was written, and replacing
        # an existing file was refused. A refused staging write, or a first
        # write with no earlier file, is a failure to save, not a lock.
        error.locked = replacing and isinstance(e, PermissionError) and out.exists()
        raise error from e
    return out


# ─────────────────────────────────────────────
# Document generators
# ─────────────────────────────────────────────

BEFORE_YOU_APPLY = (
    "Review any tailored resume or cover letter generated later before submitting. "
    "Do not send unreviewed AI output to a potential employer."
)
BEFORE_YOU_APPLY_RERUN = ("If you update your resume based on any gap items above, "
                          "rerun this analysis before applying.")


def generate_fit_summary(result: dict, company: str, role: str, folder_path: Path,
                         author: str = "") -> Path:
    doc = build_fit_summary(result, company, role, author)
    return save_replacing(doc, fit_summary_path(folder_path, company))


def fit_summary_path(folder_path, company: str) -> Path:
    return Path(folder_path) / f"FitAnalysis_{_sanitize(company)}.docx"


def build_fit_summary(result: dict, company: str, role: str, author: str = ""):
    """The fit summary document, built in memory. Nothing is written here, so a
    result that cannot be rendered fails before any output is replaced."""
    doc = Document()
    clean_properties(doc, author)
    now_str = datetime.now().strftime("%B %d, %Y")

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run(f"Fit Analysis — {company}")
    run.bold = True
    run.font.size = Pt(16)
    run.font.color.rgb = RGBColor(0x1F, 0x7A, 0x8C)

    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub.add_run(f"{role}  ·  {now_str}")
    doc.add_paragraph()

    score = result["fit_score"]
    score_color = (0x1A, 0x7A, 0x4A) if score >= 0.6 else (0xC0, 0x39, 0x2B)
    p = doc.add_paragraph()
    run = p.add_run(f"Fit Score: {score:.2f}  —  {result['score_justification']}")
    run.bold = True
    run.font.color.rgb = RGBColor(*score_color)

    _heading(doc, "Role Summary", 2)
    _body(doc, result["role_summary"])

    _heading(doc, "Alignment", 2)
    for a in result.get("alignment", []):
        p = doc.add_paragraph()
        p.add_run(f"{a['area']}: ").bold = True
        p.add_run(a["detail"])

    _heading(doc, "Gaps", 2)
    severity_colors = {
        "significant": (0xC0, 0x39, 0x2B),
        "moderate":    (0xC0, 0x7A, 0x00),
        "minor":       (0x55, 0x55, 0x55),
    }
    for g in result.get("gaps", []):
        p = doc.add_paragraph()
        run = p.add_run(f"[{g['severity'].upper()}] {g['area']}: ")
        run.bold = True
        run.font.color.rgb = RGBColor(*severity_colors.get(g["severity"], (0x55, 0x55, 0x55)))
        p.add_run(g["detail"])

    _heading(doc, "Advocate Case", 2)
    _body(doc, result["advocate_case"])

    _heading(doc, "Auditor Case", 2)
    _body(doc, result["auditor_case"])

    _heading(doc, "Next Steps", 2)
    for step in result.get("next_steps", []):
        _bullet(doc, step)

    doc.add_paragraph()
    _heading(doc, "⚠️ Before You Apply", 2)
    _bullet(doc, BEFORE_YOU_APPLY)
    _bullet(doc, BEFORE_YOU_APPLY_RERUN)
    return doc


def generate_cover_letter(result: dict, company: str, role: str, folder_path: Path,
                          file_owner: str = "", author: str = "") -> Path:
    doc = Document()
    clean_properties(doc, author)

    # Tighten margins to maximize content area for one-page fit.
    for section in doc.sections:
        section.top_margin    = Inches(0.8)
        section.bottom_margin = Inches(0.8)
        section.left_margin   = Inches(0.9)
        section.right_margin  = Inches(0.9)

    now_str = datetime.now().strftime("%B %d, %Y")

    # Contact header — populated from personal context skill if available.
    # If candidate_contact is missing or empty, header is omitted (legacy behavior).
    contact = result.get("candidate_contact") or {}
    contact_name     = (contact.get("name")     or "").strip()
    contact_email    = (contact.get("email")    or "").strip()
    contact_phone    = (contact.get("phone")    or "").strip()
    contact_location = (contact.get("location") or "").strip()
    contact_linkedin = (contact.get("linkedin") or "").strip()

    if contact_name:
        name_p = doc.add_paragraph()
        name_p.paragraph_format.space_after = Pt(2)
        name_run = name_p.add_run(contact_name)
        name_run.bold = True
        name_run.font.size = Pt(13)

        # Single-line contact strip with bullet separators (no em dashes)
        contact_parts = [p for p in (contact_location, contact_phone, contact_email) if p]
        if contact_parts:
            cp = doc.add_paragraph(" \u2022 ".join(contact_parts))
            cp.paragraph_format.space_after = Pt(2)
        if contact_linkedin:
            lp = doc.add_paragraph(contact_linkedin)
            lp.paragraph_format.space_after = Pt(10)

    date_p = doc.add_paragraph(now_str)
    date_p.paragraph_format.space_after = Pt(10)

    salutation_p = doc.add_paragraph(f"Dear {company} Hiring Team,")
    salutation_p.paragraph_format.space_after = Pt(6)

    # Strip salutation and closing — we add those structurally.
    # Break at first closing phrase so the signature name after it is also excluded.
    _closing_patterns = ("sincerely", "best regards", "regards,", "warm regards",
                         "kind regards", "respectfully", "yours truly", "best,")
    body_lines = []
    for line in result["cover_letter"].split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lower().startswith("dear "):
            continue  # Skip salutation — we add our own
        if stripped.lower().startswith(_closing_patterns):
            break  # Closing found — discard everything from here on (including signature)
        body_lines.append(stripped)

    # Render body paragraphs with controlled spacing — no blank paragraphs between.
    for para_text in body_lines:
        body_p = doc.add_paragraph(para_text.strip())
        body_p.style = "Normal"
        body_p.paragraph_format.space_after = Pt(6)

    closing_p = doc.add_paragraph("Sincerely,")
    closing_p.paragraph_format.space_after = Pt(2)
    if contact_name:
        sig_p = doc.add_paragraph(contact_name)
    else:
        sig_p = doc.add_paragraph()  # blank line for signature when no name available
    sig_p.paragraph_format.space_after = Pt(0)

    out = folder_path / upload_file_name("coverletter", company, file_owner)
    return save_replacing(doc, out)


# ─────────────────────────────────────────────
# Resume tailoring (ADR-015): sources
# parse_master_resume() reads the master .docx into an inventory with
# snapshot-scoped IDs. load_resume_pool() reads approved pool items and the
# role map. Every structural surprise raises TailoringLoadError, which the
# orchestrator turns into a master-copy run (fail closed, ADR-015 §1).
# ─────────────────────────────────────────────

POOL_PLACEHOLDER = "(not yet captured)"
ROLE_MAP_FILENAME = "role_map.yaml"
_YEAR = re.compile(r"\b(19|20)\d{2}\b")
_POOL_ITEM = re.compile(r"^### +(\S+)\s*$", re.M)
_POOL_FIELD = re.compile(r"^- \*\*([a-z_]+):\*\* ?(.*)$", re.M)


class TailoringLoadError(Exception):
    """A tailoring source could not be loaded safely; tailoring is disabled for the run."""


def _norm(text: str) -> str:
    return " ".join((text or "").split())


def _is_bullet(para) -> bool:
    ppr = para._p.pPr
    has_num = ppr is not None and ppr.numPr is not None
    return has_num or "list" in (para.style.name or "").lower()


def _is_heading(text: str) -> bool:
    label = text.split("(")[0].strip()
    return bool(label) and label.isupper() and any(c.isalpha() for c in label)


def _editable(para, where: str) -> str:
    """Return the text of an editable paragraph; one run is required (ADR-015 §1)."""
    if len(para.runs) != 1:
        raise TailoringLoadError(f"{where} has {len(para.runs)} text runs; one is required")
    return para.runs[0].text


def parse_master_resume(docx_path) -> dict:
    """Inventory of the master resume. Paragraph indexes are kept so the
    renderer edits the same paragraphs. Locked sections are not inventoried."""
    import hashlib
    path = Path(docx_path)
    doc = Document(str(path))
    if doc.tables:
        raise TailoringLoadError("master resume contains tables")
    paras = doc.paragraphs
    filled = [(i, p) for i, p in enumerate(paras) if p.text.strip()]
    if len(filled) < 4:
        raise TailoringLoadError("master resume is missing the header lines")

    inv = {
        "path": str(path),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "mtime": datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds"),
        "headline": None, "subtitle": None, "summary_paragraph": None,
        "summary_bullets": [], "competencies": [], "roles": [],
    }
    # Lines 0 and 1 (name, contact) are locked; 2 and 3 are headline and subtitle.
    for key, (i, p) in zip(("headline", "subtitle"), filled[2:4]):
        if _is_heading(p.text.strip()):
            raise TailoringLoadError(f"master resume has no {key} line")
        inv[key] = {"index": i, "text": _editable(p, key)}

    section = None
    role = None
    pending_title = None
    for i, p in filled[4:]:
        text = p.text.strip()
        if not _is_bullet(p) and _is_heading(text):
            section = text.split("(")[0].strip()
            role = pending_title = None
            continue
        if section == "PROFILE SUMMARY":
            if _is_bullet(p):
                n = len(inv["summary_bullets"])
                inv["summary_bullets"].append(
                    {"id": f"M:S:{n}", "index": i, "text": _editable(p, f"summary bullet {n}")})
            elif inv["summary_paragraph"] is None:
                inv["summary_paragraph"] = {"index": i, "text": _editable(p, "summary paragraph")}
            else:
                raise TailoringLoadError("profile summary has more than one paragraph")
        elif section == "CORE COMPETENCIES":
            if _is_bullet(p):
                raise TailoringLoadError("core competencies contain a bulleted paragraph")
            line = _editable(p, "competency line")
            label, sep, rest = line.partition(":")
            if not sep:
                raise TailoringLoadError(f"competency line has no label: {line[:40]}")
            inv["competencies"].append({
                "index": i, "label": label.strip(),
                "terms": [t.strip() for t in rest.split("|") if t.strip()],
            })
        elif section == "PROFESSIONAL EXPERIENCE":
            if _is_bullet(p):
                if role is None:
                    raise TailoringLoadError("experience bullet before any role")
                n = len(role["bullets"])
                role["bullets"].append({
                    "id": f"M:{role['role_index']}:{n}", "index": i,
                    "text": _editable(p, f"bullet {n} of {role['title']}")})
            elif pending_title is None:
                pending_title = (i, text)
                role = None
            else:
                if not _YEAR.search(text):
                    raise TailoringLoadError(f"role line has no dates: {text[:40]}")
                role = {"role_index": len(inv["roles"]), "title": pending_title[1],
                        "title_index": pending_title[0], "company_line": text,
                        "company_index": i, "bullets": []}
                inv["roles"].append(role)
                pending_title = None
        # Every other section (portfolio, volunteer, education, certifications) is locked.

    if inv["summary_paragraph"] is None or not inv["summary_bullets"]:
        raise TailoringLoadError("profile summary not found")
    if not inv["competencies"]:
        raise TailoringLoadError("core competencies not found")
    if not inv["roles"] or pending_title is not None:
        raise TailoringLoadError("professional experience roles not found or incomplete")
    seen = set()
    for r in inv["roles"]:
        ident = (_norm(r["title"]), _norm(r["company_line"]))
        if ident in seen:
            raise TailoringLoadError(f"repeated role identity: {r['title']}")
        seen.add(ident)
        if not r["bullets"]:
            raise TailoringLoadError(f"role has no bullets: {r['title']}")
    return inv


def _pool_items_in_file(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8")
    start = text.find("## Pool Items")
    if start < 0:
        return []
    body = text[start:]
    heads = list(_POOL_ITEM.finditer(body))
    items = []
    for n, h in enumerate(heads):
        end = heads[n + 1].start() if n + 1 < len(heads) else len(body)
        fields = {k: v.strip() for k, v in _POOL_FIELD.findall(body[h.end():end])}
        polished = fields.get("polished_resume_item", "")
        if not polished or polished.startswith("("):
            continue  # not approved for resume use (empty or a placeholder)
        items.append({"item_id": h.group(1), "role_period": fields.get("role_period", ""),
                      "text": polished, "file": path.name})
    return items


def load_resume_pool(pool_dir, inventory: dict) -> dict:
    """Approved pool items bound to master roles. Returns
    {"items": [...], "role_map": {period: role_index},
     "summary_excluded_roles": set of role_index}. Each item carries
    role_index (None means summary-only). A role map entry with
    in_summary: false keeps every source of that role out of summary
    bullets (ADR-015 Amendment 1)."""
    pool = Path(pool_dir)
    if not pool.is_dir():
        raise TailoringLoadError(f"resume pool folder not found: {pool}")
    map_path = pool / ROLE_MAP_FILENAME
    if not map_path.exists():
        raise TailoringLoadError(f"{ROLE_MAP_FILENAME} not found in the resume pool folder")
    try:
        raw_map = yaml.safe_load(map_path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise TailoringLoadError(f"{ROLE_MAP_FILENAME} is not valid YAML: {e}")
    if not isinstance(raw_map, dict):
        raise TailoringLoadError(f"{ROLE_MAP_FILENAME} must map role periods to roles")

    role_map, in_summary = {}, {}
    for period, entry in raw_map.items():
        if not isinstance(entry, dict) or not entry.get("title") or not entry.get("company_line"):
            raise TailoringLoadError(f"role map entry '{period}' needs title and company_line")
        want = (_norm(entry["title"]), _norm(entry["company_line"]))
        hits = [r["role_index"] for r in inventory["roles"]
                if (_norm(r["title"]), _norm(r["company_line"])) == want]
        if len(hits) != 1:
            raise TailoringLoadError(
                f"role map entry '{period}' matches {len(hits)} master roles; exactly one is required")
        flag = entry.get("in_summary", True)
        if not isinstance(flag, bool):
            raise TailoringLoadError(f"role map entry '{period}': in_summary must be true or false")
        if hits[0] in in_summary and in_summary[hits[0]] != flag:
            raise TailoringLoadError(
                f"role map entries for '{inventory['roles'][hits[0]]['title']}' disagree on in_summary")
        in_summary[hits[0]] = flag
        role_map[str(period)] = hits[0]

    items, seen = [], {}
    for path in sorted(pool.glob("*.md")):
        if path.name.upper() == "SCHEMA.MD":
            continue
        for it in _pool_items_in_file(path):
            if it["item_id"] in seen:
                raise TailoringLoadError(
                    f"duplicate pool item_id '{it['item_id']}' in {seen[it['item_id']]} and {path.name}")
            seen[it["item_id"]] = path.name
            it["role_index"] = role_map.get(it["role_period"])
            items.append(it)
    excluded = {idx for idx, flag in in_summary.items() if not flag}
    return {"items": items, "role_map": role_map, "summary_excluded_roles": excluded}


# ─────────────────────────────────────────────
# Resume tailoring (ADR-015): checks, fallbacks, limits, length capacity
# Pure functions over the inventory, the pool and the model's tailoring
# JSON. Nothing here calls the API or touches files.
#
# Tailoring JSON (model output) shape:
#   {"headline": str, "subtitle": str, "summary_paragraph": str,
#    "summary_bullets": [{"text", "source_ids", "claim_type"}],
#    "competencies": [[term, ...] per master competency line, in order],
#    "roles": [{"role_index": int, "bullets": [{"text", "source_ids", "claim_type"}]}]}
# Bullets are in priority order (ADR-015 §2).
# ─────────────────────────────────────────────

_EDGE_PUNCT = ".,;:!?()[]\"'"
_SENTENCE_END = (".", ";", ":", "?")
_MAGNITUDE = re.compile(r"\d[MKB]\b")

# ADR-015 Amendment 2 B1: shortest and longest full (non-last) line observed when
# calibrating against renders of the owner's template. A calibrated heuristic, not a
# layout guarantee; recalibrate if the template's font, size or margins change.
RESUME_LINE_MIN_CHARS = 92
RESUME_LINE_MAX_CHARS = 111


def _tokens(text: str) -> list[tuple[str, bool]]:
    """(token, sentence_initial) pairs per ADR-015 §3.1."""
    out, initial = [], True
    for raw in (text or "").split():
        tok = raw.strip(_EDGE_PUNCT)
        if tok:
            out.append((tok, initial))
        initial = raw.rstrip("\"')]").endswith(_SENTENCE_END)
    return out


def _norm_number(tok: str) -> str:
    t = tok.lstrip("~")
    t = re.sub(r"(?<=\d),(?=\d)", "", t)
    return t.lower()


def _is_named(tok: str, initial: bool) -> bool:
    if any(c.isdigit() for c in tok):
        return True
    return any(c.isupper() for c in tok) and not initial


def _term_index(texts) -> tuple[set, set]:
    """Lower-cased whole terms (plus hyphen-separated parts) and normalized
    numbers found in the source texts."""
    terms, numbers = set(), set()
    for text in texts:
        for tok, _ in _tokens(text):
            parts = [tok] + [p for p in tok.split("-") if p]
            for p in parts:
                terms.add(p.lower())
                if any(c.isdigit() for c in p):
                    numbers.add(_norm_number(p))
    return terms, numbers


def _lexical_problems(text: str, source_texts) -> list[str]:
    """Numbers and named terms in text that do not trace to the sources."""
    terms, numbers = _term_index(source_texts)
    problems = []
    for tok, initial in _tokens(text):
        if any(c.isdigit() for c in tok):
            if _norm_number(tok) not in numbers:
                problems.append(f"number '{tok}' not in its sources")
        elif _is_named(tok, initial) and tok.lower() not in terms:
            problems.append(f"term '{tok}' not in its sources")
    return problems


def _first_word(text: str) -> str:
    toks = _tokens(text)
    return toks[0][0].lower() if toks else ""


def _same(a: str, b: str) -> bool:
    return _norm(a) == _norm(b)


def _same_line(a: str, b: str) -> bool:
    """Whitespace-collapsed, lower-cased equality: the key every duplicate check uses.
    A line equal to an own-group master under this key is that master (Lexi impl. B1)."""
    return _norm(a).lower() == _norm(b).lower()


def _source_table(inventory: dict, pool: dict) -> dict:
    """source_id -> {"text", "role_index", "kind"} for every citable source."""
    table = {}
    for b in inventory["summary_bullets"]:
        table[b["id"]] = {"text": b["text"], "role_index": None, "kind": "master-summary"}
    for r in inventory["roles"]:
        for b in r["bullets"]:
            table[b["id"]] = {"text": b["text"], "role_index": r["role_index"], "kind": "master"}
    for it in pool.get("items", []):
        table[it["item_id"]] = {"text": it["text"], "role_index": it["role_index"], "kind": "pool"}
    return table


def _corpus(inventory: dict, pool: dict) -> list[str]:
    """Everything a prose field may draw names and numbers from (ADR-015 §3.2)."""
    texts = [inventory["headline"]["text"], inventory["subtitle"]["text"],
             inventory["summary_paragraph"]["text"]]
    texts += [b["text"] for b in inventory["summary_bullets"]]
    texts += [c["label"] + ": " + " | ".join(c["terms"]) for c in inventory["competencies"]]
    for r in inventory["roles"]:
        texts += [r["title"], r["company_line"]] + [b["text"] for b in r["bullets"]]
    texts += [it["text"] for it in pool.get("items", [])]
    return texts


# ADR-015 Amendment 4 D1 rev 3: a competency term is a whole phrase of the master.
_D1_LEAD = "(\"'["
_D1_TRAIL = ".,;:!?)\"']"


def _d1_tokens(text: str) -> list[tuple[str, bool, bool]]:
    """(token, leading_stripped, trailing_stripped) per Amendment 4 D1. Splits on
    whitespace, strips leading ( " ' [ and trailing . , ; : ! ? ) " ' ]; a leading '.'
    is kept, so .NET, ASP.NET, C++, C#, CI/CD and go-to-market are each one token.
    A word that is all stripped punctuation leaves no token; the token after it counts
    as leading-stripped, so no phrase runs across it."""
    out, gap = [], False
    for raw in (text or "").split():
        core = raw.lstrip(_D1_LEAD)
        tok = core.rstrip(_D1_TRAIL)
        if not tok:
            gap = True
            continue
        out.append((tok, gap or core != raw, tok != core))
        gap = False
    return out


def _d1_corpus(inventory: dict) -> list[list[tuple[str, bool, bool]]]:
    """The master texts D1 matches within, each kept separate: headline, subtitle,
    summary paragraph, each summary bullet, each competency term, each role title, each
    role bullet. Not company lines, competency labels or pool items (Amendment 4, Corpus)."""
    texts = [inventory["headline"]["text"], inventory["subtitle"]["text"],
             inventory["summary_paragraph"]["text"]]
    texts += [b["text"] for b in inventory["summary_bullets"]]
    texts += [t for c in inventory["competencies"] for t in c["terms"]]
    for r in inventory["roles"]:
        texts += [r["title"]] + [b["text"] for b in r["bullets"]]
    return [_d1_tokens(t) for t in texts]


def _d1_in_text(words: list, text: list, exact: bool) -> bool:
    """words equal a run of consecutive tokens of one master text; inside the run only
    the first token may have lost leading punctuation and only the last trailing."""
    n = len(words)
    for i in range(len(text) - n + 1):
        if all((tok == w if exact else tok.lower() == w.lower())
               and (j == 0 or not lead) and (j == n - 1 or not trail)
               for j, ((tok, lead, trail), w) in enumerate(zip(text[i:i + n], words))):
            return True
    return False


def _d1_check(term: str, corpus, master_terms: dict) -> str | None:
    """None if the term passes D1; "case" if a one-token term with a capital matches a
    master token only when case is ignored; otherwise the reason it fails."""
    if "|" in term:  # the competency separator inside a term (Lexi impl. B2)
        return "punctuation inside the term"
    if term in master_terms:  # the owner's own term always passes (D1, Effect)
        return None
    toks = _d1_tokens(term)
    if not toks:
        return "no word in the term"
    if any((j > 0 and lead) or (j < len(toks) - 1 and trail)
           for j, (_, lead, trail) in enumerate(toks)):
        return "punctuation inside the term"
    words = [t for t, _, _ in toks]
    exact = len(words) == 1 and any(c.isupper() for c in words[0])
    if any(_d1_in_text(words, text, exact) for text in corpus):
        return None
    if exact and any(_d1_in_text(words, text, False) for text in corpus):
        return "case"
    return "not a phrase in the master"


def _check_bullet(b, allowed, table, role_bullet: bool) -> list[str]:
    """§3.2 checks for one bullet. allowed(source_id) -> reason or None."""
    text = (b or {}).get("text") if isinstance(b, dict) else None
    ids = (b or {}).get("source_ids") if isinstance(b, dict) else None
    if not isinstance(text, str) or not text.strip():
        return ["empty text"]
    if not isinstance(ids, list) or not ids:
        return ["no source_ids"]
    if len(set(ids)) != len(ids):
        return ["duplicate source_ids"]
    problems = []
    for sid in ids:
        if sid not in table:
            problems.append(f"unknown source '{sid}'")
        else:
            why = allowed(sid)
            if why:
                problems.append(why)
    if problems:
        return problems
    sources = [table[s]["text"] for s in ids]
    problems += _lexical_problems(text, sources)
    if role_bullet and _first_word(text) not in {_first_word(s) for s in sources}:
        problems.append("leading verb differs from its sources")
    if "—" in text:
        problems.append("em dash")
    return problems


def _master_bullet(b: dict) -> dict:
    return {"text": b["text"], "source_ids": [b["id"]], "status": "verified", "master_id": b["id"]}


class TailoringCheckError(RuntimeError):
    """A tailored result failed a structural or final check; the run publishes master-copy."""


class StructureError(TailoringCheckError):
    """Amendment 2 F9: the result does not line up with the master (roles, lines, counts)."""

    def __init__(self, detail: str):
        super().__init__(f"tailoring structure check failed: {detail}")


class FinalInvariantError(TailoringCheckError):
    """Amendment 2 F3: a final invariant failed after every length step."""

    def __init__(self, detail: str):
        super().__init__(f"final invariant failed: {detail}")


def _is_fixed(bullets: list, i: int, masters: dict) -> bool:
    """Amendment 2 F1: bullet i is the exact text of a master of its own group,
    carries that master's ID, and no other bullet carries the same ID. Used by the A3
    step and capacity reduction; check_final_invariants() checks the same three rules
    inline, as part of a wider set."""
    mid = bullets[i].get("master_id")
    return (mid in masters and bullets[i]["text"] == masters[mid]["text"]
            and sum(1 for b in bullets if b.get("master_id") == mid) == 1)


def _restore_target(bullets: list, i: int, master_bullets: list, use_sources: bool) -> str:
    """The master that replaces bullet i: its own cited master if unused, else an
    unused master no other bullet cites, else any unused master (Amendment 2 F2).
    One always exists while bullet i is not fixed (F1: fewer IDs in use than masters)."""
    masters = {b["id"] for b in master_bullets}
    carried = {b.get("master_id") for n, b in enumerate(bullets) if n != i}
    cited = {s for n, b in enumerate(bullets) if n != i for s in b.get("source_ids", [])}
    own = [s for s in bullets[i].get("source_ids", []) if s in masters] if use_sources else []
    order = [b["id"] for b in master_bullets]
    prefs = own + [m for m in order if m not in cited] + order
    return next(m for m in prefs if m not in carried)


def _check_structure(inventory: dict, res: dict) -> None:
    """Amendment 2 F9: before any pairing of tailored and master content."""
    inv_roles, res_roles = inventory["roles"], res.get("roles", [])
    if len(res_roles) != len(inv_roles):
        raise StructureError(f"{len(res_roles)} roles against {len(inv_roles)} in the master")
    for r, m in zip(res_roles, inv_roles):
        if r.get("role_index") != m["role_index"]:
            raise StructureError(f"role_index {r.get('role_index')!r} where the master has {m['role_index']}")
        if len(r["bullets"]) > len(m["bullets"]):
            raise StructureError(f"role {m['role_index']} has {len(r['bullets'])} bullets, "
                                 f"its master {len(m['bullets'])}")
    if len(res.get("competencies", [])) != len(inventory["competencies"]):
        raise StructureError("competency line count differs from the master")
    if len(res.get("summary_bullets", [])) > len(inventory["summary_bullets"]):
        raise StructureError("more summary bullets than the master")


def validate_tailoring(inventory: dict, pool: dict, tailored: dict) -> dict:
    """ADR-015 §3, §4, §5 and Amendment 1 A2. Returns the checked result with
    every rejection, fallback and revert recorded in result["events"]."""
    table = _source_table(inventory, pool)
    corpus = _corpus(inventory, pool)
    excluded = pool.get("summary_excluded_roles", set())
    tailored = tailored if isinstance(tailored, dict) else {}
    events = []
    res = {"events": events}

    # Headline, subtitle, summary paragraph: pass or revert to master.
    for key in ("headline", "subtitle", "summary_paragraph"):
        master = inventory[key]["text"]
        text = tailored.get(key)
        if not isinstance(text, str) or not text.strip():
            res[key] = {"text": master, "status": "verified"}
            if text is not None:
                events.append({"field": key, "action": "reverted", "reason": "empty"})
            continue
        problems = _lexical_problems(text, corpus) + (["em dash"] if "—" in text else [])
        if problems:
            res[key] = {"text": master, "status": "verified"}
            events.append({"field": key, "action": "reverted", "reason": "; ".join(problems)})
        elif _same(text, master):  # Amendment 2 F1: verified means the exact master text
            res[key] = {"text": master, "status": "verified"}
        else:
            res[key] = {"text": text.strip(), "status": "retuned"}

    # Summary bullets: any source except roles excluded from the summary (A2).
    def summary_allowed(sid):
        ri = table[sid]["role_index"]
        if ri is not None and ri in excluded:
            return f"source '{sid}' belongs to a role kept out of the summary"
        return None

    summary = []
    summary_used = set()
    summary_placed = set()  # normalized texts already in the summary (Amendment 2 F8)
    for n, b in enumerate(tailored.get("summary_bullets") or []):
        problems = _check_bullet(b, summary_allowed, table, role_bullet=False)
        if problems:
            events.append({"field": f"summary bullet {n}", "action": "dropped", "reason": "; ".join(problems)})
            continue
        if _norm(b["text"]).lower() in summary_placed:
            events.append({"field": f"summary bullet {n}", "action": "dropped",
                           "reason": "same text as a bullet already in the summary"})
            continue
        summary_placed.add(_norm(b["text"]).lower())
        srcs = [table[s]["text"] for s in b["source_ids"]]
        # a summary bullet worded like a master summary bullet (case and spacing aside) becomes
        # that bullet (Amendment 2 B3, F1; Lexi impl. B1)
        m = next((m for m in inventory["summary_bullets"]
                  if m["id"] not in summary_used and _same_line(b["text"], m["text"])), None)
        if m:
            summary_used.add(m["id"])
            summary.append(_master_bullet(m))
            continue
        # otherwise a verified line publishes its source's exact text; master_id comes
        # only from the summary group, so a copy of a role bullet carries none (F1)
        match = next((s for s in srcs if _same(b["text"], s)), None)
        summary.append({"text": match if match is not None else b["text"].strip(),
                        "source_ids": list(b["source_ids"]),
                        "status": "verified" if match is not None else "retuned", "master_id": None})
    if not summary:
        summary = [_master_bullet(b) for b in inventory["summary_bullets"]]
        events.append({"field": "summary bullets", "action": "reverted", "reason": "none passed (floor)"})
    res["summary_bullets"] = summary

    # Competencies: one term list per master line, in order.
    comp_in = tailored.get("competencies")
    lines = []
    if not isinstance(comp_in, list) or len(comp_in) != len(inventory["competencies"]):
        lines = [{"label": c["label"], "terms": list(c["terms"]), "status": "verified"}
                 for c in inventory["competencies"]]
        if comp_in is not None:
            events.append({"field": "competencies", "action": "reverted",
                           "reason": "line count differs from the master"})
    else:
        # Amendment 4 D1 rev 3: duplicates go first, then the phrase and case check. A
        # one-token term that fails only on case is dropped; any other failure, or a
        # mix, reverts the whole line to its master terms.
        # A passing term is published cleaned: the owner's exact term, or its D1 words
        # joined by single spaces (edge punctuation and extra spaces removed).
        d1_corpus = _d1_corpus(inventory)
        master_terms = {_norm(t): t for c in inventory["competencies"] for t in c["terms"]}
        for c, terms in zip(inventory["competencies"], comp_in):
            field = f"competency '{c['label']}'"
            kept, drops, failures, seen = [], [], [], {}
            for t in terms if isinstance(terms, list) else []:
                if not isinstance(t, str) or not t.strip():
                    failures.append("empty or non-string term")
                    continue
                t = _norm(t)
                pub = master_terms.get(t) or " ".join(w for w, _, _ in _d1_tokens(t))
                key = " ".join(w for w, _, _ in _d1_tokens(pub)).lower()  # cleaned, owner terms too (Lexi delta N1)
                if pub and key in seen:
                    drops.append(f"'{t}': repeats '{seen[key]}'")
                    continue
                seen.setdefault(key, t)
                why = _d1_check(t, d1_corpus, master_terms)
                if why == "case":
                    drops.append(f"'{t}': capitalized differently in the master")
                elif why:
                    failures.append(f"'{t}': {why}")
                else:
                    kept.append(pub)
            if failures:
                lines.append({"label": c["label"], "terms": list(c["terms"]), "status": "verified"})
                events.append({"field": field, "action": "reverted", "reason": "; ".join(failures)})
                continue
            events += [{"field": field, "action": "dropped", "reason": r} for r in drops]
            if not kept:
                lines.append({"label": c["label"], "terms": list(c["terms"]), "status": "verified"})
                events.append({"field": field, "action": "reverted", "reason": "no terms passed"})
            else:
                same = kept == list(c["terms"])  # Amendment 2 F1: case included
                lines.append({"label": c["label"], "terms": kept,
                              "status": "verified" if same else "retuned"})
    res["competencies"] = lines

    # Role bullets.
    by_role = {}
    for r in tailored.get("roles") or []:
        ri = r.get("role_index") if isinstance(r, dict) else None
        if not isinstance(ri, int) or not (0 <= ri < len(inventory["roles"])) or ri in by_role:
            events.append({"field": "roles", "action": "ignored", "reason": f"unknown or repeated role_index {ri!r}"})
            continue
        by_role[ri] = r.get("bullets") or []

    roles = []
    for role in inventory["roles"]:
        ri = role["role_index"]
        master_ids = {b["id"]: b for b in role["bullets"]}
        used = set()
        placed = set()  # normalized texts already in this role (no line printed twice)

        def role_allowed(sid, ri=ri):
            if table[sid]["role_index"] != ri:
                return f"source '{sid}' does not belong to this role"
            return None

        out = []
        if ri not in by_role:
            out = [_master_bullet(b) for b in role["bullets"]]
            events.append({"field": f"role {ri}", "action": "reverted", "reason": "missing from the response"})
            roles.append({"role_index": ri, "bullets": out})
            continue
        for n, b in enumerate(by_role[ri]):
            problems = _check_bullet(b, role_allowed, table, role_bullet=True)
            if not problems:
                srcs = [table[s]["text"] for s in b["source_ids"]]
                mid = next((s for s in b["source_ids"]
                            if s in master_ids and _same_line(b["text"], master_ids[s]["text"])), None)
                if mid and mid in used:
                    events.append({"field": f"role {ri} bullet {n}", "action": "dropped",
                                   "reason": f"master bullet {mid} already used"})
                    continue
                if _norm(b["text"]).lower() in placed:
                    events.append({"field": f"role {ri} bullet {n}", "action": "dropped",
                                   "reason": "same text as a bullet already in this role"})
                    continue
                if mid is None:
                    # a line worded like a master bullet of this role (case and spacing aside) is that bullet
                    mid = next((m for m, mb in master_ids.items() if _same_line(b["text"], mb["text"])), None)
                    if mid in used:
                        events.append({"field": f"role {ri} bullet {n}", "action": "dropped",
                                       "reason": f"master bullet {mid} already used"})
                        continue
                placed.add(_norm(b["text"]).lower())
                if mid:  # Amendment 2 F1: a master match publishes the exact master bullet
                    used.add(mid)
                    out.append(_master_bullet(master_ids[mid]))
                    continue
                match = next((s for s in srcs if _same(b["text"], s)), None)  # pool item, exact text
                out.append({"text": match if match is not None else b["text"].strip(),
                            "source_ids": list(b["source_ids"]),
                            "status": "verified" if match is not None else "retuned", "master_id": None})
                continue
            ids = b.get("source_ids") if isinstance(b, dict) and isinstance(b.get("source_ids"), list) else []
            repl = next((s for s in ids if s in master_ids and s not in used), None)
            if repl and _norm(master_ids[repl]["text"]).lower() not in placed:
                used.add(repl)
                placed.add(_norm(master_ids[repl]["text"]).lower())
                out.append(_master_bullet(master_ids[repl]))
                events.append({"field": f"role {ri} bullet {n}", "action": "replaced",
                               "reason": "; ".join(problems) + f" (master {repl} used instead)"})
            else:
                events.append({"field": f"role {ri} bullet {n}", "action": "dropped", "reason": "; ".join(problems)})
        if not out:
            out = [_master_bullet(b) for b in role["bullets"]]
            events.append({"field": f"role {ri}", "action": "reverted", "reason": "no bullets passed (floor)"})
        roles.append({"role_index": ri, "bullets": out})
    res["roles"] = roles
    return res


def _bullet_chars(bullets) -> int:
    return sum(len(b["text"]) for b in bullets)


def apply_role_limits(inventory: dict, pool: dict, res: dict) -> dict:
    """Amendment 1 A1 (count cap per role) and Amendment 2 B5 (summary count
    cap). A3 (the character ceiling for roles kept out of the summary) runs
    inside apply_capacity() with length capacity (Amendment 2 F2). Mutates and
    returns res."""
    events = res["events"]
    s_cap = len(inventory["summary_bullets"])
    while len(res["summary_bullets"]) > s_cap:
        gone = res["summary_bullets"].pop()
        events.append({"field": "summary bullets", "action": "dropped",
                       "reason": f"over the {s_cap}-bullet summary cap (A1, Amendment 2 B5): {gone['text'][:60]}"})
    if len(res["roles"]) != len(inventory["roles"]):
        raise StructureError(f"{len(res['roles'])} roles against {len(inventory['roles'])} in the master")
    for r, m in zip(res["roles"], inventory["roles"]):  # F9: order before the first pairing
        if r.get("role_index") != m["role_index"]:
            raise StructureError(f"role_index {r.get('role_index')!r} where the master has {m['role_index']}")
    for role, master in zip(res["roles"], inventory["roles"]):
        ri, cap = role["role_index"], len(master["bullets"])
        while len(role["bullets"]) > cap:
            gone = role["bullets"].pop()
            events.append({"field": f"role {ri}", "action": "dropped",
                           "reason": f"over the {cap}-bullet cap (A1): {gone['text'][:60]}"})
    return res


def _comp_line(c: dict) -> str:
    return c["label"] + ": " + " | ".join(c["terms"])


def slot_capacity(n: int, kind: str = "body") -> int:
    """ADR-015 Amendment 2 B1. Headline and subtitle: their master length.
    Every other paragraph of n master characters: max(n, LO x ceil(n / HI)).
    Non-decreasing in n and never less than n."""
    if kind in ("headline", "subtitle"):
        return n
    return max(n, RESUME_LINE_MIN_CHARS * math.ceil(n / RESUME_LINE_MAX_CHARS))


def resume_capacities(inventory: dict) -> dict:
    """Capacity of every editable slot of the master, computed on every run."""
    inv = inventory
    return {
        "headline": slot_capacity(len(inv["headline"]["text"]), "headline"),
        "subtitle": slot_capacity(len(inv["subtitle"]["text"]), "subtitle"),
        "summary_paragraph": slot_capacity(len(inv["summary_paragraph"]["text"])),
        "competencies": [slot_capacity(len(_comp_line(c))) for c in inv["competencies"]],
        "summary_bullets": {b["id"]: slot_capacity(len(b["text"])) for b in inv["summary_bullets"]},
        "roles": [{b["id"]: slot_capacity(len(b["text"])) for b in r["bullets"]} for r in inv["roles"]],
    }


def _pair_group(bullets: list, master_bullets: list, caps: dict) -> list:
    """B2 sorted pairing: the k tailored bullets, longest first, against the k
    largest capacities. Returns [(bullet index, slot master ID)]."""
    slots = sorted(range(len(master_bullets)), key=lambda j: (-caps[master_bullets[j]["id"]], j))
    order = sorted(range(len(bullets)), key=lambda i: (-len(bullets[i]["text"]), i))
    return [(i, master_bullets[slots[j]]["id"]) for j, i in enumerate(order)]


def _reduce_group(field: str, bullets: list, master_bullets: list, caps: dict,
                  events: list, reverts: list, use_sources: bool) -> list:
    """B3 group reduction. Reverts the longest non-fixed bullet until the group
    passes; returns the final pairing. Terminates and never removes a bullet:
    an all-fixed group always passes (B3 a to d)."""
    masters = {b["id"]: b for b in master_bullets}
    if len(bullets) > len(master_bullets):  # F9; also checked before any pairing
        raise StructureError(f"{field} has more bullets than its master")

    while True:
        pairs = _pair_group(bullets, master_bullets, caps)
        over = {i: len(bullets[i]["text"]) - caps[sid] for i, sid in pairs}
        if all(v <= 0 for v in over.values()):
            return pairs
        candidates = [i for i in range(len(bullets)) if not _is_fixed(bullets, i, masters)]
        if not candidates:  # unreachable by B3 (a) once F1 holds; fail closed rather than loop
            raise FinalInvariantError(f"{field}: over capacity with every bullet at master text")
        i = max(candidates, key=lambda n: (len(bullets[n]["text"]), n))  # tie: last in document order
        target = _restore_target(bullets, i, master_bullets, use_sources)
        old = bullets[i]
        bullets[i] = _master_bullet(masters[target])
        overflow = max(0, over[i])
        events.append({"field": f"{field} bullet {i}", "action": "reverted",
                       "reason": f"length capacity: longest non-fixed bullet in failing group "
                                 f"(overflow {overflow}); master {target} restored"})
        reverts.append({"field": f"{field} bullet {i}", "replaced": old["text"], "master_id": target,
                        "selection": "longest non-fixed bullet in failing group", "overflow": overflow})


def _reduce_role(field: str, bullets: list, master_bullets: list, caps: dict, ceiling,
                 events: list, reverts: list) -> list:
    """Amendment 2 F2: length capacity and, for a role kept out of the summary,
    the A3 character ceiling, in one loop. Each A3 step restores one bullet that
    is not fixed (last in document order), so at most k steps in total; with every
    bullet fixed, capacity holds (B3 a) and A3 holds (distinct masters of the role
    cannot exceed its master total). Returns the final pairing."""
    masters = {b["id"]: b for b in master_bullets}
    while True:
        pairs = _reduce_group(field, bullets, master_bullets, caps, events, reverts, True)
        if ceiling is None or _bullet_chars(bullets) <= ceiling:
            return pairs
        candidates = [i for i in range(len(bullets)) if not _is_fixed(bullets, i, masters)]
        if not candidates:  # unreachable by the argument above; fail closed
            raise FinalInvariantError(f"{field}: over its master character total with every bullet at master text")
        i = candidates[-1]
        target = _restore_target(bullets, i, master_bullets, True)
        bullets[i] = _master_bullet(masters[target])
        events.append({"field": field, "action": "replaced",
                       "reason": f"over its master character total (A3); master {target} restored"})


def apply_capacity(inventory: dict, res: dict, excluded_roles) -> dict:
    """ADR-015 Amendment 2 B2 to B4 (replaces the §6 character budget), with A3
    for the roles in excluded_roles (Amendment 2 F2). Mutates res; the only
    writer of res["budget"] = {"slots", "reverts", "full"}, recorded once after
    every length step. Length alone never removes a bullet."""
    _check_structure(inventory, res)
    inv, caps = inventory, resume_capacities(inventory)
    events, reverts, slots = res["events"], [], []

    def single(field, text, cap, master_text, put):
        overflow = len(text) - cap
        if overflow > 0:
            put()
            events.append({"field": field, "action": "reverted",
                           "reason": f"length capacity: over its own capacity (overflow {overflow}); master restored"})
            reverts.append({"field": field, "replaced": text, "master_id": field,
                            "selection": "over its own capacity", "overflow": overflow})
            text = master_text
        slots.append({"slot": field, "capacity": cap, "used": len(text), "paired": field})

    for key in ("headline", "subtitle", "summary_paragraph"):
        master_text = inv[key]["text"]
        single(key, res[key]["text"], caps[key], master_text,
               lambda key=key, m=master_text: res.__setitem__(key, {"text": m, "status": "verified"}))
    for n, (c, m) in enumerate(zip(res["competencies"], inv["competencies"])):
        def put(n=n, m=m):
            res["competencies"][n] = {"label": m["label"], "terms": list(m["terms"]), "status": "verified"}
        single(f"competency '{m['label']}'", _comp_line(c), caps["competencies"][n], _comp_line(m), put)

    groups = [("summary", res["summary_bullets"], inv["summary_bullets"], caps["summary_bullets"],
               _reduce_group("summary", res["summary_bullets"], inv["summary_bullets"],
                             caps["summary_bullets"], events, reverts, False))]
    for k, (r, m) in enumerate(zip(res["roles"], inv["roles"])):
        field = f"role {r['role_index']}"
        ceiling = _bullet_chars(m["bullets"]) if r["role_index"] in excluded_roles else None
        pairs = _reduce_role(field, r["bullets"], m["bullets"], caps["roles"][k], ceiling, events, reverts)
        groups.append((field, r["bullets"], m["bullets"], caps["roles"][k], pairs))
    for field, bullets, masters, gcaps, pairs in groups:
        for i, sid in pairs:
            b = bullets[i]
            slots.append({"slot": sid, "capacity": gcaps[sid], "used": len(b["text"]),
                          "paired": b.get("master_id") or ", ".join(b.get("source_ids", []))})
    res["budget"] = {"slots": slots, "reverts": reverts,
                     "full": [x for x in slots if x["used"] == x["capacity"]]}
    return res


def check_final_invariants(inventory: dict, res: dict, excluded_roles) -> None:
    """Amendment 2 F3: the last check before rendering. Raises FinalInvariantError
    listing every violation; the orchestrator then publishes master-copy."""
    _check_structure(inventory, res)
    inv, caps = inventory, resume_capacities(inventory)
    bad = []
    for key in ("headline", "subtitle", "summary_paragraph"):
        if len(res[key]["text"]) > caps[key]:
            bad.append(f"{key} over its capacity")
        if res[key]["status"] == "verified" and res[key]["text"] != inv[key]["text"]:
            bad.append(f"{key} marked verified but not the exact master text")
    for n, (c, m) in enumerate(zip(res["competencies"], inv["competencies"])):
        if len(_comp_line(c)) > caps["competencies"][n]:
            bad.append(f"competency '{m['label']}' over its capacity")
        if c["status"] == "verified" and c["terms"] != m["terms"]:
            bad.append(f"competency '{m['label']}' marked verified but not the master terms")
    groups = [("summary", res["summary_bullets"], inv["summary_bullets"], caps["summary_bullets"], None)]
    for k, (r, m) in enumerate(zip(res["roles"], inv["roles"])):
        ceiling = _bullet_chars(m["bullets"]) if r["role_index"] in excluded_roles else None
        groups.append((f"role {r['role_index']}", r["bullets"], m["bullets"], caps["roles"][k], ceiling))
    for field, bullets, master_bullets, gcaps, ceiling in groups:
        masters = {b["id"]: b for b in master_bullets}
        for i, sid in _pair_group(bullets, master_bullets, gcaps):
            if len(bullets[i]["text"]) > gcaps[sid]:
                bad.append(f"{field} bullet {i} over its paired capacity")
        if ceiling is not None and _bullet_chars(bullets) > ceiling:
            bad.append(f"{field} over its master character total (A3)")
        seen_ids, seen_text = set(), set()
        for i, b in enumerate(bullets):
            mid = b.get("master_id")
            if mid is not None:
                if mid not in masters:
                    bad.append(f"{field} bullet {i} carries {mid}, not a master of this group")
                else:
                    if b["text"] != masters[mid]["text"]:
                        bad.append(f"{field} bullet {i} carries {mid} without its exact text")
                    if b.get("source_ids") != [mid]:
                        bad.append(f"{field} bullet {i} carries {mid} with source_ids {b.get('source_ids')}")
                if mid in seen_ids:
                    bad.append(f"{field} repeats {mid}")
                seen_ids.add(mid)
            else:
                twin = next((m for m in master_bullets if _same_line(b["text"], m["text"])), None)
                if twin:
                    bad.append(f"{field} bullet {i} matches {twin['id']} but does not carry it")
            key = _norm(b["text"]).lower()
            if key in seen_text:
                bad.append(f"{field} bullet {i} repeats the text of an earlier bullet")
            seen_text.add(key)
    if bad:
        raise FinalInvariantError("; ".join(bad))


def tailoring_state(res: dict) -> str:
    """tailored (no fallbacks or drops) or partial. master-copy is decided by
    the orchestrator (load failure, API failure, render failure)."""
    return "partial" if res["events"] else "tailored"


def retuned_items(res: dict) -> list[dict]:
    """Every published item that is not a verbatim source (ADR-015 §4)."""
    items = []
    for key in ("headline", "subtitle", "summary_paragraph"):
        if res[key]["status"] == "retuned":
            items.append({"field": key, "text": res[key]["text"], "source_ids": []})
    for n, b in enumerate(res["summary_bullets"]):
        if b["status"] == "retuned":
            items.append({"field": f"summary bullet {n}", "text": b["text"], "source_ids": b["source_ids"]})
    for c in res["competencies"]:
        if c["status"] == "retuned":
            items.append({"field": f"competency '{c['label']}'", "text": _comp_line(c), "source_ids": []})
    for r in res["roles"]:
        for n, b in enumerate(r["bullets"]):
            if b["status"] == "retuned":
                items.append({"field": f"role {r['role_index']} bullet {n}", "text": b["text"],
                              "source_ids": b["source_ids"]})
    return items


def retuned_growth(inventory: dict, pool: dict, res: dict) -> list[dict]:
    """ADR-015 Amendment 2 F6: the retuned items of retuned_items(), each with its
    signed growth against a baseline, sorted by signed character growth, largest
    increase first; ties in document order. Baseline: the longest cited source that
    exists (bullets), the master paragraph (headline, subtitle, summary paragraph) or
    the master competency line (competency lines). percent is None ("new") when the
    baseline is zero or no cited source exists. Lines restored to exact master text
    are verified, not retuned, so they never appear here."""
    table = _source_table(inventory, pool or {})
    items = []

    def add(field, text, source_ids, baseline, basis):
        growth = len(text) - baseline
        items.append({"field": field, "text": text, "source_ids": list(source_ids), "baseline": baseline,
                      "basis": basis, "growth": growth,
                      "percent": 100.0 * growth / baseline if baseline else None})

    def cited(field, b):
        known = [s for s in b["source_ids"] if s in table]
        if not known:
            add(field, b["text"], b["source_ids"], 0, "no cited source")
            return
        sid = max(known, key=lambda s: (len(table[s]["text"]), -known.index(s)))  # tie: first cited
        add(field, b["text"], b["source_ids"], len(table[sid]["text"]), f"source {sid}")

    for key in ("headline", "subtitle", "summary_paragraph"):
        if res[key]["status"] == "retuned":
            add(key, res[key]["text"], [], len(inventory[key]["text"]), "master paragraph")
    for n, b in enumerate(res["summary_bullets"]):
        if b["status"] == "retuned":
            cited(f"summary bullet {n}", b)
    for c, m in zip(res["competencies"], inventory["competencies"]):
        if c["status"] == "retuned":
            add(f"competency '{c['label']}'", _comp_line(c), [], len(_comp_line(m)), "master line")
    for r in res["roles"]:
        for n, b in enumerate(r["bullets"]):
            if b["status"] == "retuned":
                cited(f"role {r['role_index']} bullet {n}", b)
    order = {id(it): n for n, it in enumerate(items)}
    return sorted(items, key=lambda it: (-it["growth"], order[id(it)]))


def growth_label(it: dict) -> str:
    pct = "new" if it["percent"] is None else f"{it['percent']:+.0f}%"
    return f"{it['growth']:+d} characters ({pct}) against {it['basis']} ({it['baseline']} characters)"


# ─────────────────────────────────────────────
# Resume tailoring (ADR-015): render, trace, publication
# render_tailored_resume() edits a copy of the master .docx in place so
# formatting carries over (§7). write_resume_trace() writes the review trace.
# publish_resume() puts the resume, then the trace, in place (Amendment 6).
# ─────────────────────────────────────────────

# The trace sits in a subfolder under a name that says what it is, so it is not
# uploaded to an application by mistake in place of the resume.
TRACE_DIR = "_review"
# A trace is named for its resume: TRACE_PREFIX + resume stem + ".md". Traces
# written before the short upload names use LEGACY_TRACE_PREFIX + {Company}_{Role}
# and pair with Resume_{Company}_{Role}.docx. The two prefixes differ in the
# character after UPLOAD ("-" vs "_"), so the prefix alone says how to pair a
# trace and the two names can never be the same file (ADR-015 Amendment 5).
TRACE_PREFIX = "TRACE_DO-NOT-UPLOAD-"
LEGACY_TRACE_PREFIX = "TRACE_DO-NOT-UPLOAD_"

# Indirection so tests can inject failures between the two replacements.
_replace = os.replace
_unlink = os.unlink


def new_run_id() -> str:
    import secrets
    from datetime import timezone
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(4)


def render_tailored_resume(master_docx, inventory: dict, res: dict, out_path) -> Path:
    """Write the tailored resume to out_path by editing a copy of the master.
    Only inventoried (single-run) paragraphs change; locked sections are
    never touched. Added bullets clone an existing bullet paragraph."""
    from docx.text.paragraph import Paragraph
    doc = Document(str(master_docx))
    paras = list(doc.paragraphs)

    def set_text(index, text):
        p = paras[index]
        if len(p.runs) != 1:
            raise RuntimeError(f"paragraph {index} is no longer a single run")
        p.runs[0].text = text

    set_text(inventory["headline"]["index"], res["headline"]["text"])
    set_text(inventory["subtitle"]["index"], res["subtitle"]["text"])
    set_text(inventory["summary_paragraph"]["index"], res["summary_paragraph"]["text"])
    for c_master, c in zip(inventory["competencies"], res["competencies"]):
        set_text(c_master["index"], _comp_line(c))

    def set_bullets(master_bullets, bullets):
        slots = [paras[b["index"]] for b in master_bullets]
        for slot, b in zip(slots, bullets):
            if len(slot.runs) != 1:
                raise RuntimeError("bullet paragraph is no longer a single run")
            slot.runs[0].text = b["text"]
        last = slots[min(len(bullets), len(slots)) - 1]
        for b in bullets[len(slots):]:
            clone = copy.deepcopy(slots[-1]._p)
            last._p.addnext(clone)
            last = Paragraph(clone, last._parent)
            last.runs[0].text = b["text"]
        for slot in slots[len(bullets):]:
            slot._p.getparent().remove(slot._p)

    set_bullets(inventory["summary_bullets"], res["summary_bullets"])
    for r_master, r in zip(inventory["roles"], res["roles"]):
        set_bullets(r_master["bullets"], r["bullets"])

    clean_properties(doc, _owner_from(doc.core_properties))
    out = Path(out_path)
    doc.save(str(out))
    return out


def master_copy_resume(master_docx, out_path) -> Path:
    """The master, unchanged except for clean document properties (state master-copy)."""
    doc = Document(str(master_docx))
    clean_properties(doc, _owner_from(doc.core_properties))
    out = Path(out_path)
    doc.save(str(out))
    return out


def write_resume_trace(out_path, *, run_id: str, state: str, company: str, role: str,
                       model: str, inventory: dict | None, pool: dict | None,
                       res: dict | None, reason: str = "") -> Path:
    """The review trace (ADR-015 §4, §5, §6). Retuned items come first, each
    beside its source text."""
    lines = [f"# Resume trace: {company} | {role}", "",
             f"**run_id:** `{run_id}`", f"**state:** {state}", f"**model:** {model}"]
    if inventory:
        lines.append(f"**master:** {Path(inventory['path']).name} "
                     f"(sha256 {inventory['sha256'][:16]}, modified {inventory['mtime']})")
    if reason:
        lines.append(f"**reason:** {reason}")
    if res is None:
        lines += ["", "The resume is an unchanged copy of the master. Nothing to review."]
    else:
        table = _source_table(inventory, pool or {})
        items = retuned_growth(inventory, pool, res)
        b = res.get("budget", {})
        lines.append(f"**retuned items:** {len(items)}")
        if b:
            full = ", ".join(f"{x['slot']} ({x['paired']})" for x in b["full"]) or "none"
            lines.append(f"**length capacity:** {len(b['reverts'])} revert(s); slots at full capacity: {full}")
        lines += ["", "## Retuned items: review before sending", ""]
        if not items:
            lines.append("_(none: every published line is copied word for word from a source)_")
        else:
            lines += ["_Largest growth first. Growth is published length minus the baseline._", ""]
        for it in items:
            lines += [f"### {it['field']}", "", f"> {it['text']}", "", f"- growth: {growth_label(it)}"]
            if it["source_ids"]:
                for sid in it["source_ids"]:
                    lines.append(f"- source `{sid}`: {table[sid]['text']}")
            else:
                key = it["field"]
                if key in ("headline", "subtitle", "summary_paragraph"):
                    lines.append(f"- master: {inventory[key]['text']}")
                else:
                    lines.append("- sources: master and pool vocabulary")
            lines.append("")
        if b and b["reverts"]:
            lines += ["## Length capacity reverts", ""]
            for r in b["reverts"]:
                lines += [f"- **{r['field']}** ({r['selection']}, overflow {r['overflow']}): "
                          f"master {r['master_id']} restored; replaced: {r['replaced']}"]
            lines.append("")
        lines += ["## Changes the checks made", ""]
        lines += [f"- **{e['field']}** {e['action']}: {e['reason']}" for e in res["events"]] or ["_(none)_"]
        lines += ["", "## Published resume", "",
                  f"- headline ({res['headline']['status']}): {res['headline']['text']}",
                  f"- subtitle ({res['subtitle']['status']}): {res['subtitle']['text']}", ""]
        for n, sb in enumerate(res["summary_bullets"]):
            lines.append(f"- summary {n} ({sb['status']}, {', '.join(sb['source_ids'])}): {sb['text']}")
        for r_master, r in zip(inventory["roles"], res["roles"]):
            lines += ["", f"**{r_master['title']}** ({r_master['company_line']})"]
            for rb in r["bullets"]:
                lines.append(f"- ({rb['status']}, {', '.join(rb['source_ids'])}) {rb['text']}")
    out = Path(out_path)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def _safe_unlink(path: Path) -> bool:
    try:
        if path.exists():
            _unlink(path)
        return True
    except OSError:
        return False


def publish_resume(folder, resume_name: str, trace_name: str,
                   resume_new: Path, trace_new: Path) -> dict:
    """ADR-015 Amendment 6 E2: two single-file replacements, resume first.
    Returns {"outcome": "published" | "publication-failed", "detail": str}."""
    folder = Path(folder)
    resume_final, trace_final = folder / resume_name, folder / trace_name

    def left_behind(*paths) -> str:
        names = [Path(p).name for p in paths if not _safe_unlink(Path(p))]
        return f"; staging file left: {', '.join(names)}" if names else ""

    try:
        _replace(resume_new, resume_final)
    except OSError as e:
        kept = ("previous resume kept (is it open in Word?)" if resume_final.exists()
                else "no resume written")
        return {"outcome": "publication-failed",
                "detail": f"{e}; {kept}" + left_behind(resume_new, trace_new)}
    try:
        _replace(trace_new, trace_final)
    except OSError as e:
        # Never leave an earlier run's trace beside the new resume: its review
        # list would describe a different resume.
        if not trace_final.exists():
            on_disk = "no trace for this run"
        elif _safe_unlink(trace_final):
            on_disk = "no trace for this run; the earlier trace was removed"
        else:
            on_disk = f"the trace in {TRACE_DIR} is from an earlier run and could not be removed"
        return {"outcome": "published",
                "detail": f"trace not written ({e}); {on_disk}" + left_behind(trace_new)}
    return {"outcome": "published", "detail": ""}


def folder_resume_problems(folder) -> list[str]:
    """Every resume/trace problem in one opportunity folder, for the startup
    check (report only). Pairs are found by file name only (Amendment 6 E3):
    a trace is named for its resume (TRACE_PREFIX), and a trace from before
    the short names (LEGACY_TRACE_PREFIX) pairs with Resume_{Company}_{Role}.docx.
    The resume itself is never opened, so edits made in Word are never reported."""
    folder = Path(folder)
    if not folder.is_dir():
        return []
    problems = []
    for trace in sorted((folder / TRACE_DIR).glob("TRACE_DO-NOT-UPLOAD*.md")):
        if trace.name.startswith(TRACE_PREFIX):
            resume_name = trace.name[len(TRACE_PREFIX):-len(".md")] + ".docx"
        elif trace.name.startswith(LEGACY_TRACE_PREFIX):
            resume_name = "Resume_" + trace.name[len(LEGACY_TRACE_PREFIX):-len(".md")] + ".docx"
        else:
            continue
        problem = resume_pair_problem(folder, resume_name, f"{TRACE_DIR}/{trace.name}")
        if problem:
            problems.append(problem)
    return problems


def resume_pair_problem(folder, resume_name: str, trace_name: str) -> str | None:
    """For the startup check (report only): a trace whose resume is missing.
    A folder with neither file, or a resume with no trace, is not a problem."""
    folder = Path(folder)
    if (folder / trace_name).exists() and not (folder / resume_name).exists():
        return "resume trace without its resume"
    return None


TAILOR_PROMPT = """You tailor a candidate's master resume to one job description by selecting,
ordering and lightly rewording material that already exists. You never add facts.

Sources. Every bullet you return cites the IDs of the sources it is built from:
master bullets (IDs like M:2:1 for role 2, M:S:0 for summary bullets) and approved
pool items (their item_id). A role bullet may cite only that role's sources. A summary
bullet may cite any source except those marked as kept out of the summary.

Rules (a Python validator enforces them; a bullet that breaks one is replaced or dropped):
- Every number in a bullet appears in its cited sources, written the same way.
- Every capitalized term or tool name appears in its cited sources.
- A role bullet starts with the same first word as one of its sources.
- No em dashes.
- A role may not have more bullets than it has on the master. Pool items replace bullets; they never add.
  The summary may not have more bullets than max_summary_bullets.
- Roles marked "minimized" may not take more characters than they do on the master
  (master_total_characters).
- Prefer a source's exact text when it already fits the job description. Reword only to move
  the job description's vocabulary into a bullet whose meaning stays the same.
- Length: every master paragraph has a max_characters limit beside its current length,
  master_characters. max_characters is a hard ceiling, not a target. Do not lengthen a line
  unless a job-description term needs the room. The headline, subtitle, summary
  paragraph and each competency line ("Label: term | term") must fit their own limit, or they revert
  to the master. Within the summary and within each role, line up your bullets and that group's
  master limits, each sorted longest first; every bullet must fit the limit it lines up with, or
  bullets are reverted to master text, longest first.

Headline, subtitle and summary paragraph: rewrite toward the job description using only names,
tools and numbers that appear somewhere in the master or the pool. Competencies: return one list
of terms per master competency line, in the master's order. You may reorder and drop terms. Add a
term only if it appears in the master resume exactly as a phrase: the same words in the same order,
not split by punctuation, and for a one-word term with a capital letter, the same capitalization.
The pool, company lines and competency labels do not count. Do not repeat a term in a line. A
one-word term that differs only in capitalization is dropped; any other term not in the master
reverts its whole line to the master terms.

Return bullets in priority order (most relevant first). Respond with a JSON object and nothing
else, with exactly this structure:
{
  "headline": "...",
  "subtitle": "...",
  "summary_paragraph": "...",
  "summary_bullets": [{"text": "...", "source_ids": ["M:S:0"], "claim_type": "direct-restatement"}],
  "competencies": [["term", "term"], ["term"]],
  "roles": [{"role_index": 0, "bullets": [{"text": "...", "source_ids": ["M:0:1"], "claim_type": "jd-tailored-language"}]}]
}
claim_type is one of: direct-restatement, compressed-synthesis, jd-tailored-language,
metric-forward, role-summary."""


def _tailoring_request(inventory: dict, pool: dict, jd_text: str, result: dict) -> str:
    excluded = pool.get("summary_excluded_roles", set())
    caps = resume_capacities(inventory)
    roles = []
    for k, r in enumerate(inventory["roles"]):
        ri = r["role_index"]
        roles.append({
            "role_index": ri, "title": r["title"], "company_line": r["company_line"],
            "max_bullets": len(r["bullets"]),
            "master_total_characters": _bullet_chars(r["bullets"]),
            "minimized": ri in excluded,
            "master_bullets": [{"id": b["id"], "text": b["text"], "master_characters": len(b["text"]),
                                "max_characters": caps["roles"][k][b["id"]]}
                               for b in r["bullets"]],
            "pool_items": [{"id": it["item_id"], "text": it["text"]}
                           for it in pool.get("items", []) if it["role_index"] == ri],
        })
    payload = {
        "headline": inventory["headline"]["text"],
        "headline_master_characters": len(inventory["headline"]["text"]),
        "headline_max_characters": caps["headline"],
        "subtitle": inventory["subtitle"]["text"],
        "subtitle_master_characters": len(inventory["subtitle"]["text"]),
        "subtitle_max_characters": caps["subtitle"],
        "summary_paragraph": inventory["summary_paragraph"]["text"],
        "summary_paragraph_master_characters": len(inventory["summary_paragraph"]["text"]),
        "summary_paragraph_max_characters": caps["summary_paragraph"],
        "max_summary_bullets": len(inventory["summary_bullets"]),
        "summary_bullets": [{"id": b["id"], "text": b["text"], "master_characters": len(b["text"]),
                             "max_characters": caps["summary_bullets"][b["id"]]}
                            for b in inventory["summary_bullets"]],
        "competencies": [{"label": c["label"], "terms": c["terms"], "master_characters": len(_comp_line(c)),
                          "max_characters": caps["competencies"][n]}
                         for n, c in enumerate(inventory["competencies"])],
        "roles": roles,
        "summary_only_pool_items": [{"id": it["item_id"], "text": it["text"]}
                                    for it in pool.get("items", []) if it["role_index"] is None],
        "kept_out_of_summary_roles": sorted(excluded),
    }
    analysis = {"alignment": result.get("alignment", []), "gaps": result.get("gaps", [])}
    return ("MASTER RESUME AND POOL (JSON):\n" + json.dumps(payload, ensure_ascii=False, indent=1)
            + "\n\nFIT ANALYSIS (alignment and gaps):\n" + json.dumps(analysis, ensure_ascii=False)
            + "\n\nJOB DESCRIPTION:\n" + jd_text)


def tailor_resume(client, inventory: dict, pool: dict, jd_text: str, result: dict,
                  personal_context: str = "", *, model: str) -> dict:
    """The ADR-015 tailoring call. Returns the model's tailoring JSON (unchecked)."""
    system = TAILOR_PROMPT
    if personal_context:
        system += "\n\n---\n\n# PERSONAL CONTEXT\n\n" + personal_context + "\n\n---"
    message = _create_message(
        client,
        model=model,
        max_tokens=MAX_TOKENS,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": _tailoring_request(inventory, pool, jd_text, result)}],
    )
    raw = _response_text(message).strip()
    raw = re.sub(r"^```json\s*", "", raw)
    raw = re.sub(r"```$", "", raw.strip())
    try:
        data = json.loads(raw.strip())
    except json.JSONDecodeError as e:
        raise RuntimeError(f"tailoring response was not valid JSON: {e}")
    if not isinstance(data, dict):
        raise RuntimeError("tailoring response was not a JSON object")
    return data


def _master_docx_path(resume_path: str) -> Path:
    # Output is always .docx for ATS compatibility. If the configured
    # resume_path is .md (API input master), the .docx sibling is the source.
    src = Path(resume_path)
    if src.suffix.lower() != ".docx":
        docx_sibling = src.with_suffix(".docx")
        if not docx_sibling.exists():
            raise FileNotFoundError(
                f"ATS-ready .docx resume not found at {docx_sibling}.\n\n"
                "Place a formatted .docx version alongside your .md resume, "
                "or set Resume Path directly to the .docx file."
            )
        src = docx_sibling
    return src


def generate_tailored_resume(result: dict, company: str, role: str, folder_path: Path,
                             resume_path: str, *, client, model: str, jd_text: str,
                             personal_context: str = "", resume_pool_path: str = "",
                             file_owner: str = "") -> dict:
    """ADR-015: tailor, check, render and publish the resume with its trace.
    Returns {"resume", "trace", "state", "retuned", "outcome", "message"}.
    Any tailoring failure publishes a master copy with a trace naming why."""
    folder_path = Path(folder_path)
    master = _master_docx_path(resume_path)
    resume_name = upload_file_name("resume", company, file_owner)
    trace_name = f"{TRACE_DIR}/{TRACE_PREFIX}{resume_name[:-len('.docx')]}.md"
    notes = []
    run_id = new_run_id()
    (folder_path / TRACE_DIR).mkdir(exist_ok=True)
    resume_new = folder_path / (resume_name + ".new")
    trace_new = folder_path / (trace_name + ".new")
    state, retuned, reason = "master-copy", 0, ""
    inv = pool = res = None
    try:
        inv = parse_master_resume(master)
        pool = (load_resume_pool(resume_pool_path, inv) if (resume_pool_path or "").strip()
                else {"items": [], "role_map": {}, "summary_excluded_roles": set()})
        tailored = tailor_resume(client, inv, pool, jd_text, result, personal_context, model=model)
        res = validate_tailoring(inv, pool, tailored)
        excluded = pool.get("summary_excluded_roles", set())
        apply_role_limits(inv, pool, res)
        apply_capacity(inv, res, excluded)
        check_final_invariants(inv, res, excluded)
        state = tailoring_state(res)
        retuned = len(retuned_items(res))
        render_tailored_resume(master, inv, res, resume_new)
        write_resume_trace(trace_new, run_id=run_id, state=state, company=company, role=role,
                           model=model, inventory=inv, pool=pool, res=res)
    except Exception as e:
        state, retuned = "master-copy", 0
        if _is_model_not_found(e):
            reason = model_unavailable_message(model)
        elif isinstance(e, TailoringLoadError):
            reason = f"tailoring source not loaded: {e}"
        elif isinstance(e, TailoringCheckError):
            reason = str(e)
        else:
            reason = f"{type(e).__name__}: {e}"
        try:
            master_copy_resume(master, resume_new)
            write_resume_trace(trace_new, run_id=run_id, state=state, company=company, role=role,
                               model=model, inventory=None, pool=None, res=None, reason=reason)
        except Exception as e2:
            left = [p.name for p in (resume_new, trace_new) if not _safe_unlink(p)]
            kept = ("previous resume kept" if (folder_path / resume_name).exists()
                    else "no resume written")
            msg = f"master-copy; publication-failed, {kept} ({reason}; {e2})"
            if left:
                msg += f"; staging file left: {', '.join(left)}"
            return {"resume": None, "trace": None, "state": state, "retuned": 0,
                    "outcome": "publication-failed", "warning": True,
                    "message": " | ".join(notes + [msg])}

    pub = publish_resume(folder_path, resume_name, trace_name, resume_new, trace_new)
    if state == "master-copy":
        msg = f"master-copy ({reason})"
    else:
        msg = f"{state}: {retuned} retuned item{'s' if retuned != 1 else ''} need review"
    msg += f"; {pub['outcome']}"
    if pub["detail"]:
        msg += f" ({pub['detail']})"
    published = pub["outcome"] == "published"
    trace_written = published and not pub["detail"]
    return {"resume": folder_path / resume_name if published else None,
            "trace": folder_path / trace_name if trace_written else None,
            "state": state, "retuned": retuned, "outcome": pub["outcome"],
            "warning": not trace_written,
            "message": " | ".join(notes + [msg])}


# ─────────────────────────────────────────────
# fit_analysis.md writer
# ─────────────────────────────────────────────

_MD = """\
---
{yaml_block}
---

# Fit Analysis — {company} | {role}

*Generated: {generated_date} | Model: {model}*

---

## Role Summary

{role_summary}

---

## Alignment

{alignment}

---

## Gaps

{gaps}

---

## Advocate Case

{advocate_case}

---

## Auditor Case

{auditor_case}

---

## Fit Score

**{fit_pct}** — {score_justification}

---

## Next Steps

{next_steps}

---

### ⚠️ Before You Apply

- **Review any tailored resume or cover letter generated later** before submitting. Do not send unreviewed AI output to a potential employer.
- **If you update your resume** based on any gap items above, rerun this analysis before applying.
"""


# Sentence splitting (ADR-015 §10). Splits only where sentence punctuation is
# followed by whitespace and a capital letter, so decimals such as "98.8%"
# stay whole.
_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")


def _split_sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_BREAK.split(text or "") if s.strip()]


def _top_strengths(result: dict) -> list[str]:
    """Up to three advocate-case sentences, trailing period removed."""
    return [s.rstrip(".") for s in _split_sentences(result.get("advocate_case", ""))
            if len(s) > 20][:3]


def _apply_input_caps(jd_text: str, resume_text: str,
                      resume_file: str = "") -> tuple[str, str]:
    """Apply ADR-015 §9 caps (Amendment 3). Returns both texts unchanged.
    Raises RuntimeError when either exceeds its cap; neither is truncated.
    resume_file names a resume other than the master (ADR-017 Decision 4), so
    the message names the file that was measured."""
    if len(resume_text) > RESUME_MAX_CHARS:
        if resume_file:
            raise InputLimitError(
                f"{resume_file} is {len(resume_text):,} characters; the limit is "
                f"{RESUME_MAX_CHARS:,}.\n\nThe resume is never truncated. Shorten "
                f"{resume_file}, then run this again."
            )
        raise InputLimitError(
            f"Master resume is {len(resume_text):,} characters; the limit is "
            f"{RESUME_MAX_CHARS:,}.\n\nThe resume is never truncated. Shorten the "
            "master resume, then run the analysis again."
        )
    if len(jd_text) > JD_MAX_CHARS:
        raise InputLimitError(
            f"Job description is {len(jd_text):,} characters; the limit is "
            f"{JD_MAX_CHARS:,}.\n\nThe job description is never truncated, so this run "
            "stopped before any API call and no files were written. Check the JD file "
            "for pasted extra content, or run the assessment with Claude directly."
        )
    return jd_text, resume_text


def _bl(items) -> str:
    return "\n".join(f"- {i}" for i in items) if items else "_(none)_"


def write_fit_analysis_md(folder_path: Path, company: str, role: str,
                           job_url, fit_threshold: float, result: dict,
                           *, model: str) -> Path:
    content = fit_analysis_md_text(company, role, job_url, fit_threshold, result, model=model)
    out = Path(folder_path) / "fit_analysis.md"
    _write_replacing(out, content)
    return out


def fit_analysis_md_text(company: str, role: str, job_url, fit_threshold: float,
                         result: dict, *, model: str) -> str:
    """The text of fit_analysis.md. Nothing is written here."""
    top_gaps = [g["area"] for g in result.get("gaps", [])[:3]]
    top_strengths = _top_strengths(result)

    yaml_data = {
        "company": company,
        "role": role,
        "job_url": job_url,
        "fit_score": result["fit_score"],
        "fit_threshold": fit_threshold,
        "recommendation": "APPLY" if result["fit_score"] >= 0.75 else (
            "HOLD" if result["fit_score"] >= 0.60 else "PASS"
        ),
        "top_strengths": top_strengths,
        "top_gaps": top_gaps,
        "generated_date": date.today().isoformat(),
        "model": model,
    }

    alignment_lines = [
        f"- **{a['area']}**: {a['detail']}" for a in result.get("alignment", [])
    ]
    gap_lines = [
        f"- **[{g['severity'].upper()}] {g['area']}**: {g['detail']}"
        for g in result.get("gaps", [])
    ]

    content = _MD.format(
        yaml_block=yaml.dump(yaml_data, default_flow_style=False, allow_unicode=True).strip(),
        company=company, role=role,
        generated_date=date.today().isoformat(), model=model,
        role_summary=result.get("role_summary", ""),
        alignment="\n".join(alignment_lines) if alignment_lines else "_(none)_",
        gaps="\n".join(gap_lines) if gap_lines else "_(none)_",
        advocate_case=result.get("advocate_case", ""),
        auditor_case=result.get("auditor_case", ""),
        fit_pct=f"{result['fit_score']:.0%}",
        score_justification=result.get("score_justification", ""),
        next_steps=_bl(result.get("next_steps", [])),
    )
    return content


# ─────────────────────────────────────────────
# Main entry point
# ─────────────────────────────────────────────

def _is_model_not_found(e) -> bool:
    """True only for the API's not-found error (HTTP 404): a model ID that does
    not exist or that the key cannot access (ADR-016 Decision 4). A 400 that
    mentions the model is a request error, not this."""
    try:
        import anthropic
    except ImportError:
        return False
    return isinstance(e, anthropic.NotFoundError)


def model_unavailable_message(model: str) -> str:
    return (f"Model '{model}' is not available. Update Settings → JFA Model, "
            "then run the analysis again.")


def _error_message(e: Exception, model: str) -> str:
    """User-facing message for a failed analysis run."""
    if isinstance(e, vault.VaultError):
        return str(e)
    if _is_model_not_found(e):
        return model_unavailable_message(model)
    try:
        import anthropic
        if isinstance(e, anthropic.AuthenticationError):
            return "Anthropic rejected the credential retrieved from the agent vault."
        if isinstance(e, anthropic.RateLimitError):
            return "Rate limit reached. Wait a moment and try again."
    except ImportError:
        pass
    if isinstance(e, (FileNotFoundError, RuntimeError)):
        return str(e)
    return f"Unexpected error — {type(e).__name__}: {e}"


# ─────────────────────────────────────────────
# Shared checks. Every action runs these before the credential is retrieved,
# so a run that cannot proceed never touches the vault (ADR-015 Amendment 3,
# ADR-017 Decisions 3 and 4).
# ─────────────────────────────────────────────

def _opportunity_inputs(db_path: Path, job_search_root: str, folder_name: str, _p) -> dict:
    """The opportunity, its folder and its job description text."""
    folder_path = Path(job_search_root) / folder_name
    opp = database.get_opportunity(db_path, folder_name)
    if not opp:
        raise RuntimeError(f"Opportunity '{folder_name}' not found.")

    _p("Reading job description...", stage="read_inputs")
    jd_file = find_jd_file(folder_path)
    jd_text = extract_docx_text(jd_file) if jd_file.suffix == ".docx" \
        else _read_text_file(jd_file)
    if len(jd_text.strip()) < 100:
        raise RuntimeError(
            f"Job description appears empty ({len(jd_text.strip())} chars).\n\n"
            f"Paste the full JD into {jd_file.name} and try again."
        )
    return {"folder_path": folder_path, "opp": opp, "company": opp["company_name"],
            "role": opp["role_title"], "job_url": opp.get("job_url"), "jd_text": jd_text}


def _master_resume_text(resume_path: str, _p) -> str:
    _p("Reading master resume...", stage="read_inputs")
    resume_file = Path(resume_path)
    if not resume_file.exists():
        raise RuntimeError(f"Resume not found:\n{resume_path}\n\nUpdate Settings → Resume Path.")
    return extract_docx_text(resume_file) if resume_file.suffix == ".docx" \
        else _read_text_file(resume_file)


def _run_in_thread(work, on_error, model: str) -> threading.Thread:
    """Run one action in a background thread; any failure reaches on_error as
    the owner-facing message."""
    def _worker():
        try:
            import anthropic  # noqa: F401
        except ImportError:
            on_error("anthropic library not installed.\n\nRun:  pip install anthropic")
            return
        try:
            work()
        except Exception as e:
            on_error(_error_message(e, model))

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    return t


def _client():
    import anthropic
    resolved_key = vault.get_secret(vault.ANTHROPIC_KEY_ITEM, "desktop-jfa")
    return anthropic.Anthropic(api_key=resolved_key)


# ─────────────────────────────────────────────
# Action 1: Run Fit Analysis (ADR-017 Decision 1)
# ─────────────────────────────────────────────

def run_fit_analysis(
    db_path: Path,
    job_search_root: str,
    folder_name: str,
    resume_path: str,
    fit_threshold: float,
    on_success,             # callback(result: dict, output_files: list[Path])
    on_error,               # callback(message: str)
    progress_cb=None,       # callback(step: str, detail: str)
    context_skill_path: str = "",  # path to personal SKILL.md; omit for neutral output
    model: str = "",               # ADR-016: jfa_model setting; blank means the default
) -> threading.Thread:
    """One call: the fit analysis. Writes _review/fit_result.json, fit_analysis.md
    and the fit summary, then updates SQLite. No resume, cover letter or guide."""

    model = resolve_model(model)

    def _p(step, detail="", stage=None):
        if progress_cb:
            progress_cb(step, detail, stage)

    def _work():
        inp = _opportunity_inputs(db_path, job_search_root, folder_name, _p)
        folder_path, opp = inp["folder_path"], inp["opp"]
        company, role = inp["company"], inp["role"]
        resume_text = _master_resume_text(resume_path, _p)

        # ADR-015 Amendment 3: both input caps run before the credential is
        # retrieved, so a run that cannot proceed never touches the vault.
        jd_text, resume_text = _apply_input_caps(inp["jd_text"], resume_text)

        client = _client()

        # company and role passed explicitly so the model has authoritative
        # values as named facts at the top of the user message.
        _p("Running fit analysis...", "Fit analysis (single call)", stage="api_call")
        personal_context = _load_context_skill(context_skill_path)
        result = _call_api(client, jd_text, resume_text, company, role,
                           personal_context=personal_context, model=model)
        require_fit_fields(result)

        recommendation = (
            "APPLY" if result["fit_score"] >= 0.75 else
            "HOLD" if result["fit_score"] >= 0.60 else "PASS"
        )

        # Everything is rendered in memory first, so a result that cannot be
        # rendered fails here, before any output is replaced.
        _p("Writing fit analysis files...", stage="fit_summary")
        md_text = fit_analysis_md_text(company, role, inp["job_url"], fit_threshold,
                                       result, model=model)
        summary_doc = build_fit_summary(result, company, role, document_author(resume_path))
        updates = {
            "fit_score": result["fit_score"],
            "fit_threshold": fit_threshold,
            "recommendation": recommendation,
            "top_strengths": str(_top_strengths(result)),
            "top_gaps": str([g["area"] for g in result.get("gaps", [])[:3]]),
            "jfa_completed": 1,
        }
        # Status moves to Analyzing only from a pre-analysis status; a JFA
        # re-run never moves Applied/Pursuing/etc. backward.
        if opp.get("status") in ("New", "Capturing"):
            updates["status"] = "Analyzing"

        # Write order (ADR-017 Decision 1): saved result, fit_analysis.md, fit
        # summary, then SQLite last. `current` holds what this run has replaced.
        result_path = fit_result_path(folder_path)
        md_path = folder_path / "fit_analysis.md"
        summary_path = fit_summary_path(folder_path, company)
        database_label = "the score recorded in the database"
        steps = [f"{TRACE_DIR}/{FIT_RESULT_NAME}", md_path.name, summary_path.name,
                 database_label]
        current, warnings, step = [], [], steps[0]
        written_summary = None
        try:
            (folder_path / TRACE_DIR).mkdir(exist_ok=True)
            write_fit_result(folder_path, result, model=model)
            current.append(steps[0])

            step = steps[1]
            _write_replacing(md_path, md_text)
            current.append(steps[1])

            step = steps[2]
            try:
                written_summary = save_replacing(summary_doc, summary_path)
                current.append(steps[2])
            except OutputNotReplaced as e:
                # An existing summary that is open in Word is kept and named
                # (ADR-015 Amendment 6 E2a); the run goes on. Any other failure
                # to save it, including a first summary that could not be
                # written at all, stops the run.
                if not e.locked:
                    raise
                warnings.append(f"Fit summary: {e}")

            step = steps[3]
            database.update_opportunity(db_path, folder_name, updates)
            current.append(steps[3])
        except Exception as e:
            raise RuntimeError(_partial_fit_message(step, e, steps, current, warnings)) from e

        output_files = [p for p in (md_path, written_summary, result_path) if p]
        result["warnings"] = warnings
        _p("Complete.", f"{result['fit_score']:.0%} — {recommendation}", stage="complete")
        on_success(result, output_files)

    return _run_in_thread(_work, on_error, model)


def _partial_fit_message(step: str, error: Exception, steps: list, current: list,
                         warnings: list) -> str:
    """What the owner is told when a fit run stops after the response was
    accepted: which outputs are from this run and which are not."""
    reason = f"{type(error).__name__}: {error}"
    if not current:
        return (f"Fit analysis did not finish: saving {step} failed ({reason}).\n\n"
                "Nothing was replaced. Files and the recorded score from an earlier "
                "run, if any, are unchanged. Run Fit Analysis again.")
    stale = [s for s in steps if s not in current]
    lines = [f"Fit analysis did not finish: saving {step} failed ({reason}).", "",
             "Current, from this run: " + ", ".join(current) + ".",
             "Not updated, still from an earlier run if one exists: " + ", ".join(stale) + "."]
    lines += [w for w in warnings]
    if step == steps[-1] and not warnings:
        lines += ["", "The files are current; the score recorded in the database is "
                      "still from the earlier run. Run Fit Analysis again."]
    elif step == steps[-1]:
        lines += ["", "The score recorded in the database is still from the earlier "
                      "run, and the fit summary was not replaced. Close the summary "
                      "in Word and run Fit Analysis again."]
    else:
        lines += ["", "Run Fit Analysis again."]
    return "\n".join(lines)


# ─────────────────────────────────────────────
# Action 2: Tailor Resume (ADR-017 Decision 3)
# ─────────────────────────────────────────────

def run_resume_tailoring(
    db_path: Path,
    job_search_root: str,
    folder_name: str,
    resume_path: str,
    on_success,             # callback(result: dict, output_files: list[Path])
    on_error,               # callback(message: str)
    progress_cb=None,       # callback(step: str, detail: str)
    context_skill_path: str = "",
    model: str = "",
    resume_pool_path: str = "",    # ADR-015: approved resume pool folder; blank = master only
    file_owner: str = "",          # prefix for the upload file name; blank = none
) -> threading.Thread:
    """One call: the ADR-015 tailoring, from the saved fit result. The
    tailoring, checking and publication code is used unchanged; this reports
    the outcome it returns."""

    model = resolve_model(model)

    def _p(step, detail="", stage=None):
        if progress_cb:
            progress_cb(step, detail, stage)

    def _work():
        inp = _opportunity_inputs(db_path, job_search_root, folder_name, _p)
        folder_path = inp["folder_path"]
        resume_text = _master_resume_text(resume_path, _p)
        jd_text, _ = _apply_input_caps(inp["jd_text"], resume_text)
        saved = load_fit_result(folder_path, TAILORING_FIELDS)

        client = _client()

        _p("Tailoring resume...", "Select, check and publish", stage="resume")
        tailoring = generate_tailored_resume(
            saved, inp["company"], inp["role"], folder_path, resume_path,
            client=client, model=model, jd_text=jd_text,
            personal_context=_load_context_skill(context_skill_path),
            resume_pool_path=resume_pool_path, file_owner=file_owner,
        )
        _p("Tailored resume", tailoring["message"], stage="resume")

        result = {"message": f"Resume: {tailoring['message']}",
                  "state": tailoring["state"], "outcome": tailoring["outcome"],
                  "warnings": ([f"Resume: {tailoring['message']}"]
                               if tailoring.get("warning") else [])}
        output_files = [p for p in (tailoring["resume"], tailoring["trace"]) if p]
        _p("Complete.", result["message"], stage="complete")
        on_success(result, output_files)

    return _run_in_thread(_work, on_error, model)


# ─────────────────────────────────────────────
# Action 3: Write Cover Letter (ADR-017 Decision 4)
# ─────────────────────────────────────────────

NO_TAILORED_RESUME = ("Run Tailor Resume first. This opportunity has no tailored resume "
                      "({name}). The cover letter is never written from the master resume.")
MASTER_COPY_RESUME = ("Run Tailor Resume again. {name} has the same text as the master "
                      "resume, so it is not a tailored resume. A tailoring run that does "
                      "not succeed publishes the master unchanged; its trace in _review "
                      "says why. The cover letter is never written from the master resume.")
RUN_ANOTHER_ACTION_FIRST = ("Run Fit Analysis first.", "Run Tailor Resume first.",
                            "Run Tailor Resume again.", BAD_FIT_RESULT)


def needs_another_action(message: str) -> bool:
    """True for a stop that running the same action again cannot fix: the owner
    has to run Fit Analysis or Tailor Resume before this one can work."""
    return str(message).startswith(RUN_ANOTHER_ACTION_FIRST)


def _trace_state(trace_path: Path) -> str:
    """The state line of a resume trace ("tailored", "partial" or "master-copy"),
    or "" when there is no trace or it cannot be read."""
    try:
        for line in Path(trace_path).read_text(encoding="utf-8").splitlines()[:12]:
            if line.startswith("**state:**"):
                return line.split("**state:**", 1)[1].strip()
    except (OSError, UnicodeDecodeError):
        pass
    return ""


def _is_master_copy(text: str, folder_path: Path, name: str, resume_path: str) -> bool:
    """True when the folder resume is the master under the upload name. A
    tailoring run that fails publishes exactly that (state master-copy), and a
    hand copy of the master is the same thing. The test is the text itself, so a
    copy the owner has since edited counts as customized. Only when the master
    cannot be read for comparison does the trace's recorded state decide."""
    try:
        master = extract_docx_text(_master_docx_path(resume_path))
    except Exception:
        trace = Path(folder_path) / TRACE_DIR / f"{TRACE_PREFIX}{name[:-len('.docx')]}.md"
        return _trace_state(trace) == "master-copy"
    return " ".join(text.split()) == " ".join(master.split())


def _letter_resume(folder_path: Path, company: str, file_owner: str, resume_path: str,
                   _p) -> tuple[str, str]:
    """The resume the letter is written from: (text, file name). Always the
    upload-named resume in the folder, with the owner's Word edits (ADR-017
    Amendment 1). With none there, one that cannot be read, or one whose text
    is the master's, the action stops and says so. The master is read here only
    to make that comparison; its text never reaches the model."""
    name = upload_file_name("resume", company, file_owner)
    path = Path(folder_path) / name
    if not path.exists():
        raise RuntimeError(NO_TAILORED_RESUME.format(name=name))
    _p("Reading the resume in this folder...", name, stage="read_inputs")
    try:
        text = extract_docx_text(path)
    except Exception as e:
        raise RuntimeError(
            f"{name} is in this folder but could not be read ({type(e).__name__}: {e}).\n\n"
            "The master resume was not used in its place. Close the file if it is "
            "open, or repair or remove it, then run Write Cover Letter again."
        )
    if not text.strip():
        raise RuntimeError(
            f"{name} is in this folder but has no readable text.\n\n"
            "The master resume was not used in its place. Repair or remove the "
            "file, then run Write Cover Letter again."
        )
    if _is_master_copy(text, folder_path, name, resume_path):
        raise RuntimeError(MASTER_COPY_RESUME.format(name=name))
    return text, name


def run_cover_letter(
    db_path: Path,
    job_search_root: str,
    folder_name: str,
    resume_path: str,
    on_success,             # callback(result: dict, output_files: list[Path])
    on_error,               # callback(message: str)
    progress_cb=None,       # callback(step: str, detail: str)
    context_skill_path: str = "",
    model: str = "",
    file_owner: str = "",          # prefix for the upload file names; blank = none
) -> threading.Thread:
    """One call: the cover letter, written from the resume in the folder and the
    saved fit result. A failed call writes nothing and leaves an earlier letter."""

    model = resolve_model(model)

    def _p(step, detail="", stage=None):
        if progress_cb:
            progress_cb(step, detail, stage)

    def _work():
        inp = _opportunity_inputs(db_path, job_search_root, folder_name, _p)
        folder_path, company, role = inp["folder_path"], inp["company"], inp["role"]
        saved = load_fit_result(folder_path, COVER_LETTER_FIELDS)
        resume_text, resume_file = _letter_resume(folder_path, company, file_owner,
                                                  resume_path, _p)
        jd_text, resume_text = _apply_input_caps(inp["jd_text"], resume_text, resume_file)

        client = _client()

        _p("Writing cover letter...", "One model call", stage="cover_letter_call")
        letter = _call_cover_letter_api(
            client, jd_text, resume_text, company, role, saved,
            personal_context=_load_context_skill(context_skill_path), model=model)

        _p("Generating cover letter document...", stage="cover_letter")
        basis = f"Cover letter written from {resume_file}."
        warnings, output_files = [], []
        try:
            output_files.append(generate_cover_letter(
                letter, company, role, folder_path, file_owner,
                document_author(resume_path)))
            message = basis
        except OutputNotReplaced as e:   # ADR-015 Amendment 6 E2a
            warnings.append(f"Cover letter: {e}")
            message = "The cover letter was not replaced."

        result = {"message": message, "resume_used": resume_file,
                  "warnings": warnings}
        _p("Complete.", message, stage="complete")
        on_success(result, output_files)

    return _run_in_thread(_work, on_error, model)
