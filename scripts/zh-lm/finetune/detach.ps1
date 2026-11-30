# Starts one job script as a process that does not belong to the shell that starts it.
#
# Copy of scripts/lm-domain/detach.ps1 of the worktree lm-domain, with the logs and the state in
# build/zh-lm/finetune/. The Windows service for management (WMI) creates the process, so a
# restart of the calling shell or session leaves the job running. job.sh writes the log
# build/zh-lm/finetune/logs/NAME.log and the state files build/zh-lm/finetune/state/NAME.started
# and NAME.done. A job script must be safe to start again: it skips the work that is already done.
#
# Usage, from any folder (paths relative to the worktree root):
#   powershell -NoProfile -File scripts/zh-lm/finetune/detach.ps1 -Name NAME -Where bash -Script scripts/zh-lm/finetune/jobs/JOB.sh [-Arguments "..."]
# -Where wsl runs the script in the Ubuntu distribution of WSL, and -Where bash runs it in Git Bash.
param(
    [Parameter(Mandatory = $true)][string]$Name,
    [Parameter(Mandatory = $true)][ValidateSet("wsl", "bash")][string]$Where,
    [Parameter(Mandatory = $true)][string]$Script,
    [string]$Arguments = ""
)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
if (-not (Test-Path (Join-Path $root $Script))) { throw "the job script $Script does not exist under $root" }
$state = Join-Path $root "build\zh-lm\finetune\state"
New-Item -ItemType Directory -Force $state | Out-Null
New-Item -ItemType Directory -Force (Join-Path $root "build\zh-lm\finetune\logs") | Out-Null
$started = Join-Path $state "$Name.started"
$done = Join-Path $state "$Name.done"
if ((Test-Path $started) -and -not (Test-Path $done)) {
    $text = Get-Content $started -Raw
    if ($text -match "windows_pid (\d+)") {
        if (Get-Process -Id ([int]$Matches[1]) -ErrorAction SilentlyContinue) {
            throw "the job $Name is still running: $text"
        }
    }
}
if ($Where -eq "wsl") {
    $drive = $root.Substring(0, 1).ToLower()
    $linuxRoot = "/mnt/$drive" + ($root.Substring(2) -replace "\\", "/")
    $commandLine = "wsl.exe -d Ubuntu -- bash $linuxRoot/scripts/zh-lm/finetune/job.sh $Name $Script $Arguments"
} else {
    $unixRoot = $root -replace "\\", "/"
    $commandLine = "`"C:\Program Files\Git\bin\bash.exe`" `"$unixRoot/scripts/zh-lm/finetune/job.sh`" $Name $Script $Arguments"
}
Remove-Item -Force -ErrorAction SilentlyContinue $done
$result = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $commandLine; CurrentDirectory = $root }
if ($result.ReturnValue -ne 0) { throw "Win32_Process.Create returned $($result.ReturnValue) for: $commandLine" }
$now = Get-Date -Format "yyyy-MM-ddTHH:mm:ssK"
Set-Content -Path $started -Encoding ascii -Value "started $now windows_pid $($result.ProcessId) command $commandLine"
Write-Output "started $Name as Windows process $($result.ProcessId)"
