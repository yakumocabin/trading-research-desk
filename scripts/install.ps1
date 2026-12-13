# Research Desk installer: a Python 3.11+ virtual environment (.venv) with requirements.txt, then a check for
# Node.js and the model CLIs. install.bat runs this; start.bat runs it once when .venv is missing.
param([switch]$FromStart)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $Root

function Say([string]$Text, [string]$Color = 'Gray') { Write-Host $Text -ForegroundColor $Color }
function Ok([string]$Text) { Write-Host "  [OK] $Text" -ForegroundColor Green }
function Miss([string]$Text) { Write-Host "  [--] $Text" -ForegroundColor Yellow }

# The Python version if this one is 3.11 or newer and can make a virtual environment, else $null.
function Test-Python([string]$Exe, [string[]]$Pre) {
  $ErrorActionPreference = 'Continue'
  try {
    $out = & $Exe @Pre -c "import sys, venv, ensurepip; print('%d.%d.%d' % sys.version_info[:3]); raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" 2>$null
    if ($LASTEXITCODE -eq 0 -and $out) { return [string]($out | Select-Object -Last 1) }
  } catch {}
  return $null
}

function Find-Python {
  $candidates = New-Object System.Collections.ArrayList
  foreach ($launcher in @((Get-Command py -ErrorAction SilentlyContinue), "$env:LOCALAPPDATA\Programs\Python\Launcher\py.exe")) {
    $exe = if ($launcher -is [string]) { $launcher } elseif ($launcher) { $launcher.Source } else { $null }
    if ($exe -and (Test-Path -LiteralPath $exe)) {
      foreach ($v in '-3.11', '-3.12', '-3.13', '-3.14', '-3') { [void]$candidates.Add(@($exe, $v)) }
    }
  }
  foreach ($name in 'python', 'python3') {
    $cmd = Get-Command $name -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -notlike '*\WindowsApps\*') { [void]$candidates.Add(@($cmd.Source)) }  # not the Store stub
  }
  foreach ($dir in @("$env:LOCALAPPDATA\Programs\Python", $env:ProgramFiles)) {
    if ($dir -and (Test-Path -LiteralPath $dir)) {
      Get-ChildItem -LiteralPath $dir -Directory -Filter 'Python3*' -ErrorAction SilentlyContinue | Sort-Object Name |
        ForEach-Object { $p = Join-Path $_.FullName 'python.exe'; if (Test-Path -LiteralPath $p) { [void]$candidates.Add(@($p)) } }
    }
  }
  foreach ($c in $candidates) {
    $pre = @($c | Select-Object -Skip 1)
    $ver = Test-Python $c[0] $pre
    if ($ver) { return @{ Exe = $c[0]; Pre = $pre; Version = $ver } }
  }
  return $null
}

function Ask-Winget([string]$What, [string]$Id) {
  if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { return $false }
  $yes = Read-Host "  Install $What with winget now? Type Y and press Enter to install, or just press Enter to skip"
  if ($yes -notmatch '^[Yy]') { return $false }
  winget install --id $Id -e --source winget
  $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
  return $true
}

Say ''
Say '== Research Desk setup ==' Cyan
Say "Folder: $Root"
Say ''

# 1. Python and the virtual environment
$venvPy = Join-Path $Root '.venv\Scripts\python.exe'
if (Test-Path -LiteralPath $venvPy) {
  $ver = Test-Python $venvPy @()
  if (-not $ver) {
    Say 'The Python in .venv is too old or broken. Delete the .venv folder in the Research Desk folder, then run install.bat again.' Red
    exit 1
  }
  Ok "Python $ver (.venv already exists)"
} else {
  $py = Find-Python
  if (-not $py) {
    Miss 'Python 3.11 or newer was not found.'
    if (Ask-Winget 'Python 3.11' 'Python.Python.3.11') { $py = Find-Python }
  }
  if (-not $py) {
    Say ''
    Say 'Install Python 3.11 or newer first: https://www.python.org/downloads/' Yellow
    Say '(tick "Add python.exe to PATH" in its installer), then double-click install.bat again.' Yellow
    exit 1
  }
  Ok "Python $($py.Version): $($py.Exe) $($py.Pre -join ' ')"
  Say '  Creating .venv ...'
  & $py.Exe @($py.Pre) -m venv .venv
  if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $venvPy)) {
    Say 'Could not create the virtual environment (.venv); see the messages above.' Red
    exit 1
  }
}

# 2. Python packages (requirements.txt), installed by the desk's own command so start.bat can update them later
& $venvPy -m desk deps
if ($LASTEXITCODE -ne 0) { exit 1 }
Ok 'Python packages installed'

# 3. Node.js: the valuation, risk and portfolio computations run on it
Say ''
$node = Get-Command node -ErrorAction SilentlyContinue
if ($node) {
  Ok "Node.js $(& $node.Source --version)"
} else {
  Miss 'Node.js was not found. The valuation, risk and portfolio computations need it.'
  if (-not (Ask-Winget 'Node.js LTS' 'OpenJS.NodeJS.LTS')) { Say '  You can install the LTS version from https://nodejs.org' }
}

# 4. The model CLIs the desk signs in to, found the way the desk finds them (its first page shows the exact state)
$tools = $null
try { $tools = (& $venvPy -m desk tools) | ConvertFrom-Json } catch {}
$clis = @(
  @{ Cmd = 'claude'; Name = 'Claude Code'; What = 'uses your Claude subscription'; How = 'npm install -g @anthropic-ai/claude-code (not needed if the Claude desktop app is installed)' },
  @{ Cmd = 'codex'; Name = 'Codex'; What = 'uses your ChatGPT subscription; the engineer sandbox needs it too'; How = 'npm install -g @openai/codex' },
  @{ Cmd = 'agy'; Name = 'Antigravity'; What = 'uses your Google account; optional'; How = 'download it from the Google Antigravity website' }
)
foreach ($c in $clis) {
  $at = if ($tools) { $tools.($c.Cmd) } else { $null }
  if ($at -or (Get-Command $c.Cmd -ErrorAction SilentlyContinue)) { Ok "$($c.Name) ($($c.What))" }
  else { Miss "$($c.Name) not found ($($c.What)). Install: $($c.How)" }
}
Say '  You need at least one model: Claude Code, Codex, Antigravity, or an API key (DeepSeek and others).'

Say ''
Say 'Setup finished.' Green
if (-not $FromStart) {
  Say 'Double-click start.bat to start Research Desk. Your browser opens it already connected, on a page that lists'
  Say 'what is left to set up: signing in to the models and choosing a model for each position.'
}
exit 0
