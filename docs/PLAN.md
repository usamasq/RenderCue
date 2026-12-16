# RenderCue 2.0 Plan: Minimal, Solid, User-Centered

Status: **In progress** · December 2026 · M0, M1, the snapshot, the status bar, Pause, render profiles and the minimal panel are built. Next: the hallway test (M2b's "done when") (branch `claude/gracious-tesla-rz23ox`). Decisions are recorded in §8.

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
9. **What you see is what renders.** Render captures the file as it is, unsaved changes included. Nothing the user changes afterwards reaches a running or resumed render, and RenderCue never saves the user's file.

### UX rules (from the review of the presets proposal)

- **Show the status everywhere.** A running render is visible in every workspace (status bar), with progress, time left, which version of the file is rendering, and Pause/Stop.
- **One concept per choice.** A profile sets *quality* only. *What* to render (frame range, single frame, camera) is a separate setting.
- **One rule for presets.** A profile sets a job's starting values. Changing one shows "Draft (modified)" with a reset arrow. No second override system next to it.
- **Blender's patterns first.** Presets use Blender's preset dropdown with + / −. The panel lives where renders are set up (Properties → Output). Words follow Blender's (Render, Output, Overwrite).
- **User words, not ours.** "Resume" and "Start Over With Your Changes", not "snapshot", "run" or "spec". The run folder appears only as "Log".
- **Explain hidden behaviour where people look.** The snapshot is invisible, so the panel and status bar say "Rendering the file as it was at 14:32", and saving during a render shows "Your saved changes will be used in the next render".
- **Less by default.** New features come only through §7. Verify with a 5-task hallway test (§6, M2).

## 4. Scope of 2.0

### Keep (the minimal useful core)

| Area | 2.0 behaviour |
| --- | --- |
| **Queue** | List of jobs: scene, enabled checkbox, frame range shown. Add scene, Add all scenes, remove, reorder (drag or arrows). Saved in the .blend. |
| **Render profiles** | Built-in **Preview** (25%, 16 samples, denoised, every 2nd frame, simplified, no motion blur), **Draft** (50%, 64 samples, denoised), **Final** (the scene's own settings, the default). A profile sets quality only: resolution %, samples and denoising (only for engines that have them), frame step (not for video), simplify, motion blur, and an optional burn-in note (off in every built-in profile). Each profile except Final writes to its own subfolder so a preview never overwrites a final. Users add their own with + / − next to the profile dropdown, saved in the add-on's user folder so they work in every file. *(Built: `profiles.py`.)* |
| **Per-job settings** | Scene, profile, frame range (or one frame), camera, output path. Changing a profile value on a job marks it "(modified)", with a reset arrow. Everything else is set on the scene, like normal Blender. |
| **Output** | Scene's own Output path (with `#` padding and Blender 5 path templates). Falls back to `//<Blend>_RenderCue/<Scene>/` when the scene still points at `/tmp/`. Per-job output override wins. Collision check. *(Already built: `paths.py`.)* |
| **Formats** | Image sequences frame by frame; video formats as one animation file. *(Already built.)* |
| **Resume** | Overwrite off → existing frames are skipped. *(Already built.)* |
| **GPU** | Background process uses the session's Cycles device settings. *(Already built.)* |
| **Snapshot** | Render saves the file as it is in memory to a hidden copy next to the .blend, and every job renders that copy. Unsaved changes are included; later edits never leak in. *(Built: `snapshot.py`.)* |
| **Run** | Render, Pause, Stop, Resume. Blender stays responsive. One process per job; the queue continues past failures. Pause stops after the current frame is written (a video job finishes its file first); Resume continues with the same snapshot and keeps finished frames, also after Blender was closed. "Start Over With Your Changes" renders the current file. *(Built.)* |
| **Status** | Blender's status bar, in every workspace, while a render runs: job and progress, time left, "file as of 14:32", Pause and Stop. A paused render stays there with Resume; a stopped one is offered in the panel only. A notice when the file is saved during a render. *(Built.)* |
| **Pre-flight check** | One validation function, shown in the confirm dialog: blocking errors vs warnings (no camera, output clash, unwritable folder, GPU unavailable, file never saved). |
| **Results** | Per job: status icon, reason on failure, frames done / skipped / failed, time. Buttons: open output folder, open log. |
| **Finish notice** | One desktop notification when the queue ends (Windows / macOS / Linux). |
| **Location** | One panel in **Properties → Output**, one **Render → Add to Render Queue** menu entry, and the status bar while rendering. No 3D Viewport panel. |

### Remove or defer (until users ask, see §7)

| Feature | Decision | Why |
| --- | --- | --- |
| 10 other overrides (engine, format, device, denoising, time limit, persistent data, compositor, transparent, view layer, frame step) | **Defer.** Return later as *generic overrides* (§6) | Each duplicated a scene setting, and each needed code in 7 places. |
| Quick presets (Draft / Production), queue preset save/load | **Replace** with render profiles | The old presets overwrote users' tuned scene settings. Profiles only apply per job, Final keeps the scene's own settings, and each profile writes to its own folder. |
| Apply to All | **Defer** | Re-evaluate with generic overrides. |
| Pause / Resume | **Keep, rebuilt on the snapshot** | Without a snapshot, edits made while paused changed the remaining frames. With it, Resume matches an unbroken render. |
| Webhooks | **Removed** | Needs an online-access policy and testing; few users. Without it the add-on needs no network permission. |
| Live preview thumbnail | **Defer** | ~150 lines of fragile code; the output folder shows real frames. |
| Dashboard sub-panel, status-bar timing prefs, summary popup | **Remove** | Duplicated the main panel's results. The status bar indicator stays (see Status). |
| 3D Viewport N-panel | **Remove** | Second copy of the same UI. The status bar shows progress in every workspace, and the Render menu adds jobs. Easy to bring back if users ask. |
| One job per camera / view layer, several profiles in one click | **Defer** | Useful, but every extra way to add jobs makes the first experience harder (§7). |
| Renumber frame-step output | **Remove** | Rare; it renamed users' files. |
| Global "Custom directory" output mode | **Fold into** per-job output override + Scene Output | Fewer modes, same power. |

Target: **under ~2,500 lines**, about 10 operators, one panel.

## 5. Foundations (the architecture)

```
rendercue/
  __init__.py        registration only
  properties.py      Job + Queue data (PropertyGroups)
  storage.py         versioned JSON schema, one save/load (text block + files)       [built]
  jobs.py            queue -> JSON job specs, override table                         [built]
  snapshot.py        the file as it was when Render was pressed                      [built]
  paths.py           where each job writes                                           [built]
  checks.py          validation rules -> [Issue(level, job, message)]                [built]
  runner.py          one worker per job, status, keeps going on failure, resume      [built]
  worker.py          standalone script: blender -b snapshot --python worker.py -- job.json status.json  [built]
  version_compat.py  Blender-version differences (formats, media types, GPU prefs)   [built]
  profiles.py        built-in and user render profiles                               [M2]
  operators.py       ~10 operators
  ui.py              one panel, Render menu entry, status bar
tests/
  test_render.py, test_addon.py, test_snapshot.py   (run with bpy from PyPI)
```

**Key decisions**

- **Jobs have a type** (`render` in 2.0; `bake`, `script` later) and the worker dispatches by type.
- **Rendering uses Blender's Render Animation**, not a custom frame loop (see §5a).
- **Job lifecycle:** `PENDING → RUNNING → DONE | DONE_WITH_SKIPS | FAILED(reason) | CANCELLED`. The worker writes it; the UI only displays it.
- **Worker = standalone script with arguments after `--`.** No `sys.path` hack and no second import of the add-on. One process per job gives isolation, frees memory between jobs, and limits a crash to that job.
- **Status and logs** live in a run folder in the extension's user directory: `runs/<time>_<blend>/run.json`, `job-NN.json`, `job-NN.status.json`, `job-NN.log`. They are readable after Blender restarts, which is what Resume uses.
- **Snapshot next to the .blend:** a copy saved elsewhere keeps `//` paths for the render output, simulation bakes and File Output nodes (only textures and libraries are remapped; verified on 4.2 and 5.3). So the snapshot is a hidden `.<name>.rendercue.blend` in the same folder. It is deleted when a run completes and kept while the run can be resumed. Only the newest run of a file can be resumed, because a new render replaces the snapshot.
- **Queue storage:** JSON with `"schema": 2` in a hidden text block, written on save and read on load. A v1 reader migrates old queues; v1 presets are dropped with a message.
- **Compatibility policy:** Blender **4.5 LTS → latest**. Never hard-code enums Blender provides. CI on both ends.
- **Extensions platform hygiene:** no `bl_info`, `bpy.app.online_access` for any network use, release zip without `__pycache__`, and nothing written outside the output folder, the run folder and the temporary snapshot.

## 5a. Pipelines: compositor, Grease Pencil, VSE, simulations, baking, future features

RenderCue stays compatible with whatever Blender adds **because it runs Blender's own
renderer** instead of re-implementing it. That rule needs a few foundation decisions,
learned from 1.x:

| Pipeline need | 1.x behaviour | 2.0 foundation |
| --- | --- | --- |
| **Render animation itself** | Own frame loop with `write_still`: broke video, needed custom filename, overwrite and skip logic | **The worker calls Blender's Render Animation** (`render(animation=True)`) over the job's range. Blender then handles video, `#` padding, path templates, Overwrite/Placeholders, File Output nodes, frame step and sequential evaluation itself. A per-frame loop is used only for frame lists and chunks (later). |
| **Compositor** (incl. File Output nodes, multilayer EXR) | Worked, but File Output files are invisible to skip, collision and results | Works through Blender. Later: list File Output node paths in results and the collision check. |
| **Video Sequencer / edit scenes** | Blocked as "No active camera"; skipped by Add All Scenes | **Checks are content-aware:** a camera is required only if the scene renders 3D. A sequencer with strips, or a compositor that doesn't use a Render Layers node, needs none. *(Verified: a camera-less VSE scene renders in Blender 5.3.)* |
| **Grease Pencil, EEVEE, Workbench** | Work on desktops | They need a GPU context in background mode, so they work on desktops but not on headless Linux servers without EGL (seen in our tests). Document it; warn when the background process has no GPU context. |
| **Simulation nodes, physics (cloth, fluid, rigid body), particles** | Frame-by-frame jumps; each job reloads the file, losing in-memory caches | Rendering as an animation evaluates frames in order. **Check:** warn when a job uses unbaked simulations or caches and doesn't start at the cache start (or uses chunks/frame step), because results would differ from the viewport. |
| **Baking as a pipeline step** (sim/physics bakes, EEVEE light probes, Cycles texture bakes) | Not supported | **Jobs have a `type`** in the schema from day one. 2.0 ships only `render`; a `bake` job (and later `script`) plugs into the same worker, queue and results without a redesign. |
| **New Blender settings and features** | Hard-coded enums and per-setting override code | Read options from Blender (as the format list now does). Generic data-path overrides (§7) reach any new setting without code. CI runs on the oldest LTS and the newest release, and a scheduled job tests the newest build to catch API changes early. |

**Rule of thumb for new Blender features:** if it changes *what* Blender renders (new nodes,
engines, Grease Pencil, compositor), RenderCue gets it for free. If it changes *how a render
is started or where files go* (new output options, media types, bake systems), it needs a
small, tested addition in `compat.py`, `paths.py` or a new job type, never in the UI first.

## 6. Milestones

| Milestone | Delivers | Done when |
| --- | --- | --- |
| **M0 Safety net** ✅ | `tests/` harness with bpy; CI matrix (4.5 LTS, latest); tests for the behaviour already fixed (video, GPU snapshot, scene paths, skip existing, collisions, failure reporting) plus pipeline fixtures | CI green on both versions; every bug from §1 has a test |
| **M1 Core rebuild** ✅ | `worker.py` (per-job process, Render Animation), `runner.py`, `jobs.py`, `checks.py` (content-aware), `storage.py` (schema 2, reads 1.x); queue continues past failures; run folder with status and logs | Headless end-to-end test: a queue with a deliberately failing job finishes the others and reports the reason |
| **M1.5 Snapshot and resume** ✅ | `snapshot.py`; Resume after Stop or after closing Blender; "Start Over With Your Changes"; no more auto-save of the user's file; minimum Blender 4.5 | Test: stop partway, edit and save the file, resume; every frame matches the original file |
| **M1.6 Status bar and Pause** ✅ | Status bar indicator in every workspace (progress, time left, "file as of", Pause, Stop); Pause = stop after the current frame; notice when the file is saved during a render | A user can tell a render is running, and from which file, without opening RenderCue |
| **M2a Render profiles** ✅ | Preview / Draft / Final + user profiles with + / −; "(modified)" with reset; per-profile output folders; Use for All Jobs; quick presets removed | A Preview and a Final of one scene render side by side without collisions (test) |
| **M2b Minimal panel** ✅ (built; hallway test pending) | One panel in Properties → Output; Render menu entry; job row = scene + profile; the remaining overrides (engine, format, view layer, transparency, compositor, device, time limit, persistent data) move behind one "More" expander or go; dashboard, preview thumbnail and 3D Viewport panel removed; confirm dialog with issues; per-job results with Open folder / Log | Hallway test with 3–5 Blender users of different kinds, 5 tasks: queue two scenes as a draft; make one final; find out why a job failed; resume after closing Blender; tell from across the room that a render is running |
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
| Generic overrides (`cycles.samples`, `view_layers["FG"].use`, collection visibility) inside profiles | profiles + spec overrides | Requests for view layers / engine / visibility overrides |
| Close Blender while rendering; reconnect to a running queue | run folder | Overnight users asking |
| Frame lists (`1-100x2,120`) and chunking | worker | Long shots, retry requests |
| One job per camera / marker / view layer; queue several profiles at once | queue model | Multi-camera, compositing or review users |
| Scenes from other .blend files in one queue | model + worker | Linked-scene users |
| Multi-GPU local runner (one process per GPU) | runner | Workstation users |
| Bake jobs (simulation / physics / light probes / texture bake) before render jobs | job `type` + worker | Users with simulation or EEVEE probe scenes |
| Pre/post-job hooks (publish, preview video, webhook) | runner | Studio pipelines |
| Farm export (Flamenco / Deadline / AftrBurn) | JSON schema + worker | Pipeline TDs |

## 8. Decisions

| Question | Decision |
| --- | --- |
| Overrides | Replaced by **render profiles** (Preview / Draft / Final + user profiles) plus per-job frame range, camera and output path. View layer can be a profile setting later (§7). |
| Pause / Resume | **Keep**, rebuilt on the snapshot so edits made while paused never change the remaining frames. |
| Location | Properties → Output panel, Render menu entry, status bar. No 3D Viewport panel. |
| Minimum Blender | **4.5 LTS.** CI runs 4.5 and the latest release. |
| Branching | Work continues on `claude/gracious-tesla-rz23ox`, never on main. |

| Profile values | Preview 25% / 16 samples / every 2nd frame / simplified / no motion blur; Draft 50% / 64 samples; Final untouched. Burn-in off everywhere (a user profile can turn it on). |

| Snapshot disk use | No option: the copy is what keeps "what you see is what renders" true, and it is usually small next to the frames. Instead: a free-space check before rendering (twice the .blend size plus 100 MB), deletion when the render completes, and **Discard** for a stopped render that won't be resumed. |

### Still open

1. Code size is ~4,000 lines against the ~2,500 target (down from ~5,200: unused settings, Blender 4.2 code paths, webhooks, `constants.py` and `ui_helpers.py` are gone). Most of what is left is the features added since the target was set (snapshot, resume, pause, profiles, status bar). Don't trim further for its own sake: cut code when a feature is cut.
