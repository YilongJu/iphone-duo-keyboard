# Logs the load of the whole machine every 10 seconds, so the report can show that the model
# work stayed under the user's ceiling of 85% CPU.
#
# Output: build/zh-lm/monitor/load.csv with the columns
#   time, cpu_percent (all 32 logical cores together), gpu_percent, gpu_memory_mb
# The script stops when the file build/zh-lm/monitor/stop exists.
#
# Usage, from the worktree root:
#   powershell -NoProfile -File scripts/zh-lm/monitor/log_load.ps1
param([int]$Seconds = 10)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$folder = Join-Path $root "build\zh-lm\monitor"
New-Item -ItemType Directory -Force $folder | Out-Null
$csv = Join-Path $folder "load.csv"
$stop = Join-Path $folder "stop"
if (-not (Test-Path $csv)) { "time,cpu_percent,gpu_percent,gpu_memory_mb" | Out-File -Encoding ascii $csv }
while (-not (Test-Path $stop)) {
    $cpu = (Get-Counter '\Processor(_Total)\% Processor Time' -SampleInterval $Seconds -MaxSamples 1).CounterSamples[0].CookedValue
    $gpu = & nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader,nounits
    $parts = $gpu.Split(",") | ForEach-Object { $_.Trim() }
    $line = "{0},{1:F1},{2},{3}" -f (Get-Date -Format "yyyy-MM-ddTHH:mm:ss"), $cpu, $parts[0], $parts[1]
    Add-Content -Encoding ascii $csv $line
}
