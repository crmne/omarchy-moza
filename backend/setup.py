#!/usr/bin/python3
"""Standard-library-only first-run setup and launcher."""
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import select
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = {"gi": "python-gobject", "cairo": "python-cairo", "serial": "python-pyserial",
            "yaml": "python-yaml", "evdev": "python-evdev", "psutil": "python-psutil"}
# In udev's order of precedence: a file in /etc overrides one of the same name.
RULE_DIRS = (Path("/etc/udev/rules.d"), Path("/usr/lib/udev/rules.d"))
RULES = "70-omarchy-moza.rules"
BOXFLAT_RULES = "99-boxflat.rules"
MODE = re.compile(r'\bMODE\s*:?=\s*"?([0-7]+)')

# The rules setup installs. They are part of this program rather than files
# beside it: once it runs, nothing that can write to the plugin folder changes
# what root installs, however long the password prompt stays open.
SEAT_RULES = """\
# MOZA (Gudsen) serial devices and uinput, for the user at the seat only.
# systemd's 73-seat-late.rules applies uaccess, so this file sorts before it.
# Nothing here changes the device mode: other local users get no access.
SUBSYSTEM=="tty", KERNEL=="ttyACM*", ATTRS{idVendor}=="346e", TAG+="uaccess"

# Virtual joysticks for Boxflat's generic devices.
SUBSYSTEM=="misc", KERNEL=="uinput", OPTIONS+="static_node=uinput", TAG+="uaccess"
"""
BOXFLAT_OVERRIDE = """\
# Installed by the Omarchy MOZA plugin in place of Boxflat's rule of this
# name, which made every MOZA serial device writable by every local user
# (MODE="0666"). 70-omarchy-moza.rules grants access to the user at the seat.
"""

# Root runs this, handed over the same way, after the password prompt. It checks
# the rule file again and replaces it at once: the entry at that path, the file
# it leads to if it is a link, and the contents must be the ones read_rule saw.
# install moves whatever is at the target to a numbered backup, a link as a link.
CHANGED = 3
OVERRIDE = """\
import hashlib, json, os, sys
active, target, seen = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
try:
    entry = os.lstat(active)
    with open(os.open(active, os.O_RDONLY | os.O_NONBLOCK), "rb") as file:
        found = [[s.st_dev, s.st_ino, s.st_ctime_ns] for s in (entry, os.fstat(file.fileno()))]
        same = found == seen[:2] and hashlib.sha256(file.read()).hexdigest() == seen[2]
except OSError:
    same = False
if not same or (active != target and os.path.lexists(target)):
    sys.exit(3)
os.execv("/usr/bin/install", ["install", "--backup=numbered", "-T", "-m", "0644", "/dev/stdin", target])
"""


def boxflat_rules():
    """The Boxflat rule file udev uses, if any."""
    for directory in RULE_DIRS:
        path = directory / BOXFLAT_RULES
        if path.exists() or path.is_symlink():
            return path
    return None


def read_rule(path):
    """A rule file's contents, and what OVERRIDE needs to recognise it again."""
    entry = os.lstat(path)
    with open(os.open(path, os.O_RDONLY | os.O_NONBLOCK), "rb") as file:
        found = [[s.st_dev, s.st_ino, s.st_ctime_ns] for s in (entry, os.fstat(file.fileno()))]
        data = file.read()
    return data.decode(errors="backslashreplace"), found + [hashlib.sha256(data).hexdigest()]


def every_user_can_write(text):
    """Whether rules set a device mode that every local user can write."""
    return any(int(mode, 8) & 0o002 for line in text.splitlines() if not line.lstrip().startswith("#")
               for mode in MODE.findall(line))


def world_writable(path):
    """Whether a rule file sets a device mode that every local user can write."""
    try:
        return bool(path) and every_user_can_write(read_rule(path)[0])
    except OSError:
        return False


def printable(text):
    """Text for the terminal, with control characters spelled out."""
    return "".join(c if c.isprintable() or c in "\n\t" else c.encode("unicode_escape").decode() for c in text)


def probe():
    missing = []
    for module, package in PACKAGES.items():
        try:
            importlib.import_module(module)
        except (ImportError, OSError):
            missing.append(package)
    for namespace, version, package in (("Gtk", "4.0", "gtk4"), ("Adw", "1", "libadwaita")):
        try:
            gi = importlib.import_module("gi")
            gi.require_version(namespace, version)
            importlib.import_module("gi.repository." + namespace)
        except (ImportError, ValueError, OSError):
            missing.append(package)
    # Boxflat's own rule made MOZA serial devices writable by every user; it
    # is replaced, and access goes to the user at the seat instead.
    rules = not any((directory / RULES).is_file() for directory in RULE_DIRS) \
        or world_writable(boxflat_rules())
    binary = ROOT / "bin" / ("omarchy-moza" if os.uname().machine == "x86_64" else "omarchy-moza-" + os.uname().machine)
    return {"packages": missing, "rules": rules, "binary": not binary.is_file()}


def override_boxflat():
    """Override a Boxflat rule that lets every user in, if the user agrees."""
    active, target = boxflat_rules(), RULE_DIRS[0] / BOXFLAT_RULES
    try:
        text, seen = read_rule(active) if active else ("", None)
    except OSError:
        return
    if not every_user_can_write(text):
        return
    name = f"{active} (a link to {os.path.realpath(active)})" if active.is_symlink() else str(active)
    print(f"{printable(name)} contains:\n\n{printable(text.rstrip())}\n\n"
          f"It allows access by every user. Installing {target} will disable "
          "ALL rules in that file, including custom rules. An existing file at "
          f"{target} will be kept as a numbered backup.", flush=True)
    try:
        answer = input("Install this override? [y/N] ")
    except EOFError:
        answer = ""
    if answer.strip().lower() not in ("y", "yes"):
        raise SystemExit(f"Kept {active}. Review its permissions before retrying setup.")
    result = subprocess.run(["sudo", "/usr/bin/python3", "-I", "-c", OVERRIDE, str(active), str(target),
                             json.dumps(seen)], input=BOXFLAT_OVERRIDE.encode())
    if result.returncode == CHANGED:
        raise SystemExit("Device rules changed during setup, so nothing was overridden. Please try again.")
    result.check_returncode()


def install():
    state = probe()
    if state["binary"]:
        raise SystemExit("Build the Rust backend on this architecture with make build first.")
    print("MOZA setup: install the missing Arch packages and Boxflat device-access rules.", flush=True)
    if state["packages"]:
        subprocess.run(["omarchy", "pkg", "add", *state["packages"]], check=True)
    if state["rules"]:
        # --update=none leaves an administrator's own file of that name alone.
        subprocess.run(["sudo", "cp", "--update=none", "--no-preserve=mode", "/dev/stdin",
                        str(RULE_DIRS[0] / RULES)], input=SEAT_RULES.encode(), check=True)
        override_boxflat()
        subprocess.run(["sudo", "udevadm", "control", "--reload-rules"], check=True)
        print("Reconnect your MOZA wheelbase and peripherals to apply device access.", flush=True)
    print("Setup complete. The plugin will start automatically.", flush=True)


def serve():
    while True:
        # A fresh interpreter notices newly installed typelibs and extension modules.
        result = subprocess.run([sys.executable, "-B", "-I", __file__, "--probe"],
                                check=True, capture_output=True, text=True)
        state = json.loads(result.stdout)
        if not (state["packages"] or state["rules"] or state["binary"]):
            os.execv(sys.executable, [sys.executable, "-B", "-I", str(ROOT / "backend/bridge.py")])
        print(json.dumps({"setup": state}), flush=True)
        if select.select([sys.stdin], [], [], 2)[0]:
            line = sys.stdin.readline()
            if not line:
                return
            try:
                if json.loads(line).get("op") == "quit":
                    return
            except (ValueError, AttributeError):
                pass


if __name__ == "__main__":
    if sys.argv[1:] == ["--probe"]:
        print(json.dumps(probe()))
    elif sys.argv[1:] == ["--install"]:
        install()
    else:
        serve()
