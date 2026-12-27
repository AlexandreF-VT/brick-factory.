import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from brick_factory.config import Settings
from brick_factory.mcp_server.server import mcp
from brick_factory.project.store import Store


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


def _use(tool: str, **arguments: Any) -> dict[str, Any]:
    result = asyncio.run(mcp.call_tool(tool, arguments))
    return json.loads(result.content[0].text)  # type: ignore[union-attr, no-any-return]


def test_no_tool_can_approve_nor_receive_the_code() -> None:
    tools = asyncio.run(mcp.list_tools())
    assert not {t.name for t in tools if "approve" in t.name or "valid" in t.name}
    secrets = {"code", "secret", "token", "password", "jeton", "approval", "sha256"}
    for tool in tools:
        assert not secrets & set(tool.input_schema.get("properties", {})), tool.name
    send = next(t for t in tools if t.name == "print_send")
    assert set(send.input_schema["properties"]) == {"project", "plate", "bed_is_clear", "version"}


def test_print_tools(settings: Settings) -> None:
    _use("project_create", name="Tour")
    _use("model_build", project="tour", bricks=[{"part": "brick_2x4", "color": "rouge"}])
    assert _use("fabrication_status", project="tour")["status"] == "none"
    with pytest.raises(ToolError, match="fabrication_plan"):
        asyncio.run(
            mcp.call_tool("print_send", {"project": "tour", "plate": 1, "bed_is_clear": True})
        )
    assert _use("printer_status")["state"] == "idle"
    line = {"part": "brick_2x4", "color": "rouge", "quantity": 12}
    stock = _use("inventory_update", parts=[line], filaments=[{"color": "rouge", "quantity": 850}])
    assert stock["parts"] == [{"part": "3001", "color": "rouge", "quantity": 12}]
    assert stock["filaments_g"] == {"rouge": 850}


def test_project_workflow(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "brick_factory.api.launcher.show", lambda _: {"url": "http://x", "browser": "ouvert"}
    )
    assert _use("project_create", name="Mini tour")["project"] == "mini-tour"
    assert _use("project_open", project="mini-tour")["versions"] == []
    bricks = [
        {"part": "brick_2x4", "color": "rouge"},
        {"part": "brick_2x4", "color": "jaune", "z": 3, "rot": 90, "step": 2},
    ]
    built = _use("model_build", project="mini-tour", bricks=bricks, note="première")
    assert (built["version"], built["bricks_count"]) == (1, 2)
    assert built["footprint_studs"] == [4, 4]

    opened = _use("project_open", project="mini-tour", include_bricks=True)
    assert opened["bricks"][1]["rot"] == 90
    # La liste renvoyée se redonne telle quelle à model_build.
    assert _use("model_build", project="mini-tour", bricks=opened["bricks"])["version"] == 2

    assert _use("preview_open", project="mini-tour", mode="exploded")["showing"].endswith("2")
    assert Store(settings).view()["mode"] == "exploded"
    assert _use("preview_open", part="brick_2x4", color="rouge")["showing"] == "Brique 2×4, rouge"
    assert Store(settings).view()["color"] == "4"

    version = Store(settings).version("mini-tour")
    assert _use("approval_status", project="mini-tour")["status"] == "none"
    Store(settings).approve(version, version.digest)
    status = _use("approval_status", project="mini-tour")
    assert status["status"] == "valid"
    assert "token" not in status


@pytest.mark.parametrize(
    ("tool", "arguments", "message"),
    [
        ("preview_open", {"part": "brick_2x5"}, "brick_2x"),
        ("preview_open", {"part": "3001", "color": "rougge"}, "rouge"),
        ("preview_open", {}, "soit part, soit project"),
        ("project_open", {"project": "absent"}, "projet inconnu"),
        ("calibration_generate", {"model": "M9"}, "M9"),
    ],
)
def test_errors_reach_claude_in_clear(
    settings: Settings, tool: str, arguments: dict[str, Any], message: str
) -> None:
    with pytest.raises(ToolError, match=message):
        asyncio.run(mcp.call_tool(tool, arguments))


def test_generate_check_edit_workflow(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    trimesh = pytest.importorskip("trimesh")
    monkeypatch.setattr(
        "brick_factory.api.launcher.show", lambda _: {"url": "http://x", "browser": "ouvert"}
    )
    path = tmp_path / "cube.stl"
    trimesh.creation.box((8, 8, 8)).export(path)
    made = _use("model_generate", project="Cube", file=str(path), size=8, color="bleu")
    assert (made["project"], made["version"], made["colors"]) == ("cube", 1, ["bleu"])
    assert made["check"]["status"] == "ok"
    store = Store(settings)
    assert "generation.json" in store.load_files(store.version("cube"), ["generation.json"])

    lifted = {"action": "move", "select": {"pieces": [1]}, "dz": 40}
    edited = _use("model_edit", project="cube", edits=[lifted])
    assert edited["version"] == 2
    assert edited["check"]["status"] == "error"
    checked = _use("model_check", project="cube")
    assert checked["problems"][0]["kind"] == "floating"
    assert _use("model_check", project="cube", version=1)["status"] == "ok"
    _use("preview_open", project="cube", mode="defects")
    assert store.view()["mode"] == "defects"
    with pytest.raises(ToolError, match="une seule source"):
        _use("model_generate", project="Cube")


def test_filament_offers_tool(settings: Settings) -> None:
    offer = {
        "color": "rouge", "product": "Marque ABS", "shade": "Rouge", "close_color": True,
        "shop": "Boutique", "url": "https://exemple.fr/abs", "price_ttc": 10, "grams": 1000,
        "shipping": None, "tolerance_mm": 0.02, "nozzle_max_c": 270,
    }  # fmt: skip
    assert _use("filament_offers", offers=[offer], searched_colors=["blanc"]) == {"offers_saved": 1}


def test_refuses_to_mix_versions_after_update(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _use("project_list")["projects"] == []
    monkeypatch.setattr("brick_factory.mcp_server.server._disk_version", lambda: "99.0.0")
    with pytest.raises(ToolError, match=r"99\.0\.0.*Cmd\+Q"):
        _use("project_list")
