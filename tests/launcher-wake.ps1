# Launcher wake tests: a lane with no parent lane wakes the session that launched it, once per wait, never after a kill;
# Claude's folder trust dialog (which opens on "No, exit") is answered with "Yes". Real PTY, fake CLI, fake wake.
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$env:LANES_HOME = Join-Path ([IO.Path]::GetTempPath()) ('lanes-wake-' + [guid]::NewGuid().ToString('N'))
$env:LANES_HEAD = 'test-head'
Remove-Item Env:LANES_LANE -ErrorAction SilentlyContinue
Import-Module (Join-Path $repo 'Lanes.psm1') -Force -DisableNameChecking
$python = (Get-Command python).Source
$dialog = Join-Path $PSScriptRoot 'fake-trust-dialog.py'
$wake = '"' + $python + '" "' + (Join-Path $PSScriptRoot 'fake-wake.py') + '" "{event}"'
$session = '00000000-1111-2222-3333-444444444444'
function Assert($value, $message) { if (-not $value) { throw "FAIL $message" }; "PASS $message" }
function Wait-Until([scriptblock]$check, [int]$seconds = 20) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $deadline) { if (& $check) { return $true }; Start-Sleep -Milliseconds 200 }
    return $false
}
function Woken($name) {
    $p = Join-Path (Get-LanesRoot) $name 'woken.jsonl'
    if (-not (Test-Path $p)) { return @() }
    @(Get-Content $p | ForEach-Object { $_ | ConvertFrom-Json })
}
$work = Join-Path $env:LANES_HOME 'work'; New-Item -ItemType Directory -Force $work | Out-Null
try {
    # 1. trust dialog answered Yes, then the lane's question wakes the launcher once, after the wait
    $null = Start-Lane trust -Kind claude -Command ('"' + $python + '" "' + $dialog + '"') -Cwd $work -Hidden `
        -LauncherSession $session -WakeCommand $wake -WakeAfterSeconds 6
    $choice = Join-Path (Get-LanesRoot) 'trust\trust-choice.txt'
    Assert (Wait-Until { Test-Path $choice }) 'trust dialog answered'
    Assert ((Get-Content $choice) -eq 'yes') 'trust dialog answered with Yes, not the default No'
    Assert (Wait-Until { (Get-LaneState trust).state -eq 'needs-input' }) 'question after trust detected'
    Start-Sleep -Seconds 3
    Assert ((Woken trust).Count -eq 0) 'no wake before the wait is over'
    Assert (Wait-Until { (Woken trust).Count -ge 1 } 15) 'launcher woken after the wait'
    $ev = (Woken trust)[0]
    Assert ($ev.launcherSession -eq $session -and $ev.lane -eq 'trust' -and $ev.state -eq 'needs-input') 'wake names the lane, its state and the launcher'
    Assert ($ev.label -match 'deploy now' -and $ev.label -notmatch '\u2500') 'wake label carries the question, no box rules'
    Start-Sleep -Seconds 8
    Assert ((Woken trust).Count -eq 1) 'one wake per wait'
    $null = Stop-Lane trust
    Start-Sleep -Seconds 2
    Assert ((Woken trust).Count -eq 1) 'a killed lane sends no exit wake'

    # 2. a lane that exits by itself wakes the launcher at once
    $null = Start-Lane quits -Kind other -Command 'cmd.exe /c exit 3' -Cwd $work -Hidden -LauncherSession $session -WakeCommand $wake
    Assert (Wait-Until { @(Woken quits | Where-Object { $_.state -eq 'died' }).Count -eq 1 }) 'a lane that dies wakes the launcher'

    # 3. a lane with a parent lane is notified through the parent, never by a launcher wake
    $null = Start-Lane parent -Kind other -Command 'cmd.exe /k' -Cwd $work -Hidden -LauncherSession 'none'
    $env:LANES_LANE = 'parent'
    $null = Start-Lane child -Kind other -Command 'cmd.exe /c exit 4' -Cwd $work -Hidden -LauncherSession $session -WakeCommand $wake
    Remove-Item Env:LANES_LANE
    Assert (Wait-Until { (Get-LaneState child).state -eq 'died' }) 'child finished'
    Start-Sleep -Seconds 2
    Assert ((Woken child).Count -eq 0 -and -not (Read-JsonFile (Join-Path (Get-LanesRoot) 'child\state.json')).meta.launcherSession) 'parent lane wins over launcher wake'

    # 4. no launcher session: nothing changes
    $null = Start-Lane plain -Kind other -Command 'cmd.exe /c exit 5' -Cwd $work -Hidden -LauncherSession 'none' -WakeCommand $wake
    Assert (Wait-Until { (Get-LaneState plain).state -eq 'died' }) 'plain lane finished'
    Start-Sleep -Seconds 2
    Assert ((Woken plain).Count -eq 0) 'no launcher, no wake'
    'All launcher wake checks passed'
}
finally {
    foreach ($n in 'trust', 'quits', 'parent', 'child', 'plain') { try { $null = Stop-Lane $n -Hard } catch { } }
    "Evidence retained in $env:LANES_HOME"
}
