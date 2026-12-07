# Runs the GovJob Alert daily check from this PC against the production (Neon) database.
#
# Why: some sources (e.g. rrbapply.gov.in) block every server outside India, so the cloud job
# (GitHub Actions, US) cannot read them. This PC has an Indian IP. The GitHub hourly job stays as the backup:
# the daily check runs once per day (first run at/after the check hour), so whichever runs first does it,
# and a database lock stops both running at the same moment. No double alerts.
#
# Scheduled by scripts/install-daily-task.ps1. Run it by hand to test:
#   powershell -ExecutionPolicy Bypass -File scripts\run-daily-check.ps1 [-Force]
param([switch]$Force)

$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root "backend\.venv\Scripts\python.exe"
$logDir = Join-Path $root "logs"
$log = Join-Path $logDir "daily-check.log"
New-Item -ItemType Directory -Force $logDir | Out-Null

# Keep the log small: once it passes 1 MB, keep the newer half.
if ((Test-Path $log) -and (Get-Item $log).Length -gt 1MB) {
    $lines = Get-Content $log
    $lines[[int]($lines.Count / 2)..($lines.Count - 1)] | Set-Content $log -Encoding utf8
}

function Get-DotEnvValue([string]$name) {
    $line = Get-Content (Join-Path $root ".env") | Where-Object { $_ -match "^$name=" } | Select-Object -First 1
    if (-not $line) { return $null }
    $v = $line.Substring($name.Length + 1).Trim()
    if ($v.StartsWith('"')) { return $v.Substring(1, $v.IndexOf('"', 1) - 1) }
    return ($v -replace '\s+#.*$', '').Trim()
}

$neon = Get-DotEnvValue "NEON_DATABASE_URL_UNPOOLED"
if (-not $neon) { "$(Get-Date -Format s) ERROR: NEON_DATABASE_URL_UNPOOLED missing in .env" | Add-Content $log; exit 2 }

# Production settings; everything else (API keys, NOTIFY_EMAIL...) comes from the root .env.
$env:DATABASE_URL = $neon
$env:DASHBOARD_URL = "https://govjob-alert.vercel.app"
$env:PLAYWRIGHT_ENABLED = "true"
$env:PYTHONIOENCODING = "utf-8"

Set-Location $root
$extra = if ($Force) { " --force" } else { "" }
"===== $(Get-Date -Format s) run-daily-check$extra" | Add-Content $log -Encoding utf8
cmd /c "`"$py`" backend\run_checks.py$extra >> `"$log`" 2>&1"
$code = $LASTEXITCODE
"===== exit $code" | Add-Content $log -Encoding utf8
exit $code
