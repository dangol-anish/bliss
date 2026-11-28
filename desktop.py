"""Desktop actions used by the local web app."""
import os
import subprocess
import sys


def open_folder(path):
    if sys.platform == "win32":
        os.startfile(str(path))
    else:
        subprocess.run(["/usr/bin/open", str(path)], check=True, capture_output=True, timeout=10)


def play_alert():
    if sys.platform == "win32":
        import winsound
        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    else:
        subprocess.Popen(["/usr/bin/afplay", "/System/Library/Sounds/Sosumi.aiff"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
