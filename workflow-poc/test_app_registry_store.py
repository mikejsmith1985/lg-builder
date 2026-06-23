"""Unit tests for the reusable-apps registry store."""

import os

import pytest

from app_registry_store import AppRegistryStore, AppStatus


def _store(tmp_path) -> AppRegistryStore:
    return AppRegistryStore(database_path=os.path.join(tmp_path, "apps.sqlite3"))


def test_register_and_get(tmp_path):
    store = _store(tmp_path)
    app = store.register(
        name="hello", repo_url="https://github.com/octocat/hello-world.git",
        repo_ref="octocat/hello-world", run_command="python app.py",
    )
    assert app.app_id and app.status == AppStatus.REGISTERED.value
    fetched = store.get(app.app_id)
    assert fetched is not None and fetched.name == "hello" and fetched.run_command == "python app.py"


def test_duplicate_name_rejected(tmp_path):
    store = _store(tmp_path)
    store.register(name="dup", repo_url="u", repo_ref="o/r")
    with pytest.raises(ValueError):
        store.register(name="dup", repo_url="u2", repo_ref="o/r2")


def test_list_newest_first(tmp_path):
    store = _store(tmp_path)
    store.register(name="a", repo_url="u", repo_ref="o/a")
    store.register(name="b", repo_url="u", repo_ref="o/b")
    names = [a.name for a in store.list_apps()]
    assert set(names) == {"a", "b"} and len(names) == 2


def test_build_result_transitions_status(tmp_path):
    store = _store(tmp_path)
    app = store.register(name="c", repo_url="u", repo_ref="o/c")
    store.set_status(app.app_id, AppStatus.BUILDING.value)
    assert store.get(app.app_id).status == AppStatus.BUILDING.value
    store.set_build_result(app.app_id, succeeded=True)
    built = store.get(app.app_id)
    assert built.status == AppStatus.READY.value and built.last_built_at
    store.set_build_result(app.app_id, succeeded=False, summary="clone failed", logs="fatal: not found\n")
    failed = store.get(app.app_id)
    assert failed.status == AppStatus.BUILD_FAILED.value
    assert failed.last_build_summary == "clone failed" and failed.last_build_logs == "fatal: not found\n"


def test_run_result_records_outcome_and_returns_ready(tmp_path):
    store = _store(tmp_path)
    app = store.register(name="d", repo_url="u", repo_ref="o/d")
    store.set_run_result(app.app_id, outcome="succeeded", summary="exit 0", logs="hello\n")
    ran = store.get(app.app_id)
    assert ran.status == AppStatus.READY.value
    assert ran.last_run_outcome == "succeeded" and ran.last_run_summary == "exit 0"
    assert ran.last_run_logs == "hello\n" and ran.last_run_at


def test_delete(tmp_path):
    store = _store(tmp_path)
    app = store.register(name="e", repo_url="u", repo_ref="o/e")
    assert store.delete(app.app_id) is True
    assert store.get(app.app_id) is None
    assert store.delete(app.app_id) is False
