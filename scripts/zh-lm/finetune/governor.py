"""The load governor of the zh-lm work: it pauses the registered jobs when the machine is too busy.

The user's ceiling is 85% CPU for the whole machine. The load logger
(scripts/zh-lm/monitor/log_load.ps1) writes one row to build/zh-lm/monitor/load.csv every 10
seconds. The governor reads the last two rows every 10 seconds:
  - both rows above 85: the governor suspends every registered job;
  - both rows below 75: the governor resumes the jobs that it suspended;
  - otherwise the governor keeps the current state.
While the state is "paused", the governor also suspends each job that registers later. When the
newest row is older than 60 seconds (the logger stopped), the governor logs that and changes no
job until the rows are current again.

A job registers with one file build/zh-lm/finetune/governor/jobs/LABEL.json that holds either
{"windows_pid": N} (the governor suspends that process and all of its child processes, with
psutil) or {"wsl_pgid": N} (the governor sends SIGSTOP and SIGCONT to that process group in WSL
with `wsl.exe -d Ubuntu -- kill -STOP -- -N`). The governor removes the file of a dead job.

The governor runs until build/zh-lm/monitor/stop or build/zh-lm/finetune/governor.stop exists.
Before it ends, it resumes the jobs that it suspended. It logs each pause, resume, error and
removal to build/zh-lm/finetune/governor/governor.log. The file state.json beside the log keeps
the suspended jobs, so a new governor resumes them after a crash of the old one.

--test-threshold PAUSE RESUME runs a test governor with other thresholds in its own folder
build/zh-lm/finetune/governor-test/ (its own jobs, log, state and stop file governor.stop), so a
test never touches the real jobs. --test-load-csv FILE (only with --test-threshold) reads another
load file, for a test of the stale-row check.

Usage:
  python governor.py daemon [--test-threshold PAUSE RESUME]     (Windows Python with psutil)
  python governor.py register --label NAME (--windows-pid N | --wsl-pgid N) [--test]
  python governor.py unregister --label NAME [--test]
  python governor.py status [--test]
register, unregister and status use only the standard library, so they run in WSL too.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cpu_lock  # noqa: E402

ROOT = cpu_lock.ROOT
LOAD_CSV = ROOT / "build" / "zh-lm" / "monitor" / "load.csv"
REAL_STOP_FILES = [ROOT / "build" / "zh-lm" / "monitor" / "stop", ROOT / "build" / "zh-lm" / "finetune" / "governor.stop"]
REAL_FOLDER = ROOT / "build" / "zh-lm" / "finetune" / "governor"
TEST_FOLDER = ROOT / "build" / "zh-lm" / "finetune" / "governor-test"
PAUSE_ABOVE = 85.0
RESUME_BELOW = 75.0
CYCLE_SECONDS = 10
STALE_ROW_SECONDS = 60
LABEL_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")
WSL = cpu_lock.WSL


def folder(test: bool) -> Path:
    return TEST_FOLDER if test else REAL_FOLDER


def now() -> str:
    return cpu_lock.now()


# ---- registration (standard library only) -------------------------------------------------------

def register(label: str, target: dict, test: bool = False) -> Path:
    if not LABEL_PATTERN.match(label):
        raise SystemExit(f"the label {label!r} may hold only letters, digits, '.', '-' and '_'")
    if len(target) != 1 or next(iter(target)) not in ("windows_pid", "wsl_pgid"):
        raise SystemExit(f"a registration holds exactly one of windows_pid and wsl_pgid, got {target}")
    jobs = folder(test) / "jobs"
    jobs.mkdir(parents=True, exist_ok=True)
    path = jobs / f"{label}.json"
    if path.exists():
        old = json.loads(path.read_text(encoding="utf-8"))
        if job_alive(old):
            raise SystemExit(f"the label {label} is already registered by a live job: {old}")
    content = {"label": label, **target, "registered": now()}
    if "windows_pid" in target:
        content["token"] = cpu_lock.process_token("windows", target["windows_pid"])
        if content["token"] is None:
            raise SystemExit(f"the Windows process {target['windows_pid']} does not exist")
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(content) + "\n", encoding="utf-8")
    os.replace(temporary, path)
    print(f"{now()} registered {label} with the governor: {target}", flush=True)
    return path


def unregister(label: str, test: bool = False) -> None:
    path = folder(test) / "jobs" / f"{label}.json"
    if path.exists():
        path.unlink()
        print(f"{now()} unregistered {label} from the governor", flush=True)


def wsl_group_alive(pgid: int) -> bool:
    if cpu_lock.SIDE == "wsl":
        try:
            os.killpg(pgid, 0)
            return True
        except ProcessLookupError:
            return False
    result = subprocess.run(WSL + ["kill", "-0", "--", f"-{pgid}"], capture_output=True, text=True)
    if result.returncode == 0:
        return True
    if "No such process" in result.stderr or "No such process" in result.stdout:
        return False
    raise OSError(f"wsl.exe kill -0 -- -{pgid} failed with code {result.returncode}: {result.stderr.strip()} {result.stdout.strip()}")


def job_alive(job: dict) -> bool:
    if "windows_pid" in job:
        return cpu_lock.process_alive("windows", job["windows_pid"], job["token"])
    return wsl_group_alive(job["wsl_pgid"])


# ---- the daemon ---------------------------------------------------------------------------------

class Governor:
    def __init__(self, pause_above: float, resume_below: float, test: bool, load_csv: Path):
        self.load_csv = load_csv
        if not resume_below < pause_above:
            raise SystemExit(f"the resume threshold {resume_below} must be below the pause threshold {pause_above}")
        import psutil  # only the daemon needs psutil
        self.psutil = psutil
        self.pause_above, self.resume_below, self.test = pause_above, resume_below, test
        self.folder = folder(test)
        self.jobs = self.folder / "jobs"
        self.jobs.mkdir(parents=True, exist_ok=True)
        self.log_path = self.folder / "governor.log"
        self.state_path = self.folder / "state.json"
        self.pid_path = self.folder / "governor.pid"
        self.stop_files = [self.folder / "governor.stop"] if test else REAL_STOP_FILES
        self.stale_logged = False

    def log(self, text: str) -> None:
        line = f"{now()} {text}"
        print(line, flush=True)
        with open(self.log_path, "a", encoding="utf-8") as file:
            file.write(line + "\n")

    def load_state(self) -> dict:
        if not self.state_path.exists():
            return {"paused": False, "suspended": {}}
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def save_state(self, state: dict) -> None:
        temporary = self.state_path.with_name(self.state_path.name + ".tmp")
        temporary.write_text(json.dumps(state, indent=1) + "\n", encoding="utf-8")
        os.replace(temporary, self.state_path)

    def last_two_rows(self):
        with open(self.load_csv, "rb") as file:
            file.seek(0, os.SEEK_END)
            file.seek(max(0, file.tell() - 4096))
            lines = [line for line in file.read().decode("ascii").splitlines() if line.strip()]
        rows = []
        for line in lines[-2:]:
            parts = line.split(",")
            rows.append((datetime.datetime.fromisoformat(parts[0]), float(parts[1])))
        if len(rows) != 2:
            raise ValueError(f"{self.load_csv} has fewer than two data rows")
        return rows

    def registered(self) -> dict:
        jobs = {}
        for path in sorted(self.jobs.glob("*.json")):
            try:
                job = json.loads(path.read_text(encoding="utf-8"))
            except (ValueError, FileNotFoundError):
                continue  # being written or removed now; the next cycle reads it
            jobs[job["label"]] = job
        return jobs

    def remove_dead(self, jobs: dict, state: dict) -> None:
        for label, job in list(jobs.items()):
            try:
                alive = job_alive(job)
            except OSError as error:
                self.log(f"ERROR could not check {label} {job}: {error}")
                continue
            if not alive:
                path = self.jobs / f"{label}.json"
                if path.exists() and json.loads(path.read_text(encoding="utf-8")) == job:
                    path.unlink()
                self.log(f"removed the dead registration {label}: {job}")
                del jobs[label]
                state["suspended"].pop(label, None)

    def windows_tree(self, job: dict):
        process = self.psutil.Process(job["windows_pid"])
        return [process] + process.children(recursive=True)

    def suspend(self, label: str, job: dict) -> bool:
        if "windows_pid" in job:
            tree = self.windows_tree(job)
            for process in tree:
                process.suspend()
            self.log(f"  suspended {label}: Windows PIDs {[p.pid for p in tree]}")
            return True
        result = subprocess.run(WSL + ["kill", "-STOP", "--", f"-{job['wsl_pgid']}"], capture_output=True, text=True)
        if result.returncode != 0:
            self.log(f"ERROR kill -STOP -- -{job['wsl_pgid']} for {label} failed with code {result.returncode}: {result.stderr.strip()}")
            return False
        self.log(f"  suspended {label}: WSL process group {job['wsl_pgid']}")
        return True

    def resume(self, label: str, job: dict) -> None:
        if "windows_pid" in job:
            tree = self.windows_tree(job)
            for process in reversed(tree):
                process.resume()
            self.log(f"  resumed {label}: Windows PIDs {[p.pid for p in tree]}")
            return
        result = subprocess.run(WSL + ["kill", "-CONT", "--", f"-{job['wsl_pgid']}"], capture_output=True, text=True)
        if result.returncode != 0:
            raise OSError(f"kill -CONT -- -{job['wsl_pgid']} for {label} failed with code {result.returncode}: {result.stderr.strip()}")
        self.log(f"  resumed {label}: WSL process group {job['wsl_pgid']}")

    def resume_all(self, state: dict) -> None:
        for label, job in list(state["suspended"].items()):
            try:
                if job_alive(job):
                    self.resume(label, job)
                else:
                    self.log(f"  {label} ended while it was suspended: {job}")
            except (OSError, self.psutil.Error) as error:
                self.log(f"ERROR could not resume {label} {job}: {error!r}")
                continue
            del state["suspended"][label]

    def cycle(self, state: dict) -> None:
        rows = self.last_two_rows()
        newest = rows[-1][0]
        age = (datetime.datetime.now() - newest).total_seconds()
        loads = [row[1] for row in rows]
        jobs = self.registered()
        self.remove_dead(jobs, state)
        if age > STALE_ROW_SECONDS:
            if not self.stale_logged:
                self.log(f"ERROR the newest row of {self.load_csv} is {age:.0f} s old; the governor changes no job until the rows are current")
                self.stale_logged = True
            return
        if self.stale_logged:
            self.log(f"the rows of {self.load_csv} are current again (newest {newest.isoformat()})")
            self.stale_logged = False
        load_text = f"load {loads[0]:.1f} and {loads[1]:.1f} (rows {rows[0][0].time()} and {rows[1][0].time()})"
        if not state["paused"] and all(load > self.pause_above for load in loads):
            state["paused"] = True
            self.log(f"PAUSE {load_text} above {self.pause_above}; jobs: {sorted(jobs)}")
        elif state["paused"] and all(load < self.resume_below for load in loads):
            state["paused"] = False
            self.log(f"RESUME {load_text} below {self.resume_below}; jobs: {sorted(state['suspended'])}")
            self.resume_all(state)
        if state["paused"]:
            for label, job in jobs.items():
                if label in state["suspended"]:
                    continue
                try:
                    if self.suspend(label, job):
                        state["suspended"][label] = job
                except self.psutil.Error as error:
                    self.log(f"ERROR could not suspend {label} {job}: {error!r}")

    def check_single(self) -> None:
        if self.pid_path.exists():
            old = json.loads(self.pid_path.read_text(encoding="utf-8"))
            if cpu_lock.process_alive("windows", old["pid"], old["token"]):
                raise SystemExit(f"a governor already runs: {old}")
        content = {"pid": os.getpid(), "token": cpu_lock.process_token("windows", os.getpid()), "start": now(),
                   "pause_above": self.pause_above, "resume_below": self.resume_below}
        self.pid_path.write_text(json.dumps(content) + "\n", encoding="utf-8")

    def run(self) -> None:
        self.check_single()
        state = self.load_state()
        self.log(f"START governor PID {os.getpid()}: pause above {self.pause_above}, resume below {self.resume_below}, "
                 f"jobs folder {self.jobs}, stop files {[str(p) for p in self.stop_files]}, state {state}")
        try:
            while not any(path.exists() for path in self.stop_files):
                self.cycle(state)
                self.save_state(state)
                time.sleep(CYCLE_SECONDS)
            stop = [str(p) for p in self.stop_files if p.exists()]
            self.log(f"STOP file {stop} exists; resuming the suspended jobs {sorted(state['suspended'])}")
            state["paused"] = False
            self.resume_all(state)
            self.save_state(state)
        except BaseException:
            self.log("CRASH " + traceback.format_exc().replace("\n", "\n    "))
            self.save_state(state)
            raise
        finally:
            self.pid_path.unlink()
        self.log("END governor")


def status(test: bool) -> None:
    base = folder(test)
    for name in ("governor.pid", "state.json"):
        path = base / name
        print(f"{name}: {path.read_text(encoding='utf-8').strip() if path.exists() else 'none'}")
    for path in sorted((base / "jobs").glob("*.json")):
        print(f"job: {path.read_text(encoding='utf-8').strip()}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="action", required=True)
    daemon = commands.add_parser("daemon")
    daemon.add_argument("--test-threshold", nargs=2, type=float, metavar=("PAUSE", "RESUME"))
    daemon.add_argument("--test-load-csv", help="test only: read this load file instead of build/zh-lm/monitor/load.csv")
    reg = commands.add_parser("register")
    reg.add_argument("--label", required=True)
    target = reg.add_mutually_exclusive_group(required=True)
    target.add_argument("--windows-pid", type=int)
    target.add_argument("--wsl-pgid", type=int)
    reg.add_argument("--test", action="store_true")
    unreg = commands.add_parser("unregister")
    unreg.add_argument("--label", required=True)
    unreg.add_argument("--test", action="store_true")
    stat = commands.add_parser("status")
    stat.add_argument("--test", action="store_true")
    arguments = parser.parse_args()
    if arguments.action == "daemon":
        if cpu_lock.SIDE != "windows":
            raise SystemExit("run the governor daemon with Windows Python")
        if arguments.test_threshold:
            load_csv = Path(arguments.test_load_csv) if arguments.test_load_csv else LOAD_CSV
            Governor(arguments.test_threshold[0], arguments.test_threshold[1], test=True, load_csv=load_csv).run()
        else:
            if arguments.test_load_csv:
                raise SystemExit("--test-load-csv needs --test-threshold")
            Governor(PAUSE_ABOVE, RESUME_BELOW, test=False, load_csv=LOAD_CSV).run()
    elif arguments.action == "register":
        if arguments.windows_pid is not None:
            register(arguments.label, {"windows_pid": arguments.windows_pid}, arguments.test)
        else:
            register(arguments.label, {"wsl_pgid": arguments.wsl_pgid}, arguments.test)
    elif arguments.action == "unregister":
        unregister(arguments.label, arguments.test)
    else:
        status(arguments.test)


if __name__ == "__main__":
    main()
