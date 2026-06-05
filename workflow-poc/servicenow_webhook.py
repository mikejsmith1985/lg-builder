"""Inbound ServiceNow webhook — the push trigger that replaces intake polling.

Instead of the runner continuously polling the ServiceNow Table API (network chatter that can't run
while the container is scaled to zero), ServiceNow pushes: a Business Rule → Outbound REST Message
POSTs the incident to ``/api/webhooks/servicenow`` on this app. The inbound HTTP request cold-starts
the scaled-to-zero container, and the handler drives the LangGraph intake workflow to its first
``interrupt()`` (intake → DoR → gap → pause), persisting state via the checkpointer. No poll loop.

This module is the pure, transport-free core: HMAC verification, payload parsing, idempotency, and
dispatch to an injected ``trigger`` coroutine. The FastAPI route and the real orchestrator-backed
trigger are thin wiring on top, so this logic is unit-testable without a web server, ServiceNow, or
an LLM. The injected-trigger seam mirrors the comms-agnostic ``HumanResponseChannel`` design.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import logging
from typing import Any, Awaitable, Callable, Optional

logger = logging.getLogger(__name__)

# An async callable that starts intake for a ticket id and returns a JSON-able result summary.
IntakeTrigger = Callable[[str], Awaitable[dict[str, Any]]]

# Predicate: has this ticket already been started (idempotency — ServiceNow may retry/​re-fire)?
AlreadyProcessed = Callable[[str], bool]

_SIGNATURE_PREFIX = "sha256="


def verify_servicenow_signature(raw_body: bytes, signature: str, secret: str) -> bool:
    """Constant-time HMAC-SHA256 check of the raw request body against the configured secret.

    An empty secret rejects everything (fail closed — never accept unauthenticated triggers). The
    ServiceNow Business Rule computes ``hmac_sha256(secret, body)`` and sends it (optionally with a
    ``sha256=`` prefix) in the signature header.
    """
    if not secret:
        logger.warning("ServiceNow webhook: no webhook_secret configured — rejecting (fail closed).")
        return False

    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256)
    expected_hex = digest.hexdigest()
    expected_b64 = base64.b64encode(digest.digest()).decode("ascii")

    provided = (signature or "").strip()
    if provided.startswith(_SIGNATURE_PREFIX):
        provided = provided[len(_SIGNATURE_PREFIX):]
    if not provided:
        return False

    # Accept either hex (our own clients) or base64 (ServiceNow's GlideCertificateEncryption
    # .generateMac emits base64) so the Business Rule can use the platform's native crypto.
    if hmac.compare_digest(expected_hex, provided.lower()):
        return True
    try:
        # Normalise the provided base64 to raw bytes and compare against the expected digest bytes,
        # so padding/charset variants still match.
        provided_bytes = base64.b64decode(provided, validate=False)
    except (binascii.Error, ValueError):
        return False
    return hmac.compare_digest(digest.digest(), provided_bytes)


def extract_incident_identifier(payload: dict[str, Any]) -> Optional[str]:
    """Return the incident number (preferred) or sys_id from a ServiceNow webhook payload.

    Accepts a flat record or one wrapped under ``record`` / ``result`` / ``data`` so the Business
    Rule template shape can vary. The incident *number* (e.g. INC0010092) is preferred because it is
    the stable identifier the workflow and ``correlation_id`` scoping use.
    """
    record: dict[str, Any] = payload
    for wrapper_key in ("record", "result", "data"):
        nested = payload.get(wrapper_key)
        if isinstance(nested, dict) and nested:
            record = nested
            break
    for field_name in ("number", "sys_id"):
        value = record.get(field_name)
        if value:
            return str(value).strip()
    return None


async def handle_servicenow_incident_webhook(
    *,
    raw_body: bytes,
    signature: str,
    secret: str,
    payload: dict[str, Any],
    trigger: IntakeTrigger,
    already_processed: Optional[AlreadyProcessed] = None,
) -> dict[str, Any]:
    """Validate and dispatch a ServiceNow incident webhook to the intake trigger.

    Returns a status dict (never raises for an expected condition) so the route maps it to an HTTP
    code:
      ``unauthorized`` → 401   (bad/missing signature)
      ``ignored``      → 200   (no incident id in payload — nothing to do)
      ``duplicate``    → 200   (a run already exists for this ticket — idempotent no-op)
      ``accepted``     → 202   (intake started; result carries the run summary)
    """
    if not verify_servicenow_signature(raw_body, signature, secret):
        return {"status": "unauthorized"}

    ticket_id = extract_incident_identifier(payload)
    if not ticket_id:
        return {"status": "ignored", "reason": "no incident identifier in payload"}

    if already_processed is not None and already_processed(ticket_id):
        logger.info("ServiceNow webhook: ticket %s already has a run — idempotent skip.", ticket_id)
        return {"status": "duplicate", "ticket_id": ticket_id}

    logger.info("ServiceNow webhook: starting intake for pushed ticket %s.", ticket_id)
    result = await trigger(ticket_id)
    return {"status": "accepted", "ticket_id": ticket_id, "result": result}
