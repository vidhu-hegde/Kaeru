"""The MCP server (tools/server.py), driven by the real MCP client in-process. Offline."""

import json
import sys

import anyio
from mcp import Client
from mcp.client.stdio import StdioServerParameters

from tools import TOOL_SPECS
from tools.server import REPO_ROOT, build_server


async def _list_and_call(server):
    async with Client(server) as client:
        listed = await client.list_tools()
        ok = await client.call_tool(
            "hike_times",
            {"trail_id": "yose-mist-vernal", "start_time": "2027-06-12T08:00:00-07:00"},
        )
        trails = await client.call_tool("list_trails", {"park_code": "acad"})
        bad = await client.call_tool(
            "hike_times",
            {"trail_id": "yose-foo", "start_time": "2027-06-12T08:00:00-07:00"},
        )
        return listed, ok, trails, bad


def test_server_lists_exactly_our_tools_with_their_schemas() -> None:
    listed, *_ = anyio.run(_list_and_call, build_server())
    tools = {t.name: t for t in listed.tools}
    assert set(tools) == set(TOOL_SPECS)
    for name, tool in tools.items():
        assert tool.description == TOOL_SPECS[name]["description"]
        assert (
            tool.input_schema["properties"]
            == TOOL_SPECS[name]["input_schema"]["properties"]
        )


def test_tool_call_returns_json_and_structured_content() -> None:
    _, ok, trails, _ = anyio.run(_list_and_call, build_server())
    assert not ok.is_error
    data = json.loads(ok.content[0].text)
    assert data["trail_id"] == "yose-mist-vernal"
    assert data["provenance"]["source"].startswith("mcp:")
    assert ok.structured_content == data
    # list_trails returns a list, wrapped as {"items": [...]} for structured content
    assert len(trails.structured_content["items"]) == 15


def test_bad_input_is_a_tool_error_not_a_crash() -> None:
    *_, bad = anyio.run(_list_and_call, build_server())
    assert bad.is_error
    assert "unknown trail_id" in bad.content[0].text


async def _over_stdio():
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "tools.server"], cwd=REPO_ROOT
    )
    async with Client(params) as client:
        listed = await client.list_tools()
        result = await client.call_tool(
            "sun_times", {"park_code": "yose", "date": "2027-06-12"}
        )
        return listed, result


def test_server_starts_as_a_program_over_stdio() -> None:
    # The way real MCP clients start it: `python -m tools.server`.
    listed, result = anyio.run(_over_stdio)
    assert {t.name for t in listed.tools} == set(TOOL_SPECS)
    assert not result.is_error
    assert json.loads(result.content[0].text)["park_code"] == "yose"
