import json
import stat
import subprocess
import tomllib
from pathlib import Path
from uuid import uuid4

import pytest

from provena.integrations.host_setup import install_codex_plugin_connection, install_plugin_connection

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins" / "provena-codex"


def test_codex_plugin_files_match_the_package_and_never_block_prompts():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    scripts = project["scripts"]
    manifest = json.loads((PLUGIN / "plugin.json").read_text())
    marketplace = json.loads((ROOT / ".agents" / "plugins" / "marketplace.json").read_text())
    mcp = json.loads((PLUGIN / "mcp.json").read_text())
    hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]

    assert manifest["$schema"] == "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
    assert manifest["version"] == project["version"]
    entry, = marketplace["plugins"]
    assert entry["name"] == manifest["name"]
    assert entry["source"]["source"] == "local" and entry["source"]["path"].startswith("./")
    assert (ROOT / entry["source"]["path"]).resolve() == PLUGIN.resolve()
    assert set(entry["policy"]) == {"installation", "authentication"} and entry["category"]

    # The portable MCP format requires an explicit transport type.
    assert mcp["$schema"] == "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json"
    server = mcp["mcpServers"]["provena"]
    assert server == {"type": "stdio", "command": "provena-mcp", "args": ["--host", "codex"]}
    assert server["command"] in scripts

    assert set(hooks) == {"UserPromptSubmit", "Stop"}
    commands = [handler["command"] for groups in hooks.values() for group in groups for handler in group["hooks"]]
    for command in commands:
        assert command.endswith(" || true")
        executable, *arguments = command.removesuffix(" || true").split()
        assert executable in scripts
        assert arguments == ["--host", "codex"]

    for skill in ("status", "why"):
        text = (PLUGIN / "skills" / skill / "SKILL.md").read_text()
        assert text.startswith(f"---\nname: {skill}\n")
        assert "Claude" not in text and "$ARGUMENTS" not in text


class FakeCodex:
    def __init__(self, configured_command: str | None):
        self.configured_command = configured_command
        self.calls: list[list[str]] = []

    def __call__(self, command, **kwargs):
        self.calls.append(command[1:])
        if command[1:3] == ["mcp", "get"]:
            if self.configured_command is None:
                return subprocess.CompletedProcess(command, 1, "", "not found")
            return subprocess.CompletedProcess(command, 0, f"provena\n  command: {self.configured_command}\n", "")
        return subprocess.CompletedProcess(command, 0, "", "")


@pytest.fixture
def codex_on_path(monkeypatch):
    monkeypatch.setattr("provena.integrations.host_setup.shutil.which", lambda name: "/usr/bin/codex")


def test_codex_plugin_mode_removes_only_provena_hooks_and_mcp_server(codex_on_path, tmp_path):
    codex_home = tmp_path / "codex"
    codex_home.mkdir()
    hooks_path = codex_home / "hooks.json"
    hooks_path.write_text(json.dumps({
        "description": "Codex lifecycle hooks",
        "hooks": {
            "UserPromptSubmit": [{"hooks": [
                {"type": "command", "command": "/venv/bin/provena-agent-context --config /c/codex.json"},
                {"type": "command", "command": "/opt/other-hook"},
            ]}],
            "Stop": [{"hooks": [{"type": "command", "command": "/venv/bin/provena-agent-capture --config /c/codex.json"}]}],
        },
    }))
    runner = FakeCodex("/venv/bin/provena-mcp --config /c/codex.json")
    scope_id = str(uuid4())

    result = install_codex_plugin_connection(
        "http://127.0.0.1:8000/", "plugin-key", scope_id,
        codex_home=codex_home, config_home=tmp_path / "config", runner=runner, environ={},
    )

    connection_path = tmp_path / "config" / "provena" / "codex.json"
    assert result == {"connection_file": str(connection_path), "removed_user_hooks": "true", "removed_user_mcp_server": "true"}
    hooks = json.loads(hooks_path.read_text())
    assert "provena-agent" not in json.dumps(hooks)
    assert hooks["hooks"]["UserPromptSubmit"] == [{"hooks": [{"type": "command", "command": "/opt/other-hook"}]}]
    assert hooks["description"] == "Codex lifecycle hooks"
    assert ["mcp", "remove", "provena"] in runner.calls
    connection = json.loads(connection_path.read_text())
    assert connection == {"api_url": "http://127.0.0.1:8000", "api_key": "plugin-key", "scope_id": scope_id, "agent_host": "codex"}
    assert stat.S_IMODE(connection_path.stat().st_mode) == 0o600


def test_codex_plugin_mode_keeps_an_unrelated_server_named_provena(codex_on_path, tmp_path):
    runner = FakeCodex("/opt/someone-elses-server")

    result = install_codex_plugin_connection(
        "http://127.0.0.1:8000", "plugin-key", str(uuid4()),
        codex_home=tmp_path / "codex", config_home=tmp_path / "config", runner=runner, environ={},
    )

    assert result["removed_user_hooks"] == "false"
    assert result["removed_user_mcp_server"] == "false"
    assert ["mcp", "remove", "provena"] not in runner.calls
    assert not (tmp_path / "codex" / "hooks.json").exists()


def test_codex_plugin_mode_works_without_codex_on_path(monkeypatch, tmp_path):
    monkeypatch.setattr("provena.integrations.host_setup.shutil.which", lambda name: None)
    runner = FakeCodex(None)

    result = install_codex_plugin_connection(
        "http://127.0.0.1:8000", "plugin-key", str(uuid4()),
        codex_home=tmp_path / "codex", config_home=tmp_path / "config", runner=runner, environ={},
    )

    assert result["removed_user_mcp_server"] == "false"
    assert runner.calls == []
    assert (tmp_path / "config" / "provena" / "codex.json").exists()


def test_codex_plugin_mode_restores_files_when_codex_fails(codex_on_path, tmp_path):
    codex_home = tmp_path / "codex"
    codex_home.mkdir()
    original = json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "provena-agent-capture"}]}]}})
    (codex_home / "hooks.json").write_text(original)

    def failing(command, **kwargs):
        if command[1:3] == ["mcp", "remove"]:
            raise subprocess.CalledProcessError(1, command)
        return FakeCodex("provena-mcp")(command, **kwargs)

    with pytest.raises(RuntimeError, match="Could not prepare Codex for the Provena plugin"):
        install_codex_plugin_connection(
            "http://127.0.0.1:8000", "plugin-key", str(uuid4()),
            codex_home=codex_home, config_home=tmp_path / "config", runner=failing, environ={},
        )

    assert (codex_home / "hooks.json").read_text() == original
    assert not (tmp_path / "config" / "provena" / "codex.json").exists()


def test_plugin_mode_is_refused_for_hosts_without_a_plugin():
    with pytest.raises(RuntimeError, match="only available for claude and codex"):
        install_plugin_connection("gemini", "http://127.0.0.1:8000", "key", str(uuid4()))
