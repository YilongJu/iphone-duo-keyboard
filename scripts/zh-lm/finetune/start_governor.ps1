# Starts the real load governor (governor.py daemon, pause above 85, resume below 75) as a process
# that does not belong to the calling shell, so a restart of the session leaves it running.
# The Windows service for management (WMI) creates the process, as in
# build/worktrees/lm-domain/scripts/lm-domain/detach.ps1. The output of Python before its own log
# starts (for example an import error) goes to build/zh-lm/finetune/governor/governor.stdout.log.
#
# Usage, from any folder:
#   powershell -NoProfile -File scripts/zh-lm/finetune/start_governor.ps1
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$python = "D:\Github\iphone-duo-keyboard\build\worktrees\lm-domain\build\lm-domain\venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "the training venv Python $python does not exist" }
$folder = Join-Path $root "build\zh-lm\finetune\governor"
New-Item -ItemType Directory -Force $folder | Out-Null
$pidFile = Join-Path $folder "governor.pid"
if (Test-Path $pidFile) {
    $old = Get-Content $pidFile -Raw | ConvertFrom-Json
    if (Get-Process -Id $old.pid -ErrorAction SilentlyContinue) { throw "a governor already runs: $($old | ConvertTo-Json -Compress)" }
}
$script = Join-Path $root "scripts\zh-lm\finetune\governor.py"
$out = Join-Path $folder "governor.stdout.log"
$commandLine = "cmd.exe /c `"`"$python`" -u `"$script`" daemon >> `"$out`" 2>&1`""
$result = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $commandLine; CurrentDirectory = $root }
if ($result.ReturnValue -ne 0) { throw "Win32_Process.Create returned $($result.ReturnValue) for: $commandLine" }
Start-Sleep 5
if (-not (Test-Path $pidFile)) { throw "the governor did not write $pidFile; read $out" }
Write-Output "started the governor: cmd.exe PID $($result.ProcessId); governor.pid: $(Get-Content $pidFile -Raw)"
