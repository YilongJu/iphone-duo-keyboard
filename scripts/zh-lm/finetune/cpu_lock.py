"""The lock file that the CPU-heavy jobs of the zh-lm work share (build/zh-lm/cpu.lock).

Only one CPU-heavy command runs at a time, so the whole machine stays under the user's ceiling of
85% CPU. The design copies gpu_lock.py of lm-finetune2: a holder creates the file exclusively and
deletes it when its work ends, also after an error. The lock file holds the label, the side
("windows" or "wsl"), the holder PID and a start token of the holder process (the process
creation time), and later the PID and token of the command that the holder runs.

A waiter looks again every 10 seconds. A lock is stale when the holder process and the command
process are both dead (a PID whose start token differs counts as dead, because the PID was
reused). A waiter removes a stale lock and takes it. The check works across the two sides: from
Windows it reads /proc in WSL through wsl.exe, and from WSL it asks powershell.exe.

The script uses only the standard library, so the same file runs under any Windows Python and
under python3 in WSL.

Usage (from Windows or from WSL):
  python cpu_lock.py run --label NAME --threads N -- COMMAND [ARGUMENTS...]
  python cpu_lock.py status
In Python: `with CpuLock("NAME"): ...` (it does not register with the governor).

`run` waits for the lock, starts the command, registers the command with the governor
(scripts/zh-lm/finetune/governor.py), waits for the command, unregisters, releases the lock and
exits with the exit code of the command. It sets OMP_NUM_THREADS, MKL_NUM_THREADS,
OPENBLAS_NUM_THREADS, NUMEXPR_NUM_THREADS and CPU_LOCK_THREADS to N (1 to 8). In WSL it starts the
command as `taskset -c 0-15 nice -n 10 COMMAND` in a new process group. On Windows it starts the
command with the priority class BELOW_NORMAL.
"""
import argparse
import datetime
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LOCK_PATH = ROOT / "build" / "zh-lm" / "cpu.lock"
RETRY_SECONDS = 10
WAIT_REPORT_SECONDS = 600
MAX_THREADS = 8
SIDE = "windows" if os.name == "nt" else "wsl"
WSL = ["wsl.exe", "-d", "Ubuntu", "--"]


def now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


# ---- process identity on both sides -------------------------------------------------------------

def _windows_token_native(pid: int):
    """The creation time (FILETIME, 100 ns units) of a live Windows process, or None if it is dead."""
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        error = ctypes.get_last_error()
        if error == 87:  # ERROR_INVALID_PARAMETER: no process has this PID
            return None
        raise OSError(f"OpenProcess({pid}) failed with Windows error {error}")
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            raise OSError(f"GetExitCodeProcess({pid}) failed with Windows error {ctypes.get_last_error()}")
        if code.value != 259:  # STILL_ACTIVE
            return None
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel32.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
            raise OSError(f"GetProcessTimes({pid}) failed with Windows error {ctypes.get_last_error()}")
        return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
    finally:
        kernel32.CloseHandle(handle)


def _windows_token_from_wsl(pid: int):
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command",
         f"$p = Get-Process -Id {pid} -ErrorAction SilentlyContinue; if ($p) {{ $p.StartTime.ToFileTimeUtc() }} else {{ 'dead' }}"],
        capture_output=True, text=True)
    out = result.stdout.strip()
    if result.returncode != 0 or not out:
        raise OSError(f"powershell.exe could not check Windows PID {pid}: code {result.returncode}, {result.stderr.strip()}")
    return None if out == "dead" else int(out)


def _wsl_token_native(pid: int):
    try:
        text = Path(f"/proc/{pid}/stat").read_text()
    except FileNotFoundError:
        return None
    fields = text[text.rindex(")") + 2:].split()
    if fields[0] == "Z":  # a zombie has ended
        return None
    return int(fields[19])  # field 22 of /proc/PID/stat: start time in clock ticks after boot


def _wsl_token_from_windows(pid: int):
    result = subprocess.run(WSL + ["cat", f"/proc/{pid}/stat"], capture_output=True, text=True)
    if result.returncode != 0:
        if "No such file" in result.stderr:
            return None
        raise OSError(f"wsl.exe could not read /proc/{pid}/stat: code {result.returncode}, {result.stderr.strip()}")
    text = result.stdout
    fields = text[text.rindex(")") + 2:].split()
    return None if fields[0] == "Z" else int(fields[19])


def process_token(side: str, pid: int):
    """The start token of a live process on the given side, or None if the process is dead."""
    if side == "windows":
        return _windows_token_native(pid) if SIDE == "windows" else _windows_token_from_wsl(pid)
    if side == "wsl":
        return _wsl_token_native(pid) if SIDE == "wsl" else _wsl_token_from_windows(pid)
    raise ValueError(f"unknown side {side!r}")


def process_alive(side: str, pid: int, token) -> bool:
    current = process_token(side, pid)
    return current is not None and current == token


# ---- the lock -----------------------------------------------------------------------------------

def read_lock():
    """The content of the lock file, or None if the file does not exist. A half-written file
    raises ValueError, and the caller tries again later."""
    try:
        text = LOCK_PATH.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    return json.loads(text)


def lock_is_stale(content: dict) -> bool:
    side = content["side"]
    if process_alive(side, content["pid"], content["token"]):
        return False
    if "child_pid" in content and process_alive(side, content["child_pid"], content["child_token"]):
        return False
    return True


def _break_stale(content: dict) -> None:
    """Removes the lock file if it still holds the same stale content. A second file
    (cpu.lock.break) makes sure that only one waiter removes it."""
    breaker = LOCK_PATH.with_name(LOCK_PATH.name + ".break")
    try:
        with open(breaker, "x", encoding="utf-8") as file:
            file.write(json.dumps({"side": SIDE, "pid": os.getpid(), "start": now()}) + "\n")
    except FileExistsError:
        if time.time() - breaker.stat().st_mtime > 120:
            raise SystemExit(f"the file {breaker} is older than 2 minutes; a waiter died while it removed a stale lock. "
                             f"Check {LOCK_PATH} and delete {breaker} by hand: {breaker.read_text(errors='replace').strip()}")
        return
    try:
        if read_lock() == content:
            LOCK_PATH.unlink()
            print(f"{now()} removed the stale CPU lock (holder and command are dead): {json.dumps(content)}", flush=True)
    finally:
        breaker.unlink()


class CpuLock:
    def __init__(self, label: str):
        self.label, self.held = label, False
        self.content = {"label": label, "side": SIDE, "pid": os.getpid(),
                        "token": process_token(SIDE, os.getpid())}

    def __enter__(self):
        LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
        last_report, last_holder = 0.0, None
        while True:
            try:
                with open(LOCK_PATH, "x", encoding="utf-8") as file:
                    self.content["start"] = now()
                    file.write(json.dumps(self.content) + "\n")
                self.held = True
                print(f"{now()} took the CPU lock {LOCK_PATH}: {self.label}", flush=True)
                return self
            except FileExistsError:
                try:
                    content = read_lock()
                except ValueError:
                    time.sleep(1)
                    continue
                if content is None:
                    continue
                if lock_is_stale(content):
                    _break_stale(content)
                    continue
                holder = (content["side"], content["pid"], content.get("child_pid"))
                if holder != last_holder or time.time() - last_report > WAIT_REPORT_SECONDS:
                    print(f"{now()} waiting: the CPU lock is held: {json.dumps(content)}", flush=True)
                    last_report, last_holder = time.time(), holder
                time.sleep(RETRY_SECONDS)

    def set_child(self, pid: int) -> None:
        """Writes the PID of the command into the lock file, so the lock stays valid while the
        command runs, also if the holder dies first."""
        self.content["child_pid"] = pid
        self.content["child_token"] = process_token(SIDE, pid)
        temporary = LOCK_PATH.with_name(f"{LOCK_PATH.name}.{os.getpid()}.tmp")
        temporary.write_text(json.dumps(self.content) + "\n", encoding="utf-8")
        os.replace(temporary, LOCK_PATH)

    def __exit__(self, *exception):
        if self.held:
            self.held = False
            if read_lock() != self.content:
                raise SystemExit(f"the CPU lock {LOCK_PATH} no longer holds this holder's content: {read_lock()}")
            LOCK_PATH.unlink()
            print(f"{now()} released the CPU lock {LOCK_PATH}: {self.label}", flush=True)


# ---- command line -------------------------------------------------------------------------------

def run(label: str, threads: int, command: list) -> int:
    if not 1 <= threads <= MAX_THREADS:
        raise SystemExit(f"--threads must be 1 to {MAX_THREADS}, got {threads}")
    if not command:
        raise SystemExit("give the command after --")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import governor
    environment = dict(os.environ)
    for name in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS", "CPU_LOCK_THREADS"):
        environment[name] = str(threads)
    with CpuLock(label) as lock:
        if SIDE == "wsl":
            child = subprocess.Popen(["taskset", "-c", "0-15", "nice", "-n", "10"] + command,
                                     env=environment, start_new_session=True)
            registration = {"wsl_pgid": child.pid}
        else:
            child = subprocess.Popen(command, env=environment, creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS)
            registration = {"windows_pid": child.pid}
        try:
            lock.set_child(child.pid)
            governor.register(label, registration)
            print(f"{now()} started {label} as {SIDE} PID {child.pid} with {threads} threads: {command}", flush=True)
            code = child.wait()
        except BaseException:
            if SIDE == "wsl":
                os.killpg(child.pid, 9)
            else:
                child.kill()
            child.wait()
            raise
        finally:
            governor.unregister(label)
        print(f"{now()} {label} ended with exit code {code}", flush=True)
    return code


def status() -> None:
    content = read_lock()
    if content is None:
        print("the CPU lock is free")
        return
    age = time.time() - LOCK_PATH.stat().st_mtime
    state = "stale" if lock_is_stale(content) else "held"
    print(f"the CPU lock is {state} ({age / 60:.1f} min since the last write): {json.dumps(content)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="action", required=True)
    run_parser = commands.add_parser("run", help="wait for the lock, run the command, release the lock")
    run_parser.add_argument("--label", required=True, help="a short name of the job (letters, digits, - and _)")
    run_parser.add_argument("--threads", required=True, type=int, help=f"threads of the command, 1 to {MAX_THREADS}")
    run_parser.add_argument("command", nargs=argparse.REMAINDER, help="-- COMMAND [ARGUMENTS...]")
    commands.add_parser("status", help="show the holder of the lock")
    arguments = parser.parse_args()
    if arguments.action == "status":
        status()
        return
    command = arguments.command[1:] if arguments.command[:1] == ["--"] else arguments.command
    sys.exit(run(arguments.label, arguments.threads, command))


if __name__ == "__main__":
    main()
