import asyncio
import json
from typing import Any

from brick_factory.mcp_server.server import mcp


def _call(name: str) -> Any:
    result = asyncio.run(mcp.call_tool(name, {}))
    structured = getattr(result, "structured_content", None) or getattr(
        result, "structuredContent", None
    )
    if structured is not None:
        return structured.get("result", structured)
    return json.loads(result.content[0].text)  # type: ignore[union-attr]


def test_tools_are_listed() -> None:
    tools = {tool.name for tool in asyncio.run(mcp.list_tools())}
    assert {
        "system_status",
        "nominal_dimensions",
        "profiles_list",
        "parts_catalog",
        "part_build",
        "calibration_generate",
    } <= tools


def test_tools_have_descriptions() -> None:
    for tool in asyncio.run(mcp.list_tools()):
        assert tool.description, tool.name


def test_nominal_dimensions_tool() -> None:
    assert _call("nominal_dimensions")["pitch"] == 8.0


def test_system_status_tool_only_details_problems() -> None:
    report = _call("system_status")
    assert "version" in report
    assert all(check["status"] != "ok" for check in report["checks"])


def test_profiles_tool() -> None:
    profiles = _call("profiles_list")
    assert profiles["printers"][0]["id"] == "bambu_x2d"


def test_parts_catalog_tool() -> None:
    result = asyncio.run(mcp.call_tool("parts_catalog", {"family": "technic_axle"}))
    structured = getattr(result, "structured_content", None) or getattr(
        result, "structuredContent", None
    )
    data = (
        structured.get("result", structured) if structured else json.loads(result.content[0].text)
    )  # type: ignore[union-attr]
    assert data["count"] == 7
