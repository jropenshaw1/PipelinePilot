"""ADR-018: the tailored resume and cover letter dates shown on the list, the
Application Queue and the detail window come from the files in the folder."""
import os
from datetime import date, datetime
from pathlib import Path

import fit_analysis_engine as fae


def _touch(path: Path, day: date):
    path.write_bytes(b"x")
    stamp = datetime(day.year, day.month, day.day, 12, 0).timestamp()
    os.utime(path, (stamp, stamp))


def test_dates_come_from_the_upload_named_files(tmp_path):
    _touch(tmp_path / "pat_resume_Acme.docx", date(2026, 12, 2))
    _touch(tmp_path / "pat_coverletter_Acme.docx", date(2026, 12, 3))
    assert fae.upload_file_dates(tmp_path, "Acme", "pat") == {
        "resume": "2026-12-02", "coverletter": "2026-12-03"}


def test_a_missing_file_is_none_and_the_other_is_still_reported(tmp_path):
    _touch(tmp_path / "pat_resume_Acme.docx", date(2026, 12, 2))
    assert fae.upload_file_dates(tmp_path, "Acme", "pat") == {
        "resume": "2026-12-02", "coverletter": None}


def test_files_under_another_name_or_owner_do_not_count(tmp_path):
    _touch(tmp_path / "Resume_Acme_Director_long_old_name.docx", date(2026, 6, 1))
    _touch(tmp_path / "sam_resume_Acme.docx", date(2026, 6, 1))
    assert fae.upload_file_dates(tmp_path, "Acme", "pat") == {
        "resume": None, "coverletter": None}


def test_a_blank_owner_uses_the_unprefixed_names(tmp_path):
    _touch(tmp_path / "coverletter_Acme.docx", date(2026, 12, 3))
    assert fae.upload_file_dates(tmp_path, "Acme") == {
        "resume": None, "coverletter": "2026-12-03"}


def test_a_missing_folder_or_a_folder_in_place_of_the_file_is_none(tmp_path):
    assert fae.upload_file_dates(tmp_path / "gone", "Acme", "pat") == {
        "resume": None, "coverletter": None}
    (tmp_path / "pat_resume_Acme.docx").mkdir()
    assert fae.upload_file_dates(tmp_path, "Acme", "pat")["resume"] is None


def test_the_desktop_app_has_no_mark_applied_or_checklist():
    source = (Path(__file__).parent / "pipelinepilot.py").read_text(encoding="utf-8")
    for gone in ("Mark Applied", "_mark_applied", "Application Checklist",
                 "cl_reviewed", "resume_reviewed"):
        assert gone not in source
    assert source.count("document_dates(self.db_path, self.cfg, opp)") == 3
