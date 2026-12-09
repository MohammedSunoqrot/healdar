"""Usage records: what gets saved, and what must not."""

from __future__ import annotations

from unittest.mock import MagicMock

import huggingface_hub
import pytest

import analytics
import config


@pytest.fixture
def remote(monkeypatch, tmp_path):
    monkeypatch.setattr(analytics, "DB_PATH", tmp_path / "analytics.db")
    monkeypatch.setattr(config, "ANALYTICS_DATASET", "someone/usage")
    monkeypatch.setattr(config, "ANALYTICS_HF_TOKEN", "hf_test")
    api = MagicMock()
    monkeypatch.setattr(huggingface_hub, "HfApi", lambda **_: api)
    analytics.init_db()
    return api


def _row(**extra):
    return {"timestamp": "2026-12-09T10:11:12+00:00", "language": "en", **extra}


def test_row_is_uploaded_under_its_date(remote):
    analytics._upload(_row())
    path = remote.upload_file.call_args.kwargs["path_in_repo"]
    assert path.startswith("queries/2026-12-09/101112-")


def test_public_dataset_is_refused(remote):
    remote.repo_info.return_value.private = False
    analytics._upload(_row())
    remote.upload_file.assert_not_called()


def test_question_text_is_not_stored_by_default(remote, monkeypatch):
    saved = []
    monkeypatch.setattr(config, "ANALYTICS_STORE_QUESTIONS", False)
    monkeypatch.setattr(analytics.threading, "Thread",
                        lambda target, args, daemon: saved.append(args[0]) or MagicMock())
    analytics.log_query("private question", "en", "single", jurisdiction="all")
    assert saved[0]["question"] is None
    assert analytics.get_summary()["total"] == 1
