<#
.SYNOPSIS
    Launch the ServiceNow incident-creation bot locally.

.DESCRIPTION
    Loads shared credentials from team.env, configures the Discord intake channel,
    and starts the bot. Requires a dedicated Discord bot token set in DISCORD_SNOW_BOT_TOKEN
    (either in your shell env or as $env:DISCORD_SNOW_BOT_TOKEN before running this script).

    Setup (one-time):
        1. Create a Discord application at https://discord.com/developers/applications
        2. Bot → Reset Token → copy it
        3. Bot → Privileged Gateway Intents → enable Message Content Intent
        4. OAuth2 → URL Generator → bot + Read Messages + Send Messages → invite to your server
        5. Set the token: $env:DISCORD_SNOW_BOT_TOKEN = "your-token-here"

    Usage:  $env:DISCORD_SNOW_BOT_TOKEN = "your-token"; .\start-snow-bot.ps1
    Stop:   Ctrl+C
#>

$repoRoot    = $PSScriptRoot
$teamEnvPath = Join-Path $repoRoot "team.env"
$botDir      = Join-Path $repoRoot "workflow-poc"

if (-not $env:DISCORD_SNOW_BOT_TOKEN) {
    Write-Host ""
    Write-Host "  ERROR: DISCORD_SNOW_BOT_TOKEN is not set." -ForegroundColor Red
    Write-Host "  Create a dedicated Discord bot at https://discord.com/developers/applications" -ForegroundColor Yellow
    Write-Host "  then run: `$env:DISCORD_SNOW_BOT_TOKEN = `"your-token`"; .\start-snow-bot.ps1" -ForegroundColor Yellow
    Write-Host ""
    exit 1
}

# Load shared infrastructure credentials (ServiceNow, etc.)
Get-Content $teamEnvPath | ForEach-Object {
    $line = $_.Trim()
    if ($line -and -not $line.StartsWith('#')) {
        $idx = $line.IndexOf('=')
        if ($idx -gt 0) {
            $key   = $line.Substring(0, $idx).Trim()
            $value = $line.Substring($idx + 1).Trim()
            [System.Environment]::SetEnvironmentVariable($key, $value, 'Process')
        }
    }
}

# The snow bot uses direct HTTP calls — team.env defaults to mcp for the workflow runner.
$env:INTEGRATION_MODE = "rest"

# Channel to watch for !snow incident commands.
if (-not $env:DISCORD_SNOW_COMMAND_CHANNEL_ID) {
    $env:DISCORD_SNOW_COMMAND_CHANNEL_ID = "1512115574094696610"
}

Write-Host ""
Write-Host "  Snow bot starting" -ForegroundColor Cyan
Write-Host "  Watching channel : $env:DISCORD_SNOW_COMMAND_CHANNEL_ID" -ForegroundColor DarkCyan
Write-Host "  Command syntax   : !snow incident `"title`" `"description`" priority:High category:Software" -ForegroundColor DarkCyan
Write-Host "  Stop             : Ctrl+C"
Write-Host ""

Set-Location $botDir
python snow_bot.py
