"""The Monitor must remember what it already told us, even after a restart: that memory is what
stops a second alert for the same opening."""

from __future__ import annotations

import json

import pytest
from monitor_helpers import T0

from monitor.seen import (
    JsonFileSeenStore,
    MemorySeenStore,
    OpenEntry,
    SeenState,
    SeenStoreError,
)


def sample() -> SeenState:
    return SeenState(
        baselined={"w1|232447"},
        open={"w1|100|2026-11-20|2026-11-22": OpenEntry("w1", 232447, T0)},
    )


def test_a_new_store_starts_empty():
    assert MemorySeenStore().load() == SeenState()


def test_memory_store_returns_what_was_saved():
    store = MemorySeenStore()
    store.save(sample())
    assert store.load() == sample()


def test_changing_a_loaded_state_does_not_change_the_store_until_saved():
    store = MemorySeenStore()
    store.save(sample())
    loaded = store.load()
    loaded.open.clear()
    assert store.load() == sample()


def test_file_store_survives_a_restart(tmp_path):
    path = tmp_path / "seen.json"
    JsonFileSeenStore(path).save(sample())
    assert JsonFileSeenStore(path).load() == sample()


def test_a_missing_file_is_an_empty_state(tmp_path):
    assert JsonFileSeenStore(tmp_path / "none.json").load() == SeenState()


def test_the_file_is_written_atomically(tmp_path):
    path = tmp_path / "sub" / "seen.json"
    JsonFileSeenStore(path).save(sample())
    assert [p.name for p in path.parent.iterdir()] == ["seen.json"]


def test_saving_the_same_state_twice_gives_the_same_file(tmp_path):
    path = tmp_path / "seen.json"
    store = JsonFileSeenStore(path)
    store.save(sample())
    first = path.read_bytes()
    store.save(sample())
    assert path.read_bytes() == first


def test_a_damaged_file_is_an_error_and_is_not_replaced_by_an_empty_state(tmp_path):
    """An empty state would make every open site look new and alert everyone again."""
    path = tmp_path / "seen.json"
    path.write_text("{ not json")
    store = JsonFileSeenStore(path)
    with pytest.raises(SeenStoreError):
        store.load()
    assert path.read_text() == "{ not json"


@pytest.mark.parametrize(
    "content",
    [
        [],
        {"version": 2, "baselined": [], "open": {}},
        {"version": 1, "baselined": "x", "open": {}},
        {"version": 1, "baselined": [], "open": {"k": {"watch_id": "w"}}},
        {
            "version": 1,
            "baselined": [],
            "open": {
                "k": {
                    "watch_id": "w",
                    "campground_id": 1,
                    "first_seen_at": "2026-11-14",
                }
            },
        },
    ],
)
def test_a_wrong_shape_is_an_error(tmp_path, content):
    path = tmp_path / "seen.json"
    path.write_text(json.dumps(content))
    with pytest.raises(SeenStoreError):
        JsonFileSeenStore(path).load()
