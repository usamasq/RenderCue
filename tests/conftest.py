"""
Shared fixtures for RenderCue's tests.

Tests run against real Blender, installed as the `bpy` Python module
(pip install bpy). Each test builds a tiny .blend (16x16 px, 1 sample,
Cycles on CPU) and renders it through the real worker and runner.

Projects are created under tests/.work/ rather than the system temp folder,
because RenderCue deliberately treats /tmp paths as "Blender's default
output, not chosen by the user".
"""

import os
import shutil
import sys
import uuid

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import bpy  # noqa: E402

WORK = os.path.join(ROOT, "tests", ".work")


@pytest.fixture
def workdir():
    path = os.path.join(WORK, uuid.uuid4().hex[:8])
    os.makedirs(path)
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture(scope="session", autouse=True)
def _clean_work():
    yield
    shutil.rmtree(WORK, ignore_errors=True)


@pytest.fixture(autouse=True)
def _user_profiles(workdir):
    """Keep user profiles of each test in its own folder, never in ~/.config."""
    from rendercue import profiles
    profiles.set_storage_dir(os.path.join(workdir, "_profiles"))
    yield
    profiles.set_storage_dir(None)


class Project:
    """Builds a .blend with small, fast scenes."""

    def __init__(self, root):
        self.root = root
        self.blend = os.path.join(root, "project.blend")
        bpy.ops.wm.read_factory_settings(use_empty=True)
        cam_data = bpy.data.cameras.new("Camera")
        self.camera = bpy.data.objects.new("Camera", cam_data)
        self.camera.location = (0, -5, 0)
        self.camera.rotation_euler = (1.5708, 0, 0)

    def scene(self, name, output=None, frames=(1, 3), camera=True, engine='CYCLES'):
        scene = bpy.data.scenes.new(name)
        scene.render.engine = engine
        if engine == 'CYCLES':
            scene.cycles.samples = 1
            scene.cycles.device = 'CPU'
        scene.render.resolution_x = scene.render.resolution_y = 16
        scene.render.resolution_percentage = 100
        scene.frame_start, scene.frame_end = frames
        if camera:
            scene.collection.objects.link(self.camera)
            scene.camera = self.camera
        if output is not None:
            scene.render.filepath = output
        return scene

    def video(self, scene):
        settings = scene.render.image_settings
        if hasattr(settings, "media_type"):
            settings.media_type = 'VIDEO'
        settings.file_format = 'FFMPEG'
        scene.render.ffmpeg.format = 'MPEG4'
        scene.render.ffmpeg.codec = 'H264'

    def save(self):
        bpy.ops.wm.save_as_mainfile(filepath=self.blend)
        return self.blend

    def files(self, *parts):
        """Sorted file names in a folder below the project root."""
        path = os.path.join(self.root, *parts)
        return sorted(os.listdir(path)) if os.path.isdir(path) else []


@pytest.fixture
def project(workdir):
    return Project(workdir)


def spec(project, scene_name, idx=1, settings=None, duplicate=False, **overrides):
    """Build a job spec the same way the add-on does (paths.resolve_job_output)."""
    from rendercue import paths
    scene = bpy.data.scenes[scene_name]
    settings = settings or {"output_location": "SCENE", "global_output_path": ""}
    job = {"override_output": bool(overrides.get("output_path")),
           "output_path": overrides.pop("output_path", "")}
    out_dir, pattern, mode = paths.resolve_job_output(settings, job, scene, idx, duplicate)
    data = {
        "schema": 1, "id": f"job-{idx:02d}", "index": idx - 1, "type": "render",
        "label": f"Job {idx} · {scene_name}", "scene": scene_name,
        "frame_start": scene.frame_start, "frame_end": scene.frame_end,
        "frame_step": scene.frame_step, "output_pattern": pattern,
        "output_dir": out_dir, "output_mode": mode, "overrides": [],
        "cycles_devices": None,
    }
    data.update(overrides)
    return data


def run_queue(project, specs, command=None):
    """Run specs through the real runner + worker; returns the job results."""
    from rendercue import runner
    run = runner.QueueRun(project.blend, specs, os.path.join(project.root, "_run"),
                          command or runner.python_module_command())
    jobs = run.run_blocking(timeout=600)
    for job in jobs:
        if job["state"] not in (runner.DONE, runner.DONE_WITH_SKIPS):
            # Make failures easy to diagnose in test output
            try:
                print(f"--- {job['id']} log ---\n" + open(job["log"]).read()[-3000:])
            except OSError:
                pass
    return jobs


# bpy 4.2 can crash while Python shuts down, after every test has passed.
# Exit straight after pytest has reported, keeping its exit status.
_EXIT_STATUS = [0]


def pytest_sessionfinish(session, exitstatus):
    _EXIT_STATUS[0] = int(exitstatus)


def pytest_unconfigure(config):
    import sys
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(_EXIT_STATUS[0])
