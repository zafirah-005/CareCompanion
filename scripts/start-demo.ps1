<#
.SYNOPSIS
  Starts everything the phone-call demo needs: Docker (Postgres + Redis), care-api,
  voice-runner, the dev scheduler and the dashboard, then opens the dashboard.

.DESCRIPTION
  Run from anywhere:   powershell -ExecutionPolicy Bypass -File scripts\start-demo.ps1

  DEV ONLY. Twilio has no India region, so this only ever rings numbers you list in
  TWILIO_ALLOWED_TO_NUMBERS - never a real patient. See packages\voice-runner\README.md.

  What it does, in order:
    1. checks .env has the keys calling needs (names only - values are never printed)
    2. starts Docker Desktop if it is not running, then Postgres + Redis, then migrations
    3. finds your public tunnel (ngrok on port 8765), or starts ngrok if it is installed
    4. opens one window each for care-api, voice-runner and the dashboard
    5. waits until each answers, checks the tunnel reaches voice-runner, opens the browser
    6. once care-api and voice-runner are up, opens the dev scheduler window. It is OFF by
       default: it only rings a patient whose Schedule you turned on (or "Call in 1 minute"),
       only allowlisted numbers, one call at a time, at most 2 attempts a day.

  Close the windows to stop the demo. Docker keeps running.

.PARAMETER NoBrowser
  Do not open the dashboard in the browser.
#>
[CmdletBinding()]
param(
  [switch]$NoBrowser
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$PublicPort = 8765
$CareApiPort = 8000
$ControlPort = 8766
$DashboardPort = 5173

function Write-Step([string]$Text) { Write-Host "`n== $Text" -ForegroundColor Cyan }
function Write-Ok([string]$Text) { Write-Host "   ok  $Text" -ForegroundColor Green }
function Write-Warn([string]$Text) { Write-Host "   !!  $Text" -ForegroundColor Yellow }
function Stop-Demo([string]$Text) {
  Write-Host "`nStopped: $Text" -ForegroundColor Red
  exit 1
}

function Read-DotEnv([string]$Path) {
  $values = @{}
  foreach ($line in Get-Content -LiteralPath $Path) {
    $trimmed = $line.Trim()
    if ($trimmed -eq '' -or $trimmed.StartsWith('#')) { continue }
    $index = $trimmed.IndexOf('=')
    if ($index -lt 1) { continue }
    $key = $trimmed.Substring(0, $index).Trim()
    $value = $trimmed.Substring($index + 1).Trim().Trim('"').Trim("'")
    $values[$key] = $value
  }
  return $values
}

function Wait-Until([scriptblock]$Check, [int]$Seconds, [string]$What) {
  $deadline = (Get-Date).AddSeconds($Seconds)
  while ((Get-Date) -lt $deadline) {
    try { if (& $Check) { return $true } } catch { }
    Start-Sleep -Seconds 2
  }
  return $false
}

function Test-Docker {
  # Native stderr under $ErrorActionPreference='Stop' would throw; this only needs the exit code.
  $previous = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  try {
    docker info *> $null
    return ($LASTEXITCODE -eq 0)
  } finally {
    $ErrorActionPreference = $previous
  }
}

function Test-Url([string]$Url) {
  try {
    $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 3 `
      -Headers @{ 'ngrok-skip-browser-warning' = 'true' }
    return ($response.StatusCode -eq 200)
  } catch { return $false }
}

# --- 1. prerequisites and .env -------------------------------------------------
Write-Step 'Checking prerequisites'
foreach ($tool in 'uv', 'npm', 'docker') {
  if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
    Stop-Demo "'$tool' is not installed or not on PATH."
  }
}
$EnvFile = Join-Path $Root '.env'
if (-not (Test-Path -LiteralPath $EnvFile)) {
  Stop-Demo ".env not found. Copy .env.example to .env and fill in the keys listed in packages\voice-runner\README.md."
}
$dotenv = Read-DotEnv $EnvFile

$required = 'SARVAM_API_KEY', 'TWILIO_ACCOUNT_SID', 'TWILIO_AUTH_TOKEN', 'TWILIO_FROM_NUMBER', 'TWILIO_ALLOWED_TO_NUMBERS'
$missing = @($required | Where-Object { -not $dotenv[$_] })
if ($missing.Count -gt 0) {
  Stop-Demo ("fill these in .env first (names only shown): " + ($missing -join ', '))
}
if ($dotenv['ENVIRONMENT'] -and $dotenv['ENVIRONMENT'] -ne 'development') {
  Stop-Demo 'ENVIRONMENT must be development: Twilio calling is dev-only.'
}
Write-Ok '.env has the keys calling needs'

# --- 2. Docker, Postgres, Redis, migrations ---------------------------------------
Write-Step 'Starting Docker'
if (-not (Test-Docker)) {
  $desktop = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
  if (-not (Test-Path -LiteralPath $desktop)) { Stop-Demo 'Docker is not running and Docker Desktop was not found.' }
  Write-Host '   starting Docker Desktop (this can take a minute)...'
  Start-Process -FilePath $desktop
  $up = Wait-Until { Test-Docker } 240 'Docker'
  if (-not $up) { Stop-Demo 'Docker did not start within 4 minutes.' }
}
Write-Ok 'Docker is running'

docker compose up -d --wait postgres redis
if ($LASTEXITCODE -ne 0) { Stop-Demo 'docker compose could not start Postgres and Redis.' }
uv sync --all-packages
if ($LASTEXITCODE -ne 0) { Stop-Demo 'uv sync failed.' }
uv run alembic -c packages/care-api/alembic.ini upgrade head
if ($LASTEXITCODE -ne 0) { Stop-Demo 'database migrations failed.' }
Write-Ok 'Postgres and Redis are up, migrations applied'

# Dev-only demo data: a clinician (the dashboard's default acting user), a facility and one
# callable patient on your TWILIO_ALLOWED_TO_NUMBERS number. Safe to re-run.
uv run python -m care_api.dev_seed
if ($LASTEXITCODE -ne 0) { Stop-Demo 'seeding the demo patient failed.' }

if (-not (Test-Path -LiteralPath (Join-Path $Root 'dashboard\node_modules'))) {
  Write-Host '   installing dashboard packages (first run only)...'
  npm --prefix dashboard install
  if ($LASTEXITCODE -ne 0) { Stop-Demo 'npm install failed.' }
}

# --- 3. the public tunnel ---------------------------------------------------------
Write-Step 'Finding the public tunnel (ngrok on port 8765)'
function Get-NgrokUrl {
  try {
    $tunnels = Invoke-RestMethod -Uri 'http://127.0.0.1:4040/api/tunnels' -TimeoutSec 3
    foreach ($tunnel in $tunnels.tunnels) {
      if ($tunnel.public_url -like 'https://*' -and $tunnel.config.addr -like "*:$PublicPort") {
        return $tunnel.public_url
      }
    }
  } catch { }
  return $null
}

$publicUrl = Get-NgrokUrl
if (-not $publicUrl -and (Get-Command ngrok -ErrorAction SilentlyContinue)) {
  Write-Host '   starting ngrok in its own window...'
  Start-Process powershell -ArgumentList '-NoExit', '-Command', "`$Host.UI.RawUI.WindowTitle='ngrok'; ngrok http $PublicPort"
  [void](Wait-Until { $script:publicUrl = Get-NgrokUrl; [bool]$script:publicUrl } 30 'ngrok')
}
if ($publicUrl) {
  if ($dotenv['PUBLIC_WEBHOOK_BASE_URL'] -and $dotenv['PUBLIC_WEBHOOK_BASE_URL'].TrimEnd('/') -ne $publicUrl) {
    Write-Warn "PUBLIC_WEBHOOK_BASE_URL in .env is out of date; using the live tunnel instead: $publicUrl"
  }
  $env:PUBLIC_WEBHOOK_BASE_URL = $publicUrl
  Write-Ok "tunnel: $publicUrl"
} elseif ($dotenv['PUBLIC_WEBHOOK_BASE_URL']) {
  $publicUrl = $dotenv['PUBLIC_WEBHOOK_BASE_URL'].TrimEnd('/')
  Write-Warn "no ngrok found on this machine; using PUBLIC_WEBHOOK_BASE_URL from .env: $publicUrl"
} else {
  Stop-Demo ("no public https URL for Twilio to call back. Run 'ngrok http $PublicPort' in another window " +
    'and re-run this script, or set PUBLIC_WEBHOOK_BASE_URL in .env.')
}

# --- 4. the three servers ------------------------------------------------------------
Write-Step 'Starting care-api, voice-runner and the dashboard'
function Start-Window([string]$Title, [string]$Command) {
  $inner = "`$Host.UI.RawUI.WindowTitle='$Title'; Set-Location -LiteralPath '$Root'; $Command"
  Start-Process powershell -ArgumentList '-NoExit', '-Command', $inner
}
Start-Window 'care-api' "uv run uvicorn care_api.api.app:create_app --factory --port $CareApiPort"
Start-Window 'voice-runner' 'uv run voice-runner-serve'
Start-Window 'dashboard' 'npm --prefix dashboard run dev'

# --- 5. wait, verify, open --------------------------------------------------------------
Write-Step 'Waiting for everything to answer'
if (-not (Wait-Until { Test-Url "http://127.0.0.1:$CareApiPort/healthz" } 90 'care-api')) {
  Stop-Demo 'care-api did not answer. Look at its window for the error.'
}
Write-Ok 'care-api'

$voiceRunnerReady = $false
$null = Wait-Until {
  try {
    $health = Invoke-RestMethod -Uri "http://127.0.0.1:$ControlPort/healthz" -TimeoutSec 3
    $script:voiceRunnerReady = [bool]$health.ready
    $script:voiceRunnerMissing = @($health.missing)
    return $true
  } catch { return $false }
} 90 'voice-runner'
if ($voiceRunnerReady) {
  Write-Ok 'voice-runner is ready to call'
} elseif ($script:voiceRunnerMissing) {
  Write-Warn ('voice-runner is up but not ready; missing: ' + ($script:voiceRunnerMissing -join ', '))
} else {
  Stop-Demo 'voice-runner did not answer. Look at its window for the error.'
}

if (Test-Url "$publicUrl/healthz") {
  Write-Ok 'the tunnel reaches voice-runner'
} else {
  Write-Warn "$publicUrl does not reach voice-runner. Check ngrok is forwarding port $PublicPort."
}

if (-not (Wait-Until { Test-Url "http://localhost:$DashboardPort" } 90 'dashboard')) {
  Stop-Demo 'the dashboard did not answer. Look at its window for the error.'
}
Write-Ok 'dashboard'

# --- 6. the dev scheduler ---------------------------------------------------------------
# Started last, only after care-api and voice-runner answer: a due call is counted as an
# attempt even if care-api is down, so it must not start before they are up.
if ($voiceRunnerReady) {
  Start-Window 'scheduler' 'uv run python -m scheduler.dev_caller'
  Write-Ok 'dev scheduler started (off until a patient has a Schedule turned on)'
} else {
  Write-Warn 'dev scheduler not started: voice-runner is not ready to call'
}

Write-Host "`nReady. Dashboard: http://localhost:$DashboardPort" -ForegroundColor Green
Write-Host 'Open a patient (Patients tab) whose phone number is in TWILIO_ALLOWED_TO_NUMBERS, then press "Generate call".'
if (-not $NoBrowser) { Start-Process "http://localhost:$DashboardPort" }
