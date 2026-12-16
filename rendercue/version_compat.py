"""
RenderCue Version Compatibility - differences between Blender 4.5 LTS and 5.x.

- Eevee is 'BLENDER_EEVEE_NEXT' in 4.5 and 'BLENDER_EEVEE' in 5.x.
- Since 5.0, video and multilayer EXR formats need image_settings.media_type
  set first.
- A background Blender only sees saved Cycles preferences, so the session's
  GPU settings are captured here and applied in the worker.

worker.py imports this as a plain module (no add-on package), so it must not
use relative imports.
"""

import logging

import bpy

log = logging.getLogger("RenderCue")

EEVEE_ENGINES = {'BLENDER_EEVEE', 'BLENDER_EEVEE_NEXT'}
MOVIE_FORMATS = {'FFMPEG', 'AVI_JPEG', 'AVI_RAW'}  # one video file per render


# --- Engines -------------------------------------------------------------------------------

def is_eevee_engine(engine_id):
    return engine_id in EEVEE_ENGINES


_ENGINE_ITEMS = []  # kept alive: Blender requires it for dynamic enums


def get_available_engines():
    """Render engines in this Blender, as EnumProperty items: the built-in ones
    under this version's names, Cycles, and any installed third-party engine."""
    found = [(e.identifier, e.name) for e in
             bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items]
    found.append(('BLENDER_WORKBENCH', "Workbench"))
    for cls in bpy.types.RenderEngine.__subclasses__():
        if getattr(cls, "bl_idname", None):
            found.append((cls.bl_idname, getattr(cls, "bl_label", cls.bl_idname)))
    items, seen = [], set()
    for ident, name in sorted(found, key=lambda f: f[0] != 'CYCLES'):
        if ident not in seen:
            seen.add(ident)
            items.append((ident, name, ""))
    _ENGINE_ITEMS[:] = items
    return _ENGINE_ITEMS


def get_engine_display_name(engine_id):
    for ident, name, _desc in _ENGINE_ITEMS or get_available_engines():
        if ident == engine_id:
            return name
    return engine_id.replace("BLENDER_", "").replace("_", " ").title()


def get_eevee_samples(scene):
    return scene.eevee.taa_render_samples


def set_eevee_samples(scene, value):
    scene.eevee.taa_render_samples = value


# --- Output formats --------------------------------------------------------------------------

def get_image_format(scene):
    return scene.render.image_settings.file_format


def is_movie_format(format_id):
    return format_id in MOVIE_FORMATS


def scene_is_movie_output(scene):
    return bool(scene.render.is_movie_format)


def _set_media_type_for(scene, format_id):
    """Blender 5.0+: pick the media type that offers format_id."""
    settings = scene.render.image_settings
    if not hasattr(settings, 'media_type'):
        return
    media_type = ('VIDEO' if is_movie_format(format_id) else
                  'MULTI_LAYER_IMAGE' if format_id == 'OPEN_EXR_MULTILAYER' else 'IMAGE')
    if settings.media_type != media_type:
        settings.media_type = media_type


def set_image_format(scene, format_id):
    """Set the output format. Returns (ok, format actually set, error or None).

    If Blender refuses the format, PNG, JPEG or OpenEXR is used instead and
    ok is False, so the caller can warn: never a silent fallback.
    """
    error = None
    for candidate in [format_id] + [f for f in ('PNG', 'JPEG', 'OPEN_EXR') if f != format_id]:
        try:
            _set_media_type_for(scene, candidate)
            scene.render.image_settings.file_format = candidate
        except TypeError as e:
            error = error or str(e)
            continue
        if candidate == format_id:
            return True, candidate, None
        return False, candidate, f"Format '{format_id}' is not available ({error}), using '{candidate}'"
    return False, get_image_format(scene), f"Could not set format '{format_id}': {error}"


def get_file_format_items():
    """All output file formats this Blender supports, as EnumProperty items,
    read from Blender itself. Index 0 is PNG (the default)."""
    prop = bpy.types.ImageFormatSettings.bl_rna.properties['file_format']
    items = sorted(((i.identifier, i.name, i.description) for i in prop.enum_items_static),
                   key=lambda it: it[0] != 'PNG')
    return [(ident, name, desc, n) for n, (ident, name, desc) in enumerate(items)]


# --- Cycles devices ---------------------------------------------------------------------------

def capture_cycles_devices(context):
    """This session's Cycles compute settings: {'compute_device_type', 'devices'}.

    The worker is a separate Blender that only sees *saved* preferences, so
    without this a GPU set up but never saved would be ignored.
    """
    try:
        cprefs = context.preferences.addons['cycles'].preferences
        return {'compute_device_type': cprefs.compute_device_type,
                'devices': [{'id': d.id, 'type': d.type, 'use': bool(d.use)}
                            for d in cprefs.devices]}
    except (KeyError, AttributeError):
        return None


def apply_cycles_devices(context, data):
    """Apply capture_cycles_devices() in the worker.

    Returns (compute_device_type, [enabled GPU names]) or None.
    """
    if not data:
        return None
    try:
        cprefs = context.preferences.addons['cycles'].preferences
    except (KeyError, AttributeError):
        return None
    device_type = data.get('compute_device_type', 'NONE')
    try:
        cprefs.compute_device_type = device_type
    except (TypeError, AttributeError) as e:
        log.warning(f"Cannot use Cycles compute device type '{device_type}' in background: {e}")
        return (getattr(cprefs, 'compute_device_type', 'NONE'), [])
    try:
        cprefs.refresh_devices()
    except Exception as e:
        log.warning(f"Could not refresh Cycles devices: {e}")

    wanted = {d['id']: d['use'] for d in data.get('devices', [])}
    enabled = []
    for dev in cprefs.devices:
        if dev.id in wanted:
            dev.use = wanted[dev.id]
        if dev.use and dev.type != 'CPU':
            enabled.append(dev.name)
    # The saved list matched no GPU here: use every GPU of the chosen type
    if device_type != 'NONE' and not enabled:
        for dev in cprefs.devices:
            if dev.type == device_type:
                dev.use = True
                enabled.append(dev.name)
    return (device_type, enabled)
