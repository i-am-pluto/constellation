from constellation.harness.runtime.model_access import model_access

FAKE = "sk-ant-FAKE"


def _no_leak(a, *secrets):
    out = a.message + repr(a) + str(a.missing)
    for s in secrets:
        assert s not in out


def test_key_only():
    a = model_access({"ANTHROPIC_API_KEY": FAKE})
    assert a.ok and a.provider == "anthropic" and a.sdk_env() == {"ANTHROPIC_API_KEY": FAKE}
    _no_leak(a, FAKE)


def test_gateway_first_and_env_shape():
    """Any Anthropic-compatible gateway: base URL plus bearer token, preferred over a plain key."""
    a = model_access({"ANTHROPIC_BASE_URL": "https://gw.example.test", "ANTHROPIC_AUTH_TOKEN": "tok-FAKE",
                      "ANTHROPIC_API_KEY": FAKE})
    assert a.provider == "gateway"
    assert a.sdk_env() == {"ANTHROPIC_BASE_URL": "https://gw.example.test", "ANTHROPIC_AUTH_TOKEN": "tok-FAKE",
                           "ANTHROPIC_API_KEY": ""}
    _no_leak(a, "tok-FAKE", FAKE)


def test_gateway_needs_both_url_and_token():
    assert model_access({"ANTHROPIC_AUTH_TOKEN": "tok-FAKE"}).provider is None
    assert model_access({"ANTHROPIC_BASE_URL": "https://gw.example.test"}).provider is None


def test_claude_login_file_is_not_a_provider(tmp_path):
    """Reading Claude Code's own login file is not supported: claude-code mode uses the CLI's login instead."""
    f = tmp_path / ".credentials.json"
    f.write_text("{}")
    assert not model_access({"CONSTELLATION_AUTH_MODE": "claude_login", "CONSTELLATION_MCP_CREDENTIALS": str(f),
                             "HOME": str(tmp_path)}).ok


def test_bedrock_complete():
    env = {"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_REGION": "us-east-1", "AWS_ACCESS_KEY_ID": "AKIAFAKE", "AWS_SECRET_ACCESS_KEY": "secret-FAKE"}
    a = model_access(env)
    assert a.ok and a.provider == "bedrock"
    assert a.sdk_env() == {"CLAUDE_CODE_USE_BEDROCK": "1", **{k: v for k, v in env.items() if k != "CLAUDE_CODE_USE_BEDROCK"}}
    _no_leak(a, "AKIAFAKE", "secret-FAKE")
    assert model_access({"CLAUDE_CODE_USE_BEDROCK": "true", "AWS_REGION": "eu-west-1", "AWS_PROFILE": "p"}).ok
    assert model_access({"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_REGION": "eu-west-1", "AWS_BEARER_TOKEN_BEDROCK": "b-FAKE"}).ok


def test_bedrock_without_region():
    a = model_access({"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_PROFILE": "p"})
    assert not a.ok and a.provider is None and a.missing == ["AWS_REGION"]
    _no_leak(a)


def test_bedrock_without_credentials():
    a = model_access({"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_REGION": "us-east-1", "AWS_ACCESS_KEY_ID": "AKIAFAKE"})
    assert not a.ok and len(a.missing) == 1
    _no_leak(a, "AKIAFAKE")


def test_vertex():
    a = model_access({"CLAUDE_CODE_USE_VERTEX": "1", "ANTHROPIC_VERTEX_PROJECT_ID": "proj-fake", "CLOUD_ML_REGION": "us-east5"})
    assert a.ok and a.provider == "vertex" and a.sdk_env()["CLAUDE_CODE_USE_VERTEX"] == "1"
    b = model_access({"CLAUDE_CODE_USE_VERTEX": "1"})
    assert not b.ok and b.missing == ["ANTHROPIC_VERTEX_PROJECT_ID", "CLOUD_ML_REGION"]


def test_nothing():
    a = model_access({})
    assert not a.ok and a.provider is None and a.sdk_env() == {}
    for name in ("ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY", "CLAUDE_CODE_USE_BEDROCK", "AWS_REGION", "CLAUDE_CODE_USE_VERTEX"):
        assert name in a.message
    assert "Layers 1 and 3" in a.message or "layers 1 and 3" in a.message.lower()


def test_defaults_to_os_environ(monkeypatch):
    for k in ("ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE)
    a = model_access()
    assert a.provider == "anthropic"
    _no_leak(a, FAKE)
