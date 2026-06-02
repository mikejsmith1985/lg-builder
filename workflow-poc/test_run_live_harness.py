# Unit tests for the live-harness launcher's pure helpers.
#
# The launcher's value is in its deterministic, side-effect-free building blocks:
# parsing team.env, assembling the SimHITL demo environment, validating that the
# vault-injected secrets are present, ordering the process specs, and polling the
# admin API health endpoint. Subprocess spawning itself is a thin integration shell
# exercised live; everything below is unit-tested with injected fakes (<10ms each).

import pytest

import run_live_harness as harness


# ── parse_env_file ─────────────────────────────────────────────────────────────


def test_parse_env_file_reads_simple_key_value_pairs():
    parsed_environment = harness.parse_env_file("JIRA_BASE_URL=https://example.atlassian.net\nJIRA_PROJECT_KEY=SBRO\n")
    assert parsed_environment["JIRA_BASE_URL"] == "https://example.atlassian.net"
    assert parsed_environment["JIRA_PROJECT_KEY"] == "SBRO"


def test_parse_env_file_ignores_comments_and_blank_lines():
    parsed_environment = harness.parse_env_file("# a comment\n\nFOO=bar\n   # indented comment\n")
    assert parsed_environment == {"FOO": "bar"}


def test_parse_env_file_preserves_values_containing_equals_signs():
    # Webhook URLs and tokens routinely contain '=' in their query/padding; only the
    # first '=' delimits the key, so the remainder must survive intact.
    parsed_environment = harness.parse_env_file("DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/1/abc==def\n")
    assert parsed_environment["DISCORD_WEBHOOK_URL"] == "https://discord.com/api/webhooks/1/abc==def"


def test_parse_env_file_strips_surrounding_quotes_and_whitespace():
    parsed_environment = harness.parse_env_file('NAME = "quoted value" \n')
    assert parsed_environment["NAME"] == "quoted value"


# ── assemble_demo_environment ──────────────────────────────────────────────────


def test_assemble_demo_environment_sets_required_simhitl_toggles():
    config = harness.HarnessConfig(python_executable="python")
    assembled = harness.assemble_demo_environment(base_environment={}, config=config)
    assert assembled["SIM_HITL_MODE"] == "true"
    assert assembled["DISCORD_TEST_ALLOW_BOT_REPLIES"] == "true"
    # The bridge reads poc-chat as DBAI-TestBot and the testbot posts as DBAI-TestBot, so the
    # bridge must accept self-identity replies or the testbot's answers are dropped.
    assert assembled["DISCORD_ALLOW_SELF_REPLY"] == "true"
    assert assembled["DISCORD_CHANNEL_ID"] == harness.DISCORD_POC_CHANNEL_ID
    assert assembled["DISCORD_ESCALATION_CHANNEL_ID"] == harness.DISCORD_ESCALATION_CHANNEL_ID


def test_assemble_demo_environment_maps_demo_defect_flag_to_string():
    defect_on_config = harness.HarnessConfig(python_executable="python", introduce_demo_defect=True)
    defect_off_config = harness.HarnessConfig(python_executable="python", introduce_demo_defect=False)
    assert harness.assemble_demo_environment({}, defect_on_config)["DEMO_INTRODUCE_BUG"] == "true"
    assert harness.assemble_demo_environment({}, defect_off_config)["DEMO_INTRODUCE_BUG"] == "false"


def test_assemble_demo_environment_maps_sim_build_flag_to_string():
    sim_build_config = harness.HarnessConfig(python_executable="python", sim_build_mode=True)
    assert harness.assemble_demo_environment({}, sim_build_config)["SIM_BUILD_MODE"] == "true"


def test_assemble_demo_environment_maps_testbot_responds_flag_to_string():
    happy_path_config = harness.HarnessConfig(python_executable="python", testbot_responds=True)
    escalation_config = harness.HarnessConfig(python_executable="python", testbot_responds=False)
    assert harness.assemble_demo_environment({}, happy_path_config)["SIM_HITL_TESTBOT_RESPONDS"] == "true"
    assert harness.assemble_demo_environment({}, escalation_config)["SIM_HITL_TESTBOT_RESPONDS"] == "false"


def test_assemble_demo_environment_preserves_base_secrets_without_overwriting():
    # Vault-injected secrets already present in the base environment must pass through
    # untouched — the launcher layers demo config on top, it never blanks a token.
    base_environment = {"DBAI_TESTBOT": "token-aaa", "JIRA_API_TOKEN": "jira-bbb"}
    config = harness.HarnessConfig(python_executable="python")
    assembled = harness.assemble_demo_environment(base_environment, config)
    assert assembled["DBAI_TESTBOT"] == "token-aaa"
    assert assembled["JIRA_API_TOKEN"] == "jira-bbb"


def test_assemble_demo_environment_does_not_overwrite_caller_provided_escalation_webhook():
    base_environment = {"DISCORD_ESCALATION_WEBHOOK_URL": "https://discord.com/api/webhooks/escalation"}
    config = harness.HarnessConfig(python_executable="python")
    assembled = harness.assemble_demo_environment(base_environment, config)
    assert assembled["DISCORD_ESCALATION_WEBHOOK_URL"] == "https://discord.com/api/webhooks/escalation"


# ── find_missing_required_secrets ──────────────────────────────────────────────


def test_find_missing_required_secrets_reports_all_absent_secrets():
    missing_secret_names = harness.find_missing_required_secrets({})
    assert "DBAI_TESTBOT" in missing_secret_names
    assert "DBAI_BOSSBOT" in missing_secret_names


def test_find_missing_required_secrets_accepts_any_supported_llm_key():
    # The runner accepts Anthropic, OpenAI, or Gemini — exactly one is sufficient.
    environment_with_one_llm_key = {
        "DBAI_TESTBOT": "x",
        "DBAI_BOSSBOT": "y",
        "JIRA_API_TOKEN": "j",
        "OPENAI_API_KEY": "k",
    }
    assert harness.find_missing_required_secrets(environment_with_one_llm_key) == []


def test_find_missing_required_secrets_flags_missing_llm_key():
    environment_without_llm_key = {"DBAI_TESTBOT": "x", "DBAI_BOSSBOT": "y", "JIRA_API_TOKEN": "j"}
    missing_secret_names = harness.find_missing_required_secrets(environment_without_llm_key)
    assert any("LLM" in name or "API_KEY" in name for name in missing_secret_names)


def test_find_missing_required_secrets_treats_blank_values_as_missing():
    environment_with_blank_token = {"DBAI_TESTBOT": "  ", "DBAI_BOSSBOT": "y", "JIRA_API_TOKEN": "j", "ANTHROPIC_API_KEY": "k"}
    assert "DBAI_TESTBOT" in harness.find_missing_required_secrets(environment_with_blank_token)


# ── build_process_specs ────────────────────────────────────────────────────────


def test_build_process_specs_orders_admin_api_first():
    specs = harness.build_process_specs(harness.HarnessConfig(python_executable="python"))
    assert specs[0].name == "admin-api"


def test_build_process_specs_includes_both_bot_personas_and_three_runners():
    specs = harness.build_process_specs(harness.HarnessConfig(python_executable="python"))
    spec_names = [spec.name for spec in specs]
    assert "simhitl-testbot" in spec_names
    assert "simhitl-bossbot" in spec_names
    assert "intake-runner" in spec_names
    assert "build-runner" in spec_names
    assert "production-runner" in spec_names


def test_build_process_specs_assigns_distinct_bot_roles():
    specs = {spec.name: spec for spec in harness.build_process_specs(harness.HarnessConfig(python_executable="python"))}
    assert specs["simhitl-testbot"].environment_overlay["SIM_HITL_BOT_ROLE"] == "testbot"
    assert specs["simhitl-bossbot"].environment_overlay["SIM_HITL_BOT_ROLE"] == "bossbot"


def test_build_process_specs_uses_configured_python_executable_and_port():
    config = harness.HarnessConfig(python_executable="/custom/python", admin_api_port=8123)
    specs = {spec.name: spec for spec in harness.build_process_specs(config)}
    assert specs["admin-api"].command[0] == "/custom/python"
    assert "8123" in specs["admin-api"].command


def test_build_process_specs_gives_every_process_a_unique_log_filename():
    specs = harness.build_process_specs(harness.HarnessConfig(python_executable="python"))
    log_filenames = [spec.log_filename for spec in specs]
    assert len(log_filenames) == len(set(log_filenames))


# ── wait_for_http_ok ───────────────────────────────────────────────────────────


def test_wait_for_http_ok_returns_true_when_endpoint_responds():
    def fake_http_get(_url):
        return 200

    assert harness.wait_for_http_ok("http://x", timeout_seconds=5, http_get=fake_http_get, sleep=lambda _s: None) is True


def test_wait_for_http_ok_retries_until_endpoint_comes_up():
    call_counter = {"count": 0}

    def fake_http_get(_url):
        # Fail the first two polls (connection refused), then succeed — mimics the
        # API process still binding its port.
        call_counter["count"] += 1
        if call_counter["count"] < 3:
            raise ConnectionError("not up yet")
        return 200

    elapsed_seconds = {"total": 0.0}

    def fake_sleep(seconds):
        elapsed_seconds["total"] += seconds

    assert harness.wait_for_http_ok("http://x", timeout_seconds=10, http_get=fake_http_get, sleep=fake_sleep) is True
    assert call_counter["count"] == 3


def test_wait_for_http_ok_returns_false_when_timeout_is_exceeded():
    def always_refused(_url):
        raise ConnectionError("never up")

    elapsed_seconds = {"total": 0.0}

    def fake_sleep(seconds):
        elapsed_seconds["total"] += seconds

    # A monotonic clock that advances by the sleep amount so the loop terminates
    # deterministically without real wall-clock waiting.
    def fake_clock():
        return elapsed_seconds["total"]

    result = harness.wait_for_http_ok(
        "http://x",
        timeout_seconds=3,
        http_get=always_refused,
        sleep=fake_sleep,
        clock=fake_clock,
    )
    assert result is False
