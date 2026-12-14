# PipelinePilot — Architecture Decision Records (ADRs)

**Version:** 1.8
**Date:** December 12, 2026
**Author:** Jonathan Openshaw
**Standard:** Michael Nygard ADR Format
**Status:** Approved

**Change Log:**
- **v1.0** (March 7–12, 2026) — ADR-001 through ADR-008
- **v1.1** (August 7, 2026) — ADR-009 (Posting Status Log, Action Items Scope, Ghosted Status), ADR-010 (Follow-Up Date Standardization), ADR-011 (Multi-Select Status Filtering)
- **v1.2** (October 6, 2026) — ADR-012 (Carry job_url Through OB Import and Promote)
- **v1.3** (October 12, 2026) — ADR-013 (Credentials by Vault Reference — No Secrets in pipelinepilot.config)
- **v1.4** (October 28, 2026) — ADR-014 (Status Model v2 and Archive on Done); implementation notes added to ADR-014 after implementation
- **v1.5** (October 30, 2026) — ADR-015 (Traceable Resume Tailoring), with Amendment 1 (Role Prominence)
- **v1.6** (October 30, 2026) — ADR-016 (JFA Model as a Setting)
- **v1.6, amended** (October 31, 2026) — ADR-015 Amendment 2 (Per-Paragraph Length Capacity) and Amendment 3 (The Job Description Is Never Truncated)
- **v1.6, amended** (November 1, 2026) — ADR-015 Amendment 4 D1 (Competency Terms Are Whole Master Phrases); Amendment 2 implementation-review fixes recorded in the ADR-015 Implementation Notes
- **v1.6, amended** (November 4, 2026) — ADR-015 Amendment 5 (Short Upload File Names), accepted and implemented
- **v1.6, amended** (November 11, 2026) — ADR-015 Amendment 6 (Clean Upload Files and Simple Publication), accepted and implemented
- **v1.7** (December 2, 2026) — ADR-017 (On-Demand Resume and Cover Letter; Interview Guide Removed)
- **v1.7, amended** (December 3, 2026) — ADR-017 Amendment 1 (No Cover Letter From the Master Resume)
- **v1.7, amended** (December 3, 2026) — ADR-018 (Document Dates Replace the Manual Checklist)
- **v1.7, amended** (December 3, 2026) — ADR-017 / ADR-018 code review record and corrections
- **v1.7, amended** (December 9, 2026) — ADR-013 Operational Note (`dcli` through WSL on Windows with Smart App Control)
- **v1.8** (December 12, 2026) — ADR-019 (MCP Server on the mcp 2.x SDK)

---

## ADR-001: Filesystem as Source of Truth

**Date:** March 7, 2026
**Status:** Accepted

### Context
PipelinePilot requires both structured data (status, dates, scores) and unstructured artifacts (Word documents, markdown files). Two storage approaches were considered: database-primary (SQLite owns the record) or filesystem-primary (OneDrive folders own the record).

### Decision
The OneDrive filesystem is the source of truth. SQLite is a derived, rebuildable index.

### Rationale
- Files stored on OneDrive are automatically backed up and recoverable
- If the database is lost, it can be rebuilt from the filesystem via `rebuild-index`
- If files are lost, no database can recover them
- The most irreplaceable artifacts (tailored resume, cover letter) are files, not database rows
- When asked "which would you grieve more losing — the database or the files?" the answer was unambiguously the files
- This pattern is used in many AI-native internal tools: filesystem = truth, database = index

### Consequences
- Folder naming convention becomes critical — it is the primary key across both systems
- A folder renamed manually outside PipelinePilot breaks the primary key link
- A `rebuild-index` command is a required feature, not optional
- PipelinePilot must handle gracefully any state where filesystem and database are out of sync

---

## ADR-002: UI Framework — Python + CustomTkinter

**Date:** March 7, 2026
**Status:** Accepted

### Context
The existing tool used Streamlit, which required a background server process, a browser tab as the UI, manual shortcut creation, and icon hunting. This felt like a workaround, not an application.

Alternatives considered:
- **Streamlit** — rejected (background server process, no native Windows integration)
- **Electron** — rejected (overkill, heavy, fails KISS test)
- **React/web** — rejected (overkill, fails KISS test, requires web server)
- **Tkinter (standard)** — considered (too dated visually)
- **CustomTkinter** — selected
- **PyQt6** — considered (more powerful but more complex; fails relative KISS test)

### Decision
Python + CustomTkinter for the GUI layer.

### Rationale
- Launches as a native Windows desktop application — no background process, no browser
- Modern visual appearance compared to standard Tkinter
- Ships as a standard Python package via pip — no system dependencies
- Consistent with Python as the chosen language
- Low learning curve for future contributors
- Passes the KISS test: solves the problem without introducing unnecessary complexity

### Consequences
- Application limited to desktop (no web, no mobile) — acceptable per scope
- CustomTkinter is a third-party dependency — must be pinned in requirements.txt
- UI will not match native Windows 11 design language exactly — acceptable tradeoff

---

## ADR-003: SQLite as the Structured Data Index

**Date:** March 7, 2026
**Status:** Accepted

### Context
Structured data (status, dates, fit scores, contacts) needs a queryable store to support list views, filtering, sorting, and dashboard metrics.

Alternatives considered:
- **JSON files per opportunity** — rejected (no query capability, complex to filter/sort)
- **PostgreSQL / cloud database** — rejected (overkill, requires server, fails KISS test)
- **Supabase (OpenBrain pattern)** — rejected (external dependency, internet required, overkill for single user)
- **SQLite** — selected

### Decision
SQLite via Python's standard library `sqlite3` module.

### Rationale
- Zero server infrastructure — single file on local disk
- Automatically backed up alongside OneDrive documents
- Standard library — no additional dependency
- Sufficient for single-user, up to 500 records, local queries
- Disposable and rebuildable from filesystem (see ADR-001)
- Industry-standard choice for embedded single-user applications

### Consequences
- No concurrent write access — acceptable for single-user tool
- Database file must be stored in a known, configurable location
- All queries must be designed to degrade gracefully if database is absent

---

## ADR-004: Dual Artifact Output from Job Fit Analyst (.docx + .md)

**Date:** March 7, 2026
**Status:** Accepted

### Context
The Job Fit Analyst skill currently outputs `.docx` files. PipelinePilot requires machine-parseable structured metadata to populate the SQLite index. Three approaches were evaluated:
1. Parse the existing `.docx` narrative — brittle, fragile
2. Change Job Fit Analyst to output `.md` only — loses rich document formatting
3. Output both `.docx` and `.md` from a single analyst run — dual artifact pattern

### Decision
Job Fit Analyst shall output two fit analysis artifacts per run:
- `fit_analysis.docx` — human-readable, rich formatting, for review and recruiter demos
- `fit_analysis.md` — markdown with YAML front-matter, for PipelinePilot indexing

### Rationale
- `.docx` preserves the full Advocate/Auditor narrative in a professional format readable by anyone
- `.md` with YAML front-matter is trivial to parse reliably — no brittle prose parsing
- PipelinePilot parses only the YAML header — the narrative body is untouched by the indexer
- One analyst run produces both artifacts — no extra User effort
- Separation of concerns: human interface (.docx) vs. machine interface (.md)
- GitHub renders `.md` files natively — excellent for showcase and demo

### Consequences
- Job Fit Analyst skill requires a code change to output both file types
- YAML front-matter schema must be maintained as a documented contract between the two systems
- `analysis_version` field in the YAML enables future model/version tracking
- PipelinePilot integration module must be updated if the YAML schema changes

---

## ADR-005: No Automated Email Processing

**Date:** March 7, 2026
**Status:** Accepted

### Context
Automating email capture (confirmation emails, employer communications) via Gmail API or IMAP integration was considered to reduce manual effort.

### Decision
No automated email processing. Email content is captured manually via paste-into-text-area.

### Rationale
- Gmail API integration introduces OAuth complexity, token management, and an external dependency
- The value gained (saving ~30 seconds of paste effort) does not justify the complexity introduced
- KISS: the User copies and pastes — this is a 10-second operation that requires no infrastructure
- Reduces attack surface and eliminates credential management concerns
- Consistent with the principle: every dependency must justify its inclusion

### Consequences
- User must manually paste confirmation email text into PipelinePilot
- No automatic detection of new employer communications
- Future enhancement path exists if User finds manual capture too burdensome

**Note (August 7, 2026):** The follow-up maintenance skill (Layer 3) uses Gmail MCP to *search* for employer communications during maintenance sessions and surface them for user review. This is consistent with ADR-005 — the skill reads Gmail as a signal source during an interactive session; it does not automatically process, capture, or act on emails without user direction.

---

## ADR-006: Reference and Index, Not Reinterpret

**Date:** March 7, 2026
**Status:** Superseded by ADR-008

### Context
When integrating with Job Fit Analyst output, two approaches were considered:
1. PipelinePilot generates its own fit summary by re-calling an AI model
2. PipelinePilot indexes the existing Job Fit Analyst artifact without generating new AI content

### Decision
PipelinePilot shall never generate its own AI reasoning content. It shall only index what Job Fit Analyst produces.

### Rationale
- Two AI reasoning artifacts for the same role creates drift — they may disagree
- Job Fit Analyst already produces high-quality Advocate/Auditor analysis — reinterpreting it adds no value
- The fit document doubles as an explainability and audit artifact — a second artifact undermines this
- Clean boundary between systems: Job Fit Analyst owns reasoning; PipelinePilot owns lifecycle tracking
- For enterprise AI governance audiences: one traceable artifact per decision is stronger than two competing ones

### Consequences
- PipelinePilot has no AI API dependency — it is a pure management tool
- All AI quality improvements flow through the Job Fit Analyst skill, not PipelinePilot
- `fit_analysis.md` is the single explainability record for every opportunity

*Superseded by ADR-008, March 12, 2026. The core principle (one authoritative AI artifact per role) remains in force. The constraint (no AI in PipelinePilot) is lifted.*

---

## ADR-007: Deterministic, Idempotent Rebuild Index

**Date:** March 7, 2026
**Status:** Accepted

### Context
Given that the filesystem is the source of truth and the database is derived, a recovery mechanism is required. The design of this mechanism is a deliberate architectural signal.

### Decision
`pipelinepilot rebuild-index` shall be deterministic and idempotent. It shall use UPSERT operations (INSERT OR REPLACE) so it can be run any number of times with identical results.

### Rationale
- Idempotency is a hallmark of resilient, production-grade system design
- A deterministic rebuild means the system is always recoverable from first principles
- UPSERT pattern eliminates the need for "was this already indexed?" bookkeeping
- Senior engineers and CTOs recognize idempotent rebuild as a maturity signal
- Supports development, testing, and production recovery with the same command

### Consequences
- All INSERT operations in the rebuild path must use INSERT OR REPLACE, not INSERT
- Rebuild must be tested against: empty database, partially populated database, fully populated database — all must produce identical results
- Summary report (scanned / indexed / warnings / failures) is required output for observability

---

## ADR-008: Embedded Fit Analysis Engine (Supersedes ADR-006)

**Date:** March 12, 2026
**Status:** Accepted

### Context

ADR-006 established that PipelinePilot would never generate its own AI reasoning content. The original design called for fit analysis to be produced exclusively by the Job Fit Analyst Claude skill, invoked externally, with PipelinePilot only indexing the resulting filesystem artifacts.

This decision rested on two assumptions:

1. Clean separation of concerns required a hard boundary — Job Fit Analyst owns reasoning, PipelinePilot owns lifecycle management
2. PipelinePilot was intended for free distribution as a standalone tool with no dependency on Job Fit Analyst, minimizing setup friction for end users

After several days of production use, reality challenged both assumptions. The external invocation model created real friction: switching to Claude.ai to run Job Fit Analyst and then returning to PipelinePilot interrupted the job search workflow at exactly the wrong moment. The tool was demonstrably more useful than anticipated. Optimizing for that usefulness outweighed the original simplicity goal.

Critically: both PipelinePilot and Job Fit Analyst are independently developed, freely distributed, open-source projects by the same author. The dependency is not proprietary. End users who want integrated fit analysis are asked to clone two public repos and configure one API key — a real but manageable cost.

### Decision

Embed `fit_analysis_engine.py` directly into PipelinePilot as a first-class integrated module. Fit analysis is initiated from within the PipelinePilot UI in a single action, requiring only a locally configured Anthropic API key.

The core architectural principle from ADR-006 is preserved: one authoritative AI reasoning artifact per role, no competing or duplicate analysis. The constraint it imposed (no AI API calls inside PipelinePilot) is lifted.

### Rationale

- Production use demonstrated the tool was valuable enough to optimize. Friction removed is value delivered.
- Both components are freely distributed — the dependency is transparent and the cost to end users is documented explicitly
- `fit_analysis_engine.py` is a distinct, isolated module with a documented interface. The boundary is maintained even though the invocation mechanism changed.
- The principle that matters (one authoritative artifact per role, no drift between competing reasoning sources) is fully preserved
- The original free-distribution intent is unchanged — installation now requires both repos and an API key, clearly documented in the README

### Consequences

- End users who want integrated fit analysis must: clone both repositories, install dependencies for both, and configure a valid Anthropic API key locally
- Users who want PipelinePilot as a standalone lifecycle tracker without AI analysis can still use it that way — fit analysis is an optional feature, not a requirement
- `requirements.txt` must include the `anthropic` library
- ADR-006 is superseded. The principle it protected remains. The constraint it imposed is lifted.
- Future changes to fit analysis logic require changes only in `fit_analysis_engine.py` — the module boundary is documented and maintained

---

## ADR-009: Posting Status Log, Action Items Scope Correction, and Ghosted Status

**Date:** August 7, 2026
**Status:** Accepted
**Supersedes:** Portions of PRD v1.3 §7.1 (action_items append behavior)

### Context

The `action_items` field was defined in Data Dictionary v1.0 §5.5 as: *"Free-text per-role task list: research, training, prep."* In practice, the field accumulated five distinct categories of data:

1. **STILL POSTED date trails** — posting verification timestamps (15+ records)
2. **GHOSTED markers** — terminal status indicators with dates (20+ records)
3. **Communication history** — LinkedIn messages, email exchanges (10+ records, duplicating `communication_notes`)
4. **One-time observations** — "Degree required", "Application lost in shuffle" (10+ records)
5. **Pending tasks** — the only content matching the Data Dictionary definition (3 records)

Analysis of all 62 populated `action_items` records across 197 opportunities confirmed that Category 5 (actual action items) represented less than 5% of the field's content. The scope creep was formalized in PRD v1.3 §7.1, which codified `pipi_log_still_posted` and `pipi_close_opportunity` (ghosted=true) appending structured data to `action_items` because no dedicated field existed at build time.

Separately, "Ghosted" was tracked as a text marker (`"GHOSTED: YYYY-MM-DD"`) appended to a free-text field rather than as a first-class lifecycle status. This required text parsing to identify ghosted opportunities, prevented dashboard reporting by closure reason, and created a dependency between status determination and free-text field content.

### Decision

**1. Add `posting_status_log` field.** A new TEXT column in the `opportunities` table. Machine-maintained — written exclusively by `pipi_log_still_posted` and `pipi_close_opportunity`. Not a free-text field for human notes. Format: `STILL POSTED: YYYY-MM-DD | YYYY-MM-DD | ...` on one line, `NOT POSTED: YYYY-MM-DD` on a separate line when posting disappearance is confirmed. All dates ISO 8601.

**2. Restore `action_items` to its Data Dictionary definition.** Pending human tasks only. STILL POSTED dates, GHOSTED markers, communication history, and one-time observations do not belong here.

**3. Add "Ghosted" as a first-class terminal status.** `STATUS_VALUES` gains "Ghosted". `TERMINAL_STATUSES` gains "Ghosted" alongside Passed, Offer, Closed, and Rejected. The `ghosted` boolean parameter on `pipi_close_opportunity` is removed — the full interface is `pipi_close_opportunity(folder_name, status="Ghosted")`.

### Rationale

- Single-purpose fields are queryable, parseable, and governable. A junk-drawer field requires text parsing and heuristics to extract meaning.
- The follow-up maintenance skill (Layer 3) is the primary consumer of posting status data. Building it against a mixed-content free-text field would inherit the mess.
- Ghosted is a distinct closure reason with different implications than Rejected or Closed. Dashboard metrics can now report these as distinct categories without text parsing.
- `pipi_close_opportunity` simplifies: one parameter removed, one code path eliminated.

### Consequences

- Migration required: STILL POSTED dates and GHOSTED markers in existing `action_items` records must be relocated to `posting_status_log` and status field respectively. All dates normalized to ISO 8601.
- `pipi_log_still_posted` in `tools.py` writes to `posting_status_log` instead of `action_items`.
- `pipi_close_opportunity` in `tools.py` drops the `ghosted` boolean parameter. When `status="Ghosted"`, appends `NOT POSTED: YYYY-MM-DD` to `posting_status_log`.
- PRD v1.3 §7.1 is superseded by PRD v1.4.
- Data Dictionary v1.0 §5.5 is superseded by Data Dictionary v1.1.
- Quick-fit status-update path must recognize "Ghosted" as a valid terminal status.
- Future analytics enabled: time from application to ghost, posting duration, ghost rate by company/industry.

---

## ADR-010: Follow-Up Date Standardization — Config-Driven Offset with Monday Snap

**Date:** August 7, 2026
**Status:** Accepted
**Resolves:** PRD v1.3 §7.3 Known Inconsistency

### Context

Follow-up date calculation had three inconsistencies documented across the codebase:

| Source | Stated Offset | Actually Used |
|---|---|---|
| Data Dictionary v1.0 §5.5 | 14 days | No — documentation only |
| Process Flow v1.0, Stage 4 | 14 days | No — documentation only |
| Definition of Done v1.0 §2 | 14 days (default) | No — documentation only |
| `models.py` constant | 30 days | Yes — imported directly by `database.py` |
| `config.py` / `pipelinepilot.config` | 30 days | No — config key exists but `database.py` imports the constant instead |
| `tools.py` `log_still_posted()` | 7 days | Yes — hardcoded `timedelta(days=7)` |

Three different numbers in play (14, 30, 7), two hardcoded, and the one configurable path never read by the code that sets follow-up dates.

Separately, follow-up dates could land on any day of the week. In practice, the user runs follow-up maintenance as a dedicated Monday session. Mid-week follow-up dates created interruptions during pipeline-building work and uneven batch accumulation.

### Decision

**1. Config-driven initial offset, default 14 days.** `database.py` reads `follow_up_offset_days` from config. `models.py` constant updated from 30 to 14 as fallback default.

**2. All follow-up dates snap to next Monday.** A single utility function, `next_monday(reference_date)`, returns the next Monday strictly after the given date. Both paths use it: initial follow-up = `next_monday(date_applied + offset_days)`, still-posted recheck = `next_monday(today)`.

**3. `log_still_posted` hardcoded 7-day interval removed.** Replaced by `next_monday(today)`.

### Rationale

- One lever, one source. The config value is authoritative. The constant is the fallback.
- Monday maintenance is a workflow decision. Most employer rejections arrive Friday afternoons and weekends. Monday morning maintenance reviews the full week's signals in one session.
- Predictable batching. Every follow-up date is a Monday. No mid-week stragglers.

### `next_monday()` Specification

```python
def next_monday(reference_date: date) -> date:
    """Return the next Monday strictly after reference_date.

    If reference_date is a Monday, returns the following Monday (7 days later),
    not the same day — prevents setting a follow-up for today and immediately
    surfacing it as due.
    """
    days_ahead = 7 - reference_date.weekday()  # weekday(): Mon=0, Sun=6
    if days_ahead == 7:  # reference_date is already Monday
        days_ahead = 7   # snap to next Monday, not today
    return reference_date + timedelta(days=days_ahead)
```

### Consequences

- `models.py`: `DEFAULT_FOLLOW_UP_OFFSET_DAYS` changes from 30 to 14.
- `database.py`: `update_opportunity()` reads offset from config. `next_monday()` added as module-level utility.
- `tools.py`: `log_still_posted()` calls `next_monday(today)` instead of `today + timedelta(days=7)`.
- `pipelinepilot.config`: `follow_up_offset_days` value updated from 30 to 14.
- Existing follow-up dates are not retroactively migrated — they snap to Mondays as each opportunity is processed in the next maintenance session.

---

## ADR-011: Multi-Select Status Filtering

**Date:** August 7, 2026
**Status:** Accepted

### Context

`get_all_opportunities()` in `database.py` and `pipi_query_pipeline` in the MCP server accept a single `status_filter` string. Common workflow patterns require viewing multiple statuses simultaneously — for example, all active opportunities (Applied + In Review + Interviewing), or all terminal outcomes (Closed + Rejected + Ghosted + Passed).

### Decision

`status_filter` accepts a list of status strings. The SQL query builds a `WHERE status IN (?, ?, ...)` clause. Backward compatibility preserved: a single string is accepted and wrapped in a list internally.

### Rationale

- Multi-status views are the natural query pattern for pipeline review.
- The addition of "Ghosted" (ADR-009) makes this more pressing — terminal statuses now include five values.
- Backward compatibility means no existing code breaks.

### Consequences

- `database.py`: `get_all_opportunities()` parameter `status_filter: str | list[str] | None`. Each value validated against `STATUS_VALUES`.
- `tools.py`: `query_pipeline()` validates and accepts list for status filter.
- Desktop UI: Multi-select widget replaces single-select dropdown (lower priority).
- MCP tool schema: `status_filter` type changes from `string | null` to `string | array[string] | null`.

---

## ADR-012: Carry job_url Through OB Import and Promote

**Date:** October 6, 2026
**Status:** Accepted

### Context

The quick-fit skill requires `job_url` on every `[quick-fit-log]` block, and the data dictionary (v1.1) makes `job_url` required at capture. In practice the URL never reached a promoted opportunity. It was lost at three points:

1. `ob_bridge.parse_ob_thought()` parsed every `key: value` line, but built the SQLite record from a fixed field list that did not include `job_url`.
2. The `quick_fit_log` table had no `job_url` column, so there was nowhere to store it.
3. `database.promote_quick_fit()` built the opportunity record and JD file without a URL, so the Job URL field on every promoted opportunity started empty.

The URL had to be re-pasted by hand, usually at application time.

### Decision

Store `job_url` on `quick_fit_log` (migration 010) and carry it end to end: OB block → `parse_ob_thought()` → `quick_fit_log.job_url` → `promote_quick_fit()` → `opportunities.job_url` and the `Job URL:` line of the JD file.

- `job_url` stays **optional at import**. Entries written before the capture rule still import; a missing URL is not a parse failure.
- Migration 010 runs **after** migration 008 in `migrate_add_quick_fit_log()`. Migration 008 rebuilds the table from an explicit column list and would drop `job_url` on a fresh install if the column were added first.
- A one-time script, `migrations/backfill_job_url_from_ob.py`, fills `job_url` for entries imported before this fix by re-reading their OB blocks (matched on `ob_thought_id`) and, for promoted entries, the linked opportunity (matched on `promoted_folder_name`). **Existing values are never overwritten.** A URL already in PipelinePilot was most likely pasted by hand at application time and is treated as authoritative. Dry run by default; `--apply` takes a timestamped backup first.

### Alternatives Considered

- **Re-read OB at promote time instead of storing the URL.** Rejected: promote would depend on OpenBrain being reachable and on the thought still existing, and `quick_fit_log` rows would remain incomplete for queries and review.
- **Make `job_url` required at import.** Rejected: every pre-rule entry would become a parse failure on re-import, and recruiter-sourced roles with no public posting would fail. Enforcement stays at capture.
- **Backfill that overwrites existing URLs with the OB value.** Rejected: manual entries made at application time are newer and more accurate than the capture-time URL.

### Consequences

- `quick_fit_log` gains `job_url TEXT` (additive, nullable). `opportunities` schema is unchanged.
- `filesystem.create_opportunity_folder_with_jd()` and `_create_blank_jd()` accept an optional `job_url`.
- New tests in `test_ob_bridge.py` cover a block with and without `job_url`.
- Promoted opportunities open with the posting URL already filled in.

---

## ADR-013: Credentials by Vault Reference — No Secrets in pipelinepilot.config

**Date:** October 12, 2026
**Status:** Accepted (Jonathan Openshaw, October 12, 2026). Implementation pending: Phases 0–4 below.
**Relates to:** security review finding — live API keys stored in plain text in `pipelinepilot.config`; related fixes: Settings labels that called the OpenBrain key a "service_role JWT", and OB import returning an empty list on an authentication failure.

### Context

PipelinePilot holds two live secrets in plain text in `pipelinepilot.config`:

- `ob_supabase_key` — the per-consumer Supabase secret key used to read quick-fit entries from OpenBrain. Full read/write at the database, although PipelinePilot only reads.
- `anthropic_api_key` — used by the embedded fit analysis engine (JFA).

They are read in four places: the OB import in the desktop app (`pipelinepilot.py`), the MCP server's `run_ob_import` (`mcp_server/tools.py`, from config loaded at server start), the JFA launch check (`pipelinepilot.py`), and `fit_analysis_engine._get_api_key()`, which also falls back to a `ClaudeAPIkey.txt` file in the job search root. Settings shows both values in editable fields.

Both keys already live in a Dashlane "agent vault": a separate Dashlane account that holds only agent and API credentials. A post-hoc security review rated the plaintext config copies as a must-fix finding. Jonathan decided: PipelinePilot fetches both keys from the vault at runtime through `dcli`; programs and agents may call `dcli`, but values are never printed or echoed; OneDrive (including version history) counts as protected storage, so no rotation is required after the migration.

**Operational constraints set by Jonathan.** PipelinePilot runs the active job search, so the change must carry no risk of downtime or data corruption, with a tested backup and backout plan before the working copy is touched. When the vault needs re-authentication, Jonathan must be prompted to enter the master password. He must be able to see when the keys are retrieved.

**Observed `dcli` behavior (Windows, 2026-10-12).** Lexi's fact-check (2026-10-12) found **no official documentation** for `dcli status` output, or for `dcli read` behavior when locked or missing, or its exit codes; `dcli read` console output already changed in v6.2447.0. Everything below is observed on the installed version only. **Tested dcli version: 6.2640.1.** After any dcli upgrade, rerun the state-table tests before the next OB import or JFA run. Dashlane documents that `dcli` saves the master password in the OS keychain by default; `dcli lock` locks it until the master password is entered again. Documentation does not state session length, idle auto-lock, or forced re-login intervals. Tested on Jonathan's machine:
- `dcli status` never prompts. Unlocked: `Logged in: Yes`, `Login: <account>`, `Locked: No`. Locked: same with `Locked: Yes`. Logged out: `Logged in: No` (no `Locked` line).
- Locked: `dcli read …` and `dcli sync` prompt `Please enter your master password:` in the terminal; afterwards reads succeed without prompting.
- Logged out: `dcli sync` runs the full login in the terminal — account email → a dashlane.com device-registration URL printed in the terminal → token pasted from that page → email/authenticator one-time code → master password. A wrong master password discards the whole login (observed, not documented; harmless because the next operation always re-checks status).

**Security model, stated plainly.** While the agent vault is unlocked, any process running as Jonathan's Windows user can read it. The Windows sign-in is the effective lock. The separate agent-only account limits what such access can reach. "Never stored" below means no application-controlled persistence; the value necessarily exists briefly in process memory while a request is made.

### Decision

**1. One credential module.** New `vault.py` is the only code that touches a credential value outside the HTTP request that uses it. `get_secret(item, caller)` runs `dcli status` (no shell, `stdin` closed, stdout/stderr captured, 10-second timeout), parses it, and evaluates these rows **in order; the first match wins**. Anything not matched fails closed.

| # | `dcli status` result | Action |
|---|---|---|
| 1 | `dcli` not found | `VaultError("dcli-missing")` |
| 2 | Non-zero exit, timeout, unparseable output, or any field appearing twice with different values | No read. `VaultError("status-unrecognized")` |
| 3 | `Logged in: No` (`Locked` and `Login` not required; ignored if present) | Open unlock window (§2); `VaultError("not-logged-in")` |
| 4 | `Logged in: Yes` but `Locked` or `Login` missing | No read. `VaultError("status-unrecognized")` |
| 5 | `Logged in: Yes`, `Login` does **not** match the configured account (locked **or** unlocked) | No read, no window. `VaultError("wrong-account")`: "dcli is logged in to a different Dashlane account. Run `dcli logout`, then try the operation again to log in to the agent vault." Wrong account wins over locked so the window never unlocks the wrong vault. |
| 6 | `Logged in: Yes`, `Login` matches, `Locked: Yes` | Open unlock window (§2); `VaultError("locked")` |
| 7 | `Logged in: Yes`, `Login` matches, `Locked: No` | Append `attempt`; `dcli read`; append `retrieved`; return value |

Parsing: field names and Yes/No values compared case-insensitively after trimming; `Login` compared to the configured account email after trimming and lower-casing.

**Read by item ID, not title.** Dashlane documents that `dl://<title>` returns the *first* item with that title, so a duplicate or renamed item could silently hand over the wrong key. Config therefore stores the Dashlane **item ID** for each key, and reads use `dcli read dl://<item-id>/password` (ID lookup is also faster). Test vault access shows each item's title (`dl://<item-id>/title`) for confirmation, never the secret.

**Clean environment for dcli.** `vault.py` runs every `dcli` command with `DASHLANE_SERVICE_DEVICE_KEYS` and `DASHLANE_ENROLLED_TEAM_DEVICE_KEYS` removed from the child environment, so a stray variable cannot switch dcli to a different account or device mode.

**Version on record.** The first `get_secret` call in each process attempts to run `dcli --version` and, when available, logs it (event `dcli-version`, version string only), so an upgrade is visible in the access log next to any change in behavior. Version logging is best-effort: it is skipped silently if `dcli --version` is unavailable, times out, exits non-zero, or returns no output; credential retrieval still proceeds through the ordered status and state checks.

**Account binding.** New non-secret config setting `agent_vault_account` (the agent account's email). It is required: if empty, `get_secret` raises `VaultError("not-configured")` without calling `dcli read`. It is also printed in the unlock window header.

**A repeated operation never trusts the window.** PipelinePilot never treats the unlock window's exit code as proof of authentication. A desktop retry or a repeated MCP call reruns `get_secret` from the top, starting with `dcli status`. A cancelled window, a failed sync, or a wrong master password therefore simply shows up as the same state on the next status check.

**2. One unlock window for both states.** When the vault is locked or logged out, PipelinePilot opens a visible console window titled *Unlock agent vault* running a small helper, `unlock_window.py`. The helper sets its console title to *Unlock agent vault* itself, then prints a header — the agent account email to use, and the login steps in order (email → open the printed dashlane.com link → paste the token → one-time code → master password; locked vaults ask for the master password only) — then runs `dcli sync` attached to that console. **If `dcli sync` exits 0, the helper exits and the window closes by itself.** If it exits non-zero, the helper prints "Login did not complete. Close this window, then try the operation again." and waits for the window to be closed. The helper never captures `dcli` output and never reads a credential. The master password, token and one-time code are typed into `dcli` only; no PipelinePilot code sees them. No custom form.

The desktop app shows: "Complete the steps in the Unlock agent vault window, then try the operation again." MCP callers receive the same text as a tool error and relay it. **No window storms:** within one process, `vault.py` keeps the handle of the helper it launched. While that helper is still running, another attempt launches no second window and raises "The Unlock agent vault window is still open. Finish in the open window, or close it with Ctrl+C, then try the operation again." Because a successful helper exits on its own, an old window can never block the unlock window for a later relock. (Separate processes — the desktop app and the MCP server — could each open one; accepted.) If the window cannot be launched, the error says so and tells Jonathan to run `dcli sync` in a terminal, then try the operation again.

**3. Values are never printed or stored.** `get_secret()` captures `dcli read` stdout/stderr (never inherits the console), never logs them, never formats the process object or raw output into any message, and raises `VaultError` with `from None` so no captured output travels in a chained exception. Errors name the item and a fixed failure class only. The value is never written to disk, environment variables or the config file, and is not cached across operations. Each OB import (desktop or MCP) and each JFA run calls `get_secret` once and passes the value straight to the request client. **Test vault access** discards returned values. HTTP/SDK debug logging (`httpx`, `anthropic`, `supabase`) stays at WARNING or above so request headers are never logged.

**4. Vault access log — the record is a precondition.** In `logs/` in the PipelinePilot folder (gitignored), one file per process so the desktop app and the MCP server never write to the same file: `vault_access_desktop.log` and `vault_access_mcp.log` (Windows gives no cross-process atomic-append guarantee; separate files remove the question without locking code). One line per event, written with a single write and flushed: ISO timestamp, item name, caller, event. Never a value.
- Callers (fixed list): `desktop-ob-import`, `desktop-jfa`, `mcp-ob-import`, `settings-test`.
- Events (fixed list): `dcli-version`, `attempt`, `retrieved`, `locked`, `not-logged-in`, `wrong-account`, `unlock-window-opened`, `status-unrecognized`, `item-failed`, `timeout`, `dcli-missing`, `not-configured`.
- Ordering: `attempt` is appended before `dcli read`; `retrieved` is appended after a successful read and **before** the value is returned. If either append fails (missing or unwritable `logs/`), `get_secret` discards the value and raises `VaultError("log-unwritable")` — no key is ever handed out without a record.
- Semantics, named accurately: the log proves **retrieval from the vault by a named caller**. It does not record whether the downstream request then succeeded; because keys are fetched once per OB import or JFA run, retrieval time is the operation time. It also shows how often re-authentication is actually needed.

**5. Config holds names, not values.** `pipelinepilot.config` gains `agent_vault_account`, `ob_key_vault_id` and `anthropic_key_vault_id` (Dashlane item IDs of the two key items; required, no defaults; looked up once in Phase 1), and optional `dcli_path` (default `dcli` on PATH). The code stops reading `ob_supabase_key` and `anthropic_api_key` and never falls back to them. They are removed from `DEFAULTS`; whether they survive in the file during burn-in no longer matters for backout (see Backout).

**6. Failures are visible.** In `ob_bridge.fetch_qfl_thoughts()`, a non-200 response from Supabase raises an error instead of returning `[]`, so a bad vault credential cannot masquerade as an empty import. Shipped as its own commit with its own test, separately revertible.

**7. Remove the `ClaudeAPIkey.txt` fallback** from `fit_analysis_engine._get_api_key()` and the JFA launch check.

**8. Settings.** The two key fields are replaced by `agent_vault_account`, the two vault item IDs, and a **Test vault access** button that runs the full flow for both items and reports `OK` or the failure class, never a value. Labels and the "OB Not Configured" message stop referring to a "service_role JWT" — its own commit.

### Rollout, backup and backout

This change touches no database schema and no opportunity folders, but backup and backout are planned for the corruption case anyway, and rehearsed before the working copy is touched. Backups live in the protected OneDrive tree; config backups contain the legacy key values and are deleted in Phase 4.

**The backup set is the only supported database recovery path. OneDrive version history is not one:** it keeps 30 days, a replace-by-rename may not be recorded as a version, and OneDrive can upload a live `.db` and its `-wal` at different moments, so cloud versions of the database may be inconsistent.  is about key exposure, not recovery.

**Before any backup or restore:** be online, or set `00_JobSearch` and `PipelinePilot_Backups` to *Always keep on this device* (cloud-only placeholders download when read; offline reads fail and the run reports FAIL rather than skipping). **Pause OneDrive sync for the duration of a restore** so it cannot hold files open (the restore retries a locked replace three times, then fails safely with production unchanged).

**Phase 0 — Mark the recovery point.** In the working PipelinePilot folder: confirm `git status` is clean; tag the current commit `pre-adr013`.

**Phase 1 — Build, test and rehearse away from the working copy.** Separate checkout on branch `adr-013-vault`, with its own `pipelinepilot.config` pointing at a **copy** of the database and a scratch job search root; MCP tested against the same copy via `PIPI_MCP_DB_PATH`.
- *Build pass criteria:* automated tests green (see Tests); manual runs in **both** the desktop app and the MCP tool of: unlocked; locked (`dcli lock` first); logged out; wrong password then successful retry; window closed without completing then retry; access log lines correct; sentinel absent everywhere.
- *Backout rehearsal (on the clone, before cutover):* the backup and restore scripts read paths from the config beside them, so run from the clone checkout they act only on the clone. With the clone stopped: run `PipelinePilotBackupFile.bat`; damage the clone (change the config, delete rows); run `PipelinePilotRestoreFile.bat --only config`, then `--only database`; confirm `RESULT: PASS`, `integrity_check` = `ok` and row counts matching the backup; check out `pre-adr013` in the clone; start the desktop app and the MCP server against the restored clone; read-only smoke test (open pipeline view, list opportunities via MCP). Record the time taken. Cutover does not start until this passes.

**Phase 2 — Cutover, at a quiet time.**
1. Fully stop PipelinePilot **and** Claude Desktop (which hosts the MCP server); confirm no process holds `pipelinepilot.db`. Pause OneDrive sync until step 2 finishes.
2. Fresh cutover backup: run `PipelinePilotBackupFile.bat`. It copies the database through SQLite's backup API (WAL contents included), the config, and the job search root; records size, modified time and SHA-256 for every file in `manifest.csv`; runs `PRAGMA integrity_check` and per-table row counts; and writes `BACKUP_COMPLETE` only if every item verified. Cutover continues only on `RESULT: PASS` **and** `VALID FOR CUTOVER: YES` (the tool marks a backup not valid for cutover if PipelinePilot, its MCP server or Claude Desktop was running, or if its process check could not run).
3. Merge `adr-013-vault` to `main`; pull in the working folder.
4. Start **PipelinePilot only** (Claude Desktop stays closed, so the MCP server cannot run with incomplete settings). Set and save `agent_vault_account` and the two item IDs in Settings. Run Test vault access, one OB import, one JFA run.
5. Start Claude Desktop. MCP OB import: N/A until the MCP server is ported to the current mcp version. Check the access log for the three desktop operations (settings-test, desktop-ob-import, desktop-jfa).

**Stop / backout triggers (Phases 2–3).** Any of: `integrity_check` not `ok`; opportunity row count drops unexpectedly; OB import or JFA fails for a reason other than vault state that Jonathan can clear by unlocking; any key value appears in a log, dialog, error or file; Jonathan's call.

**Backout (any time in Phases 2–3).**
1. Fully stop PipelinePilot and Claude Desktop; pause OneDrive sync. (The restore refuses to run while either is running, or if it cannot confirm they are stopped.)
2. `git checkout pre-adr013` in the working folder.
3. Run `PipelinePilotRestoreFile.bat --only config` and choose the cutover backup. It re-verifies the backup's hashes, saves the current config under `RESTORE_<time>/pre_restore/`, and restores the config that holds the legacy key values. Settings changes made during burn-in are lost — accepted for a 7-day window. If that copy is unusable, re-enter the two values by hand from the Dashlane agent vault.
4. Restart and smoke test as in the rehearsal (`integrity_check`, row count, pipeline view, one MCP list).
5. Only if step 4 fails: `PipelinePilotRestoreFile.bat --only database` (run `--dry-run` first). It moves any live `-wal`/`-shm` aside before restoring. This loses opportunity changes made since cutover; note them before restoring and re-enter by hand. The replaced database is kept in `pre_restore/`.

**Phase 3 — Burn-in, 7 days of normal use.** Review `logs/vault_access.log` at the end: every retrieval has a caller; no unexpected callers; re-authentication frequency noted.

**Phase 4 — Completion (Jonathan sign-off required).** Remove `ob_supabase_key` and `anthropic_api_key` from `pipelinepilot.config` by hand; confirm with a count-only key-shape check that the file contains no secret-shaped string; delete the cutover and rehearsal config backups. This closes the one-step code-only rollback: after Phase 4, running `pre-adr013` again needs the keys re-entered by hand from the vault. is then resolved. The `pre-adr013` tag and the DB backups stay.

### Rationale

- One place for each secret (the vault), one module that reads it, nothing written back to disk.
- `dcli status` gives a prompt-free state probe, so the program never hangs on an unanswerable prompt; the state table makes every outcome explicit and anything unexpected fails closed.
- One `dcli`-owned window for both locked and logged-out keeps the master password and second factor out of PipelinePilot entirely, with the least code.
- Binding to the configured account stops a same-named item in the wrong vault from being sent to a service.
- Per-operation fetch is the simplest correct design for infrequent operations; a rotated key takes effect on the next operation, so the next Anthropic key rotation becomes a vault-only change.
- A fail-closed access log means every key handed out has a record.
- Backout restores the cutover config instead of relying on legacy fields surviving in place, so no settings-save path can break rollback.

### Rejected Alternatives

- **Environment variables filled by `launch.bat`.** Two launch paths would each need a launcher; values would sit in inherited process environments.
- **Windows Credential Manager / Python `keyring`.** A second secret store beside the vault; two places to rotate.
- **Keep the keys in the config file because OneDrive is protected.** Rejected: the decision to fetch from the vault keeps one location per secret.
- **Detect a locked vault by timing out a read.** Slower, and indistinguishable from other hangs.
- **dcli non-interactive service-device mode** (`dcli devices register` + `DASHLANE_SERVICE_DEVICE_KEYS`, documented, no prompts). Puts a vault-wide secret back into an environment variable or file — the problem this ADR removes — and drops the master-password prompt Jonathan asked for.
- **Pass the master password to `dcli` programmatically, or collect login steps in a custom PipelinePilot form.** Routes the master password and second factor through PipelinePilot code.
- **Background credential broker or app-lifetime cache.** More moving parts; a rotated key would not apply until restart.
- **Per-request "key used" event at each call site** (suggested in review). Retrieval is once per operation, so retrieval time already answers "when were my keys used"; extra events add code in two modules for little gain. Rejected by Jonathan, 2026-10-12.
- **Code-only backout relying on legacy fields surviving every settings save** (v2). Replaced by restoring the cutover config backup.

### Consequences

- **Dependency:** `dcli` installed and logged in to the agent account on any machine that runs OB import or JFA. All other PipelinePilot functions work without it.
- **To verify in Phase 1:** that the MCP server, started by Claude Desktop, can open the unlock window (Windows `CREATE_NEW_CONSOLE`). If it cannot, MCP returns the error with instructions to unlock from the desktop app or run `dcli sync` in a terminal; this is acceptable.
- **Backup and restore tooling (already built, tool v1.2):** `PipelinePilotBackupFile.bat`, `PipelinePilotRestoreFile.bat`, `tools/pp_backup_restore.py`. Backup: SQLite backup API, `integrity_check`, row counts, `foreign_key_check`, `user_version` and schema hash compared source-to-copy; SHA-256 per file; `VALID FOR CUTOVER` flag; process re-check at end. Restore: re-verifies the backup; refuses while PipelinePilot, the MCP server or Claude Desktop runs, or when the process check fails; stages and verifies a temp copy before touching production; moves live `-wal`/`-shm` aside only at the replace and puts them back if it fails; retries locked replaces; saves replaced files to `pre_restore/`; halts on a database/config failure; `--dry-run`, `--only`, `--path`. Every run, including refused ones, writes `run.log`, `manifest.csv`, `summary.json` and a line in `PipelinePilot_audit.log`. Tested on scratch data (cases listed in OB).
- **Code:** new `vault.py` and `unlock_window.py`; changes to `config.py`, `models.py`, `pipelinepilot.py` (Settings, OB import, JFA check), `mcp_server/tools.py`, `fit_analysis_engine.py`, `ob_bridge.py`; `.gitignore` covers `logs/`.
- **Tests (mocked subprocess, synthetic sentinel secret, no real vault):**
  - State table: each row, including logged out without a `Locked` line, case/whitespace variants, duplicate contradictory fields, unparseable output, status non-zero and timeout.
  - Account binding: wrong account while unlocked and while locked; `agent_vault_account` empty.
  - Read failures: non-zero, empty output, timeout (including a read that hangs while the vault is unlocked, e.g. an auto-sync waiting on input), `dcli` missing.
  - Read by ID: `dl://<item-id>/password` used; Test vault access shows the title only; the two Dashlane environment variables are absent from the dcli child environment; `dcli-version` logged once per process.
  - Unlock window: launched once per process while running; launch failure reported; the repeated operation reruns status.
  - Access log: `attempt` before read; `retrieved` before return; unwritable/missing `logs/` → no value returned; fixed caller/event values; desktop and MCP callers write to their own files.
  - No-leak: sentinel absent from stdout/stderr, exception text and `__cause__`/`__context__`, dialog/MCP error text, access log, other app logs, config, environment, argv, and any file written during the run.
  - Unlock helper: `dcli sync` exit 0 → helper exits; non-zero → helper waits; a repeated operation reports the window still open; after it is closed, another attempt opens a new window. Successful login, later relock → a new window opens.
  - State-table precedence: logged out with and without `Locked`/`Login`; wrong account while locked → `wrong-account`, no window; `Logged in: Yes` missing `Locked` or `Login` → `status-unrecognized`.
  - `ob_bridge` non-200 raises; MCP `run_ob_import` uses `get_secret()`; a changed vault value is used on the next operation.
- **Docs:** README setup, Data Dictionary config keys, CHANGELOG, MCP Server PRD (credential source).
- **No rotation** is required by this change. The Anthropic key still rotates before its expiry date.
- `migrations/backfill_job_url_from_ob.py` retired — one-time ADR-012 backfill already applied; recover from git history if ever needed.
- **Out of scope:** credentials held by other tools and agents.

### Review

Reviewed under Jonathan's multi-model review gate before acceptance: Claude (author), Gee (ChatGPT) in three rounds, Mini (Gemini) on design and code, and Lexi (Perplexity) as a fact-check of the external dcli, SQLite, Windows and OneDrive assumptions. All three reviewers returned APPROVE_WITH_CHANGES. Every blocking finding was fixed before acceptance, including two defects in the backup/restore tool found by the fact-check (a failed replace could strand the live WAL file; a failed process check let a restore proceed). Two suggestions were declined for simplicity: reading the Claude Desktop config to identify the MCP server (restore refuses whenever Claude Desktop runs), and having the unlock window report its own visibility (verified in Phase 1, with a fallback).

### Operational Note (December 9, 2026): `dcli` Through WSL on Windows

**Status:** Recorded by the owner on December 9, 2026. Deployment change only: no PipelinePilot code changed, so it has not been through the review gate. The decision above is unchanged.

**What happened.** On a Windows machine with **Smart App Control** turned on, the Windows build of `dcli` stopped starting: `An Application Control policy has blocked this file.` `dcli.exe` itself is Authenticode-signed by Dashlane, but on every run it unpacks native Node modules (`argon2`, `clipboard`, `keyring`, `better-sqlite3`) into `%USERPROFILE%\.cache\pkg\` and those files are unsigned. Smart App Control judges each file by its own signature and cloud reputation, and it cannot exempt a single app. The block came and went with that reputation: the modules ran for weeks, then `argon2` was blocked on November 20 and `clipboard` on December 9, 2026. Dashlane tracks the problem as [dashlane-cli#411](https://github.com/Dashlane/dashlane-cli/issues/411) (open, no response at the time of writing). The newest Windows release then, v6.2649.1, did not start at all (missing `playwright-core\browsers.json`), so no Windows build fixed it.

**What changed.** PipelinePilot now runs the **Linux** build of `dcli` inside WSL (Ubuntu), where Smart App Control does not apply:

- The Linux `dcli` (v6.2642.0, SHA-256 checked against the GitHub release) is installed in the WSL user's `~/.local/bin`.
- A two-line wrapper, `dcli-wsl.cmd`, runs `wsl.exe -d Ubuntu --exec <path-to-linux-dcli> %*`. The existing `dcli_path` setting points to it. A `dcli.cmd` with the same line lets a plain `dcli` in a terminal use it too.
- WSL `dcli` is a separate Dashlane device: it is registered and logged in once with `dcli sync`, as in the README.
- **Keep WSL running.** Ubuntu has no OS keychain, so `dcli` keeps the unlocked vault key in Linux kernel memory. WSL stops the distribution about 60 seconds after its last process exits, which wipes that memory and re-locks the vault, so every operation would hit the unlock window. A logon scheduled task runs `conhost.exe --headless wsl.exe -d Ubuntu --exec sleep infinity` to keep Ubuntu up. The vault is unlocked once per Windows logon (`dcli sync` or the unlock window) and stays unlocked until sign-out or reboot.

**How this fits the decision above.**

- Every rule in the state table, the access log, the clean child environment, account binding and read-by-ID is unchanged and verified through the wrapper: cold start of WSL plus `dcli status` took 2.7 seconds (limit 10), `status` output parses, a locked read fails non-zero with an empty stdout, and Test vault access and both secret reads succeeded. `test_vault.py`: 43 passed.
- No second secret store is added (Rejected Alternatives, Credential Manager / `keyring`). The unlocked key lives only in memory for the logon session, which is close to the Windows build's behavior.
- **Turning off Smart App Control** was the other fix considered. It was rejected to keep the protection on: it removes a protection layer for every program, and on some Windows builds it cannot be turned back on without resetting Windows.
- **Running `dcli` in a Docker container** was rejected: Docker Desktop also runs on WSL, so a container has the same missing keychain and must also stay running, and starting Docker Desktop takes longer than the 10-second `dcli` timeout.

**Backout.** When Dashlane signs the bundled modules (#411), install the Windows build again, set `dcli_path` back to `dcli` or its full path, and remove the wrapper and the logon task.

---

*ADRs 001–007 produced from a structured requirements interview and cross-platform AI design session (Claude + ChatGPT) conducted March 7, 2026.*
*ADR-008 added March 12, 2026, following several days of production use.*
*ADRs 009–011 added August 7, 2026, driven by follow-up maintenance skill design work and data analysis of all 197 pipeline records.*
*ADR-012 added October 6, 2026, after tracing why job URLs captured at quick-fit never reached promoted opportunities.*
*ADR-013 added October 12, 2026, after a security review found live API keys in plain text in the config file; reviewed by Claude, ChatGPT, Gemini and Perplexity before acceptance.*

---

## ADR-014: Status Model v2 and Archive on Done

**Date:** October 28, 2026
**Status:** Accepted (Jonathan Openshaw, October 28, 2026). Amended October 28, 2026 (Amendment 1). Implemented October 28, 2026; see Implementation Notes.
**Amends:** ADR-009 (terminal statuses), ADR-011 (status filtering defaults)

### Context

After eight months of daily use, the 12-value status list no longer matches how the pipeline is worked:

1. **Three statuses are unused.** A status count on 2026-10-28 (303 opportunities) found none in New, Capturing or In Review. New and Capturing are still hard-coded as defaults in four places (desktop new-opportunity form, `create_opportunity()`, `promote_quick_fit()`, and new folders found by `rebuild_index()`), so every promoted quick-fit enters as Capturing and is later moved to Analyzing. In Review drifted from employer-portal wording and is in practice Applied or Pursuing.
2. **No state for "analyzed, decided to apply, not yet submitted."** Those opportunities stay in Analyzing next to fresh imports, and the Pursuit Tracker (which queries Capturing, Analyzing and Pursuing) mixes three different kinds of work: new intake, roles waiting to be submitted, and live applications past their first follow-up. Its checklist columns (fit analysis completed, cover letter reviewed, resume reviewed) only apply before submission.
3. **Pursuing changed meaning.** It is now set at the first follow-up after Applied (roughly two weeks in), not before application.
4. **Offer is listed as terminal** in `TERMINAL_STATUSES` even though an offer needs a decision.
5. **Done opportunities crowd the active tree.** 253 of 303 folders under the job search root are in a terminal status. They slow the Opportunities view (every status loads by default), clutter Explorer, and block reuse of a `Company_Role` folder name when the same employer reposts the role, which the pipeline treats as a new opportunity.

### Decision

**1. Ten statuses in three groups, by whose move it is.**

| Group | Statuses |
|---|---|
| My move | Analyzing, Ready, Offer |
| Their move | Applied, Pursuing, Interviewing |
| Done | Passed, Rejected, Ghosted, Closed |

- **Ready** (new): fit analysis done, decided to apply, not yet submitted.
- **Retired:** New, Capturing, In Review. All four hard-coded defaults become **Analyzing**.
- **Offer** leaves `TERMINAL_STATUSES`. **In Review** leaves `POST_APPLICATION_STATUSES`.
- `models.py` gains `STATUS_GROUPS` (the table above) and `DONE_STATUSES`, which equals `TERMINAL_STATUSES` (Passed, Rejected, Ghosted, Closed).
- **Applied, for recruiter-submitted roles,** means the right-to-represent is signed and submission details are sent. A recruiter screen before the client conversation is Interviewing.

**2. Views follow the groups.**

- The Opportunities status filter offers the three groups plus individual statuses, and defaults to My move + Their move instead of All.
- **Pursuit Tracker becomes the Application Queue:** Analyzing and Ready only, Ready listed first. Its checklist columns (`jfa_completed`, `cl_reviewed`, `resume_reviewed`) are application-preparation tasks, so they stay with this view.
- **Live applications** (Applied, Pursuing, Interviewing) are worked from Follow-ups Due, which already lists them by follow-up date, and from the Opportunities filter set to Their move. No separate tracker view is added.

**3. Archive on Done.** When an opportunity's status changes to a Done status, through any write path (desktop edit, MCP `pipi_update_status`, MCP `pipi_close_opportunity`), PipelinePilot moves its folder from the job search root to the archive root and sets `archived = 1`, through one database function that every path calls.

- **Archive root:** `001_ArchiveJobSearch`, a sibling of the job search root, inside the same cloud-synced tree so it keeps the same backup protection. Optional config key `archive_root` overrides the default. At startup PipelinePilot refuses an archive root that is the job search root, is inside it, or contains it, and one on a different volume.
- **The move is a same-volume rename** (`os.rename`), never copy-then-delete and never an overwrite. A missing source folder or an existing destination folder refuses the change and reports both paths. A completed local rename does not mean the cloud copy has synced; PipelinePilot does not claim it has.
- **Path length:** before moving, the longest file path the move would produce is checked against the Windows 260-character limit. The archive root name is 8 characters longer than the job search root name, and artifact file names repeat the folder name, so a path that fits today can exceed the limit after the move. An item over the limit is refused with the offending path; nothing moves. *(Boundary stated exactly in Amendment 1.)*
- **Order and failure handling:** the folder moves first. `PermissionError` or `OSError` on the move (a file open in Word, a OneDrive lock) refuses the status change with a plain message to the desktop app or MCP client, and nothing changes. The status and `archived` are then written in a single database transaction. If that write fails, the folder is renamed back. If the rename back also fails, the error names both paths and the consistency check (below) reports the record until it is resolved.
- **Concurrency:** archive, opportunity creation and promote, `rebuild_index()` and the migration script each hold one lock file for the duration of the operation. The lock lives **outside the cloud-synced tree**, in `%LOCALAPPDATA%\PipelinePilot\pipi_fs.lock`, created with exclusive-create: a lock file inside OneDrive would be uploaded on every create and delete, could be held open by the sync client at the moment PipelinePilot tries to remove it, and could reach another machine as a stale or conflicting copy. The desktop app and the MCP server run as the same Windows user, so both resolve the same path. The lock coordinates processes on one machine only; running PipelinePilot against the same database from two machines at once is unsupported, as it already was. While holding it they re-read the row and re-check both paths. If the lock is held, the request is refused with a message ("another PipelinePilot operation is in progress; retry"). The lock records process ID and start time; a lock older than 10 minutes whose process is gone is treated as stale and removed with a log entry. A Done request for a record that is already archived changes the status only and moves nothing. Writes to other fields of an archived record are allowed and move nothing.
- **Consistency check:** at desktop startup and before every `rebuild_index()`, PipelinePilot lists (a) rows with `archived = 0` whose folder exists only under the archive root, (b) rows with `archived = 1` whose folder exists only under the job search root, and (c) rows whose folder exists in both or neither. It reports them; nothing is repaired automatically and no folder is moved or overwritten without the user's choice. Each repair is an explicit lifecycle decision, committed with `archived` in one transaction:
  - (a) Folder in the archive, record active (an archive interrupted after the rename): **Complete archive**, where the user picks the intended Done status and it is committed with `archived = 1`; or **Restore**, which renames the folder back to the job search root and keeps the previous status.
  - (b) Folder in the active tree, record archived (an undo or rename-back interrupted, or a hand copy): **Return to archive**, which renames the folder back into the archive and keeps the Done status; or **Reactivate**, where the user picks an active status and it is committed with `archived = 0`.
  - (c) Folder in both or neither: reported with both paths for the user to resolve by hand; no repair offered.
- **The database row stays,** with `archived = 1`. Views, the dashboard and stats already exclude `archived = 1`; counts and history are kept. *(Superseded by Amendment 1: active views exclude archived rows, history views include them.)* `rebuild_index()` already never deletes rows and scans only the job search root, so archived folders are not rebuilt into the active pipeline. It also skips, with a warning, any folder under the job search root whose name matches a row with `archived = 1` (a folder copied back by hand), and leaves that row unchanged.
- **Path resolution:** every place that opens or reads an opportunity's folder resolves the path through one function that returns the archive location when `archived = 1`.
- **Done is final.** A role that comes back, from a repost or an employer reaching out again, is a new opportunity record (existing pipeline rule). There is no un-archive path in the app.
- **Folder-name reuse:** if a generated `Company_Role` name is already in use, checked case-insensitively (Windows rules) against database keys, folders under the job search root and folders under the archive root, a `_YYYY-MM` suffix is added; if that is also in use, `_YYYY-MM-2`, `_YYYY-MM-3` and so on. The base is shortened as needed so the full name stays within the 60-character limit `rebuild_index()` enforces. The name is chosen and the folder created while holding the lock.

**4. Retired values.** At startup, any row still holding a retired status is mapped (New and Capturing to Analyzing, In Review to Applied) and each change is logged. This covers a restored older backup or an older writer.

**5. Recovery boundary.** Status has always lived only in SQLite; this ADR does not change that but makes it explicit. A fresh `rebuild_index()` from an empty database recovers the active opportunity folders and their file-derived fields only: statuses default to Analyzing, and archived records, dates and lifecycle history are not recovered. The database backup is the recovery path for lifecycle data, and OpenBrain holds the quick-fit and status-update record. `tools/pp_backup_restore.py` already backs up the database with SQLite's online backup API and runs `integrity_check` on source and copy; its scope is extended to include the archive root, so archived folders stay backed up after they leave the job search root.

**6. One-time archive of existing Done folders**, `migrations/archive_done_folders.py`:

- **Refuses to run while PipelinePilot or its MCP server is running** (the same process check the restore tool uses) and holds the lock file for the whole run.
- **Dry run by default.** It lists every opportunity in a Done status whose folder is under the job search root, with source and destination paths, and flags conflicts: destination exists, source missing, path over the limit (Amendment 1), and files that appear to be open. The open-file check is best effort; every condition is checked again at apply time.
- `--apply` first runs the backup (database, job search root and archive root) and refuses to continue unless it reports PASS; the manifest records the backup folder name. For each item the manifest records its progress. During the run the manifest is written to `%LOCALAPPDATA%\PipelinePilot\archive_manifest_<timestamp>.json` and rewritten atomically after every step, outside OneDrive so the sync client cannot hold it open mid-replace. When the run ends, including after a failure, it is copied to `logs/` in the PipelinePilot folder (gitignored, cloud-synced) so the record is backed up; `--resume` and `--undo` accept either copy. The manifest records `intent` before the rename, `moved` after it, and `db_done` after the database commit, together with source path, destination path and the previous `archived` value. An item that fails is recorded with its error and the run continues with the next item; the summary lists every failure.
- **Resume:** re-running `--apply` with `--resume <manifest>` completes items in `intent` or `moved` state after checking where the folder actually is. Items in `db_done` are skipped.
- `--undo <manifest>` reverses items in reverse order. Before each one it checks that the folder is at the destination, nothing exists at the source, and the row's `archived` is still 1. An item that fails a check is skipped and reported, never overwritten. Undo can be re-run safely. The backup is the second line of defence.
- It touches no other columns and no other folders.

### Alternatives Considered

- **Keep In Review as a pre-application state for recruiter-led roles.** Rejected: with the RTR rule, a recruiter-led role is Applied from submission, and a separate state adds a status without changing what the user does next.
- **Rebuild indexes the archive root as archived records.** Rejected: the user's intent is that the active index reflects only current work. Archived rows already persist in the database because rebuild never deletes, and OpenBrain keeps the full record.
- **Delete the database row on archive.** Rejected: loses dashboard history and would orphan `interviews` rows that reference `opportunities(folder_name)`.
- **Archive folder inside the job search root** (`00_JobSearch\Archive`). Rejected: the rebuild scan and Explorer view would still include it, and a folder named without an underscore produces a rebuild warning on every run.
- **Keep a Pursuit Tracker for Pursuing and Interviewing alongside a new Application Queue.** Rejected: it would duplicate Follow-ups Due, and its checklist columns do not apply after submission.
- **A full write-ahead operation journal for every archive** (review suggestion). Not adopted for the single-record path: the lock, the single-transaction write and the startup consistency check cover the interruption cases for a single-user tool with far less code. Because a crash between the rename and the commit loses the requested Done status, every repair asks the user for the lifecycle outcome rather than inferring it from folder location. The migration script, which moves about 250 folders in one run, does use a per-item journal.
- **Shorten all folder names (to 48 characters) to stay under the Windows path limit** (review suggestion). Not adopted: artifact file names repeat the folder name, so a shorter folder name alone does not bound the full path. A per-move check of the longest resulting path does.
- **Archive on a manual button only.** Rejected: 253 folders accumulated because closing a role and tidying its folder were separate steps.

### Consequences

- `models.py`: `STATUS_VALUES` (10 values), `TERMINAL_STATUSES` without Offer, `POST_APPLICATION_STATUSES` without In Review, new `STATUS_GROUPS` and `DONE_STATUSES`.
- `database.py`: four default statuses change to Analyzing; status writes to a Done status call the paired archive operation; folder-name collision suffix in creation and promote.
- `filesystem.py`: same-volume rename to the archive root, path-length check, `archive_root` resolver and validation, folder-path resolver, lock file helper (lock and in-progress manifests under `%LOCALAPPDATA%\PipelinePilot\`, never in the synced tree).
- `tools/pp_backup_restore.py`: backup and restore scope extended to the archive root.
- `pipelinepilot.py`: grouped status filter with the new default; Pursuit Tracker renamed Application Queue and queried on Analyzing and Ready; Ready in the status picker.
- `mcp_server/tools.py`: status validation follows `STATUS_VALUES`; `pipi_close_opportunity` and `pipi_update_status` archive through the same database function. The MCP tool descriptions list the new statuses.
- `fit_analysis_engine.py` still promotes New or Capturing to Analyzing. Left unchanged per CLAUDE.md; with no rows in those statuses the branch never runs, and it can be removed when that file is next opened for another reason.
- The quick-fit skill's status-update vocabulary is separate (OpenBrain enum) and is unchanged by this ADR.
- No schema change: `archived` already exists. The `status` column's SQL default stays `'New'` (SQLite cannot change a column default without rebuilding the table, and the canonical `SCHEMA` is not modified); every insert path sets the status explicitly, so the default is never used. New optional config key `archive_root`.
- Data Dictionary v1.2 updates §5.3 status values, §5.7 `archived`, §6 lifecycle and §7 config keys. The Data Dictionary and the MCP tool descriptions are updated in the same change set as the implementation, and both move from Proposed to current with it.
- Tests: status grouping constants; Done transition moves the folder and sets `archived`; move failure (`PermissionError`) leaves status unchanged; database failure renames the folder back; rollback failure is reported by the consistency check, and each repair choice (Complete archive, Restore, Return to archive, Reactivate) commits status and `archived` together; lock contention refuses; repeated Done request; repeated suffix collisions and case-insensitive matches; path-length refusal; retired-value mapping; migration dry run, apply, interrupted apply plus resume, and undo with a conflicting item, against a scratch root and a database copy.

### Review

Reviewed under Jonathan's multi-model review gate before acceptance: Claude (author), Gee (ChatGPT) and Mini (Gemini). Round 1: both returned APPROVE_WITH_CHANGES (Gee six blocking findings, Mini two). Revision 2 addressed every finding, substituting a different fix in two places: no write-ahead journal for single-record archives, and a per-move path-length check instead of 48-character folder names. Jonathan moved the lock file and in-progress migration manifest outside the cloud-synced tree. Confirmation round: Mini confirmed revision 2; Gee objected that the consistency check's repair could not recover the intended Done status after an interrupted archive. Revision 3 made every repair an explicit lifecycle decision committed with `archived`; Gee and Mini both confirmed revision 3 and accepted both substitutions.

### Amendment 1 (October 28, 2026)

**Approved by:** Jonathan Openshaw, October 28, 2026, after the implementation confirmation round (Claude, Gee, Mini). Supersedes the Decision §3 sentence "Views, the dashboard and stats already exclude `archived = 1`" and makes the path-length boundary and the error contract exact.

1. **Active views and history views.**
   - **Active views exclude archived rows:** the Opportunities filters Active, My move, Their move and any single non-Done status; the Application Queue; Follow-ups Due; the dashboard's `total`, `analyzed`, `avg_fit`, `above_threshold` and `follow_ups_due`; and MCP `pipi_query_pipeline` by default.
   - **History views include archived rows:** the Opportunities filters Done and All, and any single Done status; and the dashboard's `by_status`, which counts every row, archived or not, so Done history stays visible. `by_status` therefore need not sum to `total`.
   - **MCP callers** ask for history explicitly: `pipi_query_pipeline(status_filter=["Passed", "Rejected", "Ghosted", "Closed"], include_archived=true)`. A Done `status_filter` alone excludes archived Done records and may return Done records with `archived = 0` (see §4). Use `include_archived=true` to include all Done history.
2. **Path-length boundary.** The length counted is the full path string, drive letter included, of the destination folder and of every file and subfolder the move would produce. A longest path of 260 characters or more is refused, so 259 is the longest allowed. "Over the limit" in the Decision and the migration text means this.
3. **Error contract.** Refusal and failure messages, including MCP errors, may name paths under the job search root and the archive root, because those paths are how the user finds and fixes the folder. They never include configuration values or credentials. MCP Server PRD v1.5 §8 is narrowed to match.
4. **Known limit: a Done record that was never archived.** Archiving runs when the status changes to Done. A record already in a Done status with `archived = 0` (for example from a restored older backup) is not archived by a later save, and the consistency check does not list it, because its folder location agrees with `archived = 0`. Archive it with `pipi_archive_opportunity`, or re-run `migrations/archive_done_folders.py` (dry run first). A consistency case for it can be added at the next code change.

### Implementation Notes

Implemented in five commits on October 28, 2026: `f14abd7` (status model v2), `500ef26` (Application Queue), `feabfe9` (archive on Done, consistency check and repairs, name reuse), `cb1f228` (backup and restore include the archive root) and `2ce474b` (one-time archive of existing Done folders). The decision above was built as written, as changed by Amendment 1, with these additions and clarifications:

- **Consistency check, case (d):** a `Company_Role` folder under either root with no matching record (case-insensitive) is also listed, report only, with no repair offered (add a record or move the folder by hand). Names that do not match the `Company_Role` pattern, such as one with a space or no underscore, are ignored. This case surfaced the duplicate-row cause found while preparing the migration: a hand rename followed by `rebuild_index()` creates a stub row for the new name and leaves the old row without a folder.
- **Repairs in the desktop app** are labeled Archive opp as (Complete archive), Restore folder to job search (Restore), Return folder to archive (Return to archive) and Reactivate opp as (Reactivate). A Decide later button closes the window and changes nothing; open items are listed again at the next launch. Each repair re-checks the record first and refuses if its case has changed since the check ran. Repairs that move a folder hold the same lock and run the same path checks as archiving.
- **Save confirmation:** in the desktop detail view, saving a change to a Done status asks for confirmation first, because the folder moves and Done is final. No saves nothing and keeps the window open.
- **Archived records refuse active statuses** ("Done is final"). A change from one Done status to another is allowed and moves nothing.
- **The dashboard's counts by status include archived rows,** so Done history stays visible; see Amendment 1 for the full split between active and history views.
- **`pipi_archive_opportunity`** refuses unless the status is already Done. The desktop Archive button is removed, since archiving follows Done.
- **`promote_quick_fit()` no longer deletes rows.** It used to delete an opportunity row whose folder was missing from the job search root, which after archiving would have deleted archived history. The name-reuse suffix replaces that path, and the signature is now `promote_quick_fit(db_path, qfl_id)`.
- **Migration result:** the `--apply` run archived all 244 Done folders with 0 failures, after the backup reported PASS and VALID FOR CUTOVER. Before the run, eight duplicate rows (the stub-row cause above) were merged into the rows that own the folders.
- **Documentation:** Data Dictionary v1.2 and MCP Server PRD v1.5 describe the implemented behavior, which completes the "Proposed to current" step in Consequences.

---

## ADR-015: Traceable Resume Tailoring

**Date:** October 30, 2026
**Status:** Accepted (Jonathan Openshaw, October 30, 2026). Review gate: round 1, Gee and Mini APPROVE_WITH_CHANGES; confirmation, Mini CONFIRM (revision 2) and Gee CONFIRM (revision 3, publication contract). Amended October 30, 2026 (Amendment 1), October 31, 2026 (Amendments 2 and 3), November 1, 2026 (Amendment 4, D1), November 4, 2026 (Amendment 5) and November 11, 2026 (Amendment 6). Implemented October 30–31, 2026; see Implementation Notes.
**Amends:** none. Supersedes the March 14, 2026 decision (commit `fix: remove Key Qualifications prepend`) that the tailored resume is a copy of the master.

### Context

1. **The "tailored" resume is the master.** `generate_tailored_resume()` copies the master `.docx` unchanged. The earlier prepend approach was removed in March because it duplicated the summary, and nothing replaced it. Every opportunity folder holds a `Resume_{Company}_{Role}.docx` that is not tailored, while the progress dialog labels the step "Tailored Resume."
2. **Free rewriting failed before.** In March, an optimized resume contained two invented bullets ("hospitality industry's first complete cloud FinOps practice"; "trusted C-suite advisor ... to executives and boards"). The model borrowed JD language and back-filled experience; a self-audit instruction in the prompt did not stop it.
3. **A validated source exists.** The owner keeps a master resume pool (private repo, `jonathan-context/master-resume-pool/`): one markdown file per role period, each item with an `item_id`, a `role_period` tag and a `polished_resume_item` that the owner approved for resume use, plus raw capture, evidence and private notes. The master resume is the 2-page default selection; the pool holds approved bullets that do not fit on 2 pages.
4. **Three defects in the same engine (2026-10-30 run):**
   - `_call_api` receives `resume_text[:6000]`. The master is 7,709 characters, so the model never sees anything after the first Avnet bullet.
   - SYSTEM_PROMPT voice ban #6 (added May 21) requires the full 10-team roster in any cover letter that mentions the teams. The owner's personal context skill reversed that on July 7; the engine was not updated. The roster is also personal content hard-coded in a public repo.
   - `top_strengths` is built with `advocate_case.split(".")`, which splits decimals ("98.8%" becomes two items) in `fit_analysis.md` and SQLite.

### Decision

**1. A second API call tailors the resume,** after the analysis call, with its own prompt and output schema; the analysis JSON is unchanged. Inputs:
- **Master inventory** parsed from the master `.docx`: header, headline, subtitle, summary paragraph, summary bullets, competency lines, and each role (identity = title line plus company/location/date line; bullets). Master bullet IDs are `M:<role-index>:<bullet-index>`, valid for that master snapshot only; the trace records the master's SHA-256 and modified time.
- **Pool items** from `*.md` files in the folder named by the optional config key `resume_pool_path`. Parsing reads each file locally; only `item_id`, `role_period` and `polished_resume_item` enter the request. Items without a `polished_resume_item` are skipped.
- **Role map** `role_map.yaml` in the pool folder: each `role_period` maps to one full master role identity.
- The JD, the analysis call's alignment and gaps, and the personal context skill (already the cached system prompt suffix).

Load-time rejections (each disables tailoring for the run, status `master-copy`, reason recorded): duplicate `item_id`; a map entry matching zero or several master roles; a master containing tables, repeated role identities, or an editable paragraph with more than one run. Items whose role period is unmapped are eligible for summary bullets only. With `resume_pool_path` empty, tailoring runs on the master inventory alone.

**2. What the model may change.** Headline, subtitle, summary paragraph, summary bullets, competency lines; and per role, which bullets appear, their order, and light wording changes toward JD vocabulary. Each bullet returns `{text, source_ids, claim_type}` (`direct-restatement`, `compressed-synthesis`, `jd-tailored-language`, `metric-forward`, `role-summary`), in priority order. Name, contact line, role identity lines, Technical Portfolio, Volunteer Work, Education and Certifications are copied from the master by the engine and are never model output.

**3. Deterministic lexical checks in Python.**

*3.1 Tokenization.* Text is split on whitespace. Each token has leading and trailing punctuation `.,;:!?()[]"'` stripped; internal `-`, `/`, `.`, `&` and `+` are kept. A **named term** is a token that contains a digit, or an uppercase letter and is not sentence-initial (sentence-initial: the first token, or a token after `.`, `;`, `:` or `?`). A **number token** is a token containing a digit, normalized by removing thousands separators and a leading `~`, keeping attached `$`, `%`, `+` and magnitude letters (`M`, `K`, `B`). Matching is case-insensitive, whole-term, with word boundaries against the source text, never a substring of a longer word or a split part of a compound.

Accept: `AWS,` (punctuation stripped) against "AWS"; `CI/CD.` against "CI/CD"; `PCI-DSS` against "PCI-DSS"; `2000` against "2,000"; `~2,000` against "~2,000"; `AWS` against "AWS-native" (hyphen is a boundary). Reject: `10%` against a source with only "10 teams" and "20%"; `K8s` against a source with only "Kubernetes"; `$15M` against "15 million"; `DSS-PCI` against "PCI-DSS". Known limit: a lowercase product name ("terraform", "jenkins") is not a named term and escapes this check; see §4.

*3.2 Checks.* Each role bullet must pass all of: non-empty, known, unique `source_ids` that are master bullets of that role or pool items mapped to it; every number token traces to its sources; every named term traces to its sources; first word equals the first word of one of its sources; no em dash. Summary bullets may cite any source and skip the first-word check. Headline, subtitle, summary paragraph and each competency term must pass the number and named-term checks against the whole master inventory plus pool. The JD is never a source.

**4. Lexical checks are not semantic validation.** Passing §3 means no number, named term or leading verb was introduced; it does not prove the meaning was kept ("Managed vendor relationships" to "Managed enterprise infrastructure" passes). Therefore:
- An item whose final text is identical to a source (after whitespace normalization) is **verified**.
- Any other item that passes §3 is **retuned: unverified**. It is published, and listed first in the trace beside its source text.
- The run status always reports the count ("tailored: 4 retuned items need review"). The owner reviews every retuned item before sending; this is the existing "Before You Apply" rule, now pointed at exact lines.

**5. Failures and run state.**
- A role bullet that fails §3 is replaced by the first master bullet among its `source_ids` that belongs to that role and is not already used in that role; otherwise it is dropped. A master bullet appears at most once per role. A failing summary bullet is dropped. A failing competency term is dropped; a failing headline, subtitle or summary paragraph reverts to master text.
- Floor: a role left with no bullets reverts to all of its master bullets; a summary left with no bullets reverts to the master summary bullets.
- Run state is one of `tailored` (no fallbacks or drops), `partial` (at least one), or `master-copy` (tailoring not run: no pool and no API key, load rejection, API or JSON failure, validation exception, render failure, or budget failure). The progress message, trace header and the `.docx` core-properties comments field are all derived from that one state and the retuned count. *(Comments field superseded by Amendment 6: the state is in the progress message and trace header only.)*

**5.1 Publication.**

*Guarantee.* Publication is recoverable, not atomic. Windows offers no multi-file atomic rename. Each `os.replace` within the opportunity folder replaces one file atomically on the same volume; the resume/trace pair is not replaced atomically. The sequence below ensures that at any interruption point the folder holds either the previous valid pair, the new valid pair, or an in-flight state that the next run detects and resolves, and that no incomplete pair is ever reported as a successful run. *(Superseded by Amendment 6.)*

*Pair binding.* Each run generates a `run_id` (UTC timestamp plus 8 hex characters). It is written into the resume's core-properties comments field and the trace header. A resume and trace form a valid pair only when both files exist and their `run_id`s match. Anything that reports on the pair (the run's completion message, the startup consistency check) treats a missing partner or a mismatched `run_id` as incomplete. *(Superseded by Amendment 6.)*

*Sequence.* *(Superseded by Amendment 6.)*
1. **Prepare.** Write `Resume_{Company}_{Role}.docx.new` and `ResumeTrace_{Company}_{Role}.md.new` in the opportunity folder, flush and fsync. Validate both: the `.docx` reopens with python-docx and its comments field carries the `run_id`; the trace header carries the same `run_id` and the run state. If the tailored pair cannot be prepared or validated, prepare a `master-copy` pair instead (master copy plus a minimal trace naming the failure). If neither can be prepared, go to step 6. No existing file has been touched at this point.
2. **Journal.** Write `.resume_publish.json` in the folder: `run_id`, the four file names, and phase `replacing`. If the journal cannot be written, go to step 6.
3. **Back up.** Rename each existing final file, if present, to `<name>.prev`.
4. **Replace.** `os.replace` the resume `.new` to its final name, then the trace `.new` to its final name.
5. **Commit.** When both replacements succeed, delete the journal and the `.prev` files, then report the tailoring state with outcome `published`. A failure to delete leftovers is not a publication failure; the next run's recovery step cleans them up.

   **Failure in step 3 or 4:** restore each `.prev` to its final name, remove any `.new` and final file belonging to this `run_id`, delete the journal, and report `publication-failed` with the previous pair retained. If the restore itself fails, leave the journal in place and report `publication-failed: manual recovery needed`, naming the `.prev` and `.new` files on disk.
6. **Publication failure.** No existing file is changed and the previous pair, where present, is retained. Remove temporary files where possible. Report `publication-failed` with the reason. Never report a fallback as successful when its files were not written.

*Recovery from interruption.* A journal present at the start of a JFA run for that opportunity means an earlier publication was interrupted. Resolve it before anything else: *(Superseded by Amendment 6.)*
- If both final files exist and both carry the journal's `run_id`, the replacement completed: **roll forward** (delete the journal and `.prev` files).
- Otherwise **roll back**: restore each `.prev` to its final name, remove `.new` files and any final file carrying the journal's `run_id`, delete the journal, and report "previous resume restored after an interrupted publication."

The startup consistency check reports (report-only, no repair) any opportunity folder holding a journal or a mismatched pair, so an interruption is visible without waiting for the next run of that opportunity. *(Superseded by Amendment 6.)*

*Reporting.* The tailoring state (`tailored`, `partial`, `master-copy`) and the publication outcome (`published`, `publication-failed`) are reported together in the progress message, for example "tailored: 4 retuned items need review; published" or "partial; publication-failed, previous resume kept". The trace header and the `.docx` comments field record only states that were actually published. *(Comments field superseded by Amendment 6.)* The file names stay fixed in every state.

**6. Length budget.** All editable text (headline, subtitle, summary paragraph, summary bullets, competency lines, role bullets) may not exceed the master's character count for the same sections. Reduction order until it fits: (1) revert the summary paragraph to master; (2) revert competency lines to master; (3) drop the last bullet of the role with the most bullets (tie: the role lowest on the page), never below one bullet per role; (4) drop the last summary bullet, never below one; (5) if still over, `master-copy`. Every reduction is recorded. The trace reports the share of the budget used and warns above 97%. Characters are a size control, not a page count; the owner confirms 2 pages in Word before sending. *(Superseded by Amendment 2.)*

**7. Rendering.** The engine edits a copy of the master `.docx`: it replaces the text of single-run paragraphs, clones existing bullet paragraphs for added bullets, and removes paragraphs for dropped ones, so paragraph and run formatting, numbering and spacing carry over. Locked sections, including the hyperlinked contact line, are never touched. Acceptance includes a visual check of a rendered tailored sample against the master.

**8. Data boundary.** Sent to the Anthropic API: the personal context skill, the master resume text, approved pool bullets with their IDs and role periods, the JD and the analysis results. This is the same class of material the existing single call already sends. Written locally: the trace, in the private opportunity folder (outside any repo), containing source and tailored text. The public repo holds code and synthetic test fixtures only; personal config, pool files, traces and request dumps are never committed. Voice ban #6 is removed, which also removes the personal roster from public code.

**9. Input caps.** The resume is sent in full up to 20,000 characters; a longer master stops the run with a clear error instead of truncating. The JD is sent up to 12,000 characters; a longer JD is truncated with a warning in the progress message and in `fit_analysis.md`. *(JD half superseded by Amendment 3: the JD is never truncated.)*

**10. Defect fixes in the same change.** Remove the 6,000-character resume truncation (§9); delete voice ban #6 and self-check item 6; split `top_strengths` on sentence boundaries (`(?<=[.!?])\s+(?=[A-Z])`) in one `_split_sentences()` helper used by both the markdown writer and the database update.

### Alternatives Considered

- **Model rewrites the whole resume, then self-audits.** Rejected: the March failure mode.
- **Selection only, no rewording.** Would make every published item verified. Not adopted: the owner chose light retuning for keyword match, accepting that retuned items are unverified and reviewed by hand (§4).
- **Semantic validation with a second model call (entailment check).** Rejected: a model judging a model's paraphrase is not deterministic and repeats the self-audit failure mode at one remove.
- **Tailor inside the existing single call.** Rejected: that call already returns the analysis, cover letter and interview guide within 8,000 output tokens; a resume needs its own schema and checks. Prompt caching keeps the shared prefix cheap.
- **Exact page count via Word COM or LibreOffice.** Rejected for now: a dependency on an installed office suite in a background thread. The owner checks page count in Word.
- **Content-hash master IDs.** Rejected: IDs are only used within one run, so snapshot-scoped positional IDs plus the recorded master hash are enough.
- **State in the file name** (e.g. `Resume_..._MASTERCOPY.docx`). Rejected: fixed names are part of the folder contract; the state is in the progress message, trace header and document metadata.

### Consequences

- `fit_analysis_engine.py`: new `parse_master_resume()`, `load_resume_pool()`, `tailor_resume()` (API call), `validate_tailoring()`, `apply_budget()`, `render_tailored_resume()`, `write_resume_trace()`, `_split_sentences()`; `generate_tailored_resume()` orchestrates them and publishes atomically; the master copy path remains the fallback. `run_fit_analysis()` gains `resume_pool_path`. SYSTEM_PROMPT loses ban #6 and self-check item 6. Caps per §9.
- `pipelinepilot.py`: Settings gains a "Resume Pool Folder" row beside the context skill row; the JFA launch passes `resume_pool_path`; the resume stage's progress message comes from the run state.
- `config.py`: optional key `resume_pool_path` (default empty).
- New output per run: `ResumeTrace_{Company}_{Role}.md`. No database or schema change.
- Private repo `claude-skills-private`: add `master-resume-pool/role_map.yaml`; copy the Avnet bullets (E1 to E9, M1 to M6, today only inline in `jonathan-context/SKILL.md`) into the two Avnet pool files as items.
- Cost and latency: one additional API call per run, roughly 20 to 60 seconds and one cached prefix; no retries (a failure falls back per §5).
- Data Dictionary §7 (config keys) and README updated in the same change set.
- Tests (synthetic fixtures only): master parse round trip; each §3.1 accept and reject case above; each §3.2 check passing and failing; empty, unknown and duplicate source IDs; duplicate pool item IDs; ambiguous and unmatched role map entries; invalid JSON; all bullets of a role dropped (floor); summary floor; each budget reduction step and the terminal `master-copy`; render failure publishes a `master-copy` pair; failure after the first replacement restores the previous pair (`publication-failed`); interruption between replacements rolls back on the next run; interruption after both replacements rolls forward; a persistently unwritable destination changes no file and reports `publication-failed` with no fallback claimed; journal write failure replaces nothing; restore failure reports `publication-failed: manual recovery needed` and keeps the journal; mismatched `run_id`s are reported as an incomplete pair by the startup check; a first run with no previous pair publishes cleanly; retuned versus verified classification; `_split_sentences` keeps "98.8%" whole; resume cap error and JD cap warning. Plus a visual check of one rendered sample against the master.

### Amendment 1: Role Prominence

**Date:** October 30, 2026
**Status:** Accepted (Jonathan Openshaw, October 30, 2026). Confirmed by Gee and Mini (A1, A2). A3 added by Jonathan's decision after Gee's counter-case; it only narrows A1 and was not re-reviewed.

#### Context

1. **The pool is weighted toward old roles.** After the first pool load, 14 of the 19 approved items belong to the oldest role on the master resume (Avnet, 1997 to 2015), which the owner deliberately keeps short.
2. **ADR-015 limits total size, not where it goes.** §6 caps the combined character count of the editable sections. Within that budget the model could add bullets to the oldest role and shorten newer roles, and §3.2 lets summary bullets cite any source, so an old role's bullet could also lead the profile summary.
3. **The master already encodes intended prominence.** Each role's bullet count on the master reflects how much space the owner wants that role to take.

#### Decision

**A1. Per-role bullet cap.** A role's tailored bullet list may not contain more bullets than that role has on the master. Pool items and other master bullets may replace bullets in that role, but never add to the count. *(Extended to summary bullets by Amendment 2, B5.)*
- Enforced in Python after §3 checks and §5 fallbacks: if a role has more bullets than its cap, the lowest-priority bullets are dropped (the model returns bullets in priority order, §2) until it fits. Each drop is recorded in the trace and makes the run state `partial`.
- The prompt states the cap per role, so a well-behaved response needs no drops.
- The §5 floor (at least one bullet per role) is unchanged. A1 sets the ceiling; §5 sets the floor.

**A2. Summary exclusion flag.** A `role_map.yaml` entry may set `in_summary: false` (default `true`). A summary bullet whose `source_ids` include any master bullet or pool item bound to a role with `in_summary: false` fails §3.2 and is dropped per §5 (the summary floor still applies, reverting to the master summary bullets). Master summary bullets (`M:S:*`) and summary-only pool items (unmapped role periods) are not bound to a role and are unaffected.
- Load-time rejections added to §1 (each disables tailoring for the run, status `master-copy`, reason recorded): `in_summary` present but not a boolean; two role periods mapped to the same master role that disagree on `in_summary`.
- The flag lives in the owner's private role map, not in public code, so which roles are excluded is a configuration choice.

**A3. Character ceiling for minimized roles.** For a role with `in_summary: false`, the total characters of its tailored bullets may not exceed the total characters of its master bullets. This closes the gap Gee identified in confirmation: a count cap alone lets a longer replacement bullet give a minimized role more space.
- Enforced in Python after A1 and before the §6 budget: while the role is over its ceiling, the lowest-priority swapped-in bullet is replaced by the unused master bullet of that role it displaced (or, if none, dropped, never below the §5 floor); if still over, the role reverts to its master bullets. Each step is recorded in the trace and makes the run state `partial`.
- The prompt states the ceiling for each such role.
- Roles without the flag are limited only by A1 and the §6 budget, so recent roles keep their room to retune.

#### Alternatives Considered

- **Remove old-role items from the pool.** Rejected: the owner wants an old item to be able to replace a weaker one in that role when a JD calls for it (for example, a hands-on deployment-automation bullet for a CI/CD-heavy role).
- **A per-role `max_bullets` setting in the role map.** Rejected for now: the master's own counts already express the owner's intent; a separate number would duplicate it and could drift. Revisit only if a role needs a cap different from its master count.
- **Prompt instruction only.** Rejected: ADR-015's premise is that constraints on model output are enforced in Python, not requested.

#### Consequences

- `load_resume_pool()` returns `summary_excluded_roles` (the set of role indexes with `in_summary: false`) and applies the two new load-time rejections. (Implemented in the ADR-015 source-loading commit.)
- `validate_tailoring()` applies A2 to summary bullets; new steps apply A1 and then A3 per role after fallbacks, before the §6 budget.
- Tailoring prompt: lists each role's bullet cap and which roles may not be cited in the summary.
- Trace: records A1 drops and A2 rejections with their reasons.
- Tests: a role over its cap drops its lowest-priority bullets and reports `partial`; a pool item replacing a master bullet within the cap passes; a summary bullet citing an excluded role's master bullet, and one citing its pool item, are dropped; summary floor after A2 drops; master summary bullets and summary-only items are unaffected by A2; `in_summary` non-boolean and disagreeing entries reject at load. A3: a minimized role whose swaps exceed its master character total is brought back under it (swap reverted, then master bullets); a minimized role within its total passes; an unflagged role is not subject to A3.

### Amendment 2: Per-Paragraph Length Capacity

**Date:** October 31, 2026
**Status:** Accepted (Jonathan Openshaw, October 31, 2026). Review gate: round 1, Gee and Mini APPROVE_WITH_CHANGES; round 2 (redesign after validation), Gee APPROVE_WITH_CHANGES and Mini APPROVE; round 3 confirmation of revision 3, Gee CONFIRM and Mini CONFIRM. Implemented October 31, 2026 (`1e80b15`).
**Changes:** ADR-015 §6 (length budget), replaced. Amendment 1 A1 extended to summary bullets (B5). §3 to §5, §5.1, §7, A2 and A3 are unchanged. A3 (character ceiling for minimized roles) stays in characters: it governs prominence, not page fit.

#### Context

1. **The master fills its two pages.** The owner keeps the master at exactly two pages. One extra rendered line anywhere produces a third page.
2. **Characters are the wrong unit.** §6 caps total editable characters at the master's own count, so the master uses 100% of the budget and any lengthening forces a cut. In the first live tailoring, budget pressure dropped a proof point from the current role.
3. **The round-1 line estimate.** Rev 1 proposed counting each paragraph as ceil(characters / 106) lines against the master's total. Calibration showed full (non-last) bullet lines hold 92 to 111 characters on the owner's template.
4. **Validation, on the current master, LibreOffice with Carlito (metric-compatible with Calibri), page count and `pdftotext -layout` line count:**
   - Each of the 30 editable paragraphs (headline, subtitle, summary paragraph, 2 summary bullets, 3 competency lines, 22 role bullets) was lengthened to the largest size the W = 106 estimate allows without counting another line. **13 of 30 rendered an extra line and a third page**: the headline, the summary paragraph, a summary bullet and 10 role bullets. Filling all paragraphs of one type together produced a third page for four of the six types, and filling all 30 together added 13 lines.
   - Cause: ceil(n/W) with a mid-range W credits a paragraph with room its real lines may not have, since a line holds anywhere from 92 to 111 characters depending on word breaks.
   - The B1 rule was tested the same way: each of the 12 paragraphs it gives extra room was filled to full capacity alone, then all 30 together, then each page's paragraphs together. **15 renders, 0 extra lines, 0 third pages.** These are observations on this master and template, not a proof for every future substitution.

#### Decision

**B1. Capacity (calibrated heuristic).** Every editable paragraph of the master is a slot with a character capacity:
- headline and subtitle: their master length (larger or bold type; the filled headline wrapped in validation);
- every other editable paragraph of n characters: max(n, LO x ceil(n / HI)), with LO = `RESUME_LINE_MIN_CHARS = 92` and HI = `RESUME_LINE_MAX_CHARS = 111`, code constants calibrated to the owner's template.

LO and HI are the shortest and longest full lines observed in calibration. The rule credits a paragraph with extra characters only when the master's own length suggests its last line has room, using the shortest observed line. It is a guardrail calibrated against renders (Context 4), not a layout guarantee: rendered width depends on glyphs and word breaks, so text within capacity can still wrap to an extra line. Capacity is non-decreasing in n and never less than n. Capacities are computed from the master on every run, so they follow the owner's edits. Measured on the current master: 12 of 30 slots have extra room, 316 characters in total.

**B2. Fit test.**
- *Individual paragraphs:* the headline, the subtitle, the summary paragraph and each competency line must each be within their own slot's capacity.
- *Groups:* the summary bullets form one group, and each role's bullets form one group. Sort the group's tailored lengths and its master capacities in descending order, pair the k tailored bullets with the k largest capacities, and require each tailored bullet to be within its paired capacity. A group never has more bullets than its master (A1, extended by B5).

Groups and individual paragraphs are tested independently; a revert in one never changes the result of another.

**B3. Reduction** (replaces the §6 order).

*Individual paragraphs:* each that fails B2 is reverted to its master text. Master text is within its own capacity, so one step suffices.

*Groups:* a bullet is **fixed** when its text is the master text of the master bullet whose ID it carries, and no other bullet in the group carries that ID. Bullets restored by this step are fixed. While a group fails B2:
1. Select the longest bullet in the group that is not fixed (tie: last in document order).
2. Revert it to a master bullet of its own group that no other bullet in the group carries: for a role bullet, the first of its own source IDs that qualifies, otherwise the first qualifying master bullet of that role in master order; for a summary bullet, the first qualifying master summary bullet in master order. The restored bullet carries that master ID, its master text and `verified` status.
3. Re-pair and re-test the group.

*Why this terminates and never deletes:*
- (a) A group whose bullets are all fixed passes B2. Its k bullets are master texts with distinct IDs, and k is at most the master count M. The j-th longest of them is no longer than the j-th longest master bullet, which is within its own capacity; because capacity is non-decreasing in length, that capacity is the j-th largest. So every pair passes.
- (b) By (a), a failing group always has a bullet that is not fixed, so step 1 always selects one.
- (c) The other k - 1 bullets carry at most k - 1 distinct master IDs belonging to this group. Since k <= M, at least one qualifying master bullet is available for step 2. No bullet is removed.
- (d) Each step fixes one more bullet, so a group needs at most one step per bullet.

Length alone never removes a bullet, drops a proof point or produces `master-copy`. The former steps (drop the last bullet of the largest role, drop the last summary bullet, then `master-copy`) are removed.

**B4. Provenance and reporting.** The trace lists each revert: the paragraph, the tailored text it replaced, the master ID restored, the selection reason ("longest non-fixed bullet in failing group" for group bullets, "over its own capacity" for individual paragraphs) and the overflow at selection as max(0, length - paired capacity). A selected group bullet can be within its own paired capacity while another bullet in the group fails, so its recorded overflow can be 0. Any revert makes the run `partial`. After reduction, the trace header reports, against the final pairing, each slot that is at full capacity, recording the capacity slot's master ID separately from the master or source ID of the bullet paired with it. Passing the fit test does not certify two pages: the owner's manual Word check before sending is the required page-fit verification.

**B5. A1 extended to summary bullets.** The tailored summary may not contain more bullets than the master summary. Enforced with A1 for roles: excess bullets are dropped from the end of the model's priority order, each drop is recorded and makes the run `partial`, and the prompt states the cap. This is a count rule: the master has a fixed number of summary lines, and an extra bullet has no slot to fill. The §5 summary floor (at least one) is unchanged.

#### Alternatives Considered

- **Line estimate with one width (rev 1).** Rejected by validation: 13 of 30 false passes (Context 4).
- **Line estimate with per-paragraph-type widths.** Not adopted: the false passes included role bullets, the largest type, so per-type widths would still need the conservative bound B1 uses.
- **Whole-role revert (rev 1 step 3).** Rejected (Mini, Jonathan, round 1): one long bullet would discard valid tailoring for the rest of the role.
- **Revert the largest paired overflow, skipping restored bullets (round-2 suggestion).** Terminates, but paired overflow can point at a bullet that fits its own slot and is only displaced by a longer one. In the round-2 counterexample it reverts the 130-character bullet before the 220-character one, losing tailoring that fits. Reverting the longest unfixed bullet removes the cause.
- **No summary count cap; unpaired summary bullets fail with capacity 0.** Rejected: an unpaired bullet has no master slot to revert into, so it could only be removed, which is a drop for length under another name.
- **Character budget (current §6).** Rejected: it forces cuts the page does not need and drops proof points (Context 2).
- **Render and count pages.** Still rejected for the reason in ADR-015: an office-suite dependency in a background thread. LibreOffice was used offline to validate.

#### Consequences

- Growth room is smaller and more honest than rev 1: about a third of the slots can grow, and most retunes must stay within the master paragraph's length. Retunes that lengthen a headline or subtitle always revert.
- No bullet is dropped for length, so the current-role proof-point loss in Context 2 cannot recur through the budget. Summary bullets can be dropped for count (B5), as role bullets already can (A1).
- The fit test can pass a resume that renders a third page (false pass). The manual Word check catches it. If the template's font, size or margins change, recalibrate LO and HI with the validation script and re-run the validation renders.
- `fit_analysis_engine.py`: `RESUME_LINE_MIN_CHARS`, `RESUME_LINE_MAX_CHARS`; `apply_budget()` and `BUDGET_WARN_SHARE` replaced by the capacity fit test and the B3 reduction; `res["budget"]` reports per-slot results and reverts; `apply_role_limits()` applies the summary cap; summary bullets that match a master summary bullet verbatim carry its master ID, as role bullets already do; the prompt states the summary cap. The 97% warning is removed.
- Data Dictionary and README note the constants and that they are calibrated to the owner's template.
- Tests: capacity (headline and subtitle equal master length; n with and without slack; non-decreasing in n); master echo passes with zero reverts; headline over capacity reverts alone and makes the run `partial`; subtitle likewise; a bullet within capacity passes untouched; reordering within a role passes when the sorted pairing passes; a group with fewer bullets than the master pairs with the largest capacities; a bullet over capacity reverts alone while the rest of its role keeps its tailoring; the round-2 counterexample (capacities 184 and 92, tailored 130 and 220) reverts only the 220-character bullet and passes; a reworded bullet whose source master is already in the role reverts to the first unused master; a summary bullet reverts to the first unused master summary bullet, never a role bullet; tie-break by document order; reverted bullets carry master ID, text and `verified`; any revert makes the run `partial`; a summary over the master count drops from the end, records each drop and makes the run `partial`; the trace header reports full slots against the final pairing; every group passes at loop end with no bullet removed for length.

### Amendment 3: The Job Description Is Never Truncated

**Date:** October 31, 2026
**Status:** Accepted (Jonathan Openshaw, October 31, 2026). Review gate: round 1, Gee and Mini APPROVE_WITH_CHANGES; round 2, Mini APPROVE and Gee APPROVE_WITH_CHANGES (Amendment 3 resolved, test and check-order suggestions); round 3 confirmation of revision 3, Gee CONFIRM and Mini CONFIRM. Implemented October 31, 2026: revision 2 in `5a1e8ed`, the revision 3 check order and tests in `6b3e7a3`.
**Changes:** ADR-015 §9 (input caps), JD half. The resume half keeps its behavior and now raises the same exception type.

#### Context

1. §9 sent the JD up to 12,000 characters and truncated anything longer, with a one-line warning in `fit_analysis.md` and the progress message. Before ADR-015, every run silently cut the JD at 8,000 characters (and the resume at 6,000).
2. Truncation removes the end of the posting, where requirements usually sit. The first run to hit the 12,000 cap (21,474 characters) lost its Vendor/MSP section, a degree requirement with no equivalency language, and named platform requirements, in both the analysis and the tailoring call. It scored 0.75 APPLY without the main knockout risk.
3. The full JD is not lost upstream: quick-fit writes it verbatim to OpenBrain and the import writes it whole to `JD_*.txt`. Truncation happened only in `_apply_input_caps()`.
4. Sizes on file: 31 active JD files; median about 5,100 characters, 95th percentile about 11,600; one above 12,000; none above 24,000.
5. In rev 2 code the worker retrieves the Anthropic credential from the agent vault before reading the inputs, so an over-limit run still calls the vault.

#### Decision

1. The JD is sent in full up to `JD_MAX_CHARS = 40,000` characters. This is an operational guardrail against a mis-pasted file, sized to observed JD lengths; it is not a model-capacity or token bound. Provider request-size errors remain ordinary API errors.
2. The worker reads the JD and the master resume and applies both input caps before it retrieves the credential from the vault, and therefore before any API call or file write. A JD over the limit raises `InputLimitError` (a `RuntimeError` subclass, also used for the resume cap). The error dialog shows its message: the JD's size, the limit, and an instruction to check the JD file for pasted extra content or run the assessment with Claude directly.
3. The truncation-warning plumbing is removed (`jd_note`, the `fit_analysis.md` Input warning line, the progress-message suffix).

#### Alternatives Considered

- **Raise the cap and keep truncating.** Rejected: any truncation can drop the requirements section, and the owner wants to know when an assessment did not have the whole JD so he can assess it by hand.
- **Strip boilerplate before sending.** Rejected: extra parsing for a problem the size data does not show.
- **No limit.** Rejected: a mis-pasted file should stop loudly.
- **Keep the credential first and narrow the wording to "before any model call".** Rejected (Jonathan): a run that cannot proceed should not touch the vault.

#### Consequences

- Every JFA completed under this amendment sends the full loaded JD to both the analysis and the tailoring call, without application-level truncation. Assessments made before it are not revisited (owner's call); any can be re-run from its `JD_*.txt`.
- Input tokens rise for long postings only.
- Tests: a JD of 40,001 characters raises `InputLimitError` naming 40,001 and 40,000 with the manual-assessment instruction; a JD of exactly 40,000 and one of 21,474 pass unchanged; the resume cap raises `InputLimitError`; a full run with a 40,001-character JD makes no vault call, no analysis or tailoring call, reports one error, and leaves every existing file in the folder byte-identical with unchanged modification times; a successful mocked run passes a JD identical to the loaded file text to both the analysis call and the tailoring call; `fit_analysis.md` has no Input warning line. A test docstring states that the message format (the phrase "never truncated", the actual size and the limit) is asserted so boundary regressions are traceable. Rev 2 tests are implemented and passing; the vault-order assertion and the success-path equality test are new in rev 3.

### Amendment 4: Competency Terms Are Whole Master Phrases (D1)

**Status:** D1 accepted (Jonathan Openshaw, November 1, 2026), pending his final call on the implementation at the push gate. Review gate: rev 3 reviewed by Gee and Lexi (APPROVE_WITH_CHANGES) and Copi (REJECT, on D2 only); D1 corrections from round 3 applied. Implementation review (code at `f02a746`): Gee and Lexi APPROVE_WITH_CHANGES, Copi APPROVE; fixes in `bf202de` and this documentation change. D2 (sentence-initial words) and D3 (validation) are not part of this amendment; they remain under review and are recorded here when accepted.
**Changes:** ADR-015 §3.2 for competency terms only. The token check (§3.1) still applies to every other field.

**Context.** §3.1 exempts sentence-initial tokens from the named-term check, and every competency term is checked on its own, so the first token of every term was exempt. An unsourced one-word tool (`Terraform`, `Kubernetes`) passed and published (README T1). A competency test passed only because the old §6 budget reverted its line; Amendment 2 removed that budget and the test failed.

**Decision (D1, as built).**
- **Corpus.** Master texts, each kept separate: headline, subtitle, summary paragraph, each summary bullet, each competency term, each role title, each role bullet. Not company lines, competency labels or pool items.
- **Tokens.** Split on whitespace; strip leading `(` `"` `'` `[` and trailing `.` `,` `;` `:` `!` `?` `)` `"` `'` `]`. A leading `.` is kept (`.NET`). A word made only of stripped punctuation leaves no token, and the next token counts as leading-stripped, so no phrase runs across it.
- **Match.** A term passes when it is one of the owner's own competency terms (compared after collapsing whitespace), or when its tokens equal a run of consecutive tokens in one master text in which only the first token may have lost leading punctuation and only the last trailing punctuation. A one-token term with a capital letter must match case included; other terms match case-insensitively.
- **Rejected outright.** A term containing `|` (the competency separator), checked before the owner-term exemption (no master term can contain `|`); an empty or non-string term; and, unless it is one of the owner's terms, a term whose own tokens have punctuation inside them (`AWS, Azure`).
- **Failures.** Duplicates (case-insensitive, compared on cleaned forms, owner terms included) are dropped first, then the phrase and case check runs. A one-token term that fails only on case is dropped. Any other failure, or a mix, reverts the whole line to its master terms. If no terms remain, the line reverts. Every drop and revert makes the run `partial`.
- **Publication.** An owner's term is published exactly as the owner wrote it; any other passing term is published cleaned, its tokens joined by single spaces.
- **Status.** A competency line is `verified` only when its terms equal the master terms exactly; the final checks enforce this.

**Accepted residual risks.** A phrase can be lifted out of its master context (README T15). Case-insensitive matching can change a word's capitalization (README T16).

**Alternatives considered.** Token-level matching (rev 1) and word-character boundaries (rev 2) were rejected in review: the first passes words found in unrelated places, the second lets `Go` match inside `go-to-market` and `R` inside `R&D`. Reverting a line for edge punctuation was rejected for publishing the cleaned term (Jonathan, November 1, 2026).

### Amendment 5: Short Upload File Names

**Status:** Accepted (Jonathan Openshaw, November 4, 2026). Code review round 1 through OpenBrain (packet c73cc988, code `008bc6d`): Gee and Grok APPROVE_WITH_CHANGES; consolidation c22a8df9. A first Lexi review run on Claude Opus 5.5 was withdrawn (same model family as the orchestrator). Fix round below, reviewed by Lexi and verified (OpenBrain 303b1612). Merged to main November 4, 2026; see Implementation Notes.
**Changes:** the resume and cover letter file names (§5 publication names), and how the startup check (§5.1) pairs a trace with its resume. The resume content, checks, trace content and publication protocol are unchanged.

**Context.** Two ATS upload forms (GE Aerospace, November 3, 2026, and one earlier) rejected `Resume_{Company}_{Role}.docx` and `CoverLetter_{Company}_{Role}.docx` for length; the GE resume name was 57 characters, and agency folders run past 70. Jonathan shortened the names by hand to upload them. The startup check derives the resume name from the trace name, so the renamed GE resume was reported as "resume trace without its resume" although it was in the folder.

**Decision.**
- The two upload files are named `{owner}_resume_{Company}.docx` and `{owner}_coverletter_{Company}.docx`. `{owner}` is the new `file_owner` setting, read from the local `pipelinepilot.config` only so no name is committed to the public repo; it is sanitized and lower-cased, and a blank value drops the prefix (`resume_{Company}.docx`). The role is dropped from both names: the folder already identifies the role.
- `{Company}` is the existing sanitized company name cut to `COMPANY_NAME_CAP = 20` characters, and `{owner}` is cut to `OWNER_NAME_CAP = 12` and read as text whatever its JSON type. The longest name is 50 characters (cover letter, both caps); with an 8-character owner, 46.
- The owner is set in Settings (**File Name Owner**), which writes it to the local config, so it is never committed.
- The trace is named for its resume with a new prefix: `_review/TRACE_DO-NOT-UPLOAD-{owner}_resume_{Company}.md` (`TRACE_PREFIX`, hyphen after UPLOAD). Traces from before this change keep `TRACE_DO-NOT-UPLOAD_{Company}_{Role}.md` (`LEGACY_TRACE_PREFIX`, underscore). The startup check pairs by prefix alone: new traces with `{stem}.docx`, older ones with `Resume_{stem}.docx`. The two names never match, even ignoring case, so a new trace cannot overwrite an older one on Windows.
- The startup report for a resume/trace problem now says to check first for a renamed or removed resume, since re-running the analysis regenerates the resume.
- FitAnalysis and InterviewGuide names are unchanged; they are not uploaded.

**Review round 1 changes (fix round).** The first build told new traces from older ones by name shape (`(^|_)resume_`, case-insensitive). Gee and Grok found that an older folder for a company named Resume was misread, and Gee that a new and an older trace could be the same file on Windows; replaced by the prefix rule above. Also from the review: the owner cap and text conversion (Gee), the recovery test now stages the real short names (Gee), tests for the cover letter name and for `file_owner` reaching both generators, the data dictionary, the Settings field and the report wording.

**Alternatives considered.** Pairing by name shape (first build, replaced in review). Recording the published resume name inside the trace, or pairing with the folder's single resume file, would also stop false reports after a hand rename (Jonathan's option 2); not chosen, because short names remove the reason to rename. Keeping the role in the name was rejected: it is what makes the names long. Hardcoding the owner name was rejected: the repo is public.

**Consequences.** Re-running an analysis in a folder created before this change publishes the new names beside the old files; the old resume and cover letter stay until removed by hand, and the old trace keeps being checked against the old resume. A folder whose older resume was renamed by hand (GE Aerospace) is still reported until the file is renamed back; re-running the analysis does not clear it, because the older trace stays. When removing older files by hand, remove the old resume and its old trace together. Two companies whose names share the first 20 sanitized characters get the same file names, which only matters within one folder and so does not collide.

### Amendment 6: Clean Upload Files and Simple Publication

**Status:** Accepted (Jonathan Openshaw, November 11, 2026). Code review round 1 through OpenBrain (packet b5cd4a28, code `d1e4c4c`): Gee REQUEST_CHANGES, Grok APPROVE_WITH_CHANGES. A Lexi review run on Claude Opus 5.5 is not counted (same model family as the author). Confirmation: Grok CONFIRM (`c743f68`), Gee CONFIRM_WITH_NITS (`ac982fb`). Merged to main November 11, 2026; see Implementation Notes.
**Changes:** §5.1 (publication, pair binding, recovery, startup check), replaced by the rules below. The document properties of every generated `.docx`. The finish dialog of a JFA run. Amendment 5's names and prefix pairing are unchanged. §5 run states and the trace content are unchanged.

**Context.**
1. **The upload files tell the reader a tool wrote them.** The tailored resume's comments field carried `PipelinePilot resume tailoring: run_id=...; state=...; retuned=...` and its Author was "Un-named", copied from the master. The cover letter kept python-docx's default comment, "generated by python-docx", with a blank Author. Anyone opening File > Info sees it. Jonathan cleared both by hand before uploading an application on November 11, 2026 (must-fix). A resume published on November 9 still carries the comment.
2. **The run_id in the resume is what §5.1 binds the pair with.** The startup check, the publish validation, the rollback and the recovery all read it from the resume's comments field. Once the comment is cleared, as it must be, the startup check reports every published resume as "resume and trace from different runs" (first seen November 11), and the publish step rejects every new resume.
3. **The owner opens, reviews and often edits both upload files in Word before submitting.** That is the normal workflow, not an exception. A check that depends on anything inside a file the owner edits by hand will keep reporting false problems.
4. **The journal guards a case that has not occurred.** No journal, `.prev` or `.new` file has been found in any opportunity folder, active or archived. The three startup reports that did occur were each a trace beside a missing, renamed or edited resume.

**Decision.**
- **E1. Clean document properties.** Every generated `.docx` (resume, master copy, cover letter, fit summary, interview guide) is saved with Author and Last Modified By set to the owner's name; Created and Modified set to the time of the run and Revision to 1 (python-docx's template otherwise dates every new file December 23, 2013, and a resume would carry the master's dates); and Comments, Title, Subject, Keywords, Category, Content Status, Identifier and Version empty. The owner's name is the master resume's Author, which the owner sets; when that is blank or a placeholder ("Un-named", "Unknown", "User", "Author", python-docx's "python-docx", in any case), the master's Last Modified By, which is whoever saved it last; when both are, blank. No setting is added. The run_id and run state live only in the trace header. Scope: the core document properties. The extended properties part (`app.xml`) is left as python-docx or Word wrote it; it names Microsoft Word and the Normal template, not the tool. The owner's master has no custom properties part.
- **E2. Publication is two single-file replacements, resume first.** The resume is rendered to `{resume}.new` and the trace to `{trace}.new`, as before. Then `os.replace` puts the resume in place. If that fails (for example the resume is open in Word), both `.new` files are removed where possible, nothing else is changed, and the run reports `publication-failed` with the previous resume kept. When there is no previous resume, the detail says no resume was written. Then `os.replace` puts the trace in place. If that fails, the earlier run's trace, if any, is deleted so its review list never sits beside a different resume, and the run reports `published` with a detail that says what is on disk: no trace for this run, the earlier trace removed, or (if it could not be removed) the earlier trace left in place. A staging file that cannot be removed is named in the detail. No journal, no `.prev` files, no rollback, no recovery step.
- **E2a. The finish dialog shows file problems.** When the resume could not be replaced, no trace was written for this run, or another generated file was kept (E2b), the run passes a list of warnings to the finish dialog: the step reads "Analysis complete, with warnings." and each warning is shown. The rest of the run is complete, so it is not reported as a failure.
- **E2b. The other generated `.docx` files are replaced in one step.** The fit summary, cover letter and interview guide are saved to `{name}.new` and put in place with `os.replace`. If either step fails (for example the file is open in Word, or the staging write fails), the `.new` file is removed where possible, the previous file is kept, a warning names the file, and the run goes on. Before this, a cover letter open in Word stopped the whole run with "Unexpected error" after the fit summary had been rewritten.
- **E3. The startup check pairs by name only.** For each trace in `_review`, the check derives the resume name by the Amendment 5 prefix rule and reports "resume trace without its resume" when that file is missing. It does not open the resume and does not compare run_ids. A resume edited, re-saved or cleaned in Word is never reported.
- **E4. Removed.** `PUBLISH_JOURNAL`, `publish_resume_pair()` (replaced by `publish_resume()`), `_validate_new_pair()`, `_roll_back()`, `recover_resume_publication()`, `resume_run_id()`, `_stamp()`, the "interrupted resume publication" and "resume and trace from different runs" reports, and their tests.

**Alternatives considered.**
- **Keep the journal; record a fingerprint of the new resume in it** instead of reading a stamp inside the file. Keeps §5.1 working without metadata, since the fingerprint is only read during the seconds of the swap, before the owner opens the file. Not chosen: it keeps the journal, `.prev` files, rollback and recovery for a failure that has not occurred (Context 4), and the owner judged the trace feature over-built for its purpose.
- **Put the run_id back after publication, or in a custom document property.** Not chosen: any run_id inside the upload file is the leak E1 removes, and a Word edit can still drop it.
- **A new `owner_name` setting for the Author.** Not chosen: the master resume already carries the owner's name, so a setting would be a second source of the same fact.
- **Rewriting or removing `app.xml` and python-docx's thumbnail** (review round 1, Gee F2, Lexi). Not chosen: neither names the tool, and Word rewrites `app.xml` whenever the owner saves the file.
- **A durable marker for a stale trace** (Gee F5). Not chosen: E2 now deletes the earlier trace when the new one cannot be written, leaving only the crash case above.
- **Keeping a copy of the previous resume in `_review` before a rerun** (Lexi F7). Declined by the owner: a rerun is meant to replace the resume.

**Review round 1 changes (fix round).** Finish dialog warning, E2a (Gee F1); other generated files replaced in one step, E2b (owner's manual test). Created, Modified and Revision set, Content Status, Identifier and Version cleared, scope of the claim stated (Gee F2, Grok F1). Author before Last Modified By, placeholders skipped (Gee F3). Trace failure deletes the earlier trace; details report what is on disk, including the first run and staging files that could not be removed (Gee F4). Superseded markers on §5 and §5.1 and the Implementation Notes. Gee confirmed on Windows that `os.replace` onto a file held open without delete sharing raises `PermissionError` and leaves the destination intact.

**Confirmation round changes.** Grok CONFIRM at `c743f68`. Gee found two gaps, both fixed: when tailoring and the master-copy fallback both fail to prepare, the run now warns in the finish dialog and says whether a previous resume exists; and `save_replacing` now handles a failed `.new` write like a failed replace (the partial staging file is removed, the previous file kept, and the run warns). Gee then CONFIRM_WITH_NITS at `ac982fb`: cleanup is best effort; the ADR now says "removed where possible", and every path that cannot remove a staging file names it in the warning.

**Owner's manual test (November 11, 2026, Windows, Word with AutoSave on, OneDrive-synced folder, code `634967d`).** A first run published a clean resume (Author the owner, run-time dates, no tool metadata). A rerun with the cover letter open in Word stopped with "Unexpected error — PermissionError" at the cover letter: the defect E2b fixes. A rerun with the resume open in Word finished with "publication-failed ([WinError 5] Access is denied ...); previous resume kept (is it open in Word?)"; the resume and its trace on disk were unchanged and no `.new` file was left. Word's AutoSave does not release the lock, so E2 holds in the owner's setup.

**Consequences.**
- A resume or cover letter edited in Word never raises a startup report. The only resume/trace report left is a trace whose resume is missing.
- If the trace write fails after the resume was replaced, the folder holds the new resume and no trace, and the finish dialog says so. A rerun fixes it. On a local disk this is very unlikely.
- A crash in the instant between the two replacements leaves the new resume beside the earlier run's trace, with no message, and the startup check does not report it. Accepted: the window is one file move, and the protection against it was the journal this amendment removes.
- A rerun overwrites the resume, including edits the owner made in Word. Intended: the owner reruns only when the JD or his context changed and wants the new resume to reflect it. A stray `.new` file from a crash stays in the folder until removed by hand or overwritten by the next run.
- The trace records the run that wrote it, not the resume on disk: the owner's own edits after that are not tracked, which matches how the files are used.
- A placeholder Author such as "Un-named" is never copied to the upload files. If the master's Author is a placeholder and its Last Modified By is someone else (for example a resume writer who saved it last), that person's name is used; setting Author in the master avoids it.

### Implementation Notes (ADR-015)

Implemented October 30–31, 2026: `5ceb44d` (master parser and pool loader), `0069a71` (checks, fallbacks, role limits and the §6 budget), `ceec44e` (render, trace, recoverable publication), `643e0f7` (tailoring call and run wiring), `af451df` (Resume Pool Folder setting; startup check for interrupted or mismatched pairs), `79f18d2` (trace location), then Amendment 3 (`5a1e8ed`, `6b3e7a3`) and Amendment 2 (`1e80b15`). The decision was built as written, as changed by Amendments 1 to 3, with this difference:

- **Trace location.** The trace is written to `_review/TRACE_DO-NOT-UPLOAD_{Company}_{Role}.md` inside the opportunity folder, not `ResumeTrace_{Company}_{Role}.md` beside the resume, so it cannot be picked up and uploaded in place of the resume. The §5.1 publication contract applied to it unchanged (prepared as `.new`, validated, replaced as a pair with the resume, rolled back or forward from the journal). *(Historical: Amendment 6 replaced that contract.)*
- **Documentation:** Data Dictionary v1.3 (§3 trace artifact, §7 `resume_pool_path`), README and CHANGELOG describe the implemented behavior.
- **Amendment 2 code review (November 1, 2026).** Fixes F1 to F10 from the round-2 review: `2d75585` (exact source text, combined length step, final invariants, structure guards), `6b45c7e` (summary duplicates), `2c14b43` (tests), `d26fcf0` (trace growth, master length in the prompt), `5e02009` (README assurance statement and known limits). Capacity and the A3 ceiling run in one loop per role, `_reduce_role()`, called from `apply_capacity()`; an A3 step restores the replaced bullet's own cited master first, as the capacity fallback does.
- **Amendment 4 D1** in `f02a746`; implementation-review fixes in `bf202de` (a line equal to an own-group master apart from case and spacing is that master, so a capacity restore cannot publish it twice; `|` in a competency term; cleaned terms; role order checked before the count cap; `excluded_roles` required; verified competency lines checked) and in this documentation change.
- **Amendment 5** on `feat/short-upload-filenames`, fast-forwarded to main (`de4b546` to `0409bb7`): `008bc6d` (short upload names, trace named for its resume), `306ebf5` (review round 1: distinct trace prefix instead of name shape, owner cap, File Name Owner setting), `9e77521`, `71cb613` and `0409bb7` (ADR, README, data dictionary v1.4, CHANGELOG). Built as decided. 397 tests passed.
- **Amendment 6** in `324f34e` to `8dbc371` on `fix/clean-metadata-simple-publish`, fast-forwarded to main: `49f54e6` (clean core properties, resume-first publication, name-only startup check), `cddb691` (review round 1: finish-dialog warnings, run-time dates, Author before Last Modified By, trace failure removes the earlier trace), `32e0ce8` (E2b, from the owner's manual test), `4e7d3ba` and `82bff58` (confirmation round). Built as decided. The owner's manual test on Windows with Word AutoSave on in a OneDrive folder confirmed that a resume open in Word is kept and reported. 412 tests pass.

---

## ADR-016: JFA Model as a Setting

**Date:** October 30, 2026
**Status:** Accepted (Jonathan Openshaw, October 30, 2026). Review gate: round 1, Mini APPROVE and Gee APPROVE_WITH_CHANGES; confirmation of revision 2, Gee CONFIRM and Mini CONFIRM. Implemented October 30–31, 2026; see Implementation Notes.
**Amends:** none. Applies to the analysis call and to the ADR-015 tailoring call.

### Context

1. **The model is hard-coded.** `fit_analysis_engine.py` sets `MODEL = "claude-opus-4-7"`. The pin was never reviewed after it was set; it surfaced only during the ADR-015 survey on 2026-10-30. Changing it requires a code edit and a commit, so it stays stale by default.
2. **The owner wants the current model.** The owner prefers Opus 5.5's reasoning and output quality over Opus 4.7, which needed frequent realignment in his use.
3. **The fit score is a guideline, not a calibrated measure.** The owner uses the score as one signal before deciding to run a full JFA and does not compare scores across runs closely. Score drift between models is accepted and needs no recalibration step.
4. **Model behavior still matters.** Different models write cover letters, interview guides and (after ADR-015) tailored resumes differently. A model change should be a deliberate, visible event, not something that happens underneath the owner.
5. **The model is already recorded per run.** `fit_analysis.md` writes `model:` in its YAML and its header line.
6. **Opus 5.5 changes the response shape.** Per Anthropic's Opus 5.5 migration guide, thinking runs on every request, a response can begin with one or more thinking blocks before the first text block, and `max_tokens` is a hard limit on thinking plus text. The engine reads `message.content[0].text` and sets `max_tokens = 8000`, so switching the model alone could fail to find the JSON or truncate it. The guide also rejects sampling parameters, manual thinking budgets and a prefilled final assistant turn; the current call uses none of these.

### Decision

1. **Config key `jfa_model`** (string) in `pipelinepilot.config`. `config.DEFAULTS` gains `"jfa_model": DEFAULT_JFA_MODEL`, with `DEFAULT_JFA_MODEL = "claude-opus-5-5"` in `models.py` beside the other defaults. An exact model ID is pinned; no floating alias.
2. **One resolution point.** `run_fit_analysis()` gains a `model` argument. The desktop app passes `cfg["jfa_model"]`; an empty or whitespace value resolves to `DEFAULT_JFA_MODEL`. The resolved ID is used by the analysis call, the ADR-015 tailoring call, and the `model` fields in `fit_analysis.md`. The module constant `MODEL` is removed so no call path can use a different value.
3. **Settings row.** A "JFA Model" text field in Settings beside "Personal Context Skill", with a one-line note that it takes an exact Anthropic model ID. Free text, not a dropdown: a hard-coded list of models would go stale the same way the constant did. The value is trimmed on save; no other validation, because the API is the authority on which IDs exist.
4. **Model unavailable: one condition, two stages.**
   - *Condition.* The model-setting message is shown only for `anthropic.NotFoundError` (HTTP 404), the API's error for a model ID that does not exist or that the key cannot access. Any other error, including a 400 that mentions the model because a request parameter is unsupported for it, keeps its existing handling and is reported as a request error with the API's own message. No error text is pattern-matched for the model ID.
   - *Analysis call.* The run stops before any artifact is generated: "Model '<id>' is not available. Update Settings → JFA Model, then run the analysis again." Existing files in the folder are untouched.
   - *Tailoring call (ADR-015).* The analysis artifacts are already written. Tailoring fails over to `master-copy` under the ADR-015 §5 and §5.1 publication contract (including retention of the previous resume/trace pair if publication itself fails), and the progress message adds the same model-setting guidance.
   - No silent fallback to another model in either stage.
5. **Response handling for both calls.** Text is taken by block type, never by position: the concatenation of every content block with `type == "text"`; thinking and any other block types are ignored. A response whose `stop_reason` is `max_tokens` is reported as "The model ran out of output tokens before finishing" rather than as invalid JSON, and the run treats it as an API failure of that stage (Decision 4 stages apply). `max_tokens` rises to 32,000 for both calls, as a ceiling on thinking plus the JSON at the default effort; tokens are billed only as used. No `thinking`, `temperature`, `top_p`, `top_k` or effort parameter is sent; the model's defaults apply.
6. **Monitoring.** The setting is tracked in the owner's agent CMDB (private `ai-team-ops/agent-cmdb.md`) as a configuration dependency: current value, review owner (Jonathan), and notification source (Anthropic's model retirement emails to the account owner and the Model deprecations page). Any change to the setting updates that row in the same sitting. Review triggers: a retirement notice for the pinned model, or a new model release the owner wants to adopt. Review is a decision, not a test suite: change the setting, run one JFA, read the output. No score recalibration (Context 3).

### Alternatives Considered

- **Floating alias (always the newest model).** Rejected: behavior changes silently (Context 4), and a newer model may arrive before the owner wants it.
- **Keep the constant, update it in code.** Rejected: that is the arrangement that produced an unreviewed pin.
- **Dropdown of known models.** Rejected: the list itself becomes a stale constant.
- **Separate settings for the analysis call and the tailoring call.** Rejected for now: one model per run keeps outputs consistent and the setting simple. Revisit only if a concrete need appears.
- **Automatic fallback to a default model on failure.** Rejected: it would change behavior without the owner deciding to.

### Consequences

- `models.py`: `DEFAULT_JFA_MODEL`.
- `config.py`: `DEFAULTS["jfa_model"]`. Existing config files without the key get the default through the existing merge in `load_config()`.
- `fit_analysis_engine.py`: `MODEL` removed; `run_fit_analysis(model=...)`; `_call_api` and the tailoring call take the model explicitly; `write_fit_analysis_md` takes it explicitly; one `_response_text(message)` helper used by both calls (Decision 5); `MAX_TOKENS` 8,000 to 32,000; not-found handling per Decision 4.
- `pipelinepilot.py`: Settings row, save and load, and passing the value to `run_fit_analysis`.
- First run after the change uses Opus 5.5. Scores, letters and guides may differ from earlier runs; accepted.
- Data Dictionary §7 (config keys), README and CHANGELOG updated in the same change set. Agent CMDB row added in the private repo (owner commits).
- Tests (fake client, no network): empty or whitespace setting resolves to the default; a configured value reaches both calls and both `fit_analysis.md` fields; a response with thinking blocks before the text block parses; several text blocks are joined; `stop_reason` `max_tokens` gives the out-of-tokens message, not a JSON error; `NotFoundError` on the analysis call gives the model-setting message and writes no artifacts; `NotFoundError` on the tailoring call produces a `master-copy` pair with the guidance, and when publication also fails the previous resume/trace pair is retained; a 400 error mentioning the model (unsupported parameter) is reported as a request error without the model-setting message; no remaining reference to a module-level `MODEL`.
- Sequencing note: Decisions 4 (tailoring stage) and 5 (tailoring call) land with the ADR-015 tailoring call; the rest lands in this ADR's own commit.
- Sequencing: implemented as its own commit after the ADR-015 defect fixes and before the ADR-015 validation runs, so validation output comes from the model the owner will actually use.

### Implementation Notes

Implemented October 30–31, 2026: `3f530f0` (setting, default `claude-opus-5-5`, text by block type, 32,000-token ceiling, model-not-found message for the analysis call), `643e0f7` (Decisions 4 and 5 for the ADR-015 tailoring call, as sequenced), `000a6e7` (streaming). The decision was built as written, with this addition:

- **Requests are streamed.** The Anthropic SDK refuses a non-streaming request whose `max_tokens` could run past ten minutes, which the 32,000-token ceiling in Decision 5 can. Both calls stream and assemble the final message; text is still taken by block type and `stop_reason` handling is unchanged.
- **Documentation:** Data Dictionary v1.3 (§7 `jfa_model`), README and CHANGELOG describe the implemented behavior. The agent CMDB row (Decision 6) lives in the owner's private repo.

---

## ADR-017: On-Demand Resume and Cover Letter; Interview Guide Removed

**Date:** December 2, 2026
**Status:** Accepted (Jonathan Openshaw, December 2, 2026). Review gate: round 1, Gee (OpenAI), Grok (xAI) and Lexi on Gemini 4 Neon (Google) all APPROVE_WITH_CHANGES; confirmation of revision 2, Grok CONFIRM, Gee and Lexi OBJECT on Decision 1; confirmation of revision 3, Gee CONFIRM and Lexi CONFIRM. Mini was not available. Implemented December 2, 2026 on branch `adr-017-on-demand-steps`; code review pending; see Implementation Notes.
**Amends:** none. ADR-015 (tailoring, checks, publication) and ADR-016 (model setting, response handling) apply unchanged to the calls described here.

### Context

1. **One button runs everything.** "Run Fit Analysis" starts `run_fit_analysis()`, which makes two model calls. Call 1 returns the fit analysis, a cover letter and an interview guide in one JSON response. Call 2 tailors the resume (ADR-015). The run then writes five files. A full run takes about four minutes by the owner's observation; the app records no stage timings.
2. **The owner decides in stages.** He uses the score and the fit analysis document to decide whether a role deserves more time and tokens. Only after deciding to apply does he review the tailored resume and fill in the application form. Only if the form accepts a cover letter does he want one. An interview guide is needed only when an employer asks for an interview.
3. **Most of the run is wasted on roles he passes on.** The tailoring call, the cover letter and the interview guide are produced for every role, including those he declines after reading the fit analysis.
4. **Cover letters are needed for fewer than half his applications** (owner's estimate, December 2026).
5. **The interview guide from this run is not used.** When contacted for an interview, the owner runs a dedicated chat session that researches the company and builds the guide. The guide produced here is 8 to 10 questions drawn from the JD and resume with no company research.
6. **The cover letter is written before the resume is tailored.** Call 1 writes the letter from the master resume; call 2 then tailors the resume. The owner's rule is the reverse: tailor the resume first, then write a letter that supports the resume's claims.
7. **Call 1 returns a field nothing reads.** `resume_highlights` (five bullets) appears in the response schema (`fit_analysis_engine.py` line 251) and nowhere else in the code.
8. **The tailoring call needs little from call 1.** `_tailoring_request()` uses only `alignment` and `gaps` from the analysis result (line 1877), defaulting each to an empty list when absent. The result is held in memory and is not saved in a form code can read back; `fit_analysis.md` holds it as formatted markdown.
9. **The application checklist is no longer used.** The opportunity window and the Application Queue carry three checkboxes (`jfa_completed`, `cl_reviewed`, `resume_reviewed`) and a "Mark Applied" button whose color depends on them (`pipelinepilot.py` lines 1754 to 1758). The owner has stopped using all four; his process moved on and they were never removed.
10. **The progress dialog draws its cards from one list,** `ANALYSIS_STAGES`, and its title, completion text, failure text and close warning all say "analysis". Its success view assumes a fit score is present.
11. **The checks that protect a run live in the wrapper.** `run_fit_analysis()` confirms the opportunity, finds the JD, rejects a JD under 100 characters, confirms the master resume exists and applies the ADR-015 input caps, all before the credential is retrieved (lines 2264 to 2296). `generate_tailored_resume()` does none of these. It does create `_review/` and handle model-not-found by publishing a master copy.
12. **`find_jd_file()` skips generated documents by name,** including any file with "interview" or "interviewguide" in its name (line 288), so a generated file is never read as the job description.

### Decision

1. **"Run Fit Analysis" produces the fit analysis only.**
   - *Call.* Call 1's prompt and response schema keep `role_summary`, `fit_score`, `score_justification`, `alignment`, `gaps`, `advocate_case`, `auditor_case` and `next_steps`. The cover letter instructions, the voice bans, the interview guide instructions, `cover_letter`, `candidate_contact`, `interview_guide` and `resume_highlights` are removed from call 1. The run makes no tailoring call.
   - *Validation before any write.* After the response parses, the result is checked before anything is replaced: `fit_score` is a number; `role_summary`, `score_justification`, `advocate_case` and `auditor_case` are strings; `alignment` and `gaps` are lists (empty lists are valid). These are the fields the fit files and the later actions read. If any check fails, the run is reported as failed, the message names the missing or wrong fields, and no file or database row is changed. A saved result from an earlier run stays as it was.
   - *Write order.* After validation: (a) create `_review/` if it is absent; (b) write `_review/fit_result.json` to a `.new` file and replace the final file in one step; (c) write `fit_analysis.md` the same way; (d) save `FitAnalysis_{Company}.docx` through the existing `save_replacing()`; (e) update SQLite last (score, threshold, recommendation, strengths, gaps, `jfa_completed`, and the existing status rule).
   - *Completion and partial output.* The run is complete when (e) succeeds. A failure at (b) leaves every output on the earlier run. A failure at (c), a failure at (d) other than a file open in Word, or a failure at (e) is reported as a failed run whose message lists which outputs are current and which are still from the earlier run. For a failure at (e) the message says the files are current and the score recorded in the database is still from the earlier run, and tells the owner to run Fit Analysis again. A fit summary open in Word is kept and reported by file name as a warning, as today (ADR-015 Amendment 6); the run still completes.
   - The run writes no resume, trace, cover letter or guide.
2. **The fit result is saved for later actions.** `_review/fit_result.json` holds the parsed call 1 result with the model ID and run date added. `_review` is the existing ADR-015 subfolder that keeps non-upload files away from the resume in a file picker.
   - *Required content.* A JSON object with `alignment` (list), `gaps` (list) and `advocate_case` (string). Empty lists are valid. Other keys are ignored by readers. There is no version field.
   - *Reading.* A later action that needs the file checks, before vault access, any model call or any staged output: the file exists; it parses; it is an object; the keys that action uses are present with the right types (`alignment` and `gaps` for tailoring; those plus `advocate_case` for the letter). A missing file stops the action with "Run Fit Analysis first. This opportunity has no saved fit result." Any other failure stops it with "The saved fit result for this opportunity is damaged or incomplete. Run Fit Analysis again."
3. **"Tailor Resume" is its own action.** A new entry point, `run_resume_tailoring()`:
   - *Checks before the vault,* the same ones the full run applies today: the opportunity exists; the JD file is found; the JD is at least 100 characters; the master resume exists; the ADR-015 input caps pass; the saved fit result is valid (Decision 2).
   - *Call.* It then calls `generate_tailored_resume()` exactly as the full run does today, passing the saved `alignment` and `gaps`. Nothing inside the ADR-015 tailoring, checking or publication code changes.
   - *Outcome.* The action reports what `generate_tailored_resume()` returns: its state, publication outcome, message and warning flag. That includes a `master-copy` publication when the model is not found (ADR-016 Decision 4) and a kept previous resume when publication fails (ADR-015 §5.1).
4. **"Write Cover Letter" is its own action, and it reads the resume in the folder.** A new entry point, `run_cover_letter()`, makes one model call and writes `{owner}_coverletter_{Company}.docx` through the existing `generate_cover_letter()`.
   - *Resume basis.* If the upload-named resume (`upload_file_name("resume", company, file_owner)`) exists in the folder, its text is the resume the letter is written from, including any edits the owner made in Word. If that file exists but cannot be read, the action stops and names the file; it does not fall back. Only when the file does not exist is the master resume used, and the finish message then says: "Cover letter written from the master resume. No tailored resume was found in this folder."
   - *Checks before the vault.* The opportunity exists; the JD file is found and is at least 100 characters; the selected resume is readable; the input caps pass for the JD and the selected resume; the saved fit result is valid. The cap message names the file that was measured instead of always saying "Master resume".
   - *Prompt.* The cover letter instructions, the five voice bans, the job title rule, the self-check and the `candidate_contact` extraction move from call 1's prompt to this prompt without rewording. One rule is added: "The RESUME in this request is the only source for the candidate's experience, accomplishments, numbers and tools. The fit analysis notes show where to place emphasis. If they mention something the resume does not contain, leave it out. The personal context governs voice and contact details and does not add accomplishments the resume lacks." The personal context skill is appended as it is today. The response is JSON with `cover_letter` and `candidate_contact`.
   - *Analysis basis.* `alignment`, `gaps` and `advocate_case` from the saved fit result are included as the fit analysis notes.
   - *Errors.* ADR-016 response handling applies. A failed call writes nothing, leaves any earlier letter in place and reports the error; model-not-found gives the model-setting message. A letter open in Word is kept and reported by file name, as today.
5. **PipelinePilot no longer generates or offers an interview guide.** The prompt text, the `interview_guide` field, `generate_interview_guide()`, its stage card and its tests are deleted. Interview guides are built in chat sessions. `InterviewGuide_*.docx` files already in opportunity folders are left alone, and `find_jd_file()` keeps "interview" and "interviewguide" in its skip list so an old guide is never read as a job description.
6. **Three buttons replace one.** The fit section of the opportunity window shows "Run Fit Analysis", "Tailor Resume" and "Write Cover Letter". Each opens the existing progress dialog with its own stage list:
   - Fit analysis: Read Inputs, AI Analysis, Fit Summary.
   - Tailor resume: Read Inputs, Tailored Resume.
   - Cover letter: Read Inputs, Cover Letter Call, Cover Letter Document.
   The dialog's title, completion text, failure text and close warning name the action that is running. The success view shows the score and recommendation only for the fit analysis; the other two show the files written and the action's message. Warnings are shown for all three actions, including when no file was written. The `ConsistencyWindow` "resume_pair" text changes from "re-running the analysis regenerates the resume" to "use Tailor Resume to regenerate the resume".
7. **The application checklist is not touched.** The checkboxes, the "Mark Applied" button and its highlight rule stay exactly as they are. The fit analysis run still sets `jfa_completed`, as today. Retiring the unused checklist is a separate cleanup with its own change, so this one stays limited to the run split.
8. **The "Before You Apply" notes change.** In `FitAnalysis_{Company}.docx` and `fit_analysis.md`, the two lines about reviewing the cover letter and tailored resume are replaced by one line: review any tailored resume or cover letter generated later before submitting.

### Alternatives Considered

- **Keep one run with checkboxes for which outputs to produce.** Rejected: the owner makes each decision at a different time, sometimes days apart. Checkboxes on one run would still need the saved fit result to run a later step, so they add a selection screen without removing anything.
- **Leave the tailoring call in the default run and move only the cover letter and guide.** Rejected: the tailoring call is a full second model call made for every role, including those the owner passes on. It is the largest avoidable cost.
- **Read `alignment` and `gaps` back from `fit_analysis.md`.** Rejected: that file is formatted for reading. Parsing markdown bullets back into structured data would break on small wording changes.
- **Re-run the fit analysis inside each later action.** Rejected: it repeats a model call and could give the resume or letter a different analysis from the one the owner read.
- **Keep the interview guide behind a fourth button.** Rejected by the owner: his interview preparation runs in chat with company research, and an unused path in the app is the kind of leftover his own rule says to delete.
- **Require a tailored resume before a cover letter can be written.** Rejected: the owner may apply with the master resume. The letter falls back to the master and says so.
- **Fall back to the master when the folder resume cannot be read.** Rejected: the letter would then be written from a different resume than the one the owner will submit, without his knowing.
- **A version number in `fit_result.json`.** Rejected: readers validate the keys they need. A version field with a single version adds a rule nothing uses.
- **Track which analysis each resume and letter was built from.** Rejected: re-running a later action after a JD or resume change is the owner's decision. No artifact-version record is needed for a single-user tool.
- **Adjust or retire the application checklist in this change.** Deferred: the owner no longer uses it, so changing its rules has no value, and removing it is unrelated to the run split. One logical change per change set.
- **Add a culture section to the fit analysis.** Declined by the owner for this change.

### Consequences

- `fit_analysis_engine.py`: call 1 prompt and schema trimmed; `run_fit_analysis()` follows the Decision 1 write order and ends after the database update; `fit_result.json` writer and validating reader; new `run_resume_tailoring()` and `run_cover_letter()` entry points with the same threading, callback and error conventions as `run_fit_analysis()`; shared pre-vault checks; new cover letter prompt and call; the input cap message takes the name of the file measured; `generate_interview_guide()` removed; `ANALYSIS_STAGES` replaced by three stage lists; header comment updated. `generate_tailored_resume()`, `tailor_resume()`, the validators, the renderer, `publish_resume()` and `find_jd_file()` are not edited.
- `pipelinepilot.py`: two new buttons; `AnalysisProgressDialog` takes the action to run and words its title and messages for it; success view and warnings per Decision 6; `ConsistencyWindow` "resume_pair" text. No checklist code changes.
- **Calls per role.** A pass uses one model call. An application with a tailored resume uses two. Adding a cover letter makes three. Today every role uses two calls and call 1 also writes the letter and guide. Cost depends on tokens and caching, so the saving comes from roles the owner passes on and from the shorter call 1.
- **Later actions do not share the prompt cache.** The system prompt with the personal context skill is cached for about five minutes. A resume or letter requested after that pays full input price for it; accepted.
- **A new fit run leaves an earlier resume and letter in place.** Re-running the fit analysis replaces only the fit files and the saved result. A resume the owner edited in Word is no longer overwritten by a new fit run.
- **Later actions use the last saved analysis with the JD and resume as they are at that moment.** Running the fit analysis again after a material JD change, or writing the letter again after resume edits, is the owner's decision.
- **Opportunities analyzed before this change have no `fit_result.json`.** Tailoring a resume or writing a letter for one of them needs one fit analysis run first.
- **`jfa_completed` now means the fit analysis ran.** It no longer implies a resume or letter exists.
- **The cover letter follows the resume.** A letter is written from the resume the owner will submit, which matches his stated order of work. Letters may read differently from those written before this change; accepted.
- Tests (fake client, no network):
  - Fit run: exactly one call; writes only the two fit files and `fit_result.json`; creates `_review/`; the trimmed schema parses; a response missing a required field, run against a folder that already holds a valid saved result, fails and leaves that result, the fit files and the database unchanged; a failed staged write gives a failed run, no database update and a message naming the files; a failed database update after successful file writes gives the files-current, score-from-earlier-run message; a locked fit summary is kept and named.
  - Saved result: missing file; unparseable file; `{}`; wrong types; empty lists accepted; extra keys ignored. Each failure stops before vault access.
  - Tailor resume: the pre-vault checks (short JD, missing master, over-cap input) stop before the vault; saved alignment and gaps reach the tailoring call; model-not-found reports the `master-copy` outcome.
  - Cover letter: folder resume used when present; master used when absent, with the fallback message; unreadable folder resume stops and names the file; an achievement present in `advocate_case` but removed from the resume text does not get past the precedence rule in the request the call receives; over-cap folder resume names that file; a failed call leaves the earlier letter; a letter open in Word is kept and named.
  - Removal: no code path refers to generating an interview guide; `find_jd_file()` still skips a legacy guide.
  - Existing tests: the integration tests in `test_fit_engine.py` and `test_resume_publish.py` that drive `run_fit_analysis()` end to end or call `generate_interview_guide()` are updated for the split and the removal. The ADR-015 unit tests and the ADR-016 tests pass unchanged.
- Docs in the same change set: ADR log v1.7; Data Dictionary (opportunity folder files, `jfa_completed`); README (the "six agents" description, the output list, the locked-output paragraph near line 217, and any passage that describes an interview guide as PipelinePilot output; the companion-skill section describing the public chat skill is left as is); CHANGELOG.
- Delivery: built on a branch and delivered to the owner as a patch, so the working copy he runs daily stays on `main` until he applies it. Verified after three later runs of each action with no recurrence of a defect, per the owner's standing rule.

### Out of scope

- The public `job-fit-analyst` chat skill. Whether its default run should also drop the cover letter and guide is a separate decision in a separate repo.
- Stage timing logs.
- Retiring the unused application checklist (the three checkboxes and "Mark Applied"). Follow-up cleanup.

### Implementation Notes

Implemented December 2, 2026 against `main` at `7961550`. The decision was built as written, with these points a reader of the code should know:

- **Where the response is checked.** `_call_api()` keeps its signature and still returns the parsed result, so the ADR-016 tests run unchanged. The Decision 1 check is `require_fit_fields()`, called by `run_fit_analysis()` immediately after `_call_api()` and before any write. `_call_api()` no longer defaults a missing `fit_score` to 0.5; a missing or non-numeric score is left as it is so the check reports it.
- **Rendering happens before any write.** The text of `fit_analysis.md` and the fit summary document are built in memory before step (a). A result that passes the type checks but cannot be rendered (for example an alignment item without `area` and `detail`) therefore fails with nothing replaced. This goes one step beyond the decision and does not change it.
- **Locked versus failed fit summary.** `save_replacing()` raises `OutputNotReplaced` for every `OSError`. The fit run treats it as "open in Word" (warning, run completes) only when the cause is a `PermissionError`; any other cause stops the run with the partial-output message.
- **Entry points.** `run_fit_analysis()` no longer takes `resume_pool_path` or `file_owner`. `run_resume_tailoring()` and `run_cover_letter()` share `_opportunity_inputs()`, `_master_resume_text()`, `_client()` and `_run_in_thread()` with it. `load_fit_result()` takes the field set the calling action reads (`TAILORING_FIELDS` or `COVER_LETTER_FIELDS`).
- **Files listed after a fit run.** The finish view lists `fit_analysis.md`, the fit summary and `fit_result.json`.
- **Cover letter request.** One user message: company and role, the resume, the saved notes under a heading that calls them emphasis only, then the JD. The source rule is the constant `COVER_LETTER_SOURCE_RULE`, placed at the top of `COVER_LETTER_PROMPT`.
- **Button placement.** The three buttons sit on their own row under the "Fit Analysis" heading, right-aligned in the order Run Fit Analysis, Tailor Resume, Write Cover Letter. Three buttons do not fit beside the heading in the 760-pixel detail window.
- **Not covered by automated tests.** The window changes in `pipelinepilot.py` (buttons, per-action dialog wording, success view) were compiled and read but not run: the build environment has no Tk. They need the owner's manual check on Windows before this is counted as verified.
- **Tests.** `test_on_demand_actions.py` (54 tests) covers the Consequences list. Six integration tests in `test_fit_engine.py` and one in `test_resume_publish.py` were rewritten for the split. Suite: 466 passed (412 before the change).
- **Documentation:** Data Dictionary v1.4 amended (`_review/fit_result.json`, `jfa_completed`), README and CHANGELOG describe the implemented behavior.

### Amendment 1: No Cover Letter From the Master Resume

**Date:** December 3, 2026
**Status:** Accepted by the owner on December 3, 2026 and implemented the same day. Reviewer confirmation is requested as part of the ADR-017 implementation review.

**Context.** On December 3, 2026, during the first batch of real runs on the branch, the owner clicked Write Cover Letter on an opportunity that had a fit result but no tailored resume. The action did what Decision 3 specifies: it wrote the letter from the master resume and said so on the finish screen. The owner's instruction afterwards: "If a customized resume does not exist, I do not want the cover letter writer to ever run against my master resume. Would rather the call fail gracefully, informing me to generate a custom resume first."

Decision 3 allowed the master as a fallback, and Alternatives Considered rejected "require a tailored resume before a cover letter can be written" on the ground that the owner may apply with the master resume. That ground was the author's assumption. The owner does not apply that way.

**Decision.**

1. Write Cover Letter requires the upload-named resume (`upload_file_name("resume", company, file_owner)`) in the opportunity folder. When it is absent the action stops before the credential is read, makes no model call, writes nothing, and reports: "Run Tailor Resume first. This opportunity has no tailored resume ({file name}). The cover letter is never written from the master resume."
2. The saved fit result is checked first. An opportunity with neither a fit result nor a tailored resume reports "Run Fit Analysis first", since that is the step the owner has to take first.
3. The master resume is no longer read by Write Cover Letter at all. `run_cover_letter()` still receives the master's path, used only for the document Author property as before.
4. The rule for a folder resume that exists but cannot be read is unchanged: the action stops and names the file.

This supersedes the "master only if none exists" sentence of Decision 3 ("Resume basis") and reverses the rejected alternative named above. Nothing else in ADR-017 changes.

**Window changes made in the same commit** (found in the owner's first manual run, cosmetic):

- When an action stops, the stage that was running is marked stopped instead of staying shown as in progress.
- Retry is not offered when the message tells the owner to run another action first ("Run Fit Analysis first", "Run Tailor Resume first"), because retrying cannot succeed. `needs_another_action()` in the engine decides this from the start of the message.
- The button row has a right margin so Write Cover Letter no longer touches the scrollbar.

**Consequences.**

- An accidental click on Write Cover Letter costs nothing: no call, no file.
- A cover letter can no longer be produced for an opportunity whose resume was not tailored in PipelinePilot. A resume placed in the folder by hand under the upload name satisfies the check.
- A letter already written from the master before this amendment stays in its folder until Write Cover Letter is run again after Tailor Resume, or the owner deletes it.
- Tests: `test_letter_stops_when_no_folder_resume_exists` replaces the fallback test; `test_letter_reports_the_missing_fit_result_before_the_missing_resume` and `test_needs_another_action_covers_both_first_steps_only` are new. Four tests that reached the letter through the fallback now create the folder resume first. Suite: 468 passed.
- The window changes were compiled and read, not run, in the build environment. The owner's first manual run on Windows (December 3, 2026) covered the code before this amendment: Windows suite 466 passed, and all three actions completed on a real opportunity.

---

## ADR-018: Document Dates Replace the Manual Checklist

**Date:** December 3, 2026
**Status:** Accepted by the owner on December 3, 2026 and implemented the same day on branch `adr-017-on-demand-steps`. Reviewer confirmation is requested as part of the ADR-017 implementation review.

### Context

1. Since ADR-017 the tailored resume and the cover letter are created by separate actions, so an opportunity can have a fit score and neither document, the resume only, or both. The fit score on the list tells the owner the fit analysis ran. Nothing on the list, the Application Queue or the detail window tells him whether the resume or the letter exists; he has to open the folder.
2. The detail window has three manual checkboxes (`jfa_completed`, `cl_reviewed`, `resume_reviewed`) and a "Mark Applied" button, and the Application Queue shows the same three values plus its own "Mark Applied" button. The owner stopped using the checkboxes as soon as they were added and no longer uses "Mark Applied" (ADR-017 Context 9; retiring them was listed there as follow-up).
3. The files themselves answer the question. The upload names are fixed (`upload_file_name()`), and the filesystem is the source of truth for this application.

### Decision

1. **Dates are read from the folder.** `upload_file_dates(folder_path, company, owner)` in `fit_analysis_engine.py` returns the last-modified date (local, `YYYY-MM-DD`) of the upload-named tailored resume and cover letter, or nothing for a file that is not there. Nothing is stored: no new column, no new file.
2. **Where they show.** The opportunity list gains two columns, Resume and Letter. The Application Queue shows JFA (a check mark from `jfa_completed`), Resume and Letter. The detail window shows one line under the fit summary: "Tailored resume: {date or not created}      Cover letter: {date or not created}". A date is shown in the success color; a missing file is a dash on the lists.
3. **The manual checklist is removed from the desktop app:** the Application Checklist section and its three checkboxes in the detail window, and the CL and Resume check columns in the Application Queue.
4. **Both "Mark Applied" buttons are removed** (detail window and Application Queue), with `_mark_applied()` and `_mark_applied_from_detail()`. An application is recorded by setting Status to Applied and saving; that path already fills the applied date and the first follow-up date.
5. **The Application Queue stays.** The owner uses it.
6. **No schema change.** `cl_reviewed`, `resume_reviewed` and `jfa_completed` stay in the `opportunities` table with their stored values. `jfa_completed` is still written by the fit run. The MCP tool `pipi_mark_applied` and `POST_APPLICATION_STATUSES` in `models.py` are not touched.

### Alternatives Considered

- **Store the dates in SQLite when each action finishes.** Rejected: a file edited, replaced or deleted outside the app would leave the stored value wrong, and it would add columns. Reading the file cannot drift.
- **A check mark instead of a date.** Rejected by the owner in favor of the date. The date also shows a letter that is older than the resume it should follow.
- **Recognize older file names.** Rejected: the owner accepted that opportunities whose files were created under the older long names show no date. His current pipeline is clean and new opportunities use the upload names.
- **Keep "Mark Applied".** Rejected by the owner.

### Consequences

- Each list row reads two file timestamps when the screen draws. `document_dates()` in `pipelinepilot.py` never raises, so a folder that is missing or unreachable shows dashes and the row still draws.
- The date is the file's last-modified date. Editing the resume in Word changes it; so does any copy that resets the timestamp.
- A file present under any name other than the current upload name shows as not created.
- Tests: `test_document_dates.py` (six tests) covers present, absent, other names and owners, blank owner, missing folder, and that the desktop source no longer contains the checklist or "Mark Applied". Suite: 474 passed.
- The window changes were compiled and read, not run, in the build environment. They need the owner's check on Windows.
- Documentation: README, CHANGELOG, Data Dictionary v1.4 section 5.6.

---

## ADR-017 and ADR-018: Code Review Record and Corrections

**Date:** December 3, 2026
**Reviewed:** branch `adr-017-on-demand-steps` at `a4f8208` (ADR-017, Amendment 1, ADR-018, header alignment fix), from a five-file packet that embedded the complete engine and window files.
**Reviewers:** Gee (OpenAI), Lexi on Gemini 4 Neon (Google), Grok (xAI). All three: APPROVE_WITH_CHANGES. Gee raised two blocking findings; Lexi four non-blocking and three notes; Grok one non-blocking and two notes. Every quote in the three replies was checked against the commits and matches.
**Status:** corrections implemented and confirmed. Confirmation round, December 4, 2026: Grok CONFIRM, Lexi CONFIRM, Gee CONFIRM on four of five items and OBJECT on the master-copy fallback, which was then removed (see Confirmation Round below).

### Blocking findings and what changed

1. **A fit run could finish without a summary (Gee).** `save_replacing()` wraps the staging write and the replace in one handler, and the fit run treated any `PermissionError` from either as "open in Word". A refused staging write on a first run would have recorded the score with no summary on disk. **Change:** `OutputNotReplaced` carries `locked`, set by `save_replacing()` only when the new file was written, the replace was refused with `PermissionError`, and an earlier file exists. `run_fit_analysis()` continues with a warning only when `locked` is true; every other failure stops the run with the partial-output message. `save_replacing()`'s behavior for its other callers is unchanged.
   Not adopted from the finding: narrowing the test to a Windows sharing violation (error 32). Replacing a file that another program holds open is reported by Windows as access denied in the common case, so that narrowing could turn the real Word case into a hard stop. This cannot be exercised in the Linux build environment; it is the owner's manual check (open the fit summary in Word, run Fit Analysis, expect a warning and a completed run).
2. **The letter could still be written from the master (Gee).** A tailoring run that does not succeed publishes the master unchanged under the upload name (state `master-copy`), and `_letter_resume()` accepted any readable file with that name. **Change:** after reading the folder resume, `_letter_resume()` compares its text with the master `.docx` text (whitespace-normalized). Equal text stops the action before the credential is read, with "Run Tailor Resume again. {file} has the same text as the master resume...". A copy the owner has since edited is different text and is accepted, as is a resume placed by hand. When the master cannot be read for the comparison, the action stops (changed in the confirmation round; the first correction let the trace's recorded state decide).
   This corrects Amendment 1, Decision 3: Write Cover Letter does read the master, for this comparison and for the document Author property. The master's text is never sent to the model.

### Non-blocking findings

- **Contradictory partial-output message (Lexi NB-3, Gee 3):** with a locked summary and a failed database update, the message no longer says "The files are current"; it says the summary was not replaced.
- **Retry on a damaged saved result (Lexi NB-4, Gee 4):** `needs_another_action()` now covers `BAD_FIT_RESULT` and the master-copy stop. Gee's preference for a structured error reason over matching message text is not adopted in this change: the four messages are constants defined beside the function and covered by a test.
- **Stale text (Lexi NB-1, Grok F1, Gee 5):** "(the master when there is none)" removed from CHANGELOG and from the engine header comment.
- **CHANGELOG grouping (Lexi NB-2, Gee 5):** the Fixed heading no longer sits above feature entries.
- **`upload_file_dates()` (Lexi Note-1, Gee 6):** `AttributeError` and `OverflowError` are caught per file, so one unreadable timestamp does not hide the other file's date.

### Noted, not changed

- **Detail window date color (Lexi Note-2):** the detail window shows both dates in the normal text color on one line. ADR-018 Decision 2's "success color" applies to the two lists.
- **Minimum window width (Lexi Note-3):** the opportunity list's columns total about 854 pixels; at the minimum window size (1024 by 700) the content area is narrower than that. Not checked on Windows at that size.
- **Source-text tests (Gee 6, Grok F3):** they cannot detect swapped widths, clipped labels or lost click behavior. The owner's manual Windows checks cover those.
- **D-3 (Grok, Lexi):** both answered that the `PermissionError` cause test was right. Gee's first finding shows it was not sufficient; see above.
- **Data dictionary file name (Gee 5):** the dictionary still lists the fit summary as `fit_analysis.docx`; the code writes `FitAnalysis_{Company}.docx`. Not part of this change.

### Tests

Eleven tests added or changed in `test_on_demand_actions.py`: a first summary that cannot be staged, a refused staging write with an earlier summary present, a refused replace with no earlier summary, a locked summary followed by a database failure, tailoring that falls back to the master followed by the letter (stops; then accepted after a hand edit), a hand copy of the master, an unreadable master, a stale trace beside an edited resume, a folder resume with no trace, and the Retry rule. Each new stop was checked by reverting the fix and seeing the tests fail. Suite: 485 passed (Linux build). Not yet run on Windows.

### Confirmation Round (December 4, 2026)

Reviewed: commits `27ef081`, `06b5b0b` and `30d9836` (the warning mark: a run that finishes with a warning marks its output stage with a warning symbol, not a check). Windows at `30d9836`: 486 passed; Word-lock and warning-mark checks done by hand by the owner.

- **Word lock, settled by evidence.** With the fit summary open in Word, the replace failed with `[WinError 5] Access is denied`, the run completed with the warning and the previous summary was kept. Gee withdrew the recommendation to restrict the rule to error 32.
- **Grok:** CONFIRM on all five items; no concern on the warning mark.
- **Lexi (Gemini 4 Neon):** CONFIRM on all five items; no concern on the warning mark. Named three residual cases as acceptable: a copy of an earlier master after the master changes, an edit made while the master is unreadable, and formatting-only edits with identical text.
- **Gee:** CONFIRM on items 1, 2, 4 and 5. OBJECT on item 3: the trace-state fallback let an unchanged master copy through when the master was unreadable and the trace was absent, unreadable or said something else, and a stale `master-copy` trace could refuse a customized resume. Gee asked for one of two closures: fail closed, or record the fallback as an accepted exception to Amendment 1.

**Closure: fail closed.** The trace fallback is removed. `_letter_resume()` reads the master `.docx`; if it cannot be read, the action stops before the credential is read with "{file} could not be checked against the master resume, so the cover letter was not written" and points to Settings → Resume Path. Retry is offered, since fixing the path makes the same action work. The trace is no longer consulted, so a stale trace cannot refuse an edited resume. This matches the owner's rule, which has no exception in it, and removes code.

**Accepted limits (accepted by the owner, December 4, 2026):**

- The comparison is against the current master. If the master is changed after a failed tailoring run, the older copy in the folder has different text and is accepted.
- An edit that changes formatting only leaves the text identical, and the file is refused as a master copy.

Suite after the closure: 485 passed (Linux build): two tests replace the three trace-fallback cases.

**Contract wording (owner decision, December 4, 2026).** Gee confirmed the fail-closed change and kept one objection: the documents still promised that the letter is "never written from the master resume", which the comparison cannot guarantee for a copy of an earlier master. The owner was offered two courses: keep the stop and state the narrower contract, or bring back the master fallback with a notice. He chose to keep the stop and drop "never". The contract is:

> Write Cover Letter needs a tailored resume in the opportunity folder. It stops when there is none, when the file cannot be read, when the master cannot be read for comparison, or when the file's text matches the master resume as currently configured.

The sentence "The cover letter is never written from the master resume" is removed from the three on-screen messages and from the README. Amendment 1's title and text above are left as written on December 3; this paragraph is the current statement of the rule. Behavior is unchanged from `92e9813`.

**Gee, closure 2 (December 4, 2026): CONFIRM.** The remaining master-copy objection is closed by the narrower contract and the owner's acceptance of its limit. Gee's note for the record: different text does not prove actual tailoring; that is the acknowledged, owner-accepted limitation. With this, all three reviewers have confirmed the branch as merged: Gee (OpenAI), Lexi on Gemini 4 Neon (Google) and Grok (xAI). Windows at `e5bb2bf`: 485 passed.

---

## ADR-019: MCP Server on the mcp 2.x SDK

**Date:** December 12, 2026
**Status:** Accepted (Jonathan Openshaw, December 12, 2026). Implemented December 12, 2026 on branch `adr-019-mcp-2x`; see Implementation Notes. Code review: round 1 Gee and Lexi APPROVE_WITH_CHANGES; confirmation round Lexi CONFIRM, Gee OBJECT (test guards, teardown check, wording, and the import concurrency gap); those addressed in the confirmation-corrections commit, including Decision 6 (owner decision, December 12, 2026). Confirmation round 2 (December 13, 2026): Lexi CONFIRM, Gee CONFIRM; no further review required. Merged to `main` December 13, 2026 (`9fc999a`). Claude Desktop operational acceptance (Decision 5) passed December 13, 2026; Verified after three later real uses.
**Amends:** none. Touches the MCP server's SDK import, the dependency pin, the OpenBrain import lock (Decision 6), one new test file and the documents.

### Context

1. **The MCP server cannot start on the owner's machine.** The owner has `mcp` 2.0.0 installed. `requirements.txt` pinned `mcp>=1.0.0,<2`, and `mcp_server/server.py` imported `from mcp.server.fastmcp import FastMCP`. In mcp 2.x that module raises `ModuleNotFoundError` on import, with the SDK's own message that FastMCP was renamed to `MCPServer`. Found December 3, 2026; since then Claude Desktop has reached the pipeline only by opening the database directly, outside the server's validation and SQL logging.
2. **The rename is the only code change the server needs.** In mcp 2.x, `MCPServer(name)`, the `@server.tool()` decorator and `server.run(transport="stdio")` have the same shape the server already uses. `mcp_server/tools.py` does not import the SDK. One behavior changes underneath: mcp 2.x runs synchronous (`def`) tools on worker threads, so two tool calls can now run at the same time, where mcp 1.x ran them one after another (see Consequences).
3. **Evidence gathered before the decision (Linux, not the owner's machine).**
   - December 3, mcp 2.0.0: with the two lines changed, an mcp 2.0.0 client initialized a session over stdio and listed all 15 `pipi_` tools; `pipi_get_dashboard` returned the server's own JSON.
   - December 12, mcp 2.3.0 (the current release), against a disposable database through `PIPI_MCP_DB_PATH`: all 15 tools listed; `pipi_get_dashboard`, `pipi_get_opportunity`, `pipi_query_pipeline` (with and without a list `status_filter`), `pipi_search_opportunities` and `pipi_update_followup` (valid and invalid date) returned results.
   - The same calls against the unchanged code on mcp 1.30.0 gave identical results: same tool list, no output schema on any tool, no structured content, one text block per returned row, an empty list as zero content blocks, and errors as the server's own `{"error": ...}` JSON with `isError` false.
   - An mcp 1.30.0 client, which still sends the older `initialize` handshake, worked against the ported server with the same results. Compatibility was demonstrated with mcp 1.30.0 and 2.x SDK clients using the tested operations; Claude Desktop compatibility remains subject to the operational acceptance test (Decision 5).
4. **Where the protocol is going (published sources, December 12, 2026).** The current specification is 2026-07-28, which made the protocol stateless and deprecated Roots, Sampling, Logging and OAuth Dynamic Client Registration, each eligible for removal no earlier than the first revision on or after 2027-07-28. The HTTP+SSE transport, deprecated since 2025-03-26, was reclassified under the new lifecycle policy (SEP-2596) with earliest removal three months after SEP-2596 reaches Final. Revisions now ship each March and September; the next targets 2027-03-30. The roadmap of August 22, 2026 plans "HTTP over stdio" for local servers and a redesign of the `tools/call` result shape. The Python SDK 2.x is the stable line for the current specification, and its documentation imports `MCPServer` from `mcp.server`. The server already logs to stderr, which the specification recommends in place of the deprecated Logging feature.
5. **Owner decisions.** December 3: port only, the smallest working version; no auto-retry after a database unlock (the October 15 F2 item) in this change; no downgrade to mcp 1.30.0 as a stopgap. December 12: this ADR changes no database or backend; cloud access to the pipeline is a separate ADR (workstream `pipi-cloud-snapshot`); changes to the OpenBrain MCP server are a separate ADR. December 12, after review: serialize `pipi_run_ob_import` in this ADR (Decision 6).

### Decision

1. **Port the import.** In `mcp_server/server.py`, `from mcp.server.fastmcp import FastMCP` becomes `from mcp.server import MCPServer` (the form the SDK documentation uses; `mcp.server.mcpserver.MCPServer` is the same class), and `mcp = FastMCP("PipelinePilot")` becomes `mcp = MCPServer("PipelinePilot")`. Tool names, signatures, docstrings and return values are unchanged. `mcp_server/tools.py` is unchanged.
2. **Pin the major version.** `requirements.txt`: `mcp>=1.0.0,<2` becomes `mcp>=2,<3`. A future mcp 3.x is a deliberate decision, not a silent upgrade.
3. **A test that starts the real server.** New `test_mcp_server.py` executes the production `mcp_server/server.py` as `__main__` in an isolated subprocess and talks to it over stdio with the SDK's own client, against a disposable database seeded with one recognizable opportunity. It runs the client with `asyncio.run()` inside plain test functions, so no pytest async plugin is needed. Details and the isolation guards are in the Implementation Notes.
4. **Documentation.** `mcp_server/README.md` states the SDK requirement. MCP PRD v1.5 becomes v1.6 (§5.2 dependency line, change log). CHANGELOG `[Unreleased]` gains a Fixed entry. This log becomes v1.8.
5. **Reconnect Claude Desktop.** After the branch is merged and the owner has run the suite on Windows, the owner re-adds the `pipelinepilot` entry to Claude Desktop's MCP configuration (README entry unchanged), restarts Claude Desktop and calls one read tool and one write tool. The "no new connectors" freeze ended December 3, 2026.
6. **Serialize the OpenBrain import (owner decision after review, December 12, 2026).** `mcp_server/tools.py` gains one process-level `threading.Lock` held for the whole of `pipi_run_ob_import`: saving `sqlite3.connect`, installing the tracing wrapper, the import, and the restore. Two imports therefore run one at a time, and each restores the function it saved. This is the only production change beyond the port; it is in this ADR because mcp 2.x removed the one-at-a-time tool execution the import's process-wide patch relied on (Context 2). Per-connection tracing without the global patch is the longer-term fix and is not in this ADR.

### Alternatives Considered

- **Pin mcp<2 and downgrade the owner's install.** Rejected by the owner on October 15 and December 3, 2026: it works today and has to be undone by this port later.
- **Support both 1.x and 2.x with a guarded import.** Rejected: a code path for a version the project no longer installs, and a pin spanning two majors.
- **Combine the port with database or cloud changes.** Rejected by the owner on December 12, 2026: a failure could not be attributed to one change.
- **Adopt mcp 2.x features now** (structured output, tool annotations, another transport). Rejected for this change: each alters what clients receive, and the roadmap is redesigning the tool result shape. Candidates for a later ADR once that settles.
- **The standalone FastMCP framework built on SDK 2.x.** Not needed: it adds middleware, proxying and auth providers that a single-user local server does not use.

### Consequences

- `mcp_server/server.py`: two lines. `requirements.txt`: one line. `mcp_server/tools.py`: the import lock (Decision 6). New `test_mcp_server.py`. `mcp_server/README.md`, MCP PRD v1.6, CHANGELOG and this log.
- The owner's installed mcp 2.0.0 satisfies the new pin; `pip install -r requirements.txt` would also accept 2.3.0. The SDK requires Python 3.10 or later.
- mcp 2.x brings new transitive dependencies (for example `mcp-types` and `httpx2`); they install with the SDK.
- Nothing changes for the desktop app, the database, `ob_bridge.py`, or `tools/pp_backup_restore.py`, which detects the server process by its command line.
- The new tests start subprocesses and take about fifteen seconds together; they are the only tests that run the server end to end.
- **Tools may now run concurrently** (Context 2). Every tool opens its own SQLite connection per call through `database._connect`, so no connection is shared between threads; simultaneous writes rely on SQLite's locking, the server's existing one retry on "database is locked", and the archive lock file (ADR-014). `pipi_run_ob_import` swaps the process-wide `sqlite3.connect` for a tracing wrapper while it runs; Decision 6 keeps two imports from overlapping, so the swap is always undone. While an import runs, other tools that open connections through `sqlite3.connect` also get the wrapper: it calls the saved function and sets the same `_log_sql` trace callback those connections already receive through `database._connect`, so their behavior does not change. Duplicate quick-fit rows were never possible from overlapping imports: `quick_fit_log.ob_thought_id` has a unique index and `ob_bridge` skips duplicates.
- `MCPServer("PipelinePilot")` without a `version` argument reports an empty server version to clients. Display only; not changed.
- Still open and not part of this ADR: auto-retry after a database unlock (F2), the MCP PRD scenario 39 test, per-connection tracing in place of the `pipi_run_ob_import` global patch, any adoption of mcp 2.x features, and the non-blocking test hardening from confirmation round 2 (Gee CR2-1 to CR2-3: Windows process check, PID file and cleanup order in test 3, thread termination and an exception-path case for test 5).

### Implementation Notes

Implemented December 12, 2026 on branch `adr-019-mcp-2x`: `b02db20` (fix: import, pin, first test), `5d08150` (docs), `89570fc` and `ac48434` (round 1 corrections), and the confirmation-corrections commits (Decision 6, test changes, these notes). The production change is the port plus Decision 6; the test changed in review.

**The test (`test_mcp_server.py`, after review).** It executes the production server script as `__main__` in an isolated subprocess and talks to it over stdio with the MCP SDK client. It is not the same as Claude Desktop running `python mcp_server\server.py`: a `python -c` launcher installs the guards below, puts the repository root on `sys.path` (so `server.py`'s own `sys.path` bootstrap is not exercised) and runs `server.py` with `runpy`. Direct Claude Desktop launch remains the operational acceptance test (Decision 5). Five tests:

1. **Serves its tools from the disposable database.** The database is seeded through `database.create_opportunity()` with one recognizable opportunity. Asserts exactly 15 tools with the expected names and no output schema; `pipi_get_dashboard` returns one text block, `is_error` false, no structured content, the dashboard keys, a total of 1 and `{"Applied": 1}`; `pipi_get_opportunity` returns the seeded record.
2. **Guard refuses any database but the disposable one.** The server is pointed at a second, synthetic database that the guard does not allow; the call must report the guard's refusal and return no dashboard.
3. **An unresponsive server is stopped after a timeout.** A child that never answers writes its PID and a heartbeat; the session is cancelled after ten seconds, and the test checks that the PID is no longer a live process (Windows: `OpenProcess` and `GetExitCodeProcess` through `ctypes`; elsewhere `os.kill(pid, 0)`), killing it as cleanup if it survived. The elapsed-time check measures a teardown that completed; it is not a hard deadline.
4. **The guards refuse the protected config and other databases.** A negative control with synthetic files only: in a child with the guards installed, `open()` with a string and a bytes path, `io.open()` and `Path.read_text()` of the protected file are refused, an unrelated file opens, a forbidden database is refused by string and bytes path, and the allowed database opens.
5. **Overlapping OpenBrain imports run one at a time** (Decision 6). Two threads start `pipi_run_ob_import` together against a slowed, synthetic import; the test checks that they never ran at once and that `sqlite3.connect` is the original function afterwards.

**Isolation, enforced in the child before `server.py` runs.** These are application-level guards for the audited access paths, not operating-system isolation: `os.open`, hard links, native code and references captured before the patch are not covered. Paths are normalized once with `os.fsdecode()` and resolved; a path that cannot be checked is refused. `config.CONFIG_PATH` points at a missing file under `tmp_path`, and `open()`, `io.open()` and pathlib reads of the repository's real `pipelinepilot.config` raise. `sqlite3.connect` raises for every path except the allowed disposable database, and opens exactly the resolved path it checked; every database path in the server, including `ob_bridge`, goes through `sqlite3.connect`. The child receives only `PIPI_MCP_DB_PATH`; the SDK adds its fixed list of safe variables (on Windows: APPDATA, HOMEDRIVE, HOMEPATH, LOCALAPPDATA, PATH, PATHEXT, PROCESSOR_ARCHITECTURE, SYSTEMDRIVE, SYSTEMROOT, TEMP, USERNAME, USERPROFILE). `config.py` reads nothing at import; `load_config()` reads `CONFIG_PATH` when called. If the database override were ignored, the server would fall back to the configured job search root, which is empty under the missing config, and return "Config file missing" before opening any database.

**Checked by breaking things (Linux):** with `server.py` changed to ignore `PIPI_MCP_DB_PATH`, test 1 fails on the dashboard keys; with the database guard disabled, test 2 fails; with the config guard back to its round 1 form, test 4 fails on the bytes path; with the import lock removed, test 5 fails (two imports ran at once). All changes were reverted.

**SDK teardown (Gee G-3).** In both mcp 2.0.0 and 2.3.0, `stdio_client` stops the server inside a cancellation shield with bounded waits: it closes stdin, waits 2 seconds, kills the process tree (a hard kill on Windows), then waits 2 more seconds. Test 3 exercises this on each platform the suite runs on.

**Results.** Before review: Linux 488 passed on mcp 2.0.0 and 2.3.0; Windows (owner, Python 3.14, mcp 2.0.0, at `5d08150`) 488 passed in 22.93s. After round 1 corrections (`ac48434`): Linux 490 passed on mcp 2.0.0 and on mcp 2.3.0; Windows (owner, Python 3.14, mcp 2.0.0) 490 passed in 27.14s and again in 25.81s, including test 3 on Windows; `git fsck` clean. After the confirmation corrections (`3a3e601`): Linux 492 passed on mcp 2.0.0 and on mcp 2.3.0; Windows (owner, Python 3.14, mcp 2.0.0) 492 passed in 51.12s.

**Operational acceptance (Decision 5), December 13, 2026, after the merge.** The `pipelinepilot` entry was re-added to Claude Desktop's MCP configuration with the full path of the intended interpreter (Python 3.14 with mcp 2.0.0) as `command`, rather than the README's bare `python`, because the owner's machine also has the Microsoft Store `python.exe` alias on `PATH`. Before restarting Desktop, the server was started the same way with the SDK client against the production configuration: 15 tools, `pipi_get_dashboard` returned production data, stderr carried only `PIPI-MCP` SQL lines, and no server process remained afterwards. After the restart, through Claude Desktop:

- **Interpreter and tools:** Desktop started `server.py` with the configured interpreter; the connector listed all 15 `pipi_` tools.
- **Read:** `pipi_get_dashboard` returned production data (22 active; full status history), matching the pre-flight run.
- **Write:** `pipi_close_opportunity` set a real opportunity to Rejected after the employer's rejection email, with communication notes; the folder moved to the archive root, and a read-only database query confirmed status, `archived = 1` and the modified date.
- **No stray process:** Desktop starts two server processes (one per Claude client surface), both children of Desktop. After Desktop was quit and reopened, both earlier processes and their parent had ended and two new ones were running.

**Still to do:** counted as Verified after three later real uses with no recurrence.

### Code Review Record (December 12, 2026)

Reviewers: Gee (OpenAI, GPT-6.2) and Lexi (Gemini 4 Neon), independently, on the review request at `5d08150`. Both: APPROVE_WITH_CHANGES; both approved the two-line port and the `mcp>=2,<3` pin with no production change. Gee's review was relayed by the owner and committed to OpenBrain by Claude; Lexi posted her own.

| ID | Severity | Finding | Disposition |
|---|---|---|---|
| Gee G-1 | Major | An empty dashboard did not prove the server opened the disposable database | Fixed: seeded opportunity, nonzero counts, record fetched by name |
| Gee G-2 | Major | Isolation not established: config read order, full environment passed, existence check is not an access check | Fixed: path resolution audited; minimal environment; fail-closed guards on the real config and on `sqlite3.connect`; guard exercised with synthetic paths (test 2) |
| Gee G-3 | Minor | Timeout does not by itself kill the child | Checked: SDK teardown is shielded and bounded in 2.0.0 and 2.3.0; test 3 exercises it on each platform |
| Gee G-4 | Minor | `importorskip` could skip the only end-to-end test | Fixed: plain imports |
| Gee G-5 | Minor | Response envelope not asserted | Fixed: `is_error`, one text block, no structured content, 15 tools, no output schemas (mcp 2.x names: `is_error`, `structured_content`, `output_schema`) |
| Gee G-6, Lexi 4 | Minor | Launch parity with Claude Desktop overstated | Fixed: test docstring and these notes |
| Gee G-7 | Minor | Desktop compatibility and "unchanged" claims overstated; Windows record stale | Fixed: Context 3, PRD v1.6 change log, these notes |
| Lexi 1 | Minor | Deprecation windows misstated; DCR omitted | Fixed: Context 4 |
| Lexi 2 | Minor | Stale Windows status | Fixed: these notes |
| Lexi 3 | Minor | mcp 2.x runs sync tools on worker threads | Checked: per-call connections; noted in Context 2 and Consequences, including the `pipi_run_ob_import` tracing swap |
| Lexi 5, Gee housekeeping | Minor | Stale references | Checked: no `FastMCP`, `06_ADR_Log_v1.7.md` or `08_MCP_Server_PRD_v1.5.md` references remain outside intended history |

### Confirmation Round (December 12, 2026)

Reviewed: `89570fc` and `ac48434`.

- **Lexi (Gemini 4 Neon): CONFIRM** (OpenBrain `1f4b6b22`). L-1 to L-5 resolved; accepted the round 1 L-3 disposition; no new issues.
- **Gee (OpenAI, GPT-6.2): OBJECT** (relayed by the owner; committed to OpenBrain by Claude, `2dcdfa7f`). G-1, G-4, G-5, G-6 resolved; G-2, G-3, G-7 partly resolved; four new minor issues and one major objection:

| ID | Severity | Finding | Disposition |
|---|---|---|---|
| CR-1 | Minor | Config guard fails open when a path cannot be read as a `Path` (bytes paths); no negative control; guarantee overstated | Fixed: `os.fsdecode()` normalization, refuse an uncheckable path, keep integer file descriptors; test 4; guards described as application-level |
| CR-2 | Minor | Database guard checks `str(database)` but opens the original object | Fixed: normalize once, refuse an invalid path, open the resolved path that was checked; test 4 covers bytes |
| CR-3 | Minor | Heartbeat does not prove the child ended; elapsed-time check is not a deadline | Fixed: child writes its PID; test checks the process is gone and kills it as cleanup if not; timeout raised to 10 s for slow starts; docstring states the elapsed check is a postcondition |
| CR-4 | Minor | CHANGELOG still says results are unchanged; ADR still says Windows not run after corrections | Fixed: CHANGELOG wording matches the PRD; Windows runs recorded above |
| L-3 | Major | The import's process-wide `sqlite3.connect` swap is a real race once tools run concurrently; "only extra log lines" was not established | Fixed by owner decision (Decision 6, Gee's option B): one lock around the whole swap and import; test 5; the effect on other tools during an import is stated in Consequences. Per-connection tracing (option C) stays open |

After the confirmation corrections: Linux 492 passed on mcp 2.0.0 and on mcp 2.3.0 (five MCP server tests); Windows (owner, Python 3.14, mcp 2.0.0, at `3a3e601`) 492 passed in 51.12s.

### Confirmation Round 2 (December 13, 2026)

Reviewed: `b5e9e6f` and `3a3e601`. Every code quote in both replies was checked against `3a3e601` and matches.

- **Lexi (Gemini 4 Neon): CONFIRM** (OpenBrain `a93207c7`). Decision 6, test 5 and CR-1 to CR-4 confirmed; no new issues. Housekeeping: record both confirmations and the Windows run (done above).
- **Gee (OpenAI, GPT-6.2): CONFIRM** (relayed by the owner; committed to OpenBrain by Claude, `16d85a23`). CR-1 to CR-4 and the L-3 objection resolved; Decision 6 lock and test 5 approved; deferral of per-connection tracing accepted; no further confirmation round required. Non-blocking observations:

| ID | Severity | Observation | Disposition |
|---|---|---|---|
| CR2-1 | Minor | Windows process check treats a failed `OpenProcess` as "process gone" and ignores `GetExitCodeProcess`'s return value; no `ctypes` signatures | Open: test hardening, tracked in Consequences |
| CR2-2 | Minor | Heartbeat can stay empty if the child dies mid-write; the elapsed-time assert runs before cleanup | Open: test hardening, tracked in Consequences |
| CR2-3 | Minor | Test 5 does not assert the threads ended after `join`; no exception-path case | Open: test hardening, tracked in Consequences |
| CR2-4 | Info | CHANGELOG and PRD still call the tool implementations unchanged next to the lock; Windows run at `3a3e601` not recorded | Fixed: CHANGELOG and PRD v1.6 wording; Windows run recorded above |
