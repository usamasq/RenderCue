"""
RenderCue Runner - runs a queue of job specs, one Blender process per job.

Plain Python (no Blender UI): the add-on's modal operator calls poll() on a
timer, and tests call run_blocking(). Every run gets its own folder:

    <run_dir>/
        run.json            summary of the whole run (states of all jobs)
        job-01.json         spec given to the worker
        job-01.status.json  written by the worker while it renders
        job-01.log          everything the worker's Blender printed

Every job renders the run's snapshot (see snapshot.py), so a stopped run can
be resumed later with exactly the same file: QueueRun.resume(run_dir, ...).

Pause: request_pause() creates a PAUSE file in the run folder. The worker
checks for it after each frame is written and exits cleanly (state PAUSED),
so no frame is lost or cut off. A video job finishes its file first. The
runner then starts no further job until the run is resumed.

Rules (docs/PLAN.md): one process per job, the queue keeps going when a job
fails, and every job ends with an explicit state and reason.
"""

import json
import os
import subprocess
import sys
import time

WORKER_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "worker.py")

PENDING = "PENDING"
RUNNING = "RUNNING"
DONE = "DONE"
DONE_WITH_SKIPS = "DONE_WITH_SKIPS"
FAILED = "FAILED"
CANCELLED = "CANCELLED"
PAUSED = "PAUSED"
FINAL_STATES = {DONE, DONE_WITH_SKIPS, FAILED, CANCELLED, PAUSED}
FINISHED_OK = {DONE, DONE_WITH_SKIPS}
# A run with a job in one of these states did not get to the end of the queue
INTERRUPTED_STATES = {PENDING, RUNNING, CANCELLED, PAUSED}

PAUSE_FILE = "PAUSE"  # in the run folder; the worker looks for it


def blender_command(blender_binary):
    """Command builder for a real Blender executable."""
    def build(blend_path, job_path, status_path):
        return [blender_binary, "-b", blend_path,
                "--python", WORKER_SCRIPT, "--", job_path, status_path]
    return build


def python_module_command(python_executable=None):
    """Command builder for bpy installed as a Python module (tests, CI)."""
    def build(blend_path, job_path, status_path):
        return [python_executable or sys.executable, WORKER_SCRIPT,
                "--blend", blend_path, "--", job_path, status_path]
    return build


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _last_error_line(log_path):
    """Most useful line from a crashed worker's log, for the failure reason."""
    try:
        with open(log_path, encoding="utf-8", errors="replace") as f:
            lines = [l.strip() for l in f.readlines()[-200:] if l.strip()]
    except OSError:
        return ""
    for line in reversed(lines):
        if any(k in line for k in ("Error", "error:", "Traceback", "Segmentation", "Killed")):
            return line[:300]
    return lines[-1][:300] if lines else ""


class QueueRun:
    """Runs job specs sequentially, each in its own process."""

    def __init__(self, blend_path, specs, run_dir, command_builder,
                 source=None, snapshot_time=None):
        """blend_path: the file the workers open (normally the snapshot).
        source: the user's .blend the run belongs to (defaults to blend_path).
        """
        self.blend_path = blend_path
        self.source = source or blend_path
        self.snapshot_time = snapshot_time
        self.run_dir = run_dir
        self.command_builder = command_builder
        self.specs = specs
        self.resumed = False
        self.jobs = [{
            "id": s["id"], "label": s.get("label", s["id"]), "index": s.get("index", n),
            "scene": s.get("scene", ""), "state": PENDING, "reason": "", "warnings": [],
            "frames_total": len(range(s["frame_start"], s["frame_end"] + 1, s.get("frame_step", 1))),
            "frames_done": 0, "frames_skipped": 0, "is_movie": False,
            "average_frame_seconds": 0.0, "output_dir": s.get("output_dir", ""),
            "log": os.path.join(run_dir, f"{s['id']}.log"),
            "started_at": None, "ended_at": None,
        } for n, s in enumerate(specs)]
        self.current = -1
        self._proc = None
        self._log_file = None
        self.cancelled = False
        self.pause_requested = False
        self.paused = False
        self.started_at = None
        self.ended_at = None

    @classmethod
    def resume(cls, run_dir, command_builder):
        """Continue a stopped or interrupted run with the same snapshot.

        Finished jobs are kept. Every other job runs again, keeping frames
        already on disk (the worker turns Overwrite off for it and removes a
        frame that may have been cut off while it was being written).
        """
        data = _read_json(os.path.join(run_dir, "run.json"))
        if not data:
            raise OSError(f"No run found in {run_dir}")
        if not os.path.isfile(data.get("blend", "")):
            raise OSError("The snapshot of this render is gone; start a new render")
        specs, states = [], []
        for job in data["jobs"]:
            spec = _read_json(os.path.join(run_dir, f"{job['id']}.json"))
            if spec is None:
                raise OSError(f"Job file missing: {job['id']}.json")
            if job["state"] not in FINISHED_OK:
                status = _read_json(os.path.join(run_dir, f"{job['id']}.status.json")) or {}
                spec["resume"] = {"after": data.get("started_at") or 0,
                                  "partial_frame": status.get("current_frame")}
            specs.append(spec)
            states.append(job)
        run = cls(data["blend"], specs, run_dir, command_builder,
                  source=data.get("source"), snapshot_time=data.get("snapshot_time"))
        run.resumed = True
        for job, old in zip(run.jobs, states):
            if old["state"] in FINISHED_OK:
                job.update(old)  # keep results of finished jobs
        return run

    # --- lifecycle --------------------------------------------------------

    def start(self):
        os.makedirs(self.run_dir, exist_ok=True)
        self._clear_pause_file()
        for spec in self.specs:
            with open(self._path(spec["id"], ".json"), "w", encoding="utf-8") as f:
                json.dump(spec, f, indent=2)
        self.started_at = time.time()
        self._start_next()
        self._save_summary()

    @property
    def interrupted(self):
        """True when the queue did not get to the end (stopped or cut off)."""
        return any(j["state"] in INTERRUPTED_STATES for j in self.jobs)

    def poll(self):
        """Advance the run. Returns True while jobs are still running."""
        if self.finished:
            return False
        job = self.jobs[self.current]
        status = _read_json(self._path(job["id"], ".status.json"))
        if status:
            for key in ("frames_done", "frames_skipped", "average_frame_seconds", "warnings",
                        "is_movie"):
                if key in status:
                    job[key] = status[key]
        code = self._proc.poll()
        if code is None:
            return True
        self._close_job(job, status, code)
        self._start_next()
        self._save_summary()
        return not self.finished

    def request_pause(self):
        """Pause after the frame being rendered (a video job: after its file)."""
        if self.finished or self.pause_requested:
            return
        self.pause_requested = True
        try:
            with open(os.path.join(self.run_dir, PAUSE_FILE), "w") as f:
                f.write("pause\n")
        except OSError:
            pass  # the runner still stops before the next job
        self._save_summary()

    def cancel(self):
        """Stop the running job and mark everything left as cancelled."""
        self.cancelled = True
        if self._proc and self._proc.poll() is None:
            self._proc.kill()
            self._proc.wait()
        for job in self.jobs:
            if job["state"] in (PENDING, RUNNING):
                job["state"] = CANCELLED
                job["reason"] = "Stopped by user"
                job["ended_at"] = time.time()
        self._close_log()
        self.current = len(self.jobs)
        self.ended_at = time.time()
        self._save_summary()

    def run_blocking(self, interval=0.2, timeout=None):
        """Run the whole queue (tests, command line)."""
        self.start()
        deadline = time.time() + timeout if timeout else None
        while self.poll():
            if deadline and time.time() > deadline:
                self.cancel()
                break
            time.sleep(interval)
        return self.jobs

    # --- state ------------------------------------------------------------

    @property
    def finished(self):
        return self.current >= len(self.jobs)

    @property
    def current_job(self):
        return self.jobs[self.current] if 0 <= self.current < len(self.jobs) else None

    def counts(self):
        """Totals across all jobs."""
        return {
            "frames_total": sum(j["frames_total"] for j in self.jobs),
            "frames_done": sum(j["frames_done"] for j in self.jobs),
            "frames_skipped": sum(j["frames_skipped"] for j in self.jobs),
            "failed": sum(1 for j in self.jobs if j["state"] == FAILED),
            "done": sum(1 for j in self.jobs if j["state"] in FINISHED_OK),
            "cancelled": sum(1 for j in self.jobs if j["state"] == CANCELLED),
            "paused": sum(1 for j in self.jobs if j["state"] == PAUSED),
        }

    # --- internals --------------------------------------------------------

    def _path(self, job_id, suffix):
        return os.path.join(self.run_dir, f"{job_id}{suffix}")

    def _start_next(self):
        self.current += 1
        if self.pause_requested and not self.finished:
            # Paused: leave the remaining jobs pending for Resume
            if any(j["state"] not in FINAL_STATES for j in self.jobs[self.current:]):
                self.paused = True
            self.current = len(self.jobs)
        # A resumed run keeps the jobs that already finished
        while not self.finished and self.jobs[self.current]["state"] in FINISHED_OK:
            self.current += 1
        if self.finished:
            self.ended_at = time.time()
            if any(j["state"] == PAUSED for j in self.jobs):
                self.paused = True
            self._clear_pause_file()
            return
        job, spec = self.jobs[self.current], self.specs[self.current]
        cmd = self.command_builder(self.blend_path, self._path(spec["id"], ".json"),
                                   self._path(spec["id"], ".status.json"))
        job.update(state=RUNNING, reason="", warnings=[], frames_done=0, frames_skipped=0,
                   started_at=time.time(), ended_at=None)
        resuming = "resume" in spec
        self._log_file = open(job["log"], "a" if resuming else "w",
                              encoding="utf-8", errors="replace")
        if resuming:
            self._log_file.write("\n\n===== Resumed " + time.strftime("%Y-%m-%d %H:%M:%S")
                                 + " =====\n")
        self._log_file.write("$ " + " ".join(cmd) + "\n\n")
        self._log_file.flush()
        try:
            self._proc = subprocess.Popen(cmd, stdout=self._log_file, stderr=subprocess.STDOUT)
        except OSError as e:
            job["state"], job["reason"] = FAILED, f"Could not start Blender: {e}"
            job["ended_at"] = time.time()
            self._close_log()
            self._start_next()

    def _close_job(self, job, status, exit_code):
        self._close_log()
        job["ended_at"] = time.time()
        state = (status or {}).get("state")
        if state in FINAL_STATES:
            job["state"] = state
            job["reason"] = status.get("reason", "")
        elif exit_code == 0:
            job["state"] = FAILED
            job["reason"] = "Worker exited without reporting a result"
        else:
            # Crash (out of memory, segfault, killed): the status never finished
            detail = _last_error_line(job["log"])
            job["state"] = FAILED
            job["reason"] = f"Blender exited with code {exit_code}" + (f": {detail}" if detail else "")
        if job["state"] in (DONE, DONE_WITH_SKIPS) and exit_code not in (0, None):
            job["state"] = FAILED
            job["reason"] = f"Blender exited with code {exit_code} after rendering"

    def _clear_pause_file(self):
        try:
            os.remove(os.path.join(self.run_dir, PAUSE_FILE))
        except OSError:
            pass

    def _close_log(self):
        if self._log_file:
            try:
                self._log_file.close()
            except OSError:
                pass
            self._log_file = None

    def _save_summary(self):
        data = {"blend": self.blend_path, "source": self.source,
                "snapshot_time": self.snapshot_time, "resumed": self.resumed,
                "paused": self.paused,
                "started_at": self.started_at,
                "ended_at": self.ended_at, "cancelled": self.cancelled,
                "jobs": self.jobs, "totals": self.counts()}
        tmp = os.path.join(self.run_dir, "run.json.tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            os.replace(tmp, os.path.join(self.run_dir, "run.json"))
        except OSError:
            pass


def find_resumable(runs_root, source_blend):
    """The run folder of this file's last render if it can be resumed, or None.

    Only the newest run of a file counts: a new render replaces the file's
    snapshot, so older runs can no longer be resumed faithfully.
    """
    source_blend = os.path.normcase(os.path.abspath(source_blend))
    newest = None
    try:
        names = os.listdir(runs_root)
    except OSError:
        return None
    for name in names:
        data = _read_json(os.path.join(runs_root, name, "run.json"))
        if not data or os.path.normcase(os.path.abspath(data.get("source") or "")) != source_blend:
            continue
        key = data.get("started_at") or 0
        if newest is None or key > newest[0]:
            newest = (key, name, data)
    if newest is None:
        return None
    _, name, data = newest
    if not any(j.get("state") in INTERRUPTED_STATES for j in data.get("jobs", [])):
        return None
    if not os.path.isfile(data.get("blend", "")):
        return None
    return os.path.join(runs_root, name)


def read_run(run_dir):
    """The run.json summary of a run folder, or None."""
    return _read_json(os.path.join(run_dir, "run.json"))
