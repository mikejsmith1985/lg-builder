"""
Self-provision the ServiceNow push integration.

Intake is push-driven: a ServiceNow Business Rule POSTs each new incident to the admin console's
``/api/webhooks/servicenow`` endpoint with an HMAC-SHA256 signature. Historically that rule had to
be hand-built in ServiceNow — an undocumented requirement that made "do I need to configure
ServiceNow?" answerable only with "yes, actually". This module lets the console create/update that
Business Rule itself, so saving the ServiceNow connection (plus one click) sets up the push.

The Business Rule (a ``sys_script`` record, ``after insert`` on ``incident``) computes the same HMAC
the receiver verifies (``verify_servicenow_signature``): ``base64(HMAC_SHA256(secret, body))`` sent in
the ``X-DBAI-Signature`` header, using ServiceNow's native ``GlideCertificateEncryption``. Creating a
``sys_script`` record requires an ADMIN ServiceNow account. Idempotent by rule name.
"""

from __future__ import annotations

import base64
import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Optional

logger = logging.getLogger(__name__)

# Stable name so re-running updates the same rule instead of creating duplicates.
BUSINESS_RULE_NAME = "DBAI Intake Push"
# Must match admin_console_api._SERVICENOW_WEBHOOK_SIGNATURE_HEADER and the receiver's verification.
SIGNATURE_HEADER = "X-DBAI-Signature"
_REQUEST_TIMEOUT_SECONDS = 30


def build_business_rule_script(webhook_url: str, webhook_secret: str) -> str:
    """Return the ServiceNow server-side Business Rule script (runs after an incident insert).

    It POSTs ``{number, sys_id}`` to ``webhook_url`` with an ``X-DBAI-Signature`` header equal to
    ``base64(HMAC_SHA256(secret, body))`` — exactly what ``servicenow_webhook.verify_servicenow_signature``
    accepts. ``GlideCertificateEncryption.generateMac`` takes a base64-encoded key and returns the
    base64 MAC; ``GlideStringUtil.base64Encode(secret)`` makes the key the raw secret bytes, matching
    the receiver, which uses the secret's UTF-8 bytes as the HMAC key. (Use GlideStringUtil, NOT
    ``gs.base64Encode`` — the latter produced a different encoding and the receiver rejected the
    signature with 401; verified live against dev275188.) The values are embedded as JSON string
    literals so quotes/specials in the secret or URL can't break the script.
    """
    return (
        "(function executeRule(current, previous) {\n"
        "    try {\n"
        "        var payload = JSON.stringify({ number: current.getValue('number'), "
        "sys_id: current.getValue('sys_id') });\n"
        f"        var mac = new GlideCertificateEncryption().generateMac("
        f"GlideStringUtil.base64Encode({json.dumps(webhook_secret)}), 'HmacSHA256', payload);\n"
        "        var request = new sn_ws.RESTMessageV2();\n"
        f"        request.setEndpoint({json.dumps(webhook_url)});\n"
        "        request.setHttpMethod('POST');\n"
        "        request.setRequestHeader('Content-Type', 'application/json');\n"
        f"        request.setRequestHeader({json.dumps(SIGNATURE_HEADER)}, mac);\n"
        "        request.setRequestBody(payload);\n"
        "        request.executeAsync();\n"
        "    } catch (err) {\n"
        "        gs.error('[DBAI] intake push failed: ' + err);\n"
        "    }\n"
        "})(current, previous);\n"
    )


def _basic_auth_header(username: Optional[str], password: Optional[str]) -> str:
    return "Basic " + base64.b64encode(f"{username or ''}:{password or ''}".encode()).decode()


def _servicenow_request(
    url: str, method: str, auth_header: str, body: Optional[dict[str, Any]] = None
) -> dict[str, Any]:
    """Make an authenticated ServiceNow Table API request and return the parsed JSON result."""
    headers = {"Authorization": auth_header, "Accept": "application/json"}
    data: Optional[bytes] = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    http_request = urllib.request.Request(url, data=data, method=method, headers=headers)
    with urllib.request.urlopen(http_request, timeout=_REQUEST_TIMEOUT_SECONDS) as response:
        raw = response.read().decode("utf-8")
    return json.loads(raw) if raw else {}


def provision_push_business_rule(
    *,
    instance_url: str,
    username: Optional[str],
    password: Optional[str],
    webhook_url: str,
    webhook_secret: str,
) -> tuple[bool, str]:
    """Create or update the DBAI intake-push Business Rule in ServiceNow. Idempotent by name.

    Returns (ok, human_message). Never raises — connection/permission failures are reported as a
    failed result so the API surfaces a clear message rather than a 500. A 401/403 almost always
    means the saved ServiceNow account lacks the admin rights required to write ``sys_script``.
    """
    base = instance_url.rstrip("/")
    auth_header = _basic_auth_header(username, password)
    fields = {
        "name": BUSINESS_RULE_NAME,
        "collection": "incident",
        "when": "after",
        "action_insert": "true",
        "active": "true",
        "advanced": "true",
        "description": "Auto-created by the DBAI Admin Console — pushes new incidents to the intake webhook.",
        "script": build_business_rule_script(webhook_url, webhook_secret),
    }
    try:
        query = urllib.parse.urlencode(
            {"sysparm_query": f"name={BUSINESS_RULE_NAME}", "sysparm_fields": "sys_id", "sysparm_limit": "1"}
        )
        existing = _servicenow_request(
            f"{base}/api/now/table/sys_script?{query}", "GET", auth_header
        )
        results = existing.get("result") or []
        if results and results[0].get("sys_id"):
            sys_id = results[0]["sys_id"]
            _servicenow_request(
                f"{base}/api/now/table/sys_script/{sys_id}", "PATCH", auth_header, fields
            )
            logger.info("Updated ServiceNow Business Rule '%s' (sys_id=%s).", BUSINESS_RULE_NAME, sys_id)
            return True, (
                f"Updated the ServiceNow Business Rule '{BUSINESS_RULE_NAME}'. New incidents will "
                "push to the intake webhook — no manual ServiceNow setup needed."
            )
        _servicenow_request(f"{base}/api/now/table/sys_script", "POST", auth_header, fields)
        logger.info("Created ServiceNow Business Rule '%s'.", BUSINESS_RULE_NAME)
        return True, (
            f"Created the ServiceNow Business Rule '{BUSINESS_RULE_NAME}'. New incidents will now "
            "push to the intake webhook — no manual ServiceNow setup needed."
        )
    except urllib.error.HTTPError as http_error:
        if http_error.code in (401, 403):
            return False, (
                f"ServiceNow rejected the request (HTTP {http_error.code}). Creating a Business Rule "
                "requires an ADMIN ServiceNow account — save admin credentials on this tab and retry."
            )
        return False, f"ServiceNow returned HTTP {http_error.code} while provisioning the Business Rule."
    except Exception as provisioning_error:
        return False, f"Could not reach ServiceNow to provision the Business Rule: {provisioning_error}"
