"""`zen setup` must never print a saved secret, and pressing Enter must still keep it."""

import re
from unittest.mock import patch

import pytest
from click.testing import CliRunner

from zen_cli import main

SAVED = {
    "GEMINI_API_KEY": "fake-gemini-0123456789-abcdefghij",
    "OPENAI_API_KEY": "fake-openai-0123456789-abcdefghij",
    "ANTHROPIC_API_KEY": "fake-claude-0123456789-abcdefghij",
    "XAI_API_KEY": "fake-grokxx-0123456789-abcdefghij",
    "OPENROUTER_API_KEY": "fake-router-0123456789-abcdefghij",
    "ZEN_STORAGE_TYPE": "redis",
    "REDIS_PASSWORD": "fake-redis-password",
}
# Gemini, OpenAI, optional keys?, three optional keys, storage, Redis host/port/db/password/prefix, save?
KEEP_EVERYTHING = ["", "", "y", "", "", "", "", "", "", "", "", "", "y"]


@pytest.fixture
def run_setup(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("".join(f'{name}="{value}"\n' for name, value in SAVED.items()))

    def run(answers):
        # The registration step runs the real `claude` program, which is outside zen
        with (
            patch.object(main, "zen_config_dir", tmp_path),
            patch.object(main, "env_file", env_file),
            patch.object(main, "_setup_mcp_registration"),
        ):
            result = CliRunner().invoke(main.cli, ["setup"], input="\n".join(answers) + "\n")
        assert result.exit_code == 0, result.output
        return result.output, dict(re.findall(r'^(\w+)="(.*)"$', env_file.read_text(), re.M))

    return run


def test_saved_secrets_are_not_printed_and_enter_keeps_them(run_setup):
    output, saved = run_setup(KEEP_EVERYTHING)
    unwrapped = output.replace("\n", "")
    for name, value in SAVED.items():
        if name != "ZEN_STORAGE_TYPE":
            assert value not in unwrapped, name
    assert "fake-g...efghij" in unwrapped  # the masked form still shows which key is saved
    assert SAVED.items() <= saved.items()


def test_a_typed_key_replaces_the_saved_one(run_setup):
    _, saved = run_setup(["fake-new-gemini-key-0123456789", *KEEP_EVERYTHING[1:]])
    assert saved["GEMINI_API_KEY"] == "fake-new-gemini-key-0123456789"
    assert saved["OPENAI_API_KEY"] == SAVED["OPENAI_API_KEY"]
