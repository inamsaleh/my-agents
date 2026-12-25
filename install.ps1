# Installs a power from this repo into Kiro CLI, plus its optional custom agent.
# Usage (from a clone of the repo):   .\install.ps1 [-Power video-editor] [-NoAgent]
param(
    [string]$Power = "video-editor",
    [switch]$NoAgent
)
$ErrorActionPreference = "Stop"
$repo = $PSScriptRoot
$src = Join-Path $repo $Power

if (-not (Test-Path (Join-Path $src "plugin.json"))) {
    throw "No power named '$Power' in $repo"
}
if (-not (Get-Command kiro-cli -ErrorAction SilentlyContinue)) {
    throw "kiro-cli not found. Install Kiro CLI first: https://kiro.dev/docs/cli/"
}

Write-Host "Installing power '$Power'..."
kiro-cli powers install $src
if ($LASTEXITCODE -ne 0) { throw "kiro-cli powers install failed" }

if (-not $NoAgent) {
    $agentFile = Join-Path $repo "agents\$Power.json"
    if (Test-Path $agentFile) {
        $agentsDir = Join-Path $HOME ".kiro\agents"
        New-Item -ItemType Directory -Force $agentsDir | Out-Null
        $dest = Join-Path $agentsDir "$Power.json"
        if (Test-Path $dest) {
            Write-Host "Agent file already exists, leaving it alone: $dest"
        } else {
            Copy-Item $agentFile $dest
            Write-Host "Installed agent: $dest"
        }
    }
}

# Create the user's config with defaults (never replaces an existing one).
$script = Get-ChildItem (Join-Path $src "skills") -Recurse -Filter *.py | Where-Object { $_.Directory.Name -eq "scripts" } | Select-Object -First 1
if ($script) {
    $py = if (Get-Command python -ErrorAction SilentlyContinue) { "python" } else { "py" }
    & $py $script.FullName config init | Out-Null
    & $py $script.FullName doctor
}

Write-Host ""
Write-Host "Done. Start it with:  kiro-cli chat --agent $Power"
Write-Host "Or mention one of the power's keywords (see $Power\plugin.json) in any Kiro chat."
