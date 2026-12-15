# RenderCue 2.0 Plan: Minimal, Solid, User-Centered

Status: **Draft for review** · December 2026

## 1. Why a reset

RenderCue grew to ~6,100 lines and ~20 operators, 15 overrides, presets, webhooks, a
dashboard, a status bar, preview thumbnails and pause/resume. Meanwhile the reviews and
audits found that the **basics** failed:

| What happened | Lesson |
| --- | --- |
| FFmpeg jobs failed on every frame but were marked "Completed" | **Never fail silently.** A job must end in an explicit state with a reason. |
| Format override fell back to PNG without telling anyone (Blender 5 media types) | Warnings are not optional; read what Blender supports instead of hard-coding it. |
| Background render ignored unsaved GPU preferences and used the CPU | **Respect Blender's own settings**: preferences, output path, Overwrite, encoding. |
| Renders ignored the scene's Output path; resuming re-rendered every frame | RenderCue should behave like *Render Animation, queued*, not a parallel settings system. |
| The queue was lost when the file was reopened (WindowManager + `SKIP_SAVE`) | User data must be saved with the file, by default. |
| One job's overrides leaked into the next job of the same scene | **Isolate jobs.** Each job starts from the saved file. |
| One failed frame cancelled the whole overnight queue | The queue keeps going; failures are reported at the end. |
| Output path logic existed 4 times, validation 3 times, save/load twice, overrides in 7 places; the copies disagreed | **One source of truth** for each concept. |
| Every bug above was found only by running real Blender | **Automated tests against real Blender** (bpy from PyPI) before features. |
| AftrBurn built cloud features, encryption and ~20 micro-optimisation commits before the local core was reliable | Breadth before depth multiplies bugs. Foundations first. |

## 2. Who it is for

| User | Situation | What they need from RenderCue |
| --- | --- | --- |
| **Solo artist / freelancer** | One .blend with several scenes or shots, renders overnight on one machine | Queue it, keep working or go to bed, wake up to finished frames, and know immediately if something failed. |
| **Animator with shot files** | Scenes linked from several files (a reviewer praised this) | Queue shots without building one huge file; predictable output folders. |
| **Small-studio TD** | Naming conventions, resuming, logs | Output where the scene says, skip finished frames, a log per job, nothing hidden. |

**The one job to be done:**
> "Render these things in the background, exactly as Blender would, and tell me clearly what worked and what didn't."

Everything in 2.0 must serve that sentence. Anything else waits.

## 3. Principles (the rules for every change)

1. **Blender is the source of truth.** Use the scene's settings unless the user explicitly overrides one. Never invent a second way to set something Blender already has.
2. **No silent failure.** Every job ends as *Done*, *Done with skipped frames*, *Failed (reason)* or *Cancelled*. Every fallback is visible in the UI and the log.
3. **Isolation.** One fresh Blender process per job. Nothing carries over between jobs.
4. **Keep going.** A failed job never stops the rest of the queue.
5. **Saved by default.** The queue lives in the .blend file.
6. **One place per concept.** Output paths, validation, queue (de)serialisation, overrides: one module each.
7. **Tested in real Blender.** No feature merges without a headless test. CI runs on the oldest supported LTS and the latest release.
8. **Defaults over options.** A new preference or override needs a user who asked for it (see §7).

## 4. Scope of 2.0

### Keep (the minimal useful core)

| Area | 2.0 behaviour |
| --- | --- |
| **Queue** | List of jobs: scene, enabled checkbox, frame range shown. Add scene, Add all scenes, remove, reorder (drag or arrows). Saved in the .blend. |
| **Per-job overrides** | Only the ones people change per run: **Frame range**, **Resolution %**, **Samples**, **Camera**, **Output path**. Everything else is set on the scene, like normal Blender. |
| **Output** | Scene's own Output path (with `#` padding and Blender 5 path templates). Falls back to `//<Blend>_RenderCue/<Scene>/` when the scene still points at `/tmp/`. Per-job output override wins. Collision check. *(Already built: `paths.py`.)* |
| **Formats** | Image sequences frame by frame; video formats as one animation file. *(Already built.)* |
| **Resume** | Overwrite off → existing frames are skipped. *(Already built.)* |
| **GPU** | Background process uses the session's Cycles device settings. *(Already built.)* |
| **Run** | Render, Stop. Blender stays responsive. One process per job; the queue continues past failures. |
| **Pre-flight check** | One validation function, shown in the confirm dialog: blocking errors vs warnings (no camera, output clash, unwritable folder, GPU unavailable, unsaved file). |
| **Results** | Per job: status icon, reason on failure, frames done / skipped / failed, time. Buttons: open output folder, open log. |
| **Finish notice** | One desktop notification when the queue ends (Windows / macOS / Linux). |
| **Location** | One panel in Render Properties + an entry in the top-bar **Render** menu. |

### Remove or defer (until users ask, see §7)

| Feature | Decision | Why |
| --- | --- | --- |
| 10 other overrides (engine, format, device, denoising, time limit, persistent data, compositor, transparent, view layer, frame step) | **Defer.** Return later as *generic overrides* (§6) | Each duplicated a scene setting, and each needed code in 7 places. |
| Quick presets (Draft / Production), preset save/load | **Remove** | Opinionated values that overwrote users' tuned settings. |
| Apply to All | **Defer** | Re-evaluate with generic overrides. |
| Pause / Resume | **Defer** | With per-job processes, *Stop* + *Resume (skip existing)* covers the need. |
| Webhooks | **Defer** | Needs an online-access policy and testing; few users. |
| Live preview thumbnail | **Defer** | ~150 lines of fragile code; the output folder shows real frames. |
| Dashboard sub-panel, status-bar message and timing prefs, summary popup | **Remove** | Duplicated the main panel's results. |
| 3D Viewport N-panel | **Remove** | Second copy of the same UI; Render menu entry replaces it. |
| Renumber frame-step output | **Remove** | Rare; it renamed users' files. |
| Global "Custom directory" output mode | **Fold into** per-job output override + Scene Output | Fewer modes, same power. |

Target: **under ~2,500 lines**, about 10 operators, one panel.

## 5. Foundations (the architecture)

```
rendercue/
  __init__.py        registration only
  model.py           Job + Queue data (PropertyGroups) and the JSON schema (versioned), one save/load
  paths.py           where each job writes (exists, tested)
  checks.py          validation rules -> [Issue(level, job, message)]
  runner.py          launches one worker per job, reads status, keeps going on failure
  worker.py          standalone script: blender -b file --python worker.py -- job.json
  compat.py          Blender-version differences (formats, media types, GPU prefs)
  operators.py       ~10 operators
  ui.py              one panel + Render menu entry
tests/
  test_paths.py, test_worker.py, test_checks.py, test_model.py   (run with bpy from PyPI)
```

**Key decisions**

- **Job lifecycle:** `PENDING → RUNNING → DONE | DONE_WITH_SKIPS | FAILED(reason) | CANCELLED`. The worker writes it; the UI only displays it.
- **Worker = standalone script with arguments after `--`.** No `sys.path` hack and no second import of the add-on. One process per job gives isolation, frees memory between jobs, and limits a crash to that job.
- **Status and logs** live in a run folder: `<blend dir>/.rendercue/<run-id>/job-N.json`, `job-N.log`. They are readable after Blender restarts, which is the foundation for "close Blender while it renders" later.
- **Queue storage:** JSON with `"schema": 2` in a hidden text block, written on save and read on load. A v1 reader migrates old queues; v1 presets are dropped with a message.
- **Compatibility policy:** Blender **4.2 LTS → latest**. Never hard-code enums Blender provides. CI on both ends.
- **Extensions platform hygiene:** no `bl_info`, `bpy.app.online_access` for any network use, release zip without `__pycache__`, and nothing written outside the output folder and the run folder.

## 6. Milestones

| Milestone | Delivers | Done when |
| --- | --- | --- |
| **M0 Safety net** | `tests/` harness with bpy; CI matrix (4.2 LTS, latest); tests for the behaviour already fixed (video, GPU snapshot, scene paths, skip existing, collisions, failure reporting) | CI green on both versions; every bug from §1 has a test |
| **M1 Core rebuild** | `model.py`, `worker.py` (per-job process), `runner.py`, `checks.py`; queue continues past failures; run folder with status and logs; v1 migration | Headless end-to-end test: a 4-job queue with one deliberately failing job finishes the other 3 and reports the reason |
| **M2 Minimal UI** | One panel, Render menu entry, 5 overrides, confirm dialog with issues, per-job results with Open folder / Open log, finish notification | A new user can queue and render 3 scenes in under a minute without reading docs (hallway test with 3 people) |
| **M3 Release 2.0** | README rewritten around the one job to be done, migration notes, extension listing, replies to reviewers | Published; no "silent failure" reports for 4 weeks |

## 7. After 2.0: add features only when needed

A feature enters the plan when **all** of these hold:

1. At least **two users asked** for it (issues, reviews) **or** it unblocks a named pipeline need.
2. It fits the one job to be done, or there is a clear new one.
3. It adds **no default UI rows** (it sits behind an expander or the job's detail view).
4. It ships with a **headless test**.

**Likely next candidates**, in the order their foundations allow:

| Candidate | Built on | Trigger to start |
| --- | --- | --- |
| Generic overrides (`cycles.samples`, `view_layers["FG"].use`, collection visibility) and override sets ("Draft") | `model.py` schema | Requests for view layers / engine / visibility overrides |
| Close Blender while rendering; reconnect to a running queue | run folder | Overnight users asking |
| Frame lists (`1-100x2,120`) and chunking | worker | Long shots, retry requests |
| One job per camera / marker | model | Multi-camera users |
| Scenes from other .blend files in one queue | model + worker | Linked-scene users |
| Multi-GPU local runner (one process per GPU) | runner | Workstation users |
| Pre/post-job hooks (publish, preview video, webhook) | runner | Studio pipelines |
| Farm export (Flamenco / Deadline / AftrBurn) | JSON schema + worker | Pipeline TDs |

## 8. Open questions for the maintainer

1. **Overrides in 2.0:** are Frame range, Resolution %, Samples, Camera and Output path the right five, or is **View layer** essential for your users?
2. **Pause/Resume:** OK to drop in favour of Stop + Resume (skip existing)?
3. **3D Viewport panel:** OK to remove in favour of the Render menu entry?
4. **Minimum Blender:** keep 4.2 LTS, or move to 4.5 LTS to simplify compatibility code?
5. **Rebuild in place vs new branch:** suggestion: a `v2` branch, with 1.2.x maintained for bug fixes only.
