# Changelog

All notable changes to PipelinePilot are documented in this file.

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versioning follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

### Changed
- **Document dates replace the manual checklist** (ADR-018) -- the opportunity list, the Application Queue and the detail window show the dates of the tailored resume and cover letter, read from the files in the opportunity folder. The three checklist checkboxes and both "Mark Applied" buttons are removed from the desktop app. The `cl_reviewed`, `resume_reviewed` and `jfa_completed` columns stay in the database; `jfa_completed` is still set by the fit run. The MCP tool `pipi_mark_applied` is unchanged.
- **On-demand resume and cover letter; interview guide removed** (ADR-017) -- "Run Fit Analysis" now makes one model call and writes only `fit_analysis.md`, `FitAnalysis_Company.docx` and `_review/fit_result.json`. Two new buttons, **Tailor Resume** and **Write Cover Letter**, each make one call when the owner asks for them and read the saved fit result. The fit response is validated before anything is replaced, files are staged and replaced in a fixed order with SQLite updated last, and a run that stops partway lists which outputs are current. Write Cover Letter requires the tailored resume in the folder and stops without a model call when there is none (ADR-017 Amendment 1). The cover letter is written from the resume in the folder, which is the only source for experience claims; an unreadable folder resume stops the action and is named. PipelinePilot no longer generates an interview guide (existing guides are left alone and are still never read as the JD). The unused `resume_highlights` output is gone. Opportunities analyzed before this change need one fit analysis run before the two new actions work. Tests: `test_on_demand_actions.py`; the integration tests in `test_fit_engine.py` and `test_resume_publish.py` updated for the split.
- **Clean upload files and simple resume publication** (ADR-015 Amendment 6) -- generated `.docx` files no longer carry the PipelinePilot run comment, python-docx's default comment or the master's placeholder Author; Author and Last Modified By are the owner's name from the master resume (Author, else Last Modified By), and Created and Modified are the run time, not python-docx's 2013 template date. The resume is published first, then the trace, with no journal, `.prev` files or rollback; if the trace cannot be written the earlier trace is removed, and the finish dialog shows warnings instead of an all-green result. A fit summary, cover letter or interview guide open in Word is kept with a warning instead of stopping the run with "Unexpected error". The startup check reports only a trace whose resume is missing: a resume or cover letter edited in Word is never reported, and "resume and trace from different runs" and "interrupted resume publication" are gone.
- **Short upload file names** (ADR-015 Amendment 5) -- the resume and cover letter are saved as \owner_resume_Company.docx` and `owner_coverletter_Company.docx` (owner from Settings → File Name Owner, up to 12 characters; Company up to 20; 50 characters at most). Review traces are now `_review/TRACE_DO-NOT-UPLOAD-owner_resume_Company.md`; folders analyzed earlier keep their names and still pair at startup.`

### Fixed
- **MCP server starts on the mcp 2.x SDK** (ADR-019) -- mcp 2.x removed `mcp.server.fastmcp`, so the server failed on import with mcp 2.0.0 installed. It now uses `MCPServer` from `mcp.server`, and `requirements.txt` pins `mcp>=2,<3`. Tool signatures and validation are unchanged, and SDK-mediated results matched mcp 1.x for the operations tested. mcp 2.x can run tools at the same time, so the OpenBrain import (`pipi_run_ob_import`) now holds a lock for its whole run and two imports never overlap (ADR-019 Decision 6). New `test_mcp_server.py` runs the server script in an isolated subprocess over stdio against a seeded disposable database, with guards that refuse the real config and any other database, and checks the 15 tools, the dashboard and one record; it also checks the guards with synthetic files, that an unresponsive server's process is gone after a timeout, and that overlapping imports run one at a time.
- **Archive migration manifest write retried on Windows** -- `write_manifest()` in `migrations/archive_done_folders.py` retries its replace a few times when Windows refuses it with access denied, which happens when a sync client or virus scanner is still holding the manifest written a moment earlier. Seen as three intermittent test failures on December 3 and 4, 2026.
- **Code review corrections** (ADR-017, ADR-018; Gee, Lexi, Grok, December 3, 2026) -- a fit summary that cannot be written at all now stops the run; only an existing summary that is open in Word is kept with a warning. Write Cover Letter stops when the resume in the folder has the same text as the master. A locked summary followed by a failed database update no longer says "The files are current". Retry is not offered for a damaged saved fit result. A run that finishes with a warning shows a warning mark, not a check, on the stage whose file was not replaced.
- **List column headers out of line with their values** -- on the opportunity list the Status header was twice the width of the status cell, so every later value sat under the header to its left (the fit score under a blank area, the discovered date under "Applied"). The headers and rows of the opportunity list and the Application Queue now read one shared set of column widths.

### Added

- **Traceable resume tailoring** (ADR-015) -- a second model call tailors the resume from the master `.docx` and an optional resume pool (`resume_pool_path`, Settings → Resume Pool Folder). Every published line is checked in Python: digit-bearing numbers and capitalized, non-sentence-initial names in bullets against their cited sources, and in the headline, subtitle and summary paragraph against the whole master and pool; each competency term must be one of the owner's terms or appear word for word as a phrase in the master, or its line reverts; a one-word case mismatch or a repeat is dropped (Amendment 4 D1); failures are replaced or dropped. The README states what the checks guarantee and lists their known limits (T1 to T16). Per-role bullet caps and a summary exclusion flag keep old roles from growing (Amendment 1). Output keeps the master's formatting and is published with a review trace, `_review/TRACE_DO-NOT-UPLOAD_Company_Role.md`, as a recoverable pair sharing a `run_id`. Run state `tailored`, `partial` or `master-copy` is reported in the progress message, trace header and document properties. The startup check reports interrupted or mismatched resume/trace pairs.
- **Per-paragraph length capacity** (ADR-015 Amendment 2) -- each editable paragraph may grow to a capacity computed from the master (`RESUME_LINE_MIN_CHARS = 92`, `RESUME_LINE_MAX_CHARS = 111`, calibrated to the owner's template); bullets are checked per group by sorted pairing, and an over-capacity line reverts to master text. Length never deletes a bullet. The summary is capped at the master's bullet count. A line matching a source is published with that source's exact text; capacity and the A3 limit for roles kept out of the summary run in one step per role; final checks before rendering fail closed to `master-copy`; a summary bullet repeating an earlier one is dropped. The prompt sends each paragraph's master length beside its capacity, and the trace lists retuned lines largest growth first with their growth against a baseline.
- **JFA model as a setting** (ADR-016) -- `jfa_model` config key and Settings → JFA Model; default `claude-opus-5-5`. Used by the analysis and tailoring calls and recorded in `fit_analysis.md`. An unavailable model gives a message pointing to the setting, with no silent fallback.

- **Status model v2** (ADR-014) -- ten statuses in three groups by whose move it is: My move (Analyzing, Ready, Offer), Their move (Applied, Pursuing, Interviewing), Done (Passed, Rejected, Ghosted, Closed). New `Ready` status. `STATUS_GROUPS`, `DONE_STATUSES`, `RETIRED_STATUS_MAP` and `STATUS_FILTER_OPTIONS` in `models.py`. At startup, rows still holding a retired status are mapped (New and Capturing to Analyzing, In Review to Applied) and each change is logged.
- **Archive on Done** (ADR-014) -- a change to a Done status, through any write path, renames the opportunity folder to the archive root (`001_ArchiveJobSearch` beside the job search root, or config `archive_root`) and sets `archived = 1` in the same operation, inside `database.update_opportunity()`. A failed move changes nothing. A failed database write moves the folder back; if that also fails, the error names both paths and the consistency check lists the record. Guarded by a lock file at `%LOCALAPPDATA%\PipelinePilot\pipi_fs.lock` (stale after 10 minutes when its process is gone) and a check that refuses any resulting path of 260 characters or more.
- **Save confirmation on Done** -- the desktop detail view asks before saving a change to a Done status. No saves nothing and keeps the window open.
- **Consistency check** (ADR-014) -- at desktop startup and before every rebuild, lists records whose folder location disagrees with `archived`, with one-at-a-time repairs (Archive opp as, Restore folder to job search, Return folder to archive, Reactivate opp as, Decide later), plus a report-only list of `Company_Role` folders with no record.
- **Folder-name reuse** -- a name already used by a record or a folder in either root, compared case-insensitively, gets a `_YYYY-MM` suffix (then `-2`, `-3`) in capture and promote, within the 60-character limit.
- **`migrations/archive_done_folders.py`** -- one-time archive of existing Done folders: dry run by default; `--apply` gated on a backup reporting PASS and VALID FOR CUTOVER; `--resume` and `--undo` from a per-item manifest. Tests in `test_migration.py`.
- **Backup and restore of the archive root** -- `tools/pp_backup_restore.py` v1.5 adds the archive root as category `archive`.
- **Tests** -- `test_status_model.py`, `test_archive.py`, `test_migration.py`; `conftest.py` isolates the lock directory and config in tests.

- **`test_job_url.py`** -- 5 end-to-end tests for ADR-012: fresh-install migration order (010 survives 008's table rebuild), OB thought → import → promote → `opportunities.job_url` and the JD `Job URL:` line, pre-ADR entries without a URL, and a test proving the backup includes WAL-resident rows.
- **Agent-vault credential bridge** (ADR-013) -- `vault.py` retrieves OpenBrain and Anthropic credentials from Dashlane CLI item IDs on each operation, opens a visible authentication window when needed, scrubs inherited credential variables, and writes value-free audit events to per-process log files.
- **Agent-vault Settings controls** -- non-secret account, item-ID, and optional `dcli` path fields plus title-only vault-access tests for both credential items.
- **ADR-013 regression tests** -- state-table, GUID validation, log-safety, retry/window-guard, integration, HTTP-failure, and legacy-reader coverage.
- **GitHub Actions CI** (`.github/workflows/tests.yml`) -- runs the test suite on every push and pull request (Python 3.12).
- **`database.backup_database()`** -- consistent database copy via SQLite's online backup API.
- **PipelinePilot MCP server** (`mcp_server/`) -- local stdio MCP server exposing the SQLite pipeline to Claude Desktop as a thin wrapper over `database.py`, `config.py`, and `ob_bridge.py`. Read tools: `pipi_query_pipeline`, `pipi_get_opportunity`, `pipi_get_dashboard`, `pipi_get_followups_due`, `pipi_search_opportunities`. Write tools: `pipi_update_status`, `pipi_update_followup`, `pipi_log_communication`, `pipi_update_contact`, `pipi_close_opportunity`, `pipi_archive_opportunity`, `pipi_mark_applied`, `pipi_log_still_posted`, `pipi_add_interview`. Import: `pipi_run_ob_import`. SQL statements are traced to stderr (stdout is reserved for JSON-RPC). `PIPI_MCP_DB_PATH` points the server at a disposable test database. Spec: `docs/08_MCP_Server_PRD_v1.6.md`. Setup: `mcp_server/README.md`.
- **`posting_status_log` field** (ADR-009) -- machine-maintained posting lifecycle record on `opportunities`: `STILL POSTED: YYYY-MM-DD | YYYY-MM-DD | ...` plus `NOT POSTED: YYYY-MM-DD` on ghosted closure. Written only by `pipi_log_still_posted` and `pipi_close_opportunity`.
- **Ghosted status** (ADR-009) -- first-class terminal status in `STATUS_VALUES` and `TERMINAL_STATUSES`. Excluded from follow-ups due, like the other terminal statuses.
- **Multi-select status filter** (ADR-011) -- `get_all_opportunities()` and `pipi_query_pipeline` accept a single status or a list. Desktop multi-select widget not yet built.
- **`database.next_monday()`** and **`database.initial_follow_up()`** (ADR-010) -- one function for the Monday snap, one for the first follow-up date. Every caller uses them.
- **`config.get_follow_up_offset_days()`** -- the single accessor for the follow-up offset. Reads `pipelinepilot.config` on every call, so a change saved in Settings takes effect immediately in the desktop app and in a running MCP server, with no restart. Falls back to `DEFAULT_FOLLOW_UP_OFFSET_DAYS` if the key is missing or not a whole number of at least 1.
- **`POST_APPLICATION_STATUSES`** in `models.py` -- the one list that decides when "Mark Applied" is hidden. Replaces two duplicated inline sets in `pipelinepilot.py`.
- **`test_follow_up.py`** -- 13 tests covering the offset accessor (fallbacks, live re-read), Monday snap, and `update_opportunity()` follow-up auto-set.
- **`AGENTS.md`** -- agent induction file: project shape, architecture conventions, and the governance reference for coding agents working in this repo.
- **Quick-Fit Log archive** -- manual archive system for QFL entries. Toggle button ("📦 View Archive" / "📋 View Active") in the filter bar switches between active and archived views. Per-row 📦 button archives individual entries with confirmation dialog. Decision filter works in both views. Archive button only visible in active view.
- **Auto-fill date fields on status dropdown change** -- selecting "Applied" from the status dropdown in Detail view now instantly populates date_applied (today) and follow_up_date (the Monday after today + configured offset, via `database.initial_follow_up()`) on screen, so the user can see and adjust before clicking Save. Only fires when fields are empty; respects manual entries. Existing _save() auto-fill retained as safety net.
- **Parse failure diagnostics** -- every OB import parse failure now carries the rejection reason (missing required fields, invalid `source_channel` / `role_level` / `quick_fit` / `decision`, or `decision=pass` without `primary_pass_reason`), the thought's created date, and a 300-character preview of the raw entry (newlines shown as ⏎). Previously a failure showed only the thought ID and company/role, so diagnosing it meant opening the thought in OpenBrain.
- **"Not QFL" line on the import summary** -- thoughts that mention the `[quick-fit-log]` tags in prose but contain no block (for example, Context Rescue handoffs) are listed separately with created date and first line, and are no longer counted as parse failures.

### Changed

- **The job description is never truncated** (ADR-015 Amendment 3) -- sent whole up to 40,000 characters; a longer JD raises `InputLimitError` and stops the run before the credential is retrieved, any API call or any file write. The master resume limit (20,000) raises the same error. Replaces the 12,000-character JD truncation and its warning line.
- **Model responses** (ADR-016) -- text is read by content block type, so thinking blocks are ignored; the output ceiling is 32,000 tokens; requests are streamed; a `max_tokens` stop is reported as running out of output tokens rather than as invalid JSON.

- **Opportunities status filter** (ADR-014) -- offers the three groups plus individual statuses and opens on Active (My move and Their move). Done and All include archived records.
- **Pursuit Tracker renamed Application Queue** (ADR-014) -- lists Ready, then Analyzing; Pursuing removed. The detail section is renamed Application Checklist.
- **Default status for new records** is Analyzing in all four insert paths (was New or Capturing).
- **`TERMINAL_STATUSES`** no longer includes Offer; **`POST_APPLICATION_STATUSES`** no longer includes In Review.
- **Archived records refuse active statuses** ("Done is final"). A role that comes back is a new opportunity.
- **`pipi_archive_opportunity` and `database.archive_opportunity()`** now archive only a record already in a Done status, and refuse any other status.
- **Dashboard counts by status** include archived rows so Done history stays visible; the total, average fit and follow-ups due still count active rows only (ADR-014 Amendment 1).
- **`rebuild_index()`** skips, with a warning, any folder whose name matches an archived record, and adds the consistency-check findings to its report.
- **`promote_quick_fit()`** signature is now `promote_quick_fit(db_path, qfl_id)`.
- **MCP tool descriptions** list the ten statuses and the archive behavior. MCP errors may name paths under the job search and archive roots, never configuration values or credentials. Spec: `docs/08_MCP_Server_PRD_v1.6.md`.

- **Follow-up dates** (ADR-010) -- every follow-up date is a Monday. Initial follow-up = `next_monday(date_applied + offset)`. Still-posted recheck = `next_monday(today)`, replacing the hardcoded 7 days in `log_still_posted()`.
- **Default follow-up offset** changed from 30 to 14 days (`DEFAULT_FOLLOW_UP_OFFSET_DAYS`, ADR-010). Reverses the 0.4.0 change.
- **`database.update_opportunity()`** -- `follow_up_offset_days` parameter removed. The offset is resolved inside `initial_follow_up()` from live config, so no caller can pass a stale or hardcoded value.
- **`pipi_log_still_posted`** writes to `posting_status_log` instead of `action_items` (ADR-009).
- **`pipi_close_opportunity`** -- `ghosted` boolean removed. Use `status="Ghosted"`, which appends `NOT POSTED: YYYY-MM-DD` to `posting_status_log` (ADR-009). Breaking change for MCP callers that passed `ghosted=true`.
- **Fit analysis prompt caching** -- `fit_analysis_engine.py` marks the system prompt and the resume as cache breakpoints, so back-to-back JFA runs against the same resume reuse the cached prefix (about 90% lower input-token cost from the second run on, 5-minute TTL). No change to output.
- **Settings label** for the follow-up offset now states that dates snap to the next Monday.
- **OB import fetch** -- `fetch_qfl_thoughts()` now filters server-side (`content LIKE '%[/quick-fit-log]%'`) and paginates (500 per page, up to 50 pages, ordered `created_at desc, id desc`). The client-side check for both opening and closing tags is kept as a second guard. Replaces the v0.2.0 approach of fetching the newest 200 thoughts of any type and filtering client-side. Signature change: `limit` replaced by `page_size` and `max_pages`.
- **`run_import()` result** -- adds `non_qfl_skipped: list[str]`. `parse_failures` now holds only QFL blocks that failed validation.
- **_field_option helper** now accepts an optional `on_change` callback, passed through to CTkOptionMenu `command`. Backward compatible (defaults to None).
- **_refresh_qfl** now passes `show_archived` parameter to `get_quick_fit_entries()` based on archive toggle state.
- **QFL metrics** now count active entries only (`archived = 0`) for the header total, decision breakdown pills, and fit breakdown.
- **QFL row text truncation** -- company (24 chars), role (28 chars), and location (20 chars) fields truncate with ellipsis to prevent long entries from pushing action buttons off screen.
- **QFL archive performance** -- archiving a row now destroys the row widget in-place instead of triggering a full page reload. Confirmation dialog removed for faster batch archiving.
- **ob_bridge.py enum sync** -- `VALID_ROLE_LEVELS` now includes `Sr. Manager`; `VALID_SOURCE_CHANNELS` now includes `company-site`. Aligns parser validation with quick-fit skill v1.3.1 and migration 008 CHECK constraints.
- **ob_bridge.py alias normalization** -- `parse_qfl_block` now normalizes known AI-generated enum variants before validation via `PASS_REASON_ALIASES` and `ROLE_LEVEL_ALIASES` maps. Aliases like `domain-mismatch` → `wrong-domain`, `Senior Manager` → `Sr. Manager`, etc. are resolved with info-level logging. Unknown values still fail validation. Root cause: AI agents generating close-but-wrong enum values (e.g. `domain-mismatch` instead of `wrong-domain`) caused silent parse failures on OB import.
- **quick_fit_capture.py enum sync** -- `ROLE_LEVELS` now includes `Sr. Manager`; `SOURCE_CHANNELS` now includes `company-site`. Aligns Streamlit capture form with ob_bridge and migration 008 CHECK constraints.
- **Runtime credential source** (ADR-013) -- the desktop OpenBrain importer, desktop Job Fit Analyst, MCP OpenBrain importer, and Settings test now use the same agent-vault helper and fixed caller vocabulary.
- **OpenBrain failures** -- non-success HTTP responses now raise a safe, visible error instead of being treated as an empty result; response bodies are not logged or displayed.
- **Settings terminology** -- OpenBrain credential labels are provider-neutral and no longer expose the previous key type.

### Removed

- **Retired statuses** New, Capturing and In Review (ADR-014).
- **Desktop Archive button** -- archiving follows a Done status.
- **Row deletion in `promote_quick_fit()`** -- it deleted an opportunity row whose folder was missing from the job search root, which would have deleted archived history. The name-reuse suffix replaces it.

- **Plaintext credential readers** (ADR-013) -- removed all runtime reads of `ob_supabase_key`, `OB_SUPABASE_KEY_KEY`, `anthropic_api_key`, and the `ClaudeAPIkey` file fallback.
- **`migrations/backfill_job_url_from_ob.py`** -- retired after the one-time ADR-012 backfill was applied and verified; recover it from Git history if ever needed.

### Database Migration

- **Migration 010** (idempotent, inline in `migrate_add_quick_fit_log`, runs after 008): adds `job_url TEXT` to `quick_fit_log` (ADR-012).
- **Migration 007** (idempotent, inline in `migrate_add_quick_fit_log`): adds `archived INTEGER NOT NULL DEFAULT 0` column to `quick_fit_log` table.
- **Migration 009** (idempotent, `migrate_add_posting_status_log`): adds `posting_status_log TEXT` to `opportunities`.
- **`migrations/migrate_action_items_to_posting_status_log.py`** (one-time, manual): relocates STILL POSTED trails and GHOSTED markers from `action_items` to `posting_status_log` and status, normalizing dates to ISO 8601. Dry run by default; `--apply` writes after taking a timestamped backup. Records that already have `posting_status_log` data are skipped.
- **Migration 008** (idempotent, inline in `migrate_add_quick_fit_log`): table rebuild adding `Sr. Manager` to `role_level` CHECK constraint and `company-site` to `source_channel` CHECK constraint. Root cause: May 2026 job search scope expansion to include Sr. Manager roles was not reflected in the schema enum, causing 8 OB import parse failures in a single QF batch session.

### Fixed

- **Migration backups could miss recent writes** -- one-time migration scripts backed up with `shutil.copy2`, which copies only the main database file. PipelinePilot runs in WAL mode, so commits not yet checkpointed live in the `-wal` file and were absent from the backup. The remaining action-items migration now uses SQLite's backup API. Found in an external engineering review (Gee, 2026-10-06).
- **Job URL lost between quick-fit and pipeline** (ADR-012) -- the `job_url` line in every `[quick-fit-log]` block was parsed but dropped by `parse_ob_thought()`, `quick_fit_log` had no column for it, and `promote_quick_fit()` never passed it on. It is now carried from OB import through promote into `opportunities.job_url` and the `Job URL:` line of the JD file. `job_url` remains optional at import, so older entries without it still import.
- **Pursuit Tracker now includes Capturing status** -- Pursuit Tracker previously only queried Analyzing and Pursuing statuses, so newly promoted or manually captured opportunities (which enter as Capturing) were invisible. All three pre-application statuses (Capturing, Analyzing, Pursuing) are now included, matching the intended workflow: every opportunity is tracked from first entry through Applied.
- **Follow-up offset ignored by the desktop app** -- five UI paths (Mark Applied from the Pursuit Tracker, Mark Applied from Detail view, status-change auto-fill, and two in Save) computed follow-up dates themselves with a hardcoded 30-day fallback and no Monday snap. Changing the offset in Settings had no reliable effect, and desktop-set dates disagreed with MCP-set dates. All paths now call `database.initial_follow_up()`.
- **Follow-up offset change required MCP server restart** -- the server read the offset from config loaded at startup. It now reads it live through `config.get_follow_up_offset_days()`.
- **`update_opportunity()` could skip the follow-up auto-set** -- it used `setdefault`, which does nothing when the key is present with value `None` (an empty field from Detail view). Now assigns directly.
- **"Mark Applied" shown on Ghosted opportunities** -- the inline status sets predated ADR-009 and omitted Ghosted. Fixed by `POST_APPLICATION_STATUSES`.
- **Follow-ups Due view crash on malformed dates** -- a non-ISO `follow_up_date` no longer breaks the view; the row renders and the bad value is logged. Detail view Save now rejects malformed dates in `date_applied`, `follow_up_date`, `interview_date`, and `last_communication_date` with a format message.
- **`launch.bat`** now starts from its own folder (`%~dp0`) instead of a hardcoded user-profile path, so it survives profile and drive changes.
- **Personal paths and project identifiers removed from docs and code** -- example config values, local folder paths, and the OpenBrain project URL in `CHANGESET_ob_import.md`, `CLAUDE.md`, `docs/08_MCP_Server_PRD_v1.4.md`, and the "OB Not Configured" message are replaced with placeholders.
- **Older QFL entries unreachable by import** -- as OpenBrain grew past 200 thoughts, QFL entries older than the newest 200 thoughts (of any type) fell out of the fetch window and could never be imported. Fixed by the server-side filter and pagination above.
- **OB import summary diagnostics** -- import results now correctly separate duplicates (already imported entries) from parse failures (malformed content). Previously, both were reported as "parse failures" which created misleading error messages when re-importing existing quick-fit entries.

---

## [0.4.0] -- 2026-05-15

### Added

- **Pursuit Tracker view** -- new sidebar nav item showing a filtered view of opportunities in Analyzing or Pursuing status. Displays company/role, fit score, status badge, and three checklist columns (JFA, CL reviewed, resume reviewed) with a per-row Mark Applied button.
- **Follow-ups Due sidebar link** -- persistent nav link under Quick-Fit Log showing live count badge. Enabled and accent-colored when follow-ups are due; disabled and greyed when count is zero. Same query logic as the dashboard card, now always visible.
- **Pursuit Checklist in detail view** -- new section between Fit Analysis and Contact with three checkboxes: JFA completed, Cover letter reviewed, Resume reviewed. Persisted to SQLite.
- **Mark Applied one-click** -- available in both pursuit tracker rows and the detail view. Sets status to Applied, date_applied to today, follow_up_date to today plus configured offset in a single action.
- **Auto-fill date_applied** -- when status changes to Applied and date_applied is empty, auto-fills today's date (both Save and Mark Applied paths).
- **JFA completion auto-flag** -- fit_analysis_engine.py now sets `jfa_completed=1` in the SQLite update on successful analysis, removing the need for manual checkbox entry.
- **Follow-ups due database functions** -- `get_followups_due_count()` and `get_followups_due()` in database.py replace inline SQL in the UI layer.

### Changed

- **Default follow-up offset** changed from 14 to 30 days (`DEFAULT_FOLLOW_UP_OFFSET_DAYS` in models.py). Existing configs retain their saved value; update in Settings to apply.
- **Hardcoded 14-day offset** in `database.update_opportunity()` replaced with `DEFAULT_FOLLOW_UP_OFFSET_DAYS` constant.
- **Follow-ups view** refactored to use `database.get_followups_due()` instead of inline SQL.
- **Detail view navigation** -- opening a detail from the pursuit tracker returns to the pursuit tracker on close (not the opportunities list).
- **Sidebar row count** increased to accommodate two new nav items. Capture button repositioned accordingly.
- **Version** bumped to 0.4.0.

### Database Migration

- **Migration 006** (idempotent, inline in `migrate_add_quick_fit_log`): adds three columns to `opportunities` table: `cl_reviewed INTEGER NOT NULL DEFAULT 0`, `resume_reviewed INTEGER NOT NULL DEFAULT 0`, `jfa_completed INTEGER NOT NULL DEFAULT 0`.

---

## [0.3.0] -- 2026-04-06

### Added

- **Promote to Pipeline** -- QFL entries can be promoted to full pipeline opportunities via an editable PromoteWindow dialog. Company and role fields are editable with live folder name preview, duplicate warning, and pre-populated JD text from the captured opportunity artifact.
- **Sort dropdown** -- opportunity list now has a Sort selector with "Newest First" (default) and "Company Name" options. Options defined in `database.SORT_OPTIONS` dict; UI auto-populates from it. `COLLATE NOCASE` on company name sort.
- **PromoteWindow dialog** -- CTkToplevel with editable company/role fields, live folder preview, duplicate folder warning, source channel mapping, and location parser.
- **Migration 003** -- adds `promoted_folder_name` column to `quick_fit_log`.
- **Migration 004** -- drops `trg_auto_promote` trigger permanently.

### Fixed

- **Trigger bug** -- `trg_auto_promote` from migration 001 was automatically setting `promoted_to_pipeline=1` on any QFL entry with `decision=pursue` at insert time, causing the Promote button to disappear before the user clicked it. Trigger dropped permanently. Truth check changed from `promoted_to_pipeline == 1` to `promoted_folder_name IS NOT NULL`.
- **False positive reset** -- entries with `promoted_to_pipeline=1` but no `promoted_folder_name` are reset to 0 on migration.
- **Orphan detection** -- `promote_quick_fit()` handles folder-without-DB and DB-without-folder orphan states gracefully.

### Changed

- **Version** bumped to 0.3.0.
- **Promotion truth check** -- `promoted_folder_name IS NOT NULL` is the canonical test for whether a QFL entry has been promoted (not the `promoted_to_pipeline` flag).

---

## [0.2.0] -- 2026-04-06

### Added

- **Quick-Fit Log table** -- new `quick_fit_log` SQLite table for rapid JD triage, with schema-enforced enums, CHECK constraints, and auto-promotion triggers. Schema per canonical specification (OB 8c17b063). Migration: `migrations/001_create_quick_fit_log.sql`.
- **OpenBrain import** (`ob_bridge.py`) -- fetches structured `[quick-fit-log]` entries from Supabase-backed OpenBrain, parses the block format, validates against schema enums, and imports into SQLite with idempotent dedup via `ob_thought_id` unique column. Migration: `migrations/002_add_ob_thought_id.sql`.
- **Quick-Fit Log viewer** -- new "Quick-Fit Log" screen in the desktop app with color-coded fit score and decision badges, decision filter dropdown, and summary metrics bar.
- **Import from OB button** -- new "Import from OB" sidebar action with progress indicator and import results screen showing fetched/parsed/imported/skipped counts.
- **OpenBrain configuration** -- Supabase URL and service role key fields added to Settings screen, persisted in `pipelinepilot.config`.
- **Quick-fit reporting queries** (`queries/quick_fit_queries.sql`) -- 14 pre-built analytical queries for source channel quality, pass reason distribution, pursue-to-pipeline conversion, geographic mismatch rates, company watch list candidates, and weekly activity summaries. Designed to activate after ~50 entries.
- **Streamlit capture form** (`quick_fit_capture.py`) -- standalone web form for manual quick-fit entry with real-time sidebar log. Alternative to AI-based capture for direct data entry.
- **Unit tests** (`test_ob_bridge.py`) -- 16 tests covering block parsing, enum validation, field extraction, timestamp normalization, and edge cases. All passing.

### Changed

- **Version** bumped to 0.2.0.
- **`database.py`** -- `initialize_database()` now runs interviews table migration and quick-fit-log migrations (001 + 002) idempotently on startup.
- **`config.py`** -- added `ob_supabase_url` and `ob_supabase_key` to config defaults.
- **`models.py`** -- added `OB_SUPABASE_URL_KEY` and `OB_SUPABASE_KEY_KEY` constants.
- **`requirements.txt`** -- added `requests>=2.31.0` for Supabase REST API access.
- **`pipelinepilot.py`** -- added `ob_bridge` import, Quick-Fit Log nav item, Import from OB nav item, OB config fields in Settings, and associated view/handler methods.
- **README.md** -- updated with Quick-Fit Log and OpenBrain integration documentation, corrected status to v0.2.0.
- **Stack description** -- added `requests` to architecture overview.

### Architecture Decisions

- **AI as capture interface** -- quick-fit triage happens conversationally through AI agents (Claude, ChatGPT). The AI produces schema-compliant structured blocks written to OpenBrain. PipelinePilot imports from OB. No manual form entry required for the primary workflow.
- **Client-side filtering** -- OB import fetches recent thoughts via Supabase REST API and filters client-side for `[quick-fit-log]` content markers, avoiding dependency on OB's internal metadata schema.
- **Dedup via `ob_thought_id`** -- each OpenBrain thought is imported at most once, tracked by unique UUID column with index. Repeated imports are safe and idempotent.

---

## [0.1.0] -- 2026-03-08

### Added

- Initial release: CustomTkinter desktop application with dashboard, opportunity list, detail view, settings, and capture dialog.
- SQLite database layer with filesystem-first architecture.
- Fit analysis engine integration with Anthropic Claude API.
- Interviews table and migration.
- Rebuild index from filesystem.
- Full documentation set (7 documents, pre-implementation).
