# Local demo environment setup — source ONCE in a terminal you keep open.
#
#   . .\scripts\local-demo-env.ps1 -VaultScript 'C:\Users\...\forge-vault-XXXX.ps1'
#
# Sources the Forge Vault secrets, remaps the hyphenated vault entry names to the
# underscore env-var names the bots read, and sets all non-secret demo variables.
# Keep this terminal open — every demo process is launched from it so they inherit
# the environment.
param(
    [Parameter(Mandatory = $true)]
    [string]$VaultScript,

    # true  → DBAI-TestBot answers in poc-chat (happy path)
    # false → DBAI-TestBot stays silent so the SLA fires and DBAI-BossBot handles escalation
    [string]$TestbotResponds = "true"
)

# ── 1. Pull secrets from the vault (self-deleting script) ─────────────────────
if (-not (Test-Path $VaultScript)) {
    Write-Host "ERROR: vault script not found at $VaultScript" -ForegroundColor Red
    Write-Host "Ask the assistant to re-run vault_inject for a fresh path." -ForegroundColor Yellow
    return
}
. $VaultScript

# ── 2. Bot tokens — NO remap needed ───────────────────────────────────────────
# Forge Vault auto-normalizes hyphens in entry names to underscores on injection,
# so the vault entries "DBAI-TestBot" / "DBAI-BossBot" arrive as the env vars
# DBAI_TESTBOT / DBAI_BOSSBOT — exactly what discord_hitl_bot.py reads. Do NOT
# remap from ${env:DBAI-TestBot}: that name does not exist and would blank the token.

# ── 3. Discord channels (non-secret IDs) ──────────────────────────────────────
$env:DISCORD_CHANNEL_ID            = "1509282870194343946"   # poc-chat
$env:DISCORD_ESCALATION_CHANNEL_ID = "1510437633455558717"   # poc-escalation-chat

# poc-chat webhook (used by the runner to POST checkpoint notifications).
$env:DISCORD_WEBHOOK_URL = "https://discord.com/api/webhooks/1509322643084546189/20uFxkoEzEcepETNcVrhY9lBfpzXxghBrcPd2v7Ya4Lu6c8-SRRf__UDoaTlZ4Xolr32"
# Escalation webhook — set this before the escalation phase (left blank for happy path).
if (-not $env:DISCORD_ESCALATION_WEBHOOK_URL) { $env:DISCORD_ESCALATION_WEBHOOK_URL = "" }

# ── 4. SimHITL controls ───────────────────────────────────────────────────────
$env:SIM_HITL_MODE             = "true"               # required or the bots hard-exit
$env:SIM_HITL_TESTBOT_RESPONDS = $TestbotResponds     # happy path vs escalation
$env:DISCORD_TEST_ALLOW_BOT_REPLIES = "true"          # bridge must accept bot-account replies

# ── 5. Build workflow controls ────────────────────────────────────────────────
$env:SIM_BUILD_MODE = "false"   # skip the ACA az-deploy for this Discord-only walk
$env:INTEGRATION_MODE = "rest"  # avoid MCP-server dependency locally

# ── 6. Confirmation (names only — never prints secret values) ─────────────────
function _isset($name) { if ([Environment]::GetEnvironmentVariable($name)) { "SET" } else { "MISSING" } }
Write-Host ""
Write-Host "Local demo environment ready:" -ForegroundColor Green
Write-Host ("  DBAI_TESTBOT                = {0}" -f (_isset 'DBAI_TESTBOT'))
Write-Host ("  DBAI_BOSSBOT                = {0}" -f (_isset 'DBAI_BOSSBOT'))
Write-Host ("  DISCORD_BOT_TOKEN           = {0}" -f (_isset 'DISCORD_BOT_TOKEN'))
Write-Host ("  DISCORD_CHANNEL_ID          = {0}" -f $env:DISCORD_CHANNEL_ID)
Write-Host ("  DISCORD_ESCALATION_CHANNEL_ID = {0}" -f $env:DISCORD_ESCALATION_CHANNEL_ID)
Write-Host ("  SIM_HITL_MODE               = {0}" -f $env:SIM_HITL_MODE)
Write-Host ("  SIM_HITL_TESTBOT_RESPONDS   = {0}" -f $env:SIM_HITL_TESTBOT_RESPONDS)
Write-Host ("  DISCORD_TEST_ALLOW_BOT_REPLIES = {0}" -f $env:DISCORD_TEST_ALLOW_BOT_REPLIES)
Write-Host ""
Write-Host "Keep this terminal open. Launch every demo process from here." -ForegroundColor Cyan
