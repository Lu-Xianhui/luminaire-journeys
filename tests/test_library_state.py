import json
from pathlib import Path

from app.services.library_state import choose_source, load_library_state, remember_source


def test_remembers_last_library(tmp_path: Path):
    state_file = tmp_path / "state" / "library.json"
    first = tmp_path / "photos-a"
    second = tmp_path / "photos-b"
    first.mkdir()
    second.mkdir()

    remember_source(state_file, first)
    remember_source(state_file, second)

    state = load_library_state(state_file)
    assert state["active_source"] == str(second.resolve())
    assert state["recent_sources"][:2] == [str(second.resolve()), str(first.resolve())]
    assert choose_source(state_file) == second.resolve()


def test_corrupted_state_is_backed_up(tmp_path: Path):
    state_file = tmp_path / "library.json"
    state_file.write_text("{broken", encoding="utf-8")
    assert load_library_state(state_file)["recent_sources"] == []
    assert state_file.with_suffix(".json.bak").exists()


def test_explicit_source_never_falls_back_to_active_library(tmp_path: Path):
    state_file = tmp_path / "library.json"
    active = tmp_path / "active"
    active.mkdir()
    remember_source(state_file, active)

    assert choose_source(state_file) == active.resolve()
    assert choose_source(state_file, str(tmp_path / "missing")) is None
    assert choose_source(state_file, "") is None
    assert choose_source(state_file, "   ") is None
