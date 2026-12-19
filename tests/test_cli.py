import json
from io import BytesIO
from urllib.error import HTTPError, URLError

import pytest
from argparse import Namespace
from uuid import uuid4

from provena.cli import (
    _connect_command,
    _ensure_console_reviewer,
    _existing_quickstart_connection,
    _quickstart_command,
    build_client_config,
    installed_command,
    installed_mcp_command,
    render_values,
    request_json,
)


def test_request_json_posts_to_joined_url(monkeypatch):
    def respond(request, timeout):
        assert request.full_url == "https://provena.invalid/projects"
        assert request.get_method() == "POST"
        assert json.loads(request.data) == {"name": "example"}
        headers = {name.lower(): value for name, value in request.header_items()}
        assert headers["accept"] == "application/json"
        assert headers["content-type"] == "application/json"
        assert headers["x-api-key"] == "fake-key"
        return BytesIO(b'{"id": "created"}')

    monkeypatch.setattr("urllib.request.urlopen", respond)
    result = request_json(
        "https://provena.invalid/",
        "/projects",
        method="POST",
        body={"name": "example"},
        headers={"X-API-Key": "fake-key"},
    )
    assert result == {"id": "created"}


def test_request_json_preserves_http_error_detail(monkeypatch):
    def conflict(request, timeout):
        raise HTTPError(request.full_url, 409, "Conflict", {}, BytesIO(b"project exists"))

    monkeypatch.setattr("urllib.request.urlopen", conflict)
    with pytest.raises(RuntimeError, match="HTTP 409 for /projects: project exists"):
        request_json("https://provena.invalid", "/projects")


def test_request_json_identifies_unreachable_server(monkeypatch):
    def offline(request, timeout):
        raise URLError("connection refused")

    monkeypatch.setattr("urllib.request.urlopen", offline)
    with pytest.raises(RuntimeError) as error:
        request_json("https://provena.invalid", "/projects")
    assert "https://provena.invalid" in str(error.value)
    assert "connection refused" in str(error.value)


def test_installed_connector_prefers_current_python_environment(monkeypatch, tmp_path):
    connector = tmp_path / "provena-mcp"
    connector.touch()
    monkeypatch.setattr("provena.cli.sysconfig.get_path", lambda name: str(tmp_path))
    monkeypatch.setattr("provena.cli.shutil.which", lambda name: "/wrong/environment/provena-mcp")

    assert installed_mcp_command() == str(connector.resolve())


def test_installed_command_accepts_windows_executable_in_current_environment(monkeypatch, tmp_path):
    connector = tmp_path / "provena-mcp.exe"
    connector.touch()
    monkeypatch.setattr("provena.cli.sysconfig.get_path", lambda name: str(tmp_path))
    monkeypatch.setattr("provena.cli.shutil.which", lambda name: None)

    assert installed_command("provena-mcp") == str(connector.resolve())


def test_installed_command_falls_back_to_path(monkeypatch, tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    path_connector = tmp_path / "path" / "provena-mcp"
    path_connector.parent.mkdir()
    path_connector.touch()
    monkeypatch.setattr("provena.cli.sysconfig.get_path", lambda name: str(scripts))
    monkeypatch.setattr("provena.cli.shutil.which", lambda name: str(path_connector))

    assert installed_command("provena-mcp") == str(path_connector.resolve())


def test_installed_command_reports_missing_command(monkeypatch, tmp_path):
    monkeypatch.setattr("provena.cli.sysconfig.get_path", lambda name: str(tmp_path))
    monkeypatch.setattr("provena.cli.shutil.which", lambda name: None)

    with pytest.raises(
        RuntimeError,
        match="provena-mcp was not found; reinstall provena-agent-memory in the active environment",
    ):
        installed_command("provena-mcp")


def test_codex_config_uses_installed_connector():
    scope_id = str(uuid4())
    rendered = build_client_config(
        "codex",
        "https://memory.example.test/",
        "secret-key",
        scope_id,
        "/opt/provena/bin/provena-mcp",
    )

    assert "[mcp_servers.provena]" in rendered
    assert 'command = "/opt/provena/bin/provena-mcp"' in rendered
    assert "uvx" not in rendered
    assert 'PROVENA_API_URL = "https://memory.example.test"' in rendered
    assert f'PROVENA_SCOPE_ID = "{scope_id}"' in rendered


@pytest.mark.parametrize("client", ["claude", "gemini", "generic"])
def test_json_client_configs_use_installed_connector_without_args(client):
    scope_id = str(uuid4())
    config = json.loads(
        build_client_config(
            client,
            "http://127.0.0.1:8000/",
            "placeholder-key",
            scope_id,
            "/opt/provena/bin/provena-mcp",
        )
    )

    server = config["mcpServers"]["provena"]
    assert server == {
        "command": "/opt/provena/bin/provena-mcp",
        "env": {
            "PROVENA_API_URL": "http://127.0.0.1:8000",
            "PROVENA_API_KEY": "placeholder-key",
            "PROVENA_SCOPE_ID": scope_id,
        },
    }


def test_generic_install_is_rejected_before_host_setup(monkeypatch):
    monkeypatch.setattr("provena.cli.install_host", lambda *args, **kwargs: pytest.fail("install_host must not run"))
    args = Namespace(
        client="generic", install=True, api_url="http://127.0.0.1:8000",
        api_key="placeholder-key", scope_id=str(uuid4()),
    )
    with pytest.raises(RuntimeError, match="--install requires a supported host"):
        _connect_command(args)


def test_shell_bootstrap_output_quotes_credentials():
    rendered = render_values({"PROVENA_AGENT_KEY": "contains a space"}, "shell")
    assert rendered == "export PROVENA_AGENT_KEY='contains a space'"


def test_quickstart_keeps_valid_human_console_credential(monkeypatch, tmp_path):
    requests = []

    def request_json(api_url, path, **kwargs):
        requests.append((path, kwargs))
        return {"principal": {"role": "human"}}

    monkeypatch.setattr("provena.cli.request_json", request_json)
    _ensure_console_reviewer(
        "http://127.0.0.1:8000",
        tmp_path,
        {"BOOTSTRAP_TOKEN": "bootstrap", "PROVENA_API_KEY": "reviewer", "PROVENA_SCOPE_ID": "scope"},
        {"PROVENA_API_KEY": "agent", "PROVENA_SCOPE_ID": "scope", "PROVENA_ORG_ID": "organization"},
    )

    assert len(requests) == 1
    assert requests[0][0] == "/operator/context?scope_id=scope"


def test_quickstart_replaces_invalid_console_credential(monkeypatch, tmp_path):
    env_path = tmp_path / ".env"
    env_path.write_text("BOOTSTRAP_TOKEN=bootstrap\nPROVENA_API_KEY=stale\nPROVENA_SCOPE_ID=scope\n")
    requests = []

    def request_json(api_url, path, **kwargs):
        requests.append((path, kwargs))
        if path.startswith("/operator/context"):
            raise RuntimeError("invalid API key")
        return {"api_key": "new-reviewer"}

    monkeypatch.setattr("provena.cli.request_json", request_json)
    _ensure_console_reviewer(
        "http://127.0.0.1:8000",
        tmp_path,
        {"BOOTSTRAP_TOKEN": "bootstrap", "PROVENA_API_KEY": "stale", "PROVENA_SCOPE_ID": "scope"},
        {"PROVENA_API_KEY": "agent", "PROVENA_SCOPE_ID": "scope", "PROVENA_ORG_ID": "organization"},
    )

    assert requests[1][0] == "/organizations/organization/credentials"
    assert requests[1][1]["headers"] == {"X-Bootstrap-Token": "bootstrap"}
    assert "PROVENA_API_KEY=new-reviewer" in env_path.read_text()


def test_quickstart_dispatches_selected_host_installer(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr("provena.cli.require_local_tools", lambda client: calls.append(("tools", client)))
    monkeypatch.setattr("provena.cli.prepare_release", lambda version, state_dir: {"BOOTSTRAP_TOKEN": "bootstrap"})
    monkeypatch.setattr("provena.cli.start_core", lambda state_dir, deployment: None)
    monkeypatch.setattr(
        "provena.cli._existing_quickstart_connection",
        lambda api_url, client: {
            "PROVENA_API_KEY": "agent-key",
            "PROVENA_SCOPE_ID": str(uuid4()),
            "PROVENA_ORG_ID": str(uuid4()),
        },
    )
    monkeypatch.setattr("provena.cli._ensure_console_reviewer", lambda *args: None)
    monkeypatch.setattr("provena.cli.installed_mcp_command", lambda: "/bin/provena-mcp")
    monkeypatch.setattr("provena.cli.installed_command", lambda name: f"/bin/{name}")
    monkeypatch.setattr(
        "provena.cli.install_host",
        lambda host, *args, **kwargs: calls.append(("install", host)) or {"connection_file": "/config/claude.json"},
    )
    monkeypatch.setattr("provena.cli.host_ollama_models", lambda: None)
    monkeypatch.setattr("provena.cli.start_memory_and_console", lambda state_dir, mode: calls.append(("models", mode)))
    monkeypatch.setattr("provena.cli.wait_until_ready", lambda api_url: None)

    result = _quickstart_command(
        Namespace(client="claude", state_dir=str(tmp_path), organization="Local development", project="provena-demo")
    )

    assert result == 0
    assert ("tools", "claude") in calls
    assert ("install", "claude") in calls
    assert ("models", "background") in calls


def test_quickstart_falls_back_to_the_ollama_container_when_host_ollama_is_unreachable(monkeypatch, tmp_path, capsys):
    from provena.cli import _start_models

    modes = []
    monkeypatch.setattr("provena.cli.start_memory_and_console", lambda state_dir, mode: modes.append(mode))
    monkeypatch.setattr("provena.cli.wait_until_ready", lambda api_url: None)
    monkeypatch.setattr("provena.cli.api_reaches_ollama", lambda state_dir: False)
    monkeypatch.setattr("provena.cli.pull_host_models_in_background", lambda state_dir, models: False)

    assert _start_models(tmp_path, "host", {"qwen2.5:1.5b", "nomic-embed-text:latest"}) == "background"
    assert modes == ["host", "background"]
    assert "OLLAMA_HOST=0.0.0.0" in capsys.readouterr().out


def test_quickstart_keeps_host_ollama_when_the_container_reaches_it(monkeypatch, tmp_path, capsys):
    from provena.cli import _start_models

    modes = []
    monkeypatch.setattr("provena.cli.start_memory_and_console", lambda state_dir, mode: modes.append(mode))
    monkeypatch.setattr("provena.cli.wait_until_ready", lambda api_url: None)
    monkeypatch.setattr("provena.cli.api_reaches_ollama", lambda state_dir: True)
    pulled = []
    monkeypatch.setattr("provena.cli.pull_host_models_in_background", lambda state_dir, models: pulled.extend(models) or True)

    assert _start_models(tmp_path, "host", {"nomic-embed-text:latest"}) == "host"
    assert modes == ["host"]
    assert pulled == ["qwen2.5:1.5b"]


def test_catch_up_repeats_batches_until_nothing_is_pending(monkeypatch, tmp_path, capsys):
    from provena.cli import _catch_up_command

    scope_id = str(uuid4())
    responses = iter([
        {"extracted_events": 25, "still_failing_events": 0, "embedded_claims": 25, "more_pending": True},
        {"extracted_events": 3, "still_failing_events": 1, "embedded_claims": 2, "more_pending": False},
    ])
    requests = []
    monkeypatch.setattr("provena.cli.request_json", lambda url, path, **kwargs: requests.append((url, path, kwargs)) or next(responses))
    config = tmp_path / "claude.json"
    config.write_text(json.dumps({"api_url": "http://memory.test", "api_key": "agent-key", "scope_id": scope_id, "agent_host": "claude"}))

    assert _catch_up_command(Namespace(host=None, config=str(config), api_url="http://ignored", max_batches=10)) == 0

    assert [path for _, path, _ in requests] == [f"/scopes/{scope_id}/catch-up"] * 2
    assert requests[0][0] == "http://memory.test" and requests[0][2]["headers"] == {"X-API-Key": "agent-key"}
    summary = json.loads(capsys.readouterr().out)
    assert summary == {"status": "done", "extracted_events": 28, "still_failing_events": 1, "embedded_claims": 27, "embedding_error": None}


def test_catch_up_explains_missing_host_setup(monkeypatch, tmp_path):
    from provena.cli import _catch_up_command

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    with pytest.raises(RuntimeError, match="provena quickstart claude --plugin"):
        _catch_up_command(Namespace(host="claude", config=None, api_url="http://127.0.0.1:8000", max_batches=1))


def test_quickstart_reuses_a_valid_connection_from_another_host(monkeypatch, tmp_path):
    scope_id = str(uuid4())
    config_directory = tmp_path / "provena"
    config_directory.mkdir()
    (config_directory / "codex.json").write_text(
        json.dumps(
            {
                "api_url": "http://127.0.0.1:8000",
                "api_key": "shared-agent-key",
                "scope_id": scope_id,
                "agent_host": "codex",
            }
        )
    )
    monkeypatch.setattr("provena.cli.default_config_home", lambda: tmp_path)
    monkeypatch.setattr(
        "provena.cli.request_json",
        lambda api_url, path, **kwargs: {"organization": {"id": "organization-id"}},
    )

    existing = _existing_quickstart_connection("http://127.0.0.1:8000", "claude")

    assert existing == {
        "PROVENA_API_URL": "http://127.0.0.1:8000",
        "PROVENA_API_KEY": "shared-agent-key",
        "PROVENA_SCOPE_ID": scope_id,
        "PROVENA_AGENT_HOST": "codex",
        "PROVENA_ORG_ID": "organization-id",
    }


def test_status_reports_memory_model_readiness_and_tolerates_older_servers(monkeypatch, capsys):
    from provena.cli import _status_command

    monkeypatch.setattr("provena.cli.claude_duplicate_capture", lambda: False)
    answers = {"/health": {"status": "ok"}, "/ready": {"status": "ready"}, "/intelligence": {"provider": "configured", "ready": False}}
    monkeypatch.setattr("provena.cli.request_json", lambda url, path, **kwargs: answers[path])
    assert _status_command(Namespace(api_url="http://127.0.0.1:8000")) == 0
    assert json.loads(capsys.readouterr().out)["memory_models"] == {"provider": "configured", "ready": False}

    def older_server(url, path, **kwargs):
        if path == "/intelligence":
            raise RuntimeError("Provena returned HTTP 404 for /intelligence")
        return answers[path]

    monkeypatch.setattr("provena.cli.request_json", older_server)
    assert _status_command(Namespace(api_url="http://127.0.0.1:8000")) == 0
    assert json.loads(capsys.readouterr().out)["memory_models"]["ready"] is None
