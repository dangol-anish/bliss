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


def choose_video_folder():
    if sys.platform == "win32":
        command = ["powershell.exe", "-NoProfile", "-STA", "-Command", """
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Windows.Forms
$dialog = New-Object System.Windows.Forms.FolderBrowserDialog
$dialog.Description = 'Choose a folder for Bliss video downloads'
try {
    if ($dialog.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {
        [Console]::Write($dialog.SelectedPath)
    }
} finally { $dialog.Dispose() }
"""]
    elif sys.platform == "darwin":
        command = ["/usr/bin/osascript", "-e", """
try
    return POSIX path of (choose folder with prompt "Choose a folder for Bliss video downloads")
on error number -128
    return ""
end try
"""]
    else:
        raise OSError("The native folder picker is available on macOS and Windows.")
    return subprocess.run(command, capture_output=True, check=True, timeout=300,
                          text=True, encoding="utf-8").stdout.rstrip("\r\n")
