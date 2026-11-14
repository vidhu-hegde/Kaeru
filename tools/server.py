"""MCP server for the Data and tools workstream (spec: tools/TOOLS.md).

It serves exactly the tools in `tools.TOOL_SPECS` (same names, descriptions and input schemas)
and runs each call through `tools.call_tool`, so the server, the in-process runner and the tests
all share one implementation and one set of input checks.

Run it over stdio (how MCP clients such as Claude Desktop or the MCP Inspector start it):

    python -m tools.server

Answers come back two ways: as JSON text (for any client) and as `structured_content` (for
clients that read structured results). A bad input (unknown trail, missing timezone, ...) comes
back as a tool error with the plain message, not as a crash.

Written against the `mcp` package 2.3.0 (`mcp.server.Server` with `on_*` handlers,
`mcp.server.stdio.stdio_server`), checked in the installed package source.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import anyio
import mcp_types as types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from . import MODE, TOOL_SPECS, ToolError, call_tool

SERVER_NAME = "trailmate-tools"
# Start `python -m tools.server` from here.
REPO_ROOT = Path(__file__).resolve().parents[1]
INSTRUCTIONS = (
    "Trail, hike-time, sun, daylight and driving tools for Yosemite ('yose') and Acadia "
    "('acad'). Every number comes from code; each answer carries provenance (source and "
    f"fetched_at). Current mode: {MODE}."
)


async def _list_tools(
    _ctx: Any, _params: types.PaginatedRequestParams | None
) -> types.ListToolsResult:
    return types.ListToolsResult(
        tools=[
            types.Tool(
                name=spec["name"],
                description=spec["description"],
                input_schema=spec["input_schema"],
            )
            for spec in TOOL_SPECS.values()
        ]
    )


async def _call_tool(
    _ctx: Any, params: types.CallToolRequestParams
) -> types.CallToolResult:
    try:
        result = call_tool(params.name, dict(params.arguments or {}))
    except ToolError as e:
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=str(e))], is_error=True
        )
    # structured_content must be an object, so a list (list_trails) is wrapped.
    structured = result if isinstance(result, dict) else {"items": result}
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(result))],
        structured_content=structured,
    )


def build_server() -> Server:
    """A new MCP server with our tools (used by `main` and by the tests)."""
    return Server(
        SERVER_NAME,
        instructions=INSTRUCTIONS,
        on_list_tools=_list_tools,
        on_call_tool=_call_tool,
    )


async def main() -> None:
    server = build_server()
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream, write_stream, server.create_initialization_options()
        )


if __name__ == "__main__":
    anyio.run(main)
