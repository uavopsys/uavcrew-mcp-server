"""Every MCP tool needs a title and a read-only or destructive hint.

Claude's connector directory rejects tools without them. This test reads the
source with ast, so it runs without the server's dependencies.
"""

import ast
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1] / "src" / "mcp_server" / "server.py"
HELPERS = {"_read_only", "_write"}


def _tool_functions():
    tree = ast.parse(SERVER.read_text())
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            if (
                isinstance(dec, ast.Call)
                and isinstance(dec.func, ast.Attribute)
                and dec.func.attr == "tool"
            ):
                yield node.name, dec


def test_every_tool_has_title_and_hint():
    tools = list(_tool_functions())
    assert len(tools) == 20
    for name, dec in tools:
        helpers = [
            k.value.func.id
            for k in dec.keywords
            if k.arg is None
            and isinstance(k.value, ast.Call)
            and isinstance(k.value.func, ast.Name)
        ]
        assert set(helpers) & HELPERS, f"{name} is missing title/annotations"
