"""
Constants for RenderCue addon.
Centralizes filenames, status keys, manifest keys, and default values.
"""

# UI Constants
UI_RESOLUTION_PERCENTAGE_BASE = 100
UI_BANNER_SCALE = 1.1
UI_SPACER_SCALE = 2.0
UI_QUEUE_PREVIEW_BEFORE = 5
UI_QUEUE_PREVIEW_AFTER = 4
UI_MAX_JOB_NAME_LENGTH = 18
UI_PREVIEW_COLLECTION_KEY = "main"

# Icon Mappings
UI_STATUS_ICONS = {
    'PENDING': 'SORTTIME',
    'RENDERING': 'RENDER_ANIMATION',
    'COMPLETED': 'CHECKMARK',
    'FAILED': 'ERROR',
    'CANCELLED': 'CANCEL',
    'PAUSED': 'PAUSE',
}
