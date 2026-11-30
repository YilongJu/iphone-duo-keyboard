# Load controls of the zh-lm fine-tune

The user's ceiling is 85% CPU for the whole machine. Other apps already use 20% to 60%. Two
tools keep the fine-tune work under the ceiling:

- `cpu_lock.py` lets only one CPU-heavy command run at a time.
- `governor.py` suspends the registered jobs when the machine load stays above 85%, and resumes
  them when the load falls below 75%.

All paths below are relative to the worktree root
`D:\Github\iphone-duo-keyboard\build\worktrees\zh-lm` (in WSL:
`/mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm`).

## Glossary

- **CPU lock**: the file `build/zh-lm/cpu.lock`. The process that created the file is the
  holder. The file holds the label, the side (`windows` or `wsl`), the holder PID, the command
  PID and a start token for each PID.
- **Start token**: the creation time of a process (Windows FILETIME, or field 22 of
  `/proc/PID/stat` in WSL). A PID with a different start token is a reused PID, so the original
  process is dead.
- **Stale lock**: a CPU lock whose holder and command are both dead. The next waiter removes it.
- **Registration**: the file `build/zh-lm/finetune/governor/jobs/LABEL.json` that tells the
  governor which process to suspend.
- **Governor**: the long-running Windows process `governor.py daemon`.

## Python for each side

- Windows: `D:\Github\iphone-duo-keyboard\build\worktrees\lm-domain\build\lm-domain\venv\Scripts\python.exe`
  (psutil 7.2.2 is already installed there, so no install was needed). `cpu_lock.py` and the
  `register` command use only the standard library, so any Windows Python runs them.
- WSL: `python3` of Ubuntu. Call WSL from PowerShell as `wsl.exe -d Ubuntu -- ...`, because Git
  Bash rewrites `/mnt` paths.

## CPU lock

Every CPU-heavy command (duo_cli batch runs, zh_score, quantize, conversion, PyTorch CPU
scoring) runs inside `cpu_lock.py run`.

From WSL (inside a job script, or through `wsl.exe -d Ubuntu --`):

```bash
python3 /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/finetune/cpu_lock.py run --label LABEL --threads 8 -- COMMAND ARGUMENTS
```

From Windows PowerShell:

```powershell
& D:\Github\iphone-duo-keyboard\build\worktrees\lm-domain\build\lm-domain\venv\Scripts\python.exe D:\Github\iphone-duo-keyboard\build\worktrees\zh-lm\scripts\zh-lm\finetune\cpu_lock.py run --label LABEL --threads 8 -- COMMAND ARGUMENTS
```

`run` does these steps:

1. It waits for the CPU lock. It looks again every 10 seconds and prints the holder when the
   holder changes, and every 10 minutes.
2. It sets `OMP_NUM_THREADS`, `MKL_NUM_THREADS`, `OPENBLAS_NUM_THREADS`, `NUMEXPR_NUM_THREADS` and
   `CPU_LOCK_THREADS` to the `--threads` value. The value must be 1 to 8, and `run` stops with an
   error for any other value. A PyTorch script must also call
   `torch.set_num_threads(int(os.environ["CPU_LOCK_THREADS"]))`.
3. In WSL it starts `taskset -c 0-15 nice -n 10 COMMAND` in a new process group. On Windows it
   starts the command with the priority class BELOW_NORMAL.
4. It registers the command with the governor under the same label (a `wsl_pgid` in WSL, a
   `windows_pid` on Windows).
5. It waits for the command, unregisters it, releases the lock and exits with the exit code of the
   command.

Use a label of letters, digits, `.`, `-` and `_`. Two live jobs cannot share a label.

Show the holder:

```bash
python3 /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/finetune/cpu_lock.py status
```

In Python, for CPU work inside the current process:

```python
import sys
sys.path.insert(0, r"D:\Github\iphone-duo-keyboard\build\worktrees\zh-lm\scripts\zh-lm\finetune")
import os, cpu_lock, governor
with cpu_lock.CpuLock("LABEL"):
    governor.register("LABEL", {"windows_pid": os.getpid()})
    try:
        ...  # the CPU work, with torch.set_num_threads(8) at most
    finally:
        governor.unregister("LABEL")
```

## Governor

The governor already runs (see the PID in `build/zh-lm/finetune/governor/governor.pid`). Start
it again only when that PID is dead:

```powershell
powershell -NoProfile -File D:\Github\iphone-duo-keyboard\build\worktrees\zh-lm\scripts\zh-lm\finetune\start_governor.ps1
```

Each 10 seconds the governor reads the last two rows of `build/zh-lm/monitor/load.csv`:

| Last two rows | Action |
| --- | --- |
| both above 85 | state "paused": suspend every registered job |
| both below 75 | state "running": resume the jobs that the governor suspended |
| any other case | keep the state |

While the state is "paused", the governor also suspends each job that registers later. When the
newest row is older than 60 seconds, the governor logs an error and changes no job until the rows
are current again. The governor removes the registration of a dead job.

Register a job that does not run through `cpu_lock.py run` (for example a GPU training job, which
must also hold the GPU lock):

```powershell
& D:\Github\iphone-duo-keyboard\build\worktrees\lm-domain\build\lm-domain\venv\Scripts\python.exe D:\Github\iphone-duo-keyboard\build\worktrees\zh-lm\scripts\zh-lm\finetune\governor.py register --label LABEL --windows-pid PID
```

```bash
python3 /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/finetune/governor.py register --label LABEL --wsl-pgid "$(ps -o pgid= -p $$ | tr -d ' ')"
```

In Python: `governor.register("LABEL", {"windows_pid": os.getpid()})`. Remove a registration with
`governor.py unregister --label LABEL`, or let the job end (the governor then removes it).

How the governor suspends a job:

- `windows_pid`: psutil suspends the process and all of its child processes. The `python.exe` of
  the venv is a launcher that starts the real interpreter as a child, so the launcher PID covers
  both.
- `wsl_pgid`: `wsl.exe -d Ubuntu -- kill -STOP -- -PGID`, and `kill -CONT` to resume. A WSL job
  started by `wsl.exe` is the leader of its own process group, so `$$` of the job script is the
  PGID.

A suspended job keeps its CPU lock, its GPU lock and its GPU memory.

Files:

- `build/zh-lm/finetune/governor/governor.log`: each start, pause, resume, removal, error and stop,
  with the time and the two load values.
- `build/zh-lm/finetune/governor/state.json`: the state and the suspended jobs. A new governor
  reads it, so it resumes the jobs that a crashed governor left suspended.
- `build/zh-lm/finetune/governor/governor.stdout.log`: the Python output before the log starts.

Show the state: `governor.py status`.

Stop the governor: create `build/zh-lm/finetune/governor.stop` (or `build/zh-lm/monitor/stop`,
which also stops the load logger). The governor resumes the suspended jobs before it ends. Delete
the stop file before the next start.

## Test mode

`governor.py daemon --test-threshold PAUSE RESUME` runs a test governor in its own folder
`build/zh-lm/finetune/governor-test/` (its own jobs, log, state and stop file `governor.stop`), so a
test never touches the real jobs. Register test jobs with `register --test`.
`--test-load-csv FILE` reads another load file. The test scripts are in `load_controls_test/`.

## WSL shuts down when it is idle

WSL stops the Ubuntu instance some seconds after the last `wsl.exe` session ends. Then all WSL
processes end and the PIDs start again from low numbers. A detached WSL job keeps its own
`wsl.exe` alive, so the job is safe. The start token in the CPU lock makes sure that a reused PID
after such a restart does not keep a dead lock alive.
