"""Add ScreenReader to the Start menu, so it can be launched by name.

    python install.py              add it to the Start menu
    python install.py --startup    also launch it when Windows starts
    python install.py --uninstall  remove both shortcuts

Nothing is copied and no installer runs: these are ordinary shortcuts pointing at
this folder, so moving the folder means running this again.
"""

import argparse
import os
import subprocess
import sys

APP_NAME = "ScreenReader"
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(PROJECT_ROOT, "screenreader.py")
ICON = os.path.join(PROJECT_ROOT, "assets", "screenreader.ico")

DESCRIPTION = "Read what you point at or highlight, anywhere on Windows"


def start_menu_dir():
    return os.path.join(os.environ["APPDATA"], "Microsoft", "Windows",
                        "Start Menu", "Programs")


def startup_dir():
    return os.path.join(os.environ["APPDATA"], "Microsoft", "Windows",
                        "Start Menu", "Programs", "Startup")


def pythonw():
    """The windowed interpreter, so launching shows no console."""
    folder, name = os.path.split(sys.executable)
    names = [name.replace("python", "pythonw", 1), "pythonw.exe"]

    folders = []
    # Microsoft Store Python reports a versioned package path that changes every
    # time Python updates, which would quietly break the shortcut. Its alias in
    # WindowsApps points at whichever version is current, so prefer that.
    alias = os.path.join(os.environ.get("LOCALAPPDATA", ""),
                         "Microsoft", "WindowsApps")
    if "WindowsApps" in sys.executable and os.path.isdir(alias):
        folders.append(alias)
    folders.append(folder)

    for directory in folders:
        for candidate in names:
            path = os.path.join(directory, candidate)
            if os.path.exists(path):
                return path
    return sys.executable


def _powershell(script):
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "powershell failed")
    return result.stdout.strip()


def make_shortcut(path, target, arguments, workdir, icon, description):
    # WScript.Shell is the least fragile way to write a .lnk from a script.
    script = f"""
$link = (New-Object -ComObject WScript.Shell).CreateShortcut({_quote(path)})
$link.TargetPath = {_quote(target)}
$link.Arguments = {_quote(arguments)}
$link.WorkingDirectory = {_quote(workdir)}
$link.IconLocation = {_quote(icon)}
$link.Description = {_quote(description)}
$link.WindowStyle = 1
$link.Save()
"""
    _powershell(script)


def _quote(value):
    """Single-quoted PowerShell literal, so nothing in a path is expanded."""
    return "'" + str(value).replace("'", "''") + "'"


def install(also_startup):
    if not os.path.exists(SCRIPT):
        raise SystemExit(f"cannot find {SCRIPT}")

    interpreter = pythonw()
    icon = ICON if os.path.exists(ICON) else interpreter
    made = []

    shortcut = os.path.join(start_menu_dir(), APP_NAME + ".lnk")
    make_shortcut(shortcut, interpreter, _quote_arg(SCRIPT), PROJECT_ROOT,
                  icon, DESCRIPTION)
    made.append(shortcut)

    if also_startup:
        at_login = os.path.join(startup_dir(), APP_NAME + ".lnk")
        make_shortcut(at_login, interpreter, _quote_arg(SCRIPT), PROJECT_ROOT,
                      icon, DESCRIPTION)
        made.append(at_login)

    print(f"Launcher       : {interpreter}")
    print(f"Icon           : {icon}")
    for path in made:
        print(f"Created        : {path}")
    print(f"\nPress the Windows key and type \"{APP_NAME}\" to launch it.")
    if not also_startup:
        print("Add --startup to also run it when Windows starts.")


def _quote_arg(path):
    return f'"{path}"' if " " in path else path


def uninstall():
    removed = []
    for folder in (start_menu_dir(), startup_dir()):
        path = os.path.join(folder, APP_NAME + ".lnk")
        if os.path.exists(path):
            os.remove(path)
            removed.append(path)
    if removed:
        for path in removed:
            print(f"Removed        : {path}")
    else:
        print("Nothing to remove.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--startup", action="store_true",
                        help="also launch ScreenReader when Windows starts")
    parser.add_argument("--uninstall", action="store_true",
                        help="remove the shortcuts")
    args = parser.parse_args()
    if args.uninstall:
        uninstall()
    else:
        install(args.startup)


if __name__ == "__main__":
    main()
