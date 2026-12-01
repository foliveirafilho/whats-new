"""The minimal auth settings bin/run.sh passes to claude via --settings (it runs with --restricted, which ignores
~/.claude/settings.json). Runs the AUTH_FILTER / AUTH_JSON jq programs from run.sh itself on fake settings, so the
script and the test can't drift. No network, no real credential: the token below is a placeholder."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

RUN_SH = Path(__file__).resolve().parent.parent / "bin" / "run.sh"
TOKEN = "placeholder-token-0123456789"
BASE = "https://gateway.example.invalid"

pytestmark = pytest.mark.skipif(shutil.which("jq") is None, reason="jq not installed")


def _jq_program(name: str) -> str:
    m = re.search(rf"^{name}='(.*?)'$", RUN_SH.read_text(), re.S | re.M)
    assert m, f"{name} not found in run.sh"
    return m.group(1)


def _jq(program: str, settings: dict, tmp_path: Path, *flags: str) -> subprocess.CompletedProcess:
    f = tmp_path / "settings.json"
    f.write_text(json.dumps(settings))
    return subprocess.run(["jq", *flags, program, str(f)], capture_output=True, text=True)


def _passes(settings, tmp_path) -> bool:
    return _jq(_jq_program("AUTH_FILTER"), settings, tmp_path, "-e").returncode == 0


def _auth(settings, tmp_path) -> dict:
    r = _jq(_jq_program("AUTH_JSON"), settings, tmp_path)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_pool_mode_keeps_api_key_helper_and_base_url_only(tmp_path):
    s = {"apiKeyHelper": "/path/to/helper", "env": {"ANTHROPIC_BASE_URL": BASE, "OTHER_SECRET": "x"}}
    assert _passes(s, tmp_path)
    assert _auth(s, tmp_path) == {"apiKeyHelper": "/path/to/helper", "env": {"ANTHROPIC_BASE_URL": BASE}}


def test_sia_mode_passes_the_token_and_base_url_without_api_key_helper(tmp_path):
    s = {"env": {"ANTHROPIC_AUTH_TOKEN": TOKEN, "ANTHROPIC_BASE_URL": BASE, "OTHER_SECRET": "x"}}
    assert _passes(s, tmp_path)
    out = _auth(s, tmp_path)
    assert out == {"env": {"ANTHROPIC_AUTH_TOKEN": TOKEN, "ANTHROPIC_BASE_URL": BASE}}
    assert "apiKeyHelper" not in out  # no "apiKeyHelper": null


def test_api_key_also_counts_as_a_credential(tmp_path):
    s = {"env": {"ANTHROPIC_API_KEY": TOKEN}}
    assert _passes(s, tmp_path)
    assert _auth(s, tmp_path) == {"env": {"ANTHROPIC_API_KEY": TOKEN}}


@pytest.mark.parametrize("settings", [
    {"env": {"ANTHROPIC_BASE_URL": BASE}},          # base URL alone does not authenticate (case C of #1020)
    {"env": {"ANTHROPIC_AUTH_TOKEN": ""}},
    {"env": {"ANTHROPIC_AUTH_TOKEN": 123}},
    {"apiKeyHelper": ""},
    {},
])
def test_no_credential_means_no_settings(settings, tmp_path):
    assert not _passes(settings, tmp_path)


def test_run_sh_writes_the_auth_file_with_umask_077_and_never_echoes_it():
    text = RUN_SH.read_text()
    assert '(umask 077 && jq "$AUTH_JSON" "$USER_SETTINGS" >"$AUTH_SETTINGS")' in text
    assert 'CLAUDE_CMD+=(--settings "$AUTH_SETTINGS")' in text
    assert not re.search(r"(echo|printf|log)[^\n]*AUTH_SETTINGS\b(?!\")", text)
