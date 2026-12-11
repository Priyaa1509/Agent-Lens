"""Policies, configuration, rule packs, and the error catalog."""

from __future__ import annotations

import pytest

from agentlens.config import Config, load_config
from agentlens.errors import ERROR_CATALOG, WARNING_CATALOG, AgentLensError
from agentlens.explain import explain_code
from agentlens.policy import TEMPLATE_NAMES, load_policy, policy_warnings, template_text
from agentlens.rules import load_rule_pack
from tests.conftest import REPO_ROOT


# ---------------------------------------------------------------- errors
@pytest.mark.parametrize("code", sorted(ERROR_CATALOG))
def test_every_error_has_all_four_parts(code):
    rendered = AgentLensError(code, "something broke", "file.json line 3").render()
    for label in ("What:", "Where:", "Why:", "Next:"):
        line = next(line for line in rendered.splitlines() if line.strip().startswith(label))
        assert len(line.split(":", 1)[1].strip()) > 5, (code, label)
    assert code in rendered


def test_unknown_error_code_is_a_bug():
    with pytest.raises(KeyError):
        AgentLensError("AL-E999", "x")


@pytest.mark.parametrize("code", sorted([*ERROR_CATALOG, *WARNING_CATALOG]))
def test_every_code_is_documented(code):
    assert code in (REPO_ROOT / "docs" / "errors.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------- policies
@pytest.mark.parametrize("name", TEMPLATE_NAMES)
def test_templates_are_valid_policies(tmp_path, name):
    path = tmp_path / f"{name}.yaml"
    path.write_text(template_text(name), encoding="utf-8")
    policy = load_policy(path)
    assert policy.policy_id == name and policy_warnings(policy) == []
    assert template_text(name).startswith("#")  # templates explain themselves


def test_unknown_policy_field_is_an_error_with_line(tmp_path):
    path = tmp_path / "p.yaml"
    path.write_text('schema_version: "1.0"\npolicy_id: x\nforbiden_tools: [a]\n', encoding="utf-8")
    with pytest.raises(AgentLensError) as excinfo:
        load_policy(path)
    assert excinfo.value.code == "AL-E021"
    assert "forbiden_tools: unknown field" in excinfo.value.what and "line 3" in excinfo.value.where


def test_yaml_syntax_error_has_line(tmp_path):
    path = tmp_path / "p.yaml"
    path.write_text('schema_version: "1.0"\npolicy_id: [unclosed\n', encoding="utf-8")
    with pytest.raises(AgentLensError) as excinfo:
        load_policy(path)
    assert excinfo.value.code == "AL-E020" and "line" in excinfo.value.where


def test_yaml_cannot_construct_python_objects(tmp_path):
    path = tmp_path / "evil.yaml"
    path.write_text(
        'schema_version: "1.0"\npolicy_id: !!python/object/apply:os.system ["echo hi"]\n',
        encoding="utf-8",
    )
    with pytest.raises(AgentLensError) as excinfo:
        load_policy(path)
    assert excinfo.value.code == "AL-E020"


def test_policy_mistakes_are_warned(write_policy):
    policy = load_policy(
        write_policy(
            allowed_tools=["a", "b", "b"], forbidden_tools=["a"], required_tools=["a", "c"]
        )
    )
    warnings = " ".join(policy_warnings(policy, observed_tools={"a"}))
    assert "both allowed and forbidden" in warnings
    assert "both required and forbidden" in warnings
    assert "'c' is not in allowed_tools" in warnings or "Required tool 'c'" in warnings
    assert "more than once" in warnings
    assert "'b' never appears" in warnings


def test_unknown_template():
    with pytest.raises(AgentLensError) as excinfo:
        template_text("basic")
    assert excinfo.value.code == "AL-E050"


def test_unsupported_policy_version(write_policy):
    with pytest.raises(AgentLensError) as excinfo:
        load_policy(write_policy(schema_version="2.0"))
    assert excinfo.value.code == "AL-E021"


# ---------------------------------------------------------------- config
def test_no_config_file_is_fine(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config, raw, path = load_config()
    assert config == Config() and raw == {} and path is None


def test_unknown_config_key_suggests_the_nearest(tmp_path):
    path = tmp_path / "agentlens.toml"
    path.write_text('[analysis]\npolcy = "p.yaml"\n', encoding="utf-8")
    with pytest.raises(AgentLensError) as excinfo:
        load_config(path)
    assert excinfo.value.code == "AL-E030" and "Did you mean 'policy'?" in excinfo.value.what


def test_invalid_regex_in_config(tmp_path):
    path = tmp_path / "agentlens.toml"
    path.write_text('[redaction]\nextra_patterns = ["(unclosed"]\n', encoding="utf-8")
    with pytest.raises(AgentLensError) as excinfo:
        load_config(path)
    assert excinfo.value.code == "AL-E030"


def test_unknown_rule_in_config_is_rejected(write_trace):
    from agentlens.analysis import analyze_trace
    from agentlens.config import RulesSettings

    with pytest.raises(AgentLensError) as excinfo:
        analyze_trace(write_trace([]), config=Config(rules=RulesSettings(disabled=["SEC-999"])))
    assert excinfo.value.code == "AL-E030"


# ---------------------------------------------------------------- rule packs
def test_baseline_pack_is_valid():
    pack = load_rule_pack()
    assert pack.pack_id == "baseline" and len(pack.rules) == 13


def test_unknown_detector_is_rejected(tmp_path):
    path = tmp_path / "pack.yaml"
    text = (REPO_ROOT / "src/agentlens/rules/packs/baseline.yaml").read_text(encoding="utf-8")
    path.write_text(
        text.replace("detector: possible_loop", "detector: os.system"), encoding="utf-8"
    )
    with pytest.raises(AgentLensError) as excinfo:
        load_rule_pack(path)
    assert excinfo.value.code == "AL-E060" and "unknown detector" in excinfo.value.what


def test_unknown_rule_parameter_is_rejected(tmp_path):
    path = tmp_path / "pack.yaml"
    text = (REPO_ROOT / "src/agentlens/rules/packs/baseline.yaml").read_text(encoding="utf-8")
    path.write_text(text.replace("min_repeats: 3", "min_repeat: 3"), encoding="utf-8")
    with pytest.raises(AgentLensError) as excinfo:
        load_rule_pack(path)
    assert excinfo.value.code == "AL-E060"


# ---------------------------------------------------------------- explain
@pytest.mark.parametrize("code", ["SEC-002", "sec-002.1", "AL-E001", "AL-W014"])
def test_explain_known_codes(code):
    assert explain_code(code, load_rule_pack())


def test_explain_unknown_code():
    with pytest.raises(AgentLensError) as excinfo:
        explain_code("NOPE-1", load_rule_pack())
    assert excinfo.value.code == "AL-E051"
