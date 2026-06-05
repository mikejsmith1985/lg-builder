"""Discord Interactions webhook — push-based HITL replies (Phase 3 of the push model).

Instead of a gateway bot *polling* the channel for human replies (which can't run while the app is
scaled to zero), the checkpoint message carries **buttons**; when a reviewer clicks one, Discord
POSTs the interaction to ``/api/webhooks/discord-interactions``. The inbound request cold-starts the
container, we verify Discord's Ed25519 signature, decode the button's ``custom_id`` into a
(decision, checkpoint) pair, and resume the suspended LangGraph run. No persistent socket, no poll.

This module is the pure, transport-free core (verify + PING/PONG + custom_id codec + dispatch to an
injected ``resume`` coroutine), so it's unit-testable with a generated Ed25519 keypair — no Discord,
no network. The FastAPI route and the real resume wiring are thin glue on top, mirroring the
ServiceNow-webhook design.
"""

from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable, Iterable, Optional, Union

logger = logging.getLogger(__name__)

# Discord interaction request types (https://discord.com/developers/docs/interactions/receiving-and-responding)
INTERACTION_PING = 1
INTERACTION_APPLICATION_COMMAND = 2
INTERACTION_MESSAGE_COMPONENT = 3
INTERACTION_MODAL_SUBMIT = 5

# Discord interaction response types
RESPONSE_PONG = 1
RESPONSE_CHANNEL_MESSAGE = 4  # CHANNEL_MESSAGE_WITH_SOURCE

# HITL button custom_id codec: "hitl|<decision>|<checkpoint_id>" (Discord custom_id max 100 chars).
CUSTOM_ID_PREFIX = "hitl"
_CUSTOM_ID_SEP = "|"

# An async callable that resolves a checkpoint with a decision and returns a JSON-able result
# (optionally carrying a human-facing ``message`` to echo back into Discord).
ResumeCallback = Callable[[str, str], Awaitable[dict[str, Any]]]


def verify_discord_signature(
    public_key_hex: str,
    timestamp: str,
    raw_body: bytes,
    signature_hex: str,
) -> bool:
    """Verify Discord's Ed25519 signature over (timestamp + body). Fail-closed on anything missing.

    Discord signs ``timestamp || raw_body`` with the application's private key and sends the hex
    signature in ``X-Signature-Ed25519`` and the timestamp in ``X-Signature-Timestamp``. Registering
    an Interactions Endpoint URL only succeeds if this verification passes Discord's probe.
    """
    if not public_key_hex or not signature_hex or not timestamp:
        return False
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

        public_key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key_hex))
        public_key.verify(bytes.fromhex(signature_hex), timestamp.encode("utf-8") + raw_body)
        return True
    except InvalidSignature:
        return False
    except (ValueError, TypeError) as decode_error:  # malformed hex / key length
        logger.warning("Discord interaction signature could not be parsed: %s", decode_error)
        return False


def build_hitl_custom_id(decision: str, checkpoint_id: str) -> str:
    """Encode a HITL button's (decision, checkpoint) into a Discord component custom_id."""
    return f"{CUSTOM_ID_PREFIX}{_CUSTOM_ID_SEP}{decision}{_CUSTOM_ID_SEP}{checkpoint_id}"


def parse_hitl_custom_id(custom_id: str) -> Optional[tuple[str, str]]:
    """Decode a HITL custom_id into (decision, checkpoint_id), or None if it isn't ours.

    Splits on the first two separators only, so a checkpoint id containing the separator is safe.
    """
    parts = (custom_id or "").split(_CUSTOM_ID_SEP, 2)
    if len(parts) == 3 and parts[0] == CUSTOM_ID_PREFIX and parts[1] and parts[2]:
        return parts[1], parts[2]  # (decision, checkpoint_id)
    return None


def _verify_against_any_key(
    public_keys: Iterable[str],
    timestamp: str,
    raw_body: bytes,
    signature_hex: str,
) -> bool:
    """True if the signature verifies under ANY configured app public key.

    Multiple Discord *applications* (e.g. DBAI-TestBot for the primary path, DBAI-BossBot for
    escalation) post buttons and all route to this one endpoint; each signs with its own key. Trying
    each key lets a single route serve every app without per-app routes.
    """
    return any(
        verify_discord_signature(key, timestamp, raw_body, signature_hex)
        for key in public_keys
        if key
    )


async def handle_discord_interaction(
    *,
    public_key_hex: Union[str, Iterable[str]],
    timestamp: str,
    signature_hex: str,
    raw_body: bytes,
    payload: dict[str, Any],
    resume: ResumeCallback,
) -> dict[str, Any]:
    """Verify + dispatch a Discord interaction. Returns ``{"http_status", "response"}``.

    ``public_key_hex`` accepts a single key or an iterable of keys (one per Discord application that
    targets this endpoint — e.g. TestBot + BossBot). The request is accepted if it verifies under any.

    - bad signature → 401 (Discord requires this for unverified requests)
    - PING (type 1) → 200 + ``{"type": 1}`` (PONG) — the endpoint-registration handshake
    - button click (type 3) with a HITL custom_id → resume the run, 200 + an ephemeral-style ack
    - anything else → 200 + a benign message (never 5xx for an expected shape)
    """
    public_keys = [public_key_hex] if isinstance(public_key_hex, str) else list(public_key_hex)
    if not _verify_against_any_key(public_keys, timestamp, raw_body, signature_hex):
        return {"http_status": 401, "response": {"error": "invalid request signature"}}

    interaction_type = payload.get("type")

    if interaction_type == INTERACTION_PING:
        return {"http_status": 200, "response": {"type": RESPONSE_PONG}}

    if interaction_type == INTERACTION_MESSAGE_COMPONENT:
        custom_id = str((payload.get("data") or {}).get("custom_id", ""))
        parsed = parse_hitl_custom_id(custom_id)
        if parsed is None:
            return {
                "http_status": 200,
                "response": {"type": RESPONSE_CHANNEL_MESSAGE, "data": {"content": "Unrecognized action."}},
            }
        decision, checkpoint_id = parsed
        logger.info("Discord interaction: %s on checkpoint %s", decision, checkpoint_id)
        result = await resume(checkpoint_id, decision)
        ack = result.get("message") if isinstance(result, dict) else None
        return {
            "http_status": 200,
            "response": {
                "type": RESPONSE_CHANNEL_MESSAGE,
                "data": {"content": ack or f"✅ Recorded **{decision}**."},
            },
        }

    return {
        "http_status": 200,
        "response": {"type": RESPONSE_CHANNEL_MESSAGE, "data": {"content": "Unsupported interaction."}},
    }
