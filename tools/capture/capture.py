#!/usr/bin/python3
"""Render the README and marketplace images from the plugin's real UI.

tools/capture/shell.qml shows the production panel and bar icon on a made-up
desktop (a stock theme's wallpaper under a stand-in for the Omarchy bar).
The settings pages come from Boxflat's demo model with fictional readings,
built in a throwaway HOME; the copied service's backend Process is switched
off, so nothing opens a serial port, a HID device, Steam or a telemetry
socket. Each run uses a stock Omarchy theme, generated with Omarchy's own
templates into a throwaway HOME, so the images never show the theme in use
here; fonts still come from ~/.config.

Quickshell is scaled to draw at exactly 2x device pixels and the windows
are grabbed directly, so nothing is resampled. It needs a running Wayland
session, since the desktop is a layer-shell surface: it is on screen for a
few seconds and takes neither the keyboard nor the pointer.

    preview.png              the bar on a desktop with the Rev lights page
                             open. The marketplace card shows only a band
                             from the middle, about 2.7 times as wide as it
                             is tall, so the bar and the RPM readout sit in
                             that band, below a title.
    screenshots/*.png        single pages: inputs, rev lights, pedals,
                             wheelbase, vibration and first-run setup.

    tools/capture/capture.py [--only hero|pages]... [--keep DIR]
"""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[2]
TOOLS = Path(__file__).resolve().parent
OMARCHY = Path(os.environ.get("OMARCHY_PATH", "/usr/share/omarchy"))
SHELL = OMARCHY / "shell"
THEMES = OMARCHY / "themes"

THEME, WALLPAPER = "matte-black", "0-ship-at-sea.jpg"
SCALE = 2
PAGES = [("Home", "inputs.png"), ("Rev lights", "rev-lights.png"), ("Pedals", "pedals.png"),
         ("Base", "base.png"), ("Vibration module", "vibration.png")]
SETUP_PACKAGES = ["python-gobject", "gtk4", "libadwaita", "python-cairo", "python-pyserial",
                  "python-yaml", "python-evdev", "python-psutil"]


def fixtures(work):
    """Boxflat's demo model with fictional readings, in a throwaway HOME."""
    home = work / "fixture-home"
    home.mkdir()
    script = r'''
import json, sys
sys.path.insert(0, sys.argv[1])
from backend.bridge import Bridge, Gtk, Adw, GLib
Gtk.init(); Adw.init()
bridge = Bridge(True)
context = GLib.MainContext.default()
bridge.panels["Home"]._get_rotation_limit(450)
while context.pending(): context.iteration(False)
bridge.rev.status = dict(connected=True, game="Automobilista 2", rpm=6420,
                         redline=6800, mask=255, test=False, unavailableListeners=[],
                         haptics=dict(connected=True, device="/dev/ttyACM0", testing=None,
                                      active=[["brake", "abs"], ["brake", "engine"]]))
bridge.opened = True
inputs = {"Throttle input": .72, "Brake input": .26, "Clutch input": .08}
result = {}
for name in ["Home", "Base", "Pedals", "Rev lights", "Vibration module"]:
    bridge.focus = name
    doc = bridge.document()
    for page in doc["pages"]:
        for group in page["groups"]:
            if group["title"] == "Handbrake": group["visible"] = False
            for row in group["rows"]:
                if row["title"] == "Steering position": row["value"] = "−18°"
                if row["title"] == "E-Stop status": row["visible"] = False
                if row["title"] == "Wheel Rotation Angle": row["value"] = 900
                if name == "Pedals" and row["title"] == "Range End": row["value"] = 100
                if name == "Pedals" and row["kind"] == "equalizer":
                    row["value"] = 0
                    for index, slider in enumerate(row["sliders"], start=1):
                        slider["value"] = index * 20
                if row["title"] in inputs:
                    row["value"] = int(row["max"] * inputs[row["title"]])
    doc["panels"] = [dict(p, connected=p["name"] in ["Home", "Base", "Wheel", "Pedals", "Presets", "Generic Devices", "Other"]) for p in doc["panels"]]
    if name == "Home":
        doc["steam"] = dict(steamRunning=False, games=[
            dict(id="805550", name="Assetto Corsa Competizione", ready=False),
            dict(id="2399420", name="Le Mans Ultimate", ready=True)])
    result[name] = doc
open(sys.argv[2], "w").write(json.dumps(result))
'''
    env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"),
               XDG_DATA_HOME=str(home / ".local/share"), XDG_STATE_HOME=str(home / ".local/state"),
               XDG_CACHE_HOME=str(home / ".cache"), MOZA_STEAM_HOME="/nonexistent")
    result = work / "pages.json"
    subprocess.run(["/usr/bin/python3", "-B", "-c", script, str(ROOT), str(result)], env=env,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60, check=True)
    pages = json.loads(result.read_text())
    return {"pages": pages, "setup": {"setup": {"packages": SETUP_PACKAGES, "rules": True, "binary": False}}}


def monitor_scale():
    monitors = json.loads(subprocess.check_output(["hyprctl", "monitors", "-j"]))
    focused = next((m for m in monitors if m.get("focused")), monitors[0])
    return float(focused["scale"])


def theme_colors(theme):
    colors = {}
    for line in (THEMES / theme / "colors.toml").read_text().splitlines():
        m = re.match(r'\s*([a-z_]+)\s*=\s*"(#[0-9A-Fa-f]{6})"', line)
        if m:
            colors[m.group(1)] = m.group(2)
    return colors


def fake_home(work, theme):
    """A HOME whose current theme is a stock one, rendered from templates."""
    home = Path(tempfile.mkdtemp(prefix=f"home-{theme}.", dir=work))
    state = home / ".local/state/omarchy/current"
    (state / "next-theme").mkdir(parents=True)
    (home / ".config").symlink_to(Path.home() / ".config")
    (home / ".local/share").symlink_to(Path.home() / ".local/share")
    for name in ("colors.toml", "shell.toml"):
        if (THEMES / theme / name).exists():
            shutil.copy(THEMES / theme / name, state / "next-theme" / name)
    subprocess.run([str(OMARCHY / "bin/omarchy-theme-set-templates")], check=True,
                   env=dict(os.environ, HOME=str(home), OMARCHY_PATH=str(OMARCHY)))
    if (THEMES / theme / "shell.toml").exists():
        shutil.copy(THEMES / theme / "shell.toml", state / "next-theme/shell.toml")
    (state / "next-theme").rename(state / "theme")
    return home


def plugin_copy(cfg):
    """The production QML with the service's backend Process switched off."""
    plugin = cfg / "plugin"
    plugin.mkdir()
    for name in ["MozaPanel.qml", "MozaService.qml", "Bridge.js"]:
        shutil.copy(ROOT / name, plugin / name)
    shutil.copytree(ROOT / "controls", plugin / "controls")
    service = plugin / "MozaService.qml"
    text = service.read_text()
    if text.count("running: true") != 1:
        sys.exit("MozaService.qml: expected exactly one 'running: true' to disable")
    service.write_text(text.replace("running: true", "running: false"))


def run(work, data, shots, wallpaper):
    """Runs the harness once; returns its output directory and geometries."""
    home = fake_home(work, THEME)
    cfg = Path(tempfile.mkdtemp(prefix=f"cfg-{THEME}.", dir=work))
    (cfg / "Commons").symlink_to(SHELL / "Commons")
    (cfg / "Ui").symlink_to(SHELL / "Ui")
    plugin_copy(cfg)
    shutil.copy(TOOLS / "shell.qml", cfg / "shell.qml")
    (cfg / "fixtures.json").write_text(json.dumps(data))
    out = cfg / "out"
    out.mkdir()
    env = dict(os.environ, HOME=str(home), MOZA_PREVIEW_OUT=str(out),
               MOZA_PREVIEW_SHOTS=",".join(shots), MOZA_PREVIEW_WALLPAPER=str(wallpaper),
               MOZA_PREVIEW_FIXTURES=str(cfg / "fixtures.json"), QSG_INFO="1",
               QT_SCALE_FACTOR=f"{SCALE / monitor_scale():.6f}")
    log = subprocess.run(["timeout", "90s", "quickshell", "-p", str(cfg), "--no-color"],
                         env=env, capture_output=True, text=True)
    text = log.stdout + log.stderr
    # A script error in the plugin is a bug even when an image comes out.
    errors = [line for line in text.splitlines()
              if re.search(r"TypeError|ReferenceError|SyntaxError|is not a function|is not defined|not attached to a window|Unable to assign", line)]
    if errors:
        sys.exit("QML errors while rendering:\n" + "\n".join(errors))
    if "llvmpipe" in text or "softpipe" in text:
        sys.exit("Quickshell fell back to software rendering:\n" + text)
    geometry, connection = {}, None
    for line in text.splitlines():
        if "MOZA-GEOMETRY " in line:
            entry = json.loads(line.split("MOZA-GEOMETRY ", 1)[1])
            geometry[entry["name"]] = entry
        if "MOZA-CONNECTION " in line:
            connection = json.loads(line.split("MOZA-CONNECTION ", 1)[1])
    hidden, shown = (connection or {}).get("hidden", {}), (connection or {}).get("shown", {})
    if hidden.get("visible", True) or hidden.get("open", True) or not hidden.get("ready") or not shown.get("visible"):
        sys.exit(f"disconnecting should hide the icon and close the panel, reconnecting show it again: {connection}\n{text}")
    for shot in shots:
        kind, page = shot.split(":")
        name = kind + "-" + re.sub(r"[^a-z0-9]+", "-", page.lower())
        if not (out / f"{name}.png").exists():
            sys.exit(f"missing {name}.png\n{text}")
    return out, geometry


def font(size, weight="Regular"):
    for family in (f"IBM Plex Sans:style={weight}", f"sans:style={weight}"):
        path = subprocess.check_output(["fc-match", "-f", "%{file}", family], text=True)
        if path:
            return ImageFont.truetype(path, size)


def rgb(hex_):
    return tuple(int(hex_[i:i + 2], 16) for i in (1, 3, 5))


def rounded(image, radius, corners=(True, True, True, True)):
    """Rounds the chosen corners: top left, top right, bottom left, bottom right."""
    w, h = image.size
    big = 4  # drawn large and scaled down, for a smooth edge
    mask = Image.new("L", (w * big, h * big), 255)
    draw = ImageDraw.Draw(mask)
    r = radius * big
    spots = ((0, 0), (w * big - r, 0), (0, h * big - r), (w * big - r, h * big - r))
    for on, (x, y), (cx, cy) in zip(corners, spots, ((r, r), (0, r), (r, 0), (0, 0))):
        if on:
            draw.rectangle((x, y, x + r, y + r), fill=0)
            draw.ellipse((x + cx - r, y + cy - r, x + cx + r, y + cy + r), fill=255)
    image = image.convert("RGBA")
    image.putalpha(mask.resize((w, h), Image.LANCZOS))
    return image


def shadow(canvas, box, radius, blur, opacity):
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle(box, radius, fill=(0, 0, 0, int(255 * opacity)))
    canvas.alpha_composite(layer.filter(ImageFilter.GaussianBlur(blur)))


def hero(work, data):
    """The bar on a desktop, the Rev lights page open beneath it, under a title."""
    wallpaper = THEMES / THEME / "backgrounds" / WALLPAPER
    out, geometry = run(work, data, ["desktop:Rev lights"], wallpaper)
    g = geometry["desktop-rev-lights"]
    desk = Image.open(out / "desktop-rev-lights.png").convert("RGBA")
    card = Image.open(out / "desktop-rev-lights-card.png").convert("RGBA")
    desk.alpha_composite(card, (round(g["card"]["x"] * SCALE), round(g["card"]["y"] * SCALE)))

    W, H, left, top = 2560, 1600, 180, 360
    colors = theme_colors(THEME)
    canvas = Image.open(wallpaper).convert("RGB")
    scale = max(W / canvas.width, H / canvas.height)
    canvas = canvas.resize((round(canvas.width * scale), round(canvas.height * scale)), Image.LANCZOS)
    canvas = canvas.crop(((canvas.width - W) // 2, (canvas.height - H) // 2, (canvas.width - W) // 2 + W, (canvas.height - H) // 2 + H))
    canvas = canvas.filter(ImageFilter.GaussianBlur(40))
    canvas = Image.blend(canvas, Image.new("RGB", (W, H), rgb(colors["background"])), 0.72).convert("RGBA")

    # The screen's top right corner: the right part of the bar and the panel.
    view = desk.crop((desk.width - (W - left), 0, desk.width, H - top))
    view = rounded(view, 30, (True, False, False, False))
    shadow(canvas, (left, top, W + 60, H + 60), 30, 36, 0.55)
    canvas.alpha_composite(view, (left, top))

    draw = ImageDraw.Draw(canvas)
    draw.text((left, 118), "MOZA", font=font(92, "SemiBold"), fill=rgb(colors["foreground"]))
    draw.text((left + 4, 236), "Wheelbase, pedals and rev lights for MOZA racing gear, from the Omarchy bar.",
              font=font(40), fill=rgb(colors["foreground"]) + (170,))
    return canvas.convert("RGB")


def pages(work, data):
    """Each page's card alone, as in the README's details."""
    shots = [f"page:{page}" for page, _ in PAGES] + ["setup:-"]
    out, _ = run(work, data, shots, THEMES / THEME / "backgrounds" / WALLPAPER)
    names = [(f"page-{re.sub(r'[^a-z0-9]+', '-', page.lower())}.png", file) for page, file in PAGES]
    names.append(("setup--.png", "first-run.png"))
    folder = ROOT / "screenshots"
    folder.mkdir(exist_ok=True)
    for source, target in names:
        image = Image.open(out / source).convert("RGB")
        image.save(folder / target, optimize=True)
        print(f"screenshots/{target}: {image.width}x{image.height}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep", help="keep the work directory here")
    parser.add_argument("--only", choices=["hero", "pages"], action="append")
    args = parser.parse_args()
    work = Path(tempfile.mkdtemp(prefix="moza-preview."))
    try:
        data = fixtures(work)
        for key in args.only or ["hero", "pages"]:
            if key == "hero":
                image = hero(work, data)
                image.save(ROOT / "preview.png", optimize=True)
                print(f"preview.png: {image.width}x{image.height}")
            else:
                pages(work, data)
    finally:
        if args.keep:
            shutil.copytree(work, args.keep, dirs_exist_ok=True, symlinks=True)
        shutil.rmtree(work)


if __name__ == "__main__":
    main()
