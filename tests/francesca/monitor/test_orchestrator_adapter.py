"""The Orchestrator has its own `AvailabilityBlocked` and only catches that one. The adapter turns
ours into theirs, so a block pauses the watches instead of crashing the poll."""

from __future__ import annotations

import pytest
from monitor_helpers import NOV, T0, FakeSource, info, make_watch, minutes, nights, site

from monitor.adapter import OrchestratorMonitor
from monitor.errors import AvailabilityBlocked
from monitor.monitor import Monitor
from monitor.seen import MemorySeenStore
from orchestrator.agents import AvailabilityBlocked as OrchestratorBlocked


def adapter():
    source = FakeSource()
    source.put([site("100", nights())])
    monitor = Monitor(source, {"100": info("100")}, MemorySeenStore())
    return source, OrchestratorMonitor(monitor)


def test_openings_pass_through_unchanged():
    source, port = adapter()
    port.poll([make_watch()], T0)
    source.put([site("100", nights((20, 21)))])
    got = port.poll([make_watch()], T0 + minutes(5))
    assert [o.campsite_id for o in got] == ["100"]


def test_a_block_becomes_the_orchestrators_block():
    source, port = adapter()
    source.blocked = True
    with pytest.raises(OrchestratorBlocked) as caught:
        port.poll([make_watch()], T0)
    assert isinstance(caught.value.__cause__, AvailabilityBlocked)
    assert "600" in str(caught.value)  # how long the source asked us to wait


def test_the_warnings_of_the_last_poll_are_visible():
    source, port = adapter()
    source.down.add((232447, NOV))
    port.poll([make_watch()], T0)
    assert port.warnings
