"""Choosing the harness mode from CONSTELLATION_HARNESS."""

import pytest

from constellation.harness.runtime.claude_code import ClaudeCodeRuntime
from constellation.harness.runtime.claude_sdk import ClaudeSDKRuntime
from constellation.harness.runtime.select import runtime_from_env


def test_default_is_claude_code():
    assert isinstance(runtime_from_env({}), ClaudeCodeRuntime)


def test_claude_sdk_selectable():
    assert isinstance(runtime_from_env({"CONSTELLATION_HARNESS": "claude-sdk"}), ClaudeSDKRuntime)


def test_binary_override():
    assert runtime_from_env({"CONSTELLATION_CLAUDE_BIN": "/opt/claude"}).binary == "/opt/claude"


def test_unknown_mode_rejected():
    with pytest.raises(ValueError, match="claude-code or claude-sdk"):
        runtime_from_env({"CONSTELLATION_HARNESS": "pi"})
