"""
RenderCue Notifications - a desktop notification when the queue finishes.

Windows toast (PowerShell), macOS Notification Center (osascript) and Linux
notify-send. Text is escaped for each so a scene name can't inject commands.
"""

import logging
import subprocess
import sys

log = logging.getLogger("RenderCue")

_WINDOWS_TOAST = """
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
$template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$text = $template.GetElementsByTagName("text")
$text.Item(0).AppendChild($template.CreateTextNode("{title}")) > $null
$text.Item(1).AppendChild($template.CreateTextNode("{message}")) > $null
$toast = [Windows.UI.Notifications.ToastNotification]::new($template)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("RenderCue").Show($toast)
"""


def _command(title, message):
    title, message = str(title), str(message)
    if sys.platform == 'win32':
        esc = lambda t: t.replace('"', '""').replace("'", "''").replace("`", "``").replace("$", "`$")
        return ["powershell", "-NoProfile", "-Command",
                _WINDOWS_TOAST.format(title=esc(title), message=esc(message))]
    if sys.platform == 'darwin':
        esc = lambda t: t.replace('\\', '\\\\').replace('"', '\\"')
        return ['osascript', '-e', f'display notification "{esc(message)}" with title "{esc(title)}"']
    if sys.platform.startswith('linux'):
        # '--' stops option parsing, so text starting with '-' is shown as is
        return ['notify-send', '--app-name=Blender', '--', title, message]
    return None


def show_notification(title, message):
    """Log the message and show it as a desktop notification (never raises)."""
    log.info(f"{title}: {message}")
    cmd = _command(title, message)
    if not cmd:
        return
    try:
        subprocess.Popen(cmd, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, ValueError) as e:
        log.warning(f"Could not show a desktop notification: {e}")
