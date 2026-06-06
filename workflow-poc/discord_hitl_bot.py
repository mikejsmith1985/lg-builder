"""
Automated Discord SimHITL bot for POC workflow testing.

Runs as one of two distinct personas depending on SIM_HITL_BOT_ROLE:

  testbot  (DBAI-TestBot)  — Product Owner for the NON-escalation path.
                             Watches DISCORD_CHANNEL_ID using the DBAI_TESTBOT token.
                             SBrosWorkflowPOC contacts this channel for normal HITL requests.

  bossbot  (DBAI-BossBot)  — Senior PO / escalation authority.
                             Watches DISCORD_ESCALATION_CHANNEL_ID using the DBAI_BOSSBOT token.
                             SmithBrosWorkflow2 contacts this channel when the SLA for the
                             original PO request was not met.

POC-ONLY tool. Whether it AUTO-ANSWERS is governed live by the admin-console SimHITL toggle
(Runtime → Simulated HITL), re-read per checkpoint — NOT by a deploy-time env flag. The process
starts whenever it has bot credentials and stays connected but dormant, answering only while the
operator has the toggle ON, so an operator can switch between simulated and real-human HITL from
the console with no redeploy. With no credentials configured it exits cleanly.

The reply dictionaries (_TESTBOT_STAGE_REPLIES, _BOSSBOT_STAGE_REPLIES) are
defined at module level so unit tests can import and validate them without
starting the bot runtime.  All startup guards and client.run() are gated under
__name__ == "__main__" for the same reason.

Required environment variables:
  SIM_HITL_BOT_ROLE         "testbot" or "bossbot"

  When role = testbot:
    DBAI_TESTBOT             bot token for DBAI-TestBot
    DISCORD_CHANNEL_ID       channel ID to watch

  When role = bossbot:
    DBAI_BOSSBOT             bot token for DBAI-BossBot
    DISCORD_ESCALATION_CHANNEL_ID  channel ID to watch

Optional:
  SIM_PR_URL_BASE            base URL for fake PR links
                             (default: https://github.com/sim-hitl/pr)

Usage:
  SIM_HITL_BOT_ROLE=testbot DBAI_TESTBOT=<token> DISCORD_CHANNEL_ID=<id> python discord_hitl_bot.py
  SIM_HITL_BOT_ROLE=bossbot DBAI_BOSSBOT=<token> DISCORD_ESCALATION_CHANNEL_ID=<id> python discord_hitl_bot.py
"""

from __future__ import annotations

import os
import re
import sys
from typing import Any, Optional

import discord

# ── Message parsing patterns ──────────────────────────────────────────────────

# Build/production checkpoints: Stage: `name` | Checkpoint: `id`
_STAGE_PATTERN = re.compile(r"Stage:\s*`([^`]+)`\s*\|.*Checkpoint:\s*`([^`]+)`", re.IGNORECASE)

# Intake DoR checkpoints: Checkpoint: `waiting_po_input_...`
_INTAKE_CHECKPOINT_PATTERN = re.compile(r"Checkpoint:\s*`(waiting_po_input_[^`]+)`", re.IGNORECASE)

# Escalation alerts posted by the SLA escalation notifier use a human-readable format
# (🚨 SLA ESCALATION …) that does NOT carry a "Stage: `name`" token. DBAI-BossBot
# recognises this marker, pulls the checkpoint ID, and derives the stage from the
# checkpoint ID prefix so it can pick the correct boss-persona reply.
_ESCALATION_ALERT_MARKER = "SLA ESCALATION"
_ESCALATION_CHECKPOINT_PATTERN = re.compile(r"Checkpoint\s+`([^`]+)`", re.IGNORECASE)

# Matches a single numbered question line: "1. text" or "2) text", with optional leading whitespace.
_NUMBERED_QUESTION_PATTERN = re.compile(r"^\s*\d+[.)]\s+(.+)$", re.MULTILINE)

# Persona instruction injected into every PO-answer prompt.
_PO_PERSONA_INSTRUCTION = (
    "You are the Product Owner who requested this work. "
    "Answer EACH of the following clarifying questions specifically, realistically, "
    "and self-consistently so the development team can proceed. "
    "Keep each answer to ONE concise sentence. "
    "Stay consistent with the original request described above. "
    "The answer should read like a real PO answering — NOT a generic template."
)

# Maps a checkpoint ID prefix to the reply-dictionary stage key. Checkpoint IDs are
# created as "{task_name}_{timestamp}" (e.g. "build_waiting_dev_20260601_064008_514067"),
# so the leading task name identifies the workflow stage. Note the production checkpoint
# prefix ("production_waiting_verify") differs from its reply key ("production_verification").
_CHECKPOINT_PREFIX_TO_STAGE: list[tuple[str, str]] = [
    ("build_waiting_dev", "build_waiting_dev"),
    ("build_waiting_pr_review", "build_waiting_pr_review"),
    ("production_waiting_verify", "production_verification"),
    ("waiting_po_input", "waiting_po_input"),
]


def _derive_stage_from_checkpoint_id(checkpoint_id: str) -> str | None:
    """Return the reply-dictionary stage key for a checkpoint ID, or None if unrecognised."""
    lowered = checkpoint_id.lower()
    for prefix, stage_key in _CHECKPOINT_PREFIX_TO_STAGE:
        if lowered.startswith(prefix):
            return stage_key
    return None


def is_sim_hitl_response_enabled(admin_console_store: Any) -> bool:
    """Return True only when the admin console's SimHITL toggle (sim_hitl_enabled) is on.

    This makes the Runtime → "Simulated HITL" toggle authoritative at runtime: an operator can
    turn auto-responses off (for real human-in-the-loop testing) and the bot goes silent on the
    next checkpoint without needing a restart, even though the bot process keeps running. Fails
    safe — a missing store/config or any read error returns False (stay silent) so a transient
    misread never auto-resolves a checkpoint a human intended to answer.
    """
    if admin_console_store is None:
        return False
    try:
        active_config = admin_console_store.get_active_config()
        if active_config is None or active_config.runtime is None:
            return False
        return bool(active_config.runtime.conversation_policy.sim_hitl_enabled)
    except Exception:
        return False


def _persona_responds(admin_console_store: Any, *, persona: str) -> bool:
    """Read the live per-persona SimHITL auto-respond flag from the admin console.

    persona is 'testbot' or 'bossbot'. Read fresh per checkpoint (like the on/off toggle) so the
    Runtime toggles take effect with no restart — NOT a deploy-time env var. Fails safe to the
    dataclass defaults (TestBot answers, BossBot silent) on any read error."""
    default = persona == "testbot"
    if admin_console_store is None:
        return default
    try:
        active_config = admin_console_store.get_active_config()
        if active_config is None or active_config.runtime is None:
            return default
        policy = active_config.runtime.conversation_policy
        return bool(
            policy.sim_hitl_testbot_responds if persona == "testbot" else policy.sim_hitl_bossbot_responds
        )
    except Exception:
        return default


def testbot_should_answer(admin_console_store: Any) -> bool:
    """True when the primary TestBot (Product Owner) should auto-answer: SimHITL master on AND the
    TestBot per-persona toggle on. Turn the TestBot toggle off to run the escalation test (TestBot
    stays silent → response SLA fires → escalation)."""
    return is_sim_hitl_response_enabled(admin_console_store) and _persona_responds(admin_console_store, persona="testbot")


def bossbot_should_answer(admin_console_store: Any) -> bool:
    """True when the escalation BossBot should auto-answer: SimHITL master on AND the BossBot
    per-persona toggle on."""
    return is_sim_hitl_response_enabled(admin_console_store) and _persona_responds(admin_console_store, persona="bossbot")


# ── PO LLM-answer helpers (pure, unit-testable, no bot runtime required) ─────


def extract_po_questions(checkpoint_message_content: str) -> list[str]:
    """Parse numbered questions from a HITL checkpoint message and return them as plain strings.

    Recognises both "1. question" and "2) question" formats, with optional leading
    whitespace. Returns an empty list when no numbered lines are found so callers can
    decide whether to attempt an LLM call without special-casing None.
    """
    return _NUMBERED_QUESTION_PATTERN.findall(checkpoint_message_content)


def build_po_answer_prompt(
    checkpoint_message_content: str,
    questions: list[str],
) -> str:
    """Compose a Product-Owner persona prompt that asks the LLM to answer specific questions.

    Embeds the full checkpoint message as ticket context so the model can give
    self-consistent answers, then appends each question as a numbered item.
    The instruction cap ("ONE concise sentence") is critical because the text
    client is capped at ~256 output tokens.
    """
    numbered_questions_block = "\n".join(
        f"{index + 1}. {question}" for index, question in enumerate(questions)
    )
    return (
        f"Original ticket / checkpoint context:\n"
        f"{checkpoint_message_content}\n\n"
        f"{_PO_PERSONA_INSTRUCTION}\n\n"
        f"Questions to answer:\n"
        f"{numbered_questions_block}"
    )


def compose_po_reply(
    checkpoint_message_content: str,
    llm_client: Optional[Any],
    fallback_reply: str,
) -> str:
    """Generate a genuine PO answer using the LLM, falling back to a static reply on any failure.

    Returns the fallback immediately when no client is wired in or when the checkpoint
    message contains no numbered questions (so the model would have nothing concrete to
    answer). Any exception thrown by the LLM client is silently swallowed to keep the
    bot alive — the worst outcome is a scripted static reply, not a crash.
    """
    if llm_client is None:
        return fallback_reply

    extracted_questions = extract_po_questions(checkpoint_message_content)
    if not extracted_questions:
        # No questions to answer — static fallback is the most useful response.
        return fallback_reply

    try:
        generated_answer = llm_client.generate_text(
            build_po_answer_prompt(checkpoint_message_content, extracted_questions)
        )
        stripped_answer = (generated_answer or "").strip()
        if stripped_answer:
            return stripped_answer
    except Exception:
        # Any LLM failure (timeout, auth error, empty response) is non-fatal.
        pass

    return fallback_reply


# ── DBAI-TestBot stage replies (primary PO — non-escalation path) ─────────────
# These responses intentionally sound like a real PO so the LLM classifier
# in the reply bridge classifies them correctly on the first pass.
_TESTBOT_STAGE_REPLIES: dict[str, str] = {
    # Developer submits a PR — {pr_url} replaced at runtime with a fake PR link.
    "build_waiting_dev": "{pr_url}",

    # PR reviewer approves with a professional sign-off.
    "build_waiting_pr_review": (
        "Reviewed the implementation — logic looks clean and acceptance criteria are met. "
        "Approved to merge."
    ),

    # Production verifier confirms deployment.
    "production_verification": (
        "Deployment confirmed on the production instance. "
        "App is running and output matches spec. Verified."
    ),

    # PO answers DoR gap questions with concrete requirements.
    # Includes acceptance criteria so the intake validator classifies as APPROVE.
    "waiting_po_input": (
        "Approved. As a Python developer I want a hello world application that demonstrates "
        "basic Python syntax for onboarding. "
        "Business value: reference example for new team members. "
        "Acceptance criteria: "
        "1. The app prints 'Hello, World!' with an exclamation mark. "
        "2. It runs with 'python hello_world.py'. "
        "3. Output font is Courier New size 12 in any GUI wrapper. "
        "System dependencies: Python 3.8+, no third-party packages, no external dependency. "
        "Integration constraints: standalone script, no external API calls, no rate limit needed."
    ),
}

# ── DBAI-BossBot stage replies (escalation PO boss) ──────────────────────────
# These responses have an authoritative override tone to signal that an
# escalation authority — not the primary PO — is responding.
_BOSSBOT_STAGE_REPLIES: dict[str, str] = {
    # Developer escalation — boss grants override to proceed.
    "build_waiting_dev": "{pr_url}",

    # PR escalation — boss provides override approval.
    "build_waiting_pr_review": (
        "Escalation override authorised by DBAI-BossBot. "
        "PR review completed at management level — approved to merge."
    ),

    # Production escalation — boss signs off.
    "production_verification": (
        "Escalation override authorised by DBAI-BossBot. "
        "Production sign-off confirmed at management level. Verified."
    ),

    # Intake DoR escalation — boss provides a complete requirements override including
    # all DoR keywords so the deterministic validator classifies the ticket as ready.
    "waiting_po_input": (
        "DBAI-BossBot escalation override authorised. "
        "As a Python developer I want a hello world application for team onboarding. "
        "Business value: onboarding reference example for new engineering team members. "
        "Acceptance criteria: "
        "1. The app prints 'Hello, World!' with an exclamation mark. "
        "2. It runs with 'python hello_world.py'. "
        "3. Output font is Courier New size 12 in any GUI wrapper. "
        "System dependencies: Python 3.8+, no third-party packages, no external dependency. "
        "Integration constraints: standalone script, no external API calls, no rate limit needed. "
        "Approved to proceed to Jira issue creation."
    ),
}


# ── Bot factory — only instantiated when running as __main__ ─────────────────


def _build_discord_client(
    bot_role: str,
    watched_channel_id: int,
    active_replies: dict[str, str],
    sim_pr_url_base: str,
    bot_display_name: str,
    testbot_responds: bool,
    is_escalation_role: bool,
    po_answer_llm_client: Optional[Any] = None,
    admin_console_store: Any = None,
) -> discord.Client:
    """Create and configure a Discord client for the given role.

    Args:
        testbot_responds: When False, the primary (testbot) persona stays silent on
            standard checkpoint notifications so the response SLA expires and the
            workflow escalates to the boss channel. Ignored for the escalation role.
        is_escalation_role: True for DBAI-BossBot. Enables recognition of the
            SLA-escalation alert format (which differs from standard checkpoint
            notifications) so the boss persona can respond to escalated checkpoints.
        po_answer_llm_client: Optional LLM client used to generate genuine answers to
            the clarifying questions in a waiting_po_input checkpoint. When None, the
            static fallback string from active_replies is used instead.
    """
    intents = discord.Intents.default()
    intents.message_content = True
    client = discord.Client(intents=intents)

    async def _reply_for_stage(
        message: discord.Message, stage_name: str, checkpoint_id: str
    ) -> None:
        """Post the configured persona reply for a resolved stage, or log if none exists.

        For the waiting_po_input stage, attempts a genuine LLM-generated answer using
        compose_po_reply so the simulated PO responds to the actual questions asked.
        All other stages keep the scripted template reply (decisions, not Q&A).
        """
        # Honor the admin-console SimHITL toggle at runtime. When an operator turns SimHITL off
        # (Runtime → Simulated HITL), the bot leaves the checkpoint for a real human to answer —
        # without needing a bot restart. Checked here (the single point both the standard and
        # escalation paths funnel through) and re-read per checkpoint so the toggle is live.
        if not is_sim_hitl_response_enabled(admin_console_store):
            print(
                f"[{bot_display_name}] SimHITL is OFF in the admin console — leaving checkpoint "
                f"'{checkpoint_id}' for a human to answer."
            )
            return

        reply_template = active_replies.get(stage_name)
        if reply_template is None:
            # The message's Stage token is the checkpoint task_name, which for production
            # verification ("production_waiting_verify") differs from the reply-dictionary stage
            # key ("production_verification"). Normalize via the checkpoint-id prefix map so the
            # correct persona reply is found instead of silently skipping the checkpoint.
            normalized_stage_name = _derive_stage_from_checkpoint_id(checkpoint_id)
            if normalized_stage_name and normalized_stage_name != stage_name:
                reply_template = active_replies.get(normalized_stage_name)
                if reply_template is not None:
                    stage_name = normalized_stage_name
        if reply_template is None:
            print(f"[{bot_display_name}] unknown stage '{stage_name}' — no auto-reply configured.")
            return

        if stage_name == "waiting_po_input":
            # Use LLM to answer the specific clarifying questions; fall back to static reply on failure.
            reply_text = compose_po_reply(message.content, po_answer_llm_client, reply_template)
        else:
            # Build/PR/production stages are scripted decisions — keep them exactly as configured.
            reply_text = reply_template.format(pr_url=f"{sim_pr_url_base}/auto-{checkpoint_id[-8:]}")

        await message.reply(reply_text)
        print(
            f"[{bot_display_name}] replied to stage '{stage_name}' "
            f"checkpoint '{checkpoint_id}': {reply_text[:80]}"
        )

    @client.event
    async def on_ready() -> None:
        silent_note = "" if testbot_responds or is_escalation_role else " [SILENT — forcing escalation]"
        print(
            f"[discord-hitl-bot] {bot_display_name} logged in as {client.user} "
            f"— watching channel {watched_channel_id} "
            f"(role={bot_role}; auto-answers only while the admin-console SimHITL toggle is ON){silent_note}"
        )

    @client.event
    async def on_message(message: discord.Message) -> None:
        if message.channel.id != watched_channel_id:
            return
        if message.author == client.user:
            return

        content = message.content

        # ── Escalation-alert path (DBAI-BossBot only) ─────────────────────────
        # The SLA escalation notifier posts a human-readable 🚨 alert without the
        # standard "Stage: `name`" token. Derive the stage from the checkpoint ID
        # so the boss persona can respond to an escalated checkpoint.
        if is_escalation_role and _ESCALATION_ALERT_MARKER in content:
            # The BossBot only auto-answers escalations when the live console mode allows it
            # ('escalation' or 'all') — so 'normal' keeps the boss silent.
            if not bossbot_should_answer(admin_console_store):
                return
            esc_match = _ESCALATION_CHECKPOINT_PATTERN.search(content)
            if not esc_match:
                return
            checkpoint_id = esc_match.group(1).strip()
            stage_name = _derive_stage_from_checkpoint_id(checkpoint_id)
            if stage_name is None:
                print(f"[{bot_display_name}] escalation alert for unrecognised checkpoint '{checkpoint_id}'.")
                return
            await _reply_for_stage(message, stage_name, checkpoint_id)
            return

        # ── Standard checkpoint-notification path (DBAI-TestBot) ──────────────
        # Stay silent so the SLA fires and the checkpoint escalates to the boss channel when EITHER
        # the deploy-time kill switch is off (testbot_responds=False) OR the LIVE console mode is
        # 'escalation'. The console is authoritative + read fresh, so flipping Runtime → SimHITL mode
        # to "Escalation" silences the TestBot with no restart (fixes the dropdown being a no-op).
        if not testbot_responds or not testbot_should_answer(admin_console_store):
            return

        is_build_checkpoint = "HITL Checkpoint" in content
        is_intake_checkpoint = "Workflow paused" in content
        if not is_build_checkpoint and not is_intake_checkpoint:
            return

        stage_match = _STAGE_PATTERN.search(content)
        if stage_match:
            stage_name = stage_match.group(1).lower().strip()
            checkpoint_id = stage_match.group(2).strip()
        else:
            intake_match = _INTAKE_CHECKPOINT_PATTERN.search(content)
            if not intake_match:
                print(
                    f"[{bot_display_name}] checkpoint message found but could not parse stage.\n"
                    f"  content: {content[:120]}"
                )
                return
            stage_name = "waiting_po_input"
            checkpoint_id = intake_match.group(1).strip()

        await _reply_for_stage(message, stage_name, checkpoint_id)

    return client


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    from llm_text_client import build_text_llm_client_from_environment

    # The SimHITL bot's authority is the admin-console toggle (Runtime → Simulated HITL), read live
    # per checkpoint in is_sim_hitl_response_enabled() — NOT a deploy-time env flag. So the process
    # starts whenever it has bot credentials (token + channel, validated below) and stays connected
    # but DORMANT, auto-answering only while the operator has SimHITL switched on. That lets an
    # operator flip between simulated and real-human HITL from the console with no redeploy — the
    # toggle is the single source of truth. With no credentials configured the bot exits cleanly
    # below (supervisor treats that as expected and does not restart-loop it).
    _bot_role = os.getenv("SIM_HITL_BOT_ROLE", "testbot").strip().lower()
    if _bot_role not in ("testbot", "bossbot"):
        print(
            f"[discord-hitl-bot] ERROR: SIM_HITL_BOT_ROLE='{_bot_role}' is not recognised.\n"
            "Valid values: testbot | bossbot"
        )
        sys.exit(1)

    if _bot_role == "testbot":
        _bot_token = (
            os.environ.get("DBAI_TESTBOT")
            or os.environ.get("DISCORD_TEST_BOT_TOKEN")
            or os.environ.get("DISCORD_BOT_TOKEN")
            or ""
        )
        _channel_id_str = os.environ.get("DISCORD_CHANNEL_ID", "")
        _display_name = "DBAI-TestBot"
        _active_replies = _TESTBOT_STAGE_REPLIES
    else:
        _bot_token = (
            os.environ.get("DBAI_BOSSBOT")
            or os.environ.get("DISCORD_BOSS_BOT_TOKEN")
            or ""
        )
        _channel_id_str = (
            os.environ.get("DISCORD_ESCALATION_CHANNEL_ID")
            or os.environ.get("DISCORD_CHANNEL_ID", "")
        )
        _display_name = "DBAI-BossBot"
        _active_replies = _BOSSBOT_STAGE_REPLIES

    if not _bot_token:
        print(
            f"[discord-hitl-bot] ERROR: No bot token found for role '{_bot_role}'.\n"
            "Set DBAI_TESTBOT (testbot) or DBAI_BOSSBOT (bossbot)."
        )
        sys.exit(1)

    if not _channel_id_str:
        print(
            f"[discord-hitl-bot] ERROR: No channel ID found for role '{_bot_role}'.\n"
            "Set DISCORD_CHANNEL_ID (testbot) or DISCORD_ESCALATION_CHANNEL_ID (bossbot)."
        )
        sys.exit(1)

    _sim_pr_base = os.getenv("SIM_PR_URL_BASE", "https://github.com/sim-hitl/pr")

    # Ensure MODEL_NAME is set so the text client resolves claude-sonnet-4-6 whenever
    # ANTHROPIC_API_KEY is present without requiring an extra env-var from the operator.
    os.environ.setdefault("MODEL_NAME", "claude-sonnet-4-6")

    # Admin-console store: the bot reads the SimHITL toggle (Runtime → Simulated HITL) from here on
    # each checkpoint, so an operator can enable/disable auto-responses live for real HITL testing.
    try:
        from admin_console_store import AdminConsoleStore
        _admin_console_store = AdminConsoleStore()
    except Exception as store_init_error:
        print(
            f"[discord-hitl-bot] WARNING: could not open the admin console store ({store_init_error}); "
            "SimHITL auto-responses stay OFF until it is reachable."
        )
        _admin_console_store = None

    # The testbot generates GENUINE LLM PO answers, so it needs the provider key in this process's
    # env. The key follows the bring-your-own-key model — it lives in the admin console's active
    # config (RAW_KEY:<base64>, or a FORGE_VAULT:VAR reference to a vault-injected env var), NOT in a
    # raw env var baked into the image. The background runner resolves it the same way at startup; the
    # bot is a SEPARATE process, so it must resolve it here too (there is no shared in-process env).
    if _bot_role == "testbot" and _admin_console_store is not None:
        try:
            from runtime_ai_settings import apply_runtime_ai_environment_settings
            _provider, _credential_label = apply_runtime_ai_environment_settings(
                _admin_console_store.get_active_config()
            )
            print(
                f"[discord-hitl-bot] AI runtime resolved from admin console: "
                f"provider={_provider or 'none'} credential={_credential_label or 'none'}"
            )
        except Exception as ai_settings_error:
            print(
                f"[discord-hitl-bot] WARNING: could not apply admin-console AI settings "
                f"({ai_settings_error}); the testbot will be unable to generate PO answers until a key "
                "is configured in the console."
            )

    # The testbot needs a live LLM client to generate genuine PO answers; bossbot
    # uses a scripted escalation-override reply so its client stays None.
    _po_answer_llm_client = build_text_llm_client_from_environment() if _bot_role == "testbot" else None

    # SIM_HITL_TESTBOT_RESPONDS controls the demo path:
    #   true  (default) → DBAI-TestBot answers in poc-chat; no escalation (happy path)
    #   false           → DBAI-TestBot stays silent; SLA fires; DBAI-BossBot handles
    #                     the escalation in poc-escalation-chat (escalation path demo)
    _testbot_responds = os.getenv("SIM_HITL_TESTBOT_RESPONDS", "true").lower() in ("true", "1", "yes")
    _is_escalation_role = _bot_role == "bossbot"

    _client = _build_discord_client(
        bot_role=_bot_role,
        watched_channel_id=int(_channel_id_str),
        active_replies=_active_replies,
        sim_pr_url_base=_sim_pr_base,
        bot_display_name=_display_name,
        testbot_responds=_testbot_responds,
        is_escalation_role=_is_escalation_role,
        po_answer_llm_client=_po_answer_llm_client,
        admin_console_store=_admin_console_store,
    )
    _client.run(_bot_token)
