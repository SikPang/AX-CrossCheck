# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["mcp==2.3.0"]
# ///
"""Test the CrossCheck PoC server through the official MCP client."""

import argparse
import asyncio
import sys
import tempfile
from pathlib import Path

from mcp import Client, StdioServerParameters
from mcp.types import CallToolResult, TextContent

SERVER = (
    Path(__file__).resolve().parent / "plugins" / "crosscheck-mcp-poc" / "server.py"
)
TEST_MESSAGE = 'CrossCheck PoC 3: 한글 echo 🧪\n두 번째 줄 "그대로"'
FAKE_LAUNCHER = """
import sys
from functools import partial
from pathlib import Path

state = Path(sys.argv[2])
sys.path.insert(0, sys.argv[1])
import server
from crosscheck import private_write

private_write(state / "settings.json", {"poc_root": "/fake", "gpt_credits_disabled": True})

def fake(_root, request):
    assert "A-only-draft" not in request["prompt"]
    assert request["provider"] == "gpt"
    return {"status": "b_complete", "answer": "Two plus two is four."}

server.execute = partial(server.execute, state=state, invoke=fake)
del sys.argv[1:]
server.main()
"""
TOOL_ARGS = {
    "question": "What is 2 + 2?",
    "context": "",
    "provider": "gpt",
    "model": "gpt-6.1-sol",
    "reasoning_effort": "low",
    "web_search": False,
}


def require_text(result: CallToolResult, expected: str) -> None:
    if (
        result.is_error
        or len(result.content) != 1
        or not isinstance(result.content[0], TextContent)
        or result.content[0].text != expected
    ):
        raise RuntimeError("Unexpected text tool result")


async def probe(port: int | None, fake_state: Path | None = None) -> None:
    transport = f"http://127.0.0.1:{port}/mcp" if port else "stdio"
    endpoint = (
        transport
        if port
        else StdioServerParameters(command=sys.executable, args=[str(SERVER)])
    )
    if fake_state is not None:
        endpoint = StdioServerParameters(
            command=sys.executable,
            args=["-c", FAKE_LAUNCHER, str(SERVER.parent), str(fake_state)],
        )
    for mode in ("legacy", "auto"):
        async with Client(endpoint, mode=mode, read_timeout_seconds=5) as client:
            listing = await client.list_tools()
            tools = {tool.name: tool for tool in listing.tools}
            if set(tools) != {"ping", "echo", "crosscheck"} or listing.next_cursor:
                raise RuntimeError(f"Unexpected tools: {sorted(tools)}")
            echo_schema = tools["echo"].input_schema
            if echo_schema.get("required") != ["message"] or (
                echo_schema.get("properties", {}).get("message", {}).get("type")
                != "string"
            ):
                raise RuntimeError("echo message must be a required string")
            if any(
                tools[name].annotations is None
                or not tools[name].annotations.read_only_hint
                for name in ("ping", "echo")
            ):
                raise RuntimeError("Missing read-only tool annotation")
            require_text(await client.call_tool("ping"), "pong")
            require_text(
                await client.call_tool("echo", {"message": TEST_MESSAGE}), TEST_MESSAGE
            )
            require_text(await client.call_tool("echo", {"message": ""}), "")
            if not (await client.call_tool("echo", {})).is_error:
                raise RuntimeError("Missing echo message was accepted")
            crosscheck = tools["crosscheck"]
            if "initial_answer" not in crosscheck.input_schema.get("required", []):
                raise RuntimeError("Missing crosscheck initial-answer requirement")
            if not (await client.call_tool("crosscheck", TOOL_ARGS)).is_error:
                raise RuntimeError("Crosscheck accepted a missing initial answer")
            print(
                f"PASS {transport} {mode} [{client.protocol_version}]: tools/list, ping, echo, invalid args"
            )
            if fake_state is not None:
                result = await client.call_tool(
                    "crosscheck",
                    TOOL_ARGS | {"initial_answer": "A-only-draft: 2 + 2 = 4."},
                )
                data = result.structured_content or {}
                if (
                    result.is_error
                    or data.get("status") != "b_complete"
                    or not data.get("run_id")
                ):
                    raise RuntimeError(
                        "Crosscheck result must contain the independent answer and run ID"
                    )
                if data.get("answer") != "Two plus two is four.":
                    raise RuntimeError("Incorrect independent provider output")
                print(f"PASS {mode}: fake crosscheck and structured B result")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--http-port",
        type=int,
        help="Check the running loopback HTTP server instead of stdio",
    )
    modes.add_argument("--fake-crosscheck", action="store_true")
    args = parser.parse_args()
    if args.fake_crosscheck:
        with tempfile.TemporaryDirectory(prefix="crosscheck-mcp-test-") as directory:
            asyncio.run(probe(None, Path(directory)))
    else:
        asyncio.run(probe(args.http_port))
