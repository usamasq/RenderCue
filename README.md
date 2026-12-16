![RenderCue Banner](assets/RenderCue.jpg)

# RenderCue

**Sequence. Queue. Render.**

![Blender Version](https://img.shields.io/badge/Blender-4.5%20LTS%20--%205.x-orange?logo=blender)
[![License](https://img.shields.io/badge/License-GPL%20v3-blue.svg)](LICENSE)
[![Version](https://img.shields.io/badge/Version-1.1.2-green)](CHANGELOG.md)

RenderCue is the ultimate batch rendering solution for Blender, designed to bridge the gap between Scene Management and background execution. It provides a streamlined, professional interface to queue multiple scenes, override their settings per-job, and execute renders in the background—keeping your UI responsive so you can keep working.

Built for modern pipelines, RenderCue fully supports **Blender 4.5 LTS through 5.x**.

## 🚀 Features

- **Global Render Queue**: Add scenes from anywhere in your .blend file to a centralized, reorderable queue.
- **True Background Rendering**: Renders are performed in a separate background process, keeping Blender completely responsive.
- **Queue Health System**: Automatically validates your queue for errors (missing cameras, invalid paths) before you start, preventing wasted render time.
- **Smart Overrides**: Instantly override settings per job without changing your scene data. Organized into collapsible sections:
  - **Output Settings**: Custom Output Path, Camera, Transparent Background, and Compositor toggle.
  - **Range & Resolution**: Frame Range (Start/End), Frame Step, and Resolution Scale %.
  - **Format**: Change file format (PNG, EXR, JPEG, etc.) per job.
  - **Render Engine**: Switch between Cycles, Eevee, and Workbench.
  - **Quality**: Override Samples and Cycles-specific settings (Denoising, Device, Time Limit, Persistent Data).
- **Context Menus**: Right-click any job to duplicate, remove, or jump to its scene.
- **Smart Validation**: Inline warnings alert you to potential issues (e.g., missing cameras) before you render.
- **Renders what you see, and nothing you change later**: Pressing Render captures the file as it is, unsaved changes included. You can keep working, and even save, while it renders: your changes are used by the next render, never halfway through this one.
- **Keeps going on failure**: If a job fails, the queue moves on to the next one. The job shows the reason, and **Log** opens that job's full render log.
- **Render profiles**: Give each job a profile instead of setting overrides one by one:
  - **Preview**: 25% size, 16 samples, denoised, every 2nd frame, simplified, no motion blur. For checking timing and motion.
  - **Draft**: 50% size, 64 samples, denoised. For checking lighting and look.
  - **Final**: your scene's own settings, untouched (the default).

  Each profile except Final writes into its own subfolder (`.../preview/`), so a preview never overwrites a final render. Change any value on a job and it shows "Draft (modified)", with a reset button. Use **+** to save a job's settings as your own profile, available in every file, and **−** to remove it. Samples and denoising are only used by engines that have them. A video keeps every frame, because a frame step would make it play too fast.
- **Always know it's rendering**: Blender's status bar shows the job, progress, time left and which version of the file is rendering, with Pause and Stop buttons, in every workspace.
- **Pause, Stop and Resume**: **Pause** waits until the frame being rendered is written, so nothing is lost (a video job finishes its file first). **Stop** ends right away, even by closing Blender. **Resume** continues either one with the same version of the file, keeping finished frames. **Start Over With Your Changes** renders again with the file as it is now.
- **Queue File**: Save the queue to a JSON file and load it in another .blend file.
- **Notifications**:
  - **Desktop Notifications**: Native notifications on Windows, macOS and Linux when the queue finishes.
  - **Webhooks**: Send completion reports to your Discord or Slack channels.
- **Detailed Summary**: View a comprehensive report of render times, successful frames, and errors upon completion.

## 📦 Installation

1.  Download the latest release zip file.
2.  Open Blender.
3.  Go to **Edit > Preferences > Add-ons**.
4.  Click **Install...** and select the zip file.
5.  Enable the addon by checking the box next to **Render: RenderCue**.

## 🎮 Usage

### 1. Building the Queue

- Open the **RenderCue** panel in the Render Properties tab or N-Panel.
- Click **Add All Scenes** or use the **[ + ]** button to populate your queue.
- **Queue Health**: Check for inline warnings (e.g., "Scene has no camera") which will appear directly below the list or on specific jobs.
- **Reordering**: Use the Arrow keys or right-click context menu (Move to Top/Bottom) to organize your sequence.

![Building the Queue](assets/Features1.jpg)

### 2. Configuring Jobs

### 2. Configuring Jobs

- **Scene Summary**: Select a job to view its details (Engine, Resolution, Samples) in the summary card below the list.
- **Overrides**: Expand the **Overides** section to change settings per-job:
  - Enable specific overrides like **Resolution**, **Frame Range**, or **Camera**.
  - **Tip**: Use the "Apply to All" button next to any setting to instantly propagate it to every job in the queue.
- **Quick Switch**: Click the [👁] (eye) icon in the list or summary to instantly jump to that scene in the viewport.

![Configuring Jobs](assets/Features2.jpg)

### 3. Rendering

- Click **Render Cue** to start.
- Monitor progress via the **Rendering in Progress** panel, which shows:
  - Job progress (e.g., "Job 1/5")
  - Time Remaining (ETR)
  - **Live Preview**: A thumbnail of the last rendered frame.
  - **Queue Status**: A mini-view of upcoming jobs.
- You can continue working in Blender while your renders churn in the background!

![Rendering](assets/Features3.jpg)

### Where Renders Go

Pick an **Output Location** in the Global Output section:

- **Scene Output** (default): each scene renders to its own **Output Properties** path, exactly like Render Animation. `#` frame padding and Blender 5 path templates such as `{scene_name}` work. A scene still on Blender's default `/tmp/` path (or just `//`) falls back to *Next to Blend File*.
- **Next to Blend File**: `//<BlendName>_RenderCue/<Scene>/<Scene>_####`
- **Custom Directory**: `<Directory>/<Scene>/<Scene>_####`

A job's **Output Path** override always wins. A scene queued more than once gets a `Job<N>` subfolder so its runs don't overwrite each other. The queue check reports an error when two jobs would write the same files.

**Resuming a render**: turn off **Overwrite** in the scene's Output Properties, and frames that already exist are skipped. Re-running a half-finished queue then picks up where it stopped.

Each job starts from the same snapshot of the file, so overrides from one job never carry over into the next. While a render runs you'll see a hidden file named `.<your file>.rendercue.blend` next to your .blend: that's the snapshot. It's deleted when the render finishes, and kept after a stop so Resume can use it.

### Video Output (FFmpeg)

- Jobs whose output format is **FFmpeg Video** (set in the scene or via the Format override) are rendered as a single animation into one file, e.g. `Scene_0001-0250.mp4`.
- Container, codec and quality come from the scene's **Output Properties > Encoding** panel. FFmpeg is built into Blender, so no external executable is needed.
- Stopping during a video job leaves an incomplete file.

### GPU Rendering

- Renders run in a separate background Blender process. RenderCue passes along your current **Preferences > System > Cycles Render Devices** settings (CUDA / OptiX / HIP / Metal / oneAPI and the enabled devices), so the background render uses the same GPU even if you haven't saved your preferences.
- A Cycles scene only uses the GPU if its **Device** is set to *GPU Compute*. Use the **Device** override to force GPU per job. The pre-render check warns you if a Cycles job would run on the CPU while a GPU is available.
- The render log (`rendercue.log` in Blender's temp folder) records which backend and devices were used.

## Support

If you find this tool useful, consider supporting its development.

## License

**GPL v3**
