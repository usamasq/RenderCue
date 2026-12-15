"""
RenderCue Runner - runs a queue of job specs, one Blender process per job.

Plain Python (no Blender UI): the add-on's modal operator calls poll() on a
timer, and tests call run_blocking(). Every run gets its own folder:

    <run_dir>/
        run.json            summary of the whole run (states of all jobs)
        job-01.json         spec given to the worker
        job-01.status.json  written by the worker while it renders
        job-01.log          everything the worker's Blender printed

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
FINAL_STATES = {DONE, DONE_WITH_SKIPS, FAILED, CANCELLED}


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

    def __init__(self, blend_path, specs, run_dir, command_builder):
        self.blend_path = blend_path
        self.run_dir = run_dir
        self.command_builder = command_builder
        self.specs = specs
        self.jobs = [{
            "id": s["id"], "label": s.get("label", s["id"]), "index": s.get("index", n),
            "state": PENDING, "reason": "", "warnings": [],
            "frames_total": len(range(s["frame_start"], s["frame_end"] + 1, s.get("frame_step", 1))),
            "frames_done": 0, "frames_skipped": 0,
            "average_frame_seconds": 0.0, "output_dir": s.get("output_dir", ""),
            "log": os.path.join(run_dir, f"{s['id']}.log"),
            "started_at": None, "ended_at": None,
        } for n, s in enumerate(specs)]
        self.current = -1
        self._proc = None
        self._log_file = None
        self.cancelled = False
        self.started_at = None
        self.ended_at = None

    # --- lifecycle --------------------------------------------------------

    def start(self):
        os.makedirs(self.run_dir, exist_ok=True)
        for spec in self.specs:
            with open(self._path(spec["id"], ".json"), "w", encoding="utf-8") as f:
                json.dump(spec, f, indent=2)
        self.started_at = time.time()
        self._start_next()
        self._save_summary()

    def poll(self):
        """Advance the run. Returns True while jobs are still running."""
        if self.finished:
            return False
        job = self.jobs[self.current]
        status = _read_json(self._path(job["id"], ".status.json"))
        if status:
            for key in ("frames_done", "frames_skipped", "average_frame_seconds", "warnings"):
                if key in status:
                    job[key] = status[key]
        code = self._proc.poll()
        if code is None:
            return True
        self._close_job(job, status, code)
        self._start_next()
        self._save_summary()
        return not self.finished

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
            "done": sum(1 for j in self.jobs if j["state"] in (DONE, DONE_WITH_SKIPS)),
            "cancelled": sum(1 for j in self.jobs if j["state"] == CANCELLED),
        }

    # --- internals --------------------------------------------------------

    def _path(self, job_id, suffix):
        return os.path.join(self.run_dir, f"{job_id}{suffix}")

    def _start_next(self):
        self.current += 1
        if self.finished:
            self.ended_at = time.time()
            return
        job, spec = self.jobs[self.current], self.specs[self.current]
        cmd = self.command_builder(self.blend_path, self._path(spec["id"], ".json"),
                                   self._path(spec["id"], ".status.json"))
        job["state"] = RUNNING
        job["started_at"] = time.time()
        self._log_file = open(job["log"], "w", encoding="utf-8", errors="replace")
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

    def _close_log(self):
        if self._log_file:
            try:
                self._log_file.close()
            except OSError:
                pass
            self._log_file = None

    def _save_summary(self):
        data = {"blend": self.blend_path, "started_at": self.started_at,
                "ended_at": self.ended_at, "cancelled": self.cancelled,
                "jobs": self.jobs, "totals": self.counts()}
        tmp = os.path.join(self.run_dir, "run.json.tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            os.replace(tmp, os.path.join(self.run_dir, "run.json"))
        except OSError:
            pass
