param(
    [int]$Workers = 16,
    [switch]$ForceBuild,
    [switch]$SkipBuild
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$LogDir = Join-Path $RepoRoot "data\logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$LogFile = Join-Path $LogDir "sync.log"

$Timestamp = (Get-Date).ToString("yyyy-MM-dd HH:mm:ss")
"[$Timestamp] starting collector run" | Add-Content -Path $LogFile -Encoding UTF8

$ArgsList = @("-m", "collector", "run", "--workers", $Workers.ToString())
if ($ForceBuild) { $ArgsList += "--force-build" }
if ($SkipBuild) { $ArgsList += "--skip-build" }

Push-Location $RepoRoot
try {
    & python @ArgsList 2>&1 | Tee-Object -FilePath $LogFile -Append
    $ExitCode = $LASTEXITCODE
} finally {
    Pop-Location
}

$EndTimestamp = (Get-Date).ToString("yyyy-MM-dd HH:mm:ss")
"[$EndTimestamp] finished with exit code $ExitCode" | Add-Content -Path $LogFile -Encoding UTF8
exit $ExitCode
