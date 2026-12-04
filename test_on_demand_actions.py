"""ADR-017: on-demand resume and cover letter; interview guide removed.
Fake clients and stubs, no network."""
import inspect
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from docx import Document

import fit_analysis_engine as fae
from test_resume_sources import make_master

GOOD = {
    "fit_score": 0.72,
    "role_summary": "Runs infrastructure.",
    "score_justification": "Strong on budgets.",
    "advocate_case": "Led the datacenter exit across many teams. Cut cloud cost by 40%.",
    "auditor_case": "Light on Kubernetes.",
    "alignment": [{"area": "Cloud", "detail": "Ran the migration."}],
    "gaps": [{"area": "K8s", "severity": "minor", "detail": "Team-level only."}],
    "next_steps": ["Apply"],
}
LETTER = {"cover_letter": "Dear team,\nI ran the migration.\nSincerely,", "candidate_contact": {}}
JD = "We want someone to run platforms and budgets. " * 10


class Env:
    """One opportunity folder with a JD and a master resume, plus the stubs every
    action needs. `calls` records vault, database and model activity in order."""

    def __init__(self, tmp_path, monkeypatch, status="Analyzing"):
        pytest.importorskip("anthropic")
        self.tmp, self.mp = tmp_path, monkeypatch
        self.folder = tmp_path / "Acme_Director"
        self.folder.mkdir()
        (self.folder / "JD_Acme_Director.txt").write_text(JD, encoding="utf-8")
        self.resume = tmp_path / "resume.md"
        self.resume.write_text("Master resume text. " * 20, encoding="utf-8")
        make_master(tmp_path / "resume.docx")   # the .docx the letter is compared with
        self.calls, self.updates = [], []
        monkeypatch.setattr(fae.vault, "get_secret",
                            lambda *a, **k: self.calls.append("vault") or "key")
        monkeypatch.setattr(fae.database, "get_opportunity",
                            lambda db, name: {"company_name": "Acme", "role_title": "Director",
                                              "job_url": None, "status": status})
        monkeypatch.setattr(fae.database, "update_opportunity",
                            lambda db, name, updates: self.updates.append(updates))
        # Any model call a test does not stub is a failure.
        for name in ("_call_api", "tailor_resume", "_call_cover_letter_api"):
            monkeypatch.setattr(fae, name, self._forbidden(name))

    def _forbidden(self, name):
        def stub(*a, **k):
            self.calls.append(name)
            raise AssertionError(f"{name} must not be called")
        return stub

    def answer(self, name, value):
        def stub(*a, **k):
            self.calls.append(name)
            if isinstance(value, Exception):
                raise value
            return json.loads(json.dumps(value))
        self.mp.setattr(fae, name, stub)

    def saved(self, result=GOOD):
        (self.folder / fae.TRACE_DIR).mkdir(exist_ok=True)
        return fae.write_fit_result(self.folder, result, model="claude-test-1")

    def run(self, action, **kwargs):
        errors, results = [], []
        args = [self.tmp / "x.db", str(self.tmp), "Acme_Director", str(self.resume)]
        if action is fae.run_fit_analysis:
            args.append(0.65)
        t = action(*args, on_success=lambda r, f: results.append((r, f)),
                   on_error=errors.append, model="claude-test-1", **kwargs)
        t.join(10)
        return errors, results

    def names(self):
        return sorted(str(p.relative_to(self.folder)).replace("\\", "/")
                      for p in self.folder.rglob("*") if p.is_file())

    def snapshot(self):
        return {n: (self.folder / n).read_bytes() for n in self.names()}


@pytest.fixture
def env(tmp_path, monkeypatch):
    return Env(tmp_path, monkeypatch)


def folder_resume(env, text="Ran the migration for 7,500 properties.", owner="pat"):
    path = env.folder / fae.upload_file_name("resume", "Acme", owner)
    doc = Document()
    doc.add_paragraph(text)
    doc.save(str(path))
    return path


# ── Decision 1: the fit run ──

def test_fit_prompt_asks_for_the_fit_analysis_only():
    for gone in ("cover_letter", "candidate_contact", "interview_guide", "resume_highlights",
                 "Cover letter", "Interview guide", "HARD VOICE BANS"):
        assert gone not in fae.SYSTEM_PROMPT
    for kept in ("role_summary", "fit_score", "score_justification", "alignment", "gaps",
                 "advocate_case", "auditor_case", "next_steps"):
        assert f'"{kept}"' in fae.SYSTEM_PROMPT


def test_fit_run_makes_one_call_and_writes_only_the_fit_files(env):
    env.answer("_call_api", GOOD)
    assert not (env.folder / fae.TRACE_DIR).exists()
    errors, results = env.run(fae.run_fit_analysis)
    assert errors == [] and len(results) == 1
    assert env.calls == ["vault", "_call_api"]            # one model call, no tailoring, no letter
    assert env.names() == ["FitAnalysis_Acme.docx", "JD_Acme_Director.txt",
                           "_review/fit_result.json", "fit_analysis.md"]
    result, files = results[0]
    assert sorted(f.name for f in files) == ["FitAnalysis_Acme.docx", "fit_analysis.md",
                                             "fit_result.json"]
    assert result["warnings"] == []
    saved = json.loads((env.folder / "_review" / "fit_result.json").read_text(encoding="utf-8"))
    assert saved["alignment"] == GOOD["alignment"] and saved["gaps"] == GOOD["gaps"]
    assert saved["advocate_case"] == GOOD["advocate_case"]
    assert saved["model"] == "claude-test-1" and saved["generated_date"]
    assert len(env.updates) == 1 and env.updates[0]["jfa_completed"] == 1
    assert env.updates[0]["fit_score"] == GOOD["fit_score"]
    md = (env.folder / "fit_analysis.md").read_text(encoding="utf-8")
    assert "Review any tailored resume or cover letter generated later" in md
    assert "verify the contact header" not in md


def test_fit_run_keeps_the_existing_status_rule(tmp_path, monkeypatch):
    for status, moved in (("New", True), ("Applied", False)):
        sub = tmp_path / status
        sub.mkdir()
        env = Env(sub, monkeypatch, status=status)
        env.answer("_call_api", GOOD)
        assert env.run(fae.run_fit_analysis)[0] == []
        assert (env.updates[0].get("status") == "Analyzing") is moved


@pytest.mark.parametrize("damage, named", [
    (lambda r: r.pop("advocate_case"), "advocate_case is missing"),
    (lambda r: r.pop("fit_score"), "fit_score is missing"),
    (lambda r: r.update(gaps="none"), "gaps is not a list"),
    (lambda r: r.update(alignment=None), "alignment is not a list"),
    (lambda r: r.update(fit_score="high"), "fit_score is not a number"),
    (lambda r: r.update(role_summary=3), "role_summary is not text"),
])
def test_malformed_rerun_leaves_the_earlier_result_files_and_database(env, damage, named):
    """Gee and Lexi, confirmation of revision 2: a response that parses but lacks a
    field must not replace a usable saved result or reach SQLite."""
    env.answer("_call_api", GOOD)
    assert env.run(fae.run_fit_analysis)[0] == []
    before, env.updates[:] = env.snapshot(), []
    bad = json.loads(json.dumps(GOOD))
    damage(bad)
    env.answer("_call_api", bad)
    errors, results = env.run(fae.run_fit_analysis)
    assert results == [] and len(errors) == 1
    assert named in errors[0] and "Nothing was written" in errors[0]
    assert env.snapshot() == before and env.updates == []


def test_missing_score_is_reported_not_defaulted():
    """The call used to default a missing fit_score to 0.5, which would have hidden
    a damaged response from the check."""
    reply = {k: v for k, v in GOOD.items() if k != "fit_score"}
    result = fae._call_api(_Client(json.dumps(reply)), "jd", "resume", "Acme", "Director",
                           model="claude-test-1")
    assert "fit_score" not in result
    with pytest.raises(RuntimeError, match="fit_score is missing"):
        fae.require_fit_fields(result)
    snapped = fae._call_api(_Client(json.dumps(GOOD)), "jd", "resume", "Acme", "Director",
                            model="claude-test-1")
    assert snapped["fit_score"] == 0.7
    fae.require_fit_fields(snapped)


def test_empty_lists_are_a_valid_fit_result(env):
    env.answer("_call_api", {**GOOD, "alignment": [], "gaps": []})
    errors, results = env.run(fae.run_fit_analysis)
    assert errors == [] and len(results) == 1


def test_result_that_cannot_be_rendered_fails_before_any_write(env):
    """An alignment item without its keys passes the type check; rendering happens
    in memory first, so nothing is replaced."""
    env.answer("_call_api", {**GOOD, "alignment": [{"topic": "Cloud"}]})
    errors, results = env.run(fae.run_fit_analysis)
    assert results == [] and len(errors) == 1
    assert env.names() == ["JD_Acme_Director.txt"] and env.updates == []


def _fail_replace(env, target_name, error):
    real = fae._replace

    def replace(src, dst):
        if Path(dst).name == target_name:
            raise error
        real(src, dst)
    env.mp.setattr(fae, "_replace", replace)


def test_failed_first_write_replaces_nothing(env):
    env.saved()
    before = env.snapshot()
    env.answer("_call_api", GOOD)
    _fail_replace(env, "fit_result.json", OSError("disk full"))
    errors, results = env.run(fae.run_fit_analysis)
    assert results == [] and "Nothing was replaced" in errors[0]
    assert "_review/fit_result.json" in errors[0]
    assert env.snapshot() == before and env.updates == []


def test_failed_staged_write_names_current_and_stale_outputs(env):
    env.answer("_call_api", GOOD)
    _fail_replace(env, "fit_analysis.md", OSError("disk full"))
    errors, results = env.run(fae.run_fit_analysis)
    assert results == [] and len(errors) == 1 and env.updates == []
    msg = errors[0]
    assert "saving fit_analysis.md failed" in msg
    assert "Current, from this run: _review/fit_result.json." in msg
    assert ("Not updated, still from an earlier run if one exists: fit_analysis.md, "
            "FitAnalysis_Acme.docx, the score recorded in the database.") in msg
    assert not [n for n in env.names() if n.endswith(".new")]


def test_hard_failure_saving_the_summary_stops_the_run(env):
    env.answer("_call_api", GOOD)
    _fail_replace(env, "FitAnalysis_Acme.docx", OSError("disk full"))
    errors, results = env.run(fae.run_fit_analysis)
    assert results == [] and env.updates == []
    assert "saving FitAnalysis_Acme.docx failed" in errors[0]
    assert "Current, from this run: _review/fit_result.json, fit_analysis.md." in errors[0]


def test_summary_open_in_word_is_kept_and_the_run_completes(env):
    old = env.folder / "FitAnalysis_Acme.docx"
    old.write_bytes(b"previous summary")
    env.answer("_call_api", GOOD)
    _fail_replace(env, "FitAnalysis_Acme.docx", PermissionError(13, "Permission denied"))
    errors, results = env.run(fae.run_fit_analysis)
    assert errors == [] and len(results) == 1
    result, files = results[0]
    assert result["warnings"][0].startswith("Fit summary: FitAnalysis_Acme.docx not replaced")
    assert old.read_bytes() == b"previous summary" and old not in files
    assert len(env.updates) == 1


def test_first_summary_that_cannot_be_staged_stops_the_run(env):
    """Code review, December 3, 2026 (Gee): a PermissionError while writing the
    new summary is not a file open in Word. With no earlier summary the run must
    stop, not record a score for a summary that does not exist."""
    env.answer("_call_api", GOOD)
    def refuse(self, path, *a, **k):
        raise PermissionError(13, "Permission denied")
    env.mp.setattr(type(fae.build_fit_summary(GOOD, "Acme", "Director", "")), "save", refuse)
    errors, results = env.run(fae.run_fit_analysis)
    assert results == [] and env.updates == [] and len(errors) == 1
    assert "saving FitAnalysis_Acme.docx failed" in errors[0]
    assert "FitAnalysis_Acme.docx" not in env.names()
    assert "FitAnalysis_Acme.docx.new" not in env.names()


def test_refused_staging_write_stops_the_run_even_with_an_earlier_summary(env):
    old = env.folder / "FitAnalysis_Acme.docx"
    old.write_bytes(b"previous summary")
    env.answer("_call_api", GOOD)

    def refuse(self, path, *a, **k):
        raise PermissionError(13, "Permission denied")
    env.mp.setattr(type(fae.build_fit_summary(GOOD, "Acme", "Director", "")), "save", refuse)
    errors, results = env.run(fae.run_fit_analysis)
    assert results == [] and env.updates == [] and len(errors) == 1
    assert old.read_bytes() == b"previous summary"


def test_first_summary_whose_replace_is_refused_stops_the_run(env):
    env.answer("_call_api", GOOD)
    _fail_replace(env, "FitAnalysis_Acme.docx", PermissionError(13, "Permission denied"))
    errors, results = env.run(fae.run_fit_analysis)
    assert results == [] and env.updates == [] and len(errors) == 1
    assert "FitAnalysis_Acme.docx" not in env.names()


def test_locked_summary_then_failed_database_update_does_not_say_files_are_current(env):
    """Code review, December 3, 2026 (Lexi NB-3, Gee)."""
    old = env.folder / "FitAnalysis_Acme.docx"
    old.write_bytes(b"previous summary")
    env.answer("_call_api", GOOD)
    _fail_replace(env, "FitAnalysis_Acme.docx", PermissionError(13, "Permission denied"))

    def boom(db, name, updates):
        raise RuntimeError("database is locked")
    env.mp.setattr(fae.database, "update_opportunity", boom)
    errors, results = env.run(fae.run_fit_analysis)
    assert results == [] and len(errors) == 1
    assert "The files are current" not in errors[0]
    assert "the fit summary was not replaced" in errors[0]
    assert "Fit summary: FitAnalysis_Acme.docx not replaced" in errors[0]


def test_failed_database_update_says_files_are_current(env):
    env.answer("_call_api", GOOD)

    def boom(db, name, updates):
        raise RuntimeError("database is locked")
    env.mp.setattr(fae.database, "update_opportunity", boom)
    errors, results = env.run(fae.run_fit_analysis)
    assert results == [] and len(errors) == 1
    msg = errors[0]
    assert "saving the score recorded in the database failed" in msg and "database is locked" in msg
    assert ("The files are current; the score recorded in the database is still from the "
            "earlier run. Run Fit Analysis again.") in msg
    assert "_review/fit_result.json" in env.names() and "fit_analysis.md" in env.names()


# ── Decision 2: the saved result ──

def _write_saved(env, text):
    (env.folder / fae.TRACE_DIR).mkdir(exist_ok=True)
    (env.folder / fae.TRACE_DIR / fae.FIT_RESULT_NAME).write_text(text, encoding="utf-8")


BAD_SAVED = [
    ("not json at all", "damaged or incomplete"),
    ("[]", "damaged or incomplete"),
    ("{}", "damaged or incomplete"),
    (json.dumps({**GOOD, "gaps": "none"}), "damaged or incomplete"),
    (json.dumps({k: v for k, v in GOOD.items() if k != "alignment"}), "damaged or incomplete"),
]


@pytest.mark.parametrize("action", [fae.run_resume_tailoring, fae.run_cover_letter])
def test_no_saved_result_stops_before_the_vault(env, action):
    before = env.snapshot()
    errors, results = env.run(action)
    assert errors == [fae.NO_FIT_RESULT] and results == []
    assert env.calls == [] and env.snapshot() == before


@pytest.mark.parametrize("action", [fae.run_resume_tailoring, fae.run_cover_letter])
@pytest.mark.parametrize("text, phrase", BAD_SAVED)
def test_damaged_saved_result_stops_before_the_vault(env, action, text, phrase):
    _write_saved(env, text)
    before = env.snapshot()
    errors, results = env.run(action)
    assert results == [] and len(errors) == 1
    assert phrase in errors[0] and "Run Fit Analysis again" in errors[0]
    assert env.calls == [] and env.snapshot() == before


def test_each_reader_checks_only_the_fields_it_uses(env):
    """No advocate_case: the tailoring reader accepts it, the letter reader does not."""
    _write_saved(env, json.dumps({"alignment": [], "gaps": [], "something_else": 1}))
    assert fae.load_fit_result(env.folder, fae.TAILORING_FIELDS)["something_else"] == 1
    with pytest.raises(RuntimeError, match="advocate_case is missing"):
        fae.load_fit_result(env.folder, fae.COVER_LETTER_FIELDS)


# ── Decision 3: Tailor Resume ──

def test_tailoring_gets_the_saved_alignment_and_gaps(env):
    env.saved()
    seen = {}

    def tailored(result, company, role, folder_path, resume_path, **k):
        seen.update(result=result, company=company, role=role, **k)
        return {"resume": env.folder / "pat_resume_Acme.docx", "trace": None, "state": "tailored",
                "retuned": 0, "outcome": "published", "warning": False, "message": "tailored; published"}
    env.mp.setattr(fae, "generate_tailored_resume", tailored)
    errors, results = env.run(fae.run_resume_tailoring, file_owner="pat", resume_pool_path="pool")
    assert errors == [] and env.calls == ["vault"]
    assert seen["result"]["alignment"] == GOOD["alignment"] and seen["result"]["gaps"] == GOOD["gaps"]
    assert seen["jd_text"] == JD and seen["file_owner"] == "pat" and seen["resume_pool_path"] == "pool"
    assert seen["model"] == "claude-test-1"
    result, files = results[0]
    assert result["message"] == "Resume: tailored; published" and result["warnings"] == []
    assert [f.name for f in files] == ["pat_resume_Acme.docx"]
    assert env.updates == []                               # the tailoring action records nothing


@pytest.mark.parametrize("break_input, phrase", [
    (lambda e: (e.folder / "JD_Acme_Director.txt").write_text("short", encoding="utf-8"),
     "Job description appears empty"),
    (lambda e: e.resume.unlink(), "Resume not found"),
    (lambda e: e.resume.write_text("r" * (fae.RESUME_MAX_CHARS + 1), encoding="utf-8"),
     "Master resume is"),
    (lambda e: (e.folder / "JD_Acme_Director.txt").write_text("j" * (fae.JD_MAX_CHARS + 1),
                                                              encoding="utf-8"),
     "40,001 characters; the limit is 40,000"),
])
def test_tailoring_keeps_the_checks_that_run_before_the_vault(env, break_input, phrase):
    """Gee 3, Lexi 2: these guards lived only in the full-run wrapper."""
    env.saved()
    break_input(env)
    errors, results = env.run(fae.run_resume_tailoring)
    assert results == [] and len(errors) == 1 and phrase in errors[0]
    assert env.calls == []


class _NotFoundClient:
    def __init__(self, error):
        self.messages = NS(stream=self._stream)
        self.error = error

    def _stream(self, **kwargs):
        raise self.error


def test_tailoring_model_not_found_reports_the_master_copy_outcome(env, api_error):
    """ADR-016 Decision 4 through the new entry point: generate_tailored_resume()
    is used unchanged and its outcome is what the action reports."""
    make_master(env.tmp / "resume.docx")
    env.saved()
    env.mp.undo()                    # the real tailor_resume, with a client that raises
    env.mp.setattr(fae.vault, "get_secret", lambda *a, **k: "key")
    env.mp.setattr(fae.database, "get_opportunity",
                   lambda db, name: {"company_name": "Acme", "role_title": "Director",
                                     "job_url": None, "status": "Analyzing"})
    env.mp.setattr(fae, "_client",
                   lambda: _NotFoundClient(api_error("NotFoundError", 404, "model: claude-test-1")))
    errors, results = env.run(fae.run_resume_tailoring, file_owner="pat")
    assert errors == [] and len(results) == 1
    result, files = results[0]
    assert result["state"] == "master-copy" and result["outcome"] == "published"
    assert "Settings → JFA Model" in result["message"]
    assert "pat_resume_Acme.docx" in [f.name for f in files]


# ── Decision 4: Write Cover Letter ──

def test_letter_is_written_from_the_resume_in_the_folder(env):
    env.saved()
    folder_resume(env, "Ran the migration for 7,500 properties.")
    seen = {}

    def letter(client, jd_text, resume_text, company, role, saved, **k):
        seen.update(jd=jd_text, resume=resume_text, saved=saved)
        return json.loads(json.dumps(LETTER))
    env.mp.setattr(fae, "_call_cover_letter_api", letter)
    errors, results = env.run(fae.run_cover_letter, file_owner="pat")
    assert errors == [] and env.calls == ["vault"]
    assert seen["resume"] == "Ran the migration for 7,500 properties." and seen["jd"] == JD
    assert seen["saved"]["advocate_case"] == GOOD["advocate_case"]
    result, files = results[0]
    assert result["message"] == "Cover letter written from pat_resume_Acme.docx."
    assert [f.name for f in files] == ["pat_coverletter_Acme.docx"]
    assert "I ran the migration." in "\n".join(p.text for p in Document(str(files[0])).paragraphs)


def test_letter_stops_when_no_folder_resume_exists(env):
    """ADR-017 Amendment 1: Write Cover Letter needs a tailored resume in the folder."""
    env.saved()
    before = sorted(f.name for f in env.folder.rglob("*"))
    errors, results = env.run(fae.run_cover_letter, file_owner="pat")
    assert results == [] and env.calls == []
    assert errors == [fae.NO_TAILORED_RESUME.format(name="pat_resume_Acme.docx")]
    assert errors[0].startswith("Run Tailor Resume first.")
    assert sorted(f.name for f in env.folder.rglob("*")) == before


def test_letter_reports_the_missing_fit_result_before_the_missing_resume(env):
    errors, results = env.run(fae.run_cover_letter, file_owner="pat")
    assert errors == [fae.NO_FIT_RESULT] and results == [] and env.calls == []


def test_needs_another_action_covers_every_stop_a_retry_cannot_fix():
    """Code review, December 3, 2026 (Lexi NB-4): a damaged saved result also
    needs Fit Analysis, so it must not offer Retry either."""
    assert fae.needs_another_action(fae.NO_FIT_RESULT)
    assert fae.needs_another_action(fae.NO_TAILORED_RESUME.format(name="x.docx"))
    assert fae.needs_another_action(fae.MASTER_COPY_RESUME.format(name="x.docx"))
    assert fae.needs_another_action(f"{fae.BAD_FIT_RESULT}\n\n(fit_result.json: missing: gaps)")
    assert not fae.needs_another_action("x.docx is in this folder but could not be read")
    assert not fae.needs_another_action("APIConnectionError: connection reset")


def test_tailoring_that_fell_back_to_the_master_then_stops_the_letter(env, api_error):
    """Code review, December 3, 2026 (Gee): a failed tailoring run publishes the
    master unchanged under the upload name. The next letter run must not accept
    that file as a tailored resume."""
    make_master(env.tmp / "resume.docx")
    env.saved()
    env.mp.undo()
    vault_reads = []
    env.mp.setattr(fae.vault, "get_secret", lambda *a, **k: vault_reads.append(1) or "key")
    env.mp.setattr(fae.database, "get_opportunity",
                   lambda db, name: {"company_name": "Acme", "role_title": "Director",
                                     "job_url": None, "status": "Analyzing"})
    env.mp.setattr(fae, "_client",
                   lambda: _NotFoundClient(api_error("NotFoundError", 404, "model: claude-test-1")))
    errors, results = env.run(fae.run_resume_tailoring, file_owner="pat")
    assert errors == [] and results[0][0]["state"] == "master-copy"
    assert (env.folder / "pat_resume_Acme.docx").is_file()

    letter_calls = []
    env.mp.setattr(fae, "_call_cover_letter_api", lambda *a, **k: letter_calls.append(1))
    del vault_reads[:]
    before = env.snapshot()
    errors, results = env.run(fae.run_cover_letter, file_owner="pat")
    assert results == [] and vault_reads == [] and letter_calls == []
    assert errors == [fae.MASTER_COPY_RESUME.format(name="pat_resume_Acme.docx")]
    assert env.snapshot() == before

    # The owner then customizes that copy by hand: it is no longer the master.
    resume = env.folder / "pat_resume_Acme.docx"
    doc = Document(str(resume))
    doc.add_paragraph("Added by hand: led the Acme-relevant vendor consolidation.")
    doc.save(str(resume))
    env.mp.setattr(fae, "_call_cover_letter_api",
                   lambda *a, **k: json.loads(json.dumps(LETTER)))
    errors, results = env.run(fae.run_cover_letter, file_owner="pat")
    assert errors == [] and len(results) == 1


def test_a_hand_copy_of_the_master_under_the_upload_name_stops_the_letter(env):
    make_master(env.tmp / "resume.docx")
    env.saved()
    (env.folder / "pat_resume_Acme.docx").write_bytes((env.tmp / "resume.docx").read_bytes())
    errors, results = env.run(fae.run_cover_letter, file_owner="pat")
    assert results == [] and env.calls == []
    assert errors == [fae.MASTER_COPY_RESUME.format(name="pat_resume_Acme.docx")]


def test_letter_stops_when_the_master_cannot_be_read_for_comparison(env):
    """Confirmation round, December 4, 2026 (Gee item 3): with no master to
    compare against, nothing shows the folder resume is not the master, so the
    action stops. It does not fall back to what a trace says."""
    env.saved()
    folder_resume(env)
    (env.folder / fae.TRACE_DIR / "TRACE_DO-NOT-UPLOAD-pat_resume_Acme.md").write_text(
        "# Resume trace: Acme | Director\n\n**run_id:** `r1`\n**state:** tailored\n", encoding="utf-8")
    (env.tmp / "resume.docx").unlink()
    before = env.snapshot()
    errors, results = env.run(fae.run_cover_letter, file_owner="pat")
    assert results == [] and env.calls == [] and len(errors) == 1
    assert errors[0].startswith("pat_resume_Acme.docx could not be checked against the master resume")
    assert "Settings → Resume Path" in errors[0]
    assert not fae.needs_another_action(errors[0])      # fixing the setting, then Retry, works
    assert env.snapshot() == before


def test_a_stale_master_copy_trace_does_not_refuse_an_edited_resume(env):
    """The text decides, not the trace: a resume the owner edited after a
    failed tailoring run still has a trace that says master-copy."""
    env.saved()
    folder_resume(env, "Edited by hand after the failed run.")
    (env.folder / fae.TRACE_DIR / "TRACE_DO-NOT-UPLOAD-pat_resume_Acme.md").write_text(
        "# Resume trace: Acme | Director\n\n**run_id:** `r1`\n**state:** master-copy\n", encoding="utf-8")
    env.answer("_call_cover_letter_api", LETTER)
    errors, results = env.run(fae.run_cover_letter, file_owner="pat")
    assert errors == [] and len(results) == 1


def test_letter_accepts_a_folder_resume_that_has_no_trace(env):
    """A resume placed in the folder by hand under the upload name (Amendment 1)."""
    env.saved()
    folder_resume(env)
    env.answer("_call_cover_letter_api", LETTER)
    errors, results = env.run(fae.run_cover_letter, file_owner="pat")
    assert errors == [] and len(results) == 1


@pytest.mark.parametrize("content", [b"not a word file", None])
def test_unreadable_folder_resume_stops_and_names_the_file(env, content):
    """Gee 4, Lexi 3: no silent fallback to the master."""
    env.saved()
    path = env.folder / "pat_resume_Acme.docx"
    if content is None:
        Document().save(str(path))                         # opens, but holds no text
    else:
        path.write_bytes(content)
    errors, results = env.run(fae.run_cover_letter, file_owner="pat")
    assert results == [] and len(errors) == 1
    assert errors[0].startswith("pat_resume_Acme.docx is in this folder but")
    assert "The master resume was not used in its place" in errors[0]
    assert env.calls == []


def test_over_cap_folder_resume_names_that_file(env):
    env.saved()
    folder_resume(env, "r" * (fae.RESUME_MAX_CHARS + 1))
    errors, results = env.run(fae.run_cover_letter, file_owner="pat")
    assert results == [] and env.calls == []
    assert errors[0].startswith("pat_resume_Acme.docx is 20,001 characters; the limit is 20,000")
    assert "Master resume" not in errors[0] and "never truncated" in errors[0]


def test_master_cap_message_is_unchanged():
    with pytest.raises(fae.InputLimitError, match="^Master resume is 20,001 characters"):
        fae._apply_input_caps("jd", "r" * (fae.RESUME_MAX_CHARS + 1))


class _Client:
    """A fake client whose stream() works as a context manager."""

    def __init__(self, reply):
        self.reply, self.calls = reply, []
        self.messages = self

    def stream(self, **kwargs):
        self.calls.append(kwargs)
        message = NS(content=[NS(type="text", text=self.reply)], stop_reason="end_turn")

        class _S:
            def __enter__(s):
                return s

            def __exit__(s, *exc):
                return False

            def get_final_message(s):
                return message
        return _S()


def test_letter_request_makes_the_resume_the_only_source_for_claims():
    """Gee 4, Lexi 3: an achievement the owner removed in Word is still in the saved
    advocate_case. The request carries the precedence rule, the resume as edited,
    and the saved notes labelled as emphasis only."""
    removed = "Cut cloud cost by 40%."
    resume_text = "Ran the migration for 7,500 properties."
    assert removed in GOOD["advocate_case"] and removed not in resume_text
    client = _Client(json.dumps(LETTER))
    out = fae._call_cover_letter_api(client, JD, resume_text, "Acme", "Director", GOOD,
                                     personal_context="Voice: direct.", model="claude-test-1")
    kw = client.calls[0]
    system = kw["system"][0]["text"]
    assert fae.COVER_LETTER_SOURCE_RULE in system
    assert "is the only source for the candidate's experience" in system
    assert "does not add accomplishments the resume lacks" in system
    assert system.index("SOURCE RULE") < system.index("HARD VOICE BANS") < system.index("PERSONAL CONTEXT")
    user = kw["messages"][-1]["content"]
    assert kw["messages"][-1]["role"] == "user" and len(kw["messages"]) == 1
    assert f"RESUME:\n{resume_text}\n" in user
    notes = user[user.index("FIT ANALYSIS NOTES"):user.index("JOB DESCRIPTION:")]
    assert "emphasis only" in notes and removed in notes
    assert removed not in user[:user.index("FIT ANALYSIS NOTES")]
    assert user.index("ROLE: Director") < user.index("RESUME:") < user.index("JOB DESCRIPTION:")
    assert kw["model"] == "claude-test-1" and kw["max_tokens"] == fae.MAX_TOKENS
    assert out["cover_letter"].startswith("Dear team")


def test_cover_letter_text_moved_from_the_fit_prompt_unchanged():
    for moved in (
        "Cover letter: Write a full, specific, professional cover letter (3-4 paragraphs). No placeholders.",
        "HARD VOICE BANS — these are enforcement rules, not style suggestions.",
        "5. No em dashes anywhere in the cover letter. Use commas, colons, or new sentences.",
        "CRITICAL — Job title accuracy:",
        "Self-check before returning JSON: Scan the generated cover_letter field for violations of bans 1-5 above.",
        "Candidate contact: If the PERSONAL CONTEXT section below contains contact details",
    ):
        assert moved in fae.COVER_LETTER_PROMPT


@pytest.mark.parametrize("reply", ['{"candidate_contact": {}}', '{"cover_letter": "  "}', '[]'])
def test_letter_response_without_text_fails_before_any_write(reply):
    with pytest.raises(RuntimeError, match="had no letter text"):
        fae._call_cover_letter_api(_Client(reply), JD, "resume", "Acme", "Director", GOOD,
                                   model="claude-test-1")


def test_failed_letter_call_leaves_the_earlier_letter(env, api_error):
    env.saved()
    folder_resume(env)
    old = env.folder / "pat_coverletter_Acme.docx"
    old.write_bytes(b"previous cover letter")
    before = env.snapshot()
    env.answer("_call_cover_letter_api", api_error("NotFoundError", 404, "model: claude-test-1"))
    errors, results = env.run(fae.run_cover_letter, file_owner="pat")
    assert results == [] and errors == [fae.model_unavailable_message("claude-test-1")]
    assert env.snapshot() == before


# ── Decision 5: the interview guide is gone, the legacy exclusion stays ──

def test_no_code_generates_an_interview_guide():
    assert not hasattr(fae, "generate_interview_guide") and not hasattr(fae, "ANALYSIS_STAGES")
    source = inspect.getsource(fae)
    assert "interview_guide" not in source and "InterviewGuide" not in source
    stage_ids = [s[0] for stages in (fae.FIT_STAGES, fae.RESUME_STAGES, fae.COVER_LETTER_STAGES)
                 for s in stages]
    assert "interview_guide" not in stage_ids


def test_legacy_interview_guide_is_never_read_as_the_jd(tmp_path):
    folder = tmp_path / "Acme_Director"
    folder.mkdir()
    Document().save(str(folder / "InterviewGuide_Acme_Director.docx"))
    with pytest.raises(FileNotFoundError):
        fae.find_jd_file(folder)
    (folder / "posting.txt").write_text("the jd", encoding="utf-8")
    assert fae.find_jd_file(folder).name == "posting.txt"


# ── Decision 6: one stage list per action ──

def test_each_action_has_its_own_stage_list():
    assert [s[1] for s in fae.FIT_STAGES] == ["Read Inputs", "AI Analysis", "Fit Summary"]
    assert [s[1] for s in fae.RESUME_STAGES] == ["Read Inputs", "Tailored Resume"]
    assert [s[1] for s in fae.COVER_LETTER_STAGES] == ["Read Inputs", "Cover Letter Call",
                                                       "Cover Letter Document"]


@pytest.mark.parametrize("action, stages", [
    (fae.run_fit_analysis, fae.FIT_STAGES),
    (fae.run_resume_tailoring, fae.RESUME_STAGES),
    (fae.run_cover_letter, fae.COVER_LETTER_STAGES),
])
def test_progress_only_reports_stages_the_action_declares(env, action, stages):
    env.saved()
    env.answer("_call_api", GOOD)
    env.answer("_call_cover_letter_api", LETTER)
    env.mp.setattr(fae, "generate_tailored_resume", lambda *a, **k: {
        "resume": None, "trace": None, "state": "tailored", "retuned": 0,
        "outcome": "published", "warning": False, "message": "ok"})
    seen = []
    kwargs = {}
    if action is fae.run_cover_letter:
        folder_resume(env)
        kwargs["file_owner"] = "pat"
    errors, results = env.run(action, progress_cb=lambda step, detail="", stage=None: seen.append(stage),
                              **kwargs)
    assert errors == [] and len(results) == 1
    declared = [s[0] for s in stages]
    assert [s for s in dict.fromkeys(seen) if s != "complete"] == declared
    assert seen[-1] == "complete"


def test_a_run_with_warnings_marks_its_output_stage_as_a_warning():
    """Owner's manual run, December 3, 2026: with the fit summary open in Word
    the run warned correctly but the Fit Summary card still showed a check mark.
    The window marks the action's last stage, so the last stage of each action
    must be the one that writes its output file."""
    assert fae.FIT_STAGES[-1][0] == "fit_summary"
    assert fae.RESUME_STAGES[-1][0] == "resume"
    assert fae.COVER_LETTER_STAGES[-1][0] == "cover_letter"
    source = (Path(__file__).parent / "pipelinepilot.py").read_text(encoding="utf-8")
    assert 'self._set_card_state(self._stages[-1][0], "warning")' in source
    assert 'elif state == "warning":' in source
