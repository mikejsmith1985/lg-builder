"""
Run one MCP tool call against a repo-owned stdio MCP server and print JSON output.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import anyio
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.types import CallToolResult


SUPPORTED_MCP_SERVER_NAMES = ("jira", "servicenow")
SERVER_SCRIPT_FILE_NAMES = {
    "jira": "mcp_jira_server.py",
    "servicenow": "mcp_servicenow_server.py",
}


def resolve_server_script_path(server_name: str) -> Path:
    """Resolve the repo-owned MCP server script path for the selected target system."""
    if server_name not in SERVER_SCRIPT_FILE_NAMES:
        raise ValueError(f"Unsupported MCP server '{server_name}'. Supported: {', '.join(SUPPORTED_MCP_SERVER_NAMES)}.")
    return Path(__file__).with_name(SERVER_SCRIPT_FILE_NAMES[server_name])


def create_server_parameters(server_name: str) -> StdioServerParameters:
    """Create stdio client parameters for a repo-owned MCP server process."""
    server_script_path = resolve_server_script_path(server_name)
    server_environment = {**os.environ, "INTEGRATION_MODE": "rest"}
    return StdioServerParameters(
        command=sys.executable,
        args=[str(server_script_path)],
        env=server_environment,
        cwd=server_script_path.parent,
    )


def decode_tool_arguments(arguments_json: str | None) -> dict[str, Any] | None:
    """Decode JSON arguments passed from the adapter subprocess wrapper."""
    if not arguments_json:
        return None
    decoded_arguments = json.loads(arguments_json)
    if not isinstance(decoded_arguments, dict):
        raise ValueError("Tool arguments must decode to a JSON object.")
    return decoded_arguments


def extract_tool_payload(tool_result: CallToolResult) -> Any:
    """Extract structured JSON payloads from a completed MCP tool result."""
    if tool_result.structuredContent is not None:
        return tool_result.structuredContent

    text_fragments: list[str] = []
    for content_item in tool_result.content:
        content_text = getattr(content_item, "text", None)
        if content_text:
            text_fragments.append(content_text)

    if len(text_fragments) == 1:
        try:
            return json.loads(text_fragments[0])
        except json.JSONDecodeError:
            return text_fragments[0]
    if text_fragments:
        return "\n".join(text_fragments)
    raise RuntimeError("MCP tool returned no structured content or text payload.")


async def run_tool_call(server_name: str, tool_name: str, tool_arguments: dict[str, Any] | None) -> Any:
    """Run one MCP tool call against a stdio server and return the decoded payload."""
    server_parameters = create_server_parameters(server_name)
    async with stdio_client(server_parameters) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            tool_result = await session.call_tool(tool_name, tool_arguments)
    if tool_result.isError:
        raise RuntimeError(extract_tool_payload(tool_result))
    return extract_tool_payload(tool_result)


def main() -> None:
    """Parse CLI arguments, execute the MCP tool call, and print JSON output."""
    argument_parser = argparse.ArgumentParser(description="Run one MCP tool call against a repo-owned stdio server.")
    argument_parser.add_argument("--server", required=True, choices=SUPPORTED_MCP_SERVER_NAMES)
    argument_parser.add_argument("--tool", required=True)
    argument_parser.add_argument("--arguments-json", default=None)
    parsed_arguments = argument_parser.parse_args()

    tool_arguments = decode_tool_arguments(parsed_arguments.arguments_json)
    tool_payload = anyio.run(run_tool_call, parsed_arguments.server, parsed_arguments.tool, tool_arguments)
    print(json.dumps(tool_payload))


if __name__ == "__main__":
    main()
