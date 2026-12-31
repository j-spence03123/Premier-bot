"""Data files are only readable by the user the bot runs as."""

import os
import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

from utils.private_files import keep_private


@pytest.fixture(autouse=True)
def restore_umask():
    before = os.umask(0o022)
    yield
    os.umask(before)


def test_databases_old_and_new_are_private(tmp_path):
    old = tmp_path / "site.sqlite3"
    sqlite3.connect(old).close()
    old.touch()
    (tmp_path / "site.sqlite3-wal").touch()
    old.chmod(0o644)
    keep_private(tmp_path)
    sqlite3.connect(tmp_path / "new.sqlite3").execute("CREATE TABLE t (a)")
    assert {path.name: path.stat().st_mode & 0o777 for path in tmp_path.iterdir()} == {
        "site.sqlite3": 0o600, "site.sqlite3-wal": 0o600, "new.sqlite3": 0o600}


def test_a_file_that_cannot_be_changed_is_only_a_warning(tmp_path, caplog):
    path = tmp_path / "site.sqlite3"
    path.touch(0o644)
    path.chmod(0o644)
    with patch.object(Path, "chmod", side_effect=PermissionError("not yours")):
        keep_private(tmp_path)
    assert "Couldn't make" in caplog.text
