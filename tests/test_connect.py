import json
from pathlib import Path

import pytest

from brick_factory.errors import BrickFactoryError
from brick_factory.mcp_server.connect import check_server, connect_desktop, server_command


def test_command_exists() -> None:
    assert server_command().is_absolute()


def test_keeps_other_servers(tmp_path: Path) -> None:
    config = tmp_path / "Claude" / "claude_desktop_config.json"
    config.parent.mkdir()
    before = {"theme": "dark", "mcpServers": {"autre": {"command": "x"}}}
    config.write_text(json.dumps(before))
    assert connect_desktop(config, Path("/bf/mcp"))
    after = json.loads(config.read_text())
    assert after["theme"] == "dark"
    assert after["mcpServers"]["autre"] == {"command": "x"}
    assert after["mcpServers"]["brick-factory"]["command"] == "/bf/mcp"
    backup = config.with_name(f"{config.name}.avant-brick-factory")
    assert json.loads(backup.read_text()) == before
    assert not connect_desktop(config, Path("/bf/mcp"))


def test_creates_missing_file(tmp_path: Path) -> None:
    assert connect_desktop(tmp_path / "Claude" / "c.json", Path("/bf/mcp"))


def test_never_overwrites_invalid_file(tmp_path: Path) -> None:
    config = tmp_path / "c.json"
    config.write_text("{ cassé")
    with pytest.raises(BrickFactoryError):
        connect_desktop(config, Path("/bf/mcp"))
    assert config.read_text() == "{ cassé"


def test_server_really_starts(tmp_path: Path) -> None:
    assert check_server(server_command()) > 10
    broken = tmp_path / "casse"
    broken.write_text("#!/bin/sh\necho 'module absent' >&2\nexit 1\n")
    broken.chmod(0o755)
    with pytest.raises(BrickFactoryError, match="module absent"):
        check_server(broken)
