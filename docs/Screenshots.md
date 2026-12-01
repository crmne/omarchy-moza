# Screenshot provenance

`preview.png` shows the MOZA icon in a stand-in for the Omarchy bar on a
made-up desktop, with the real panel open on the Rev lights page beneath it.
The marketplace card shows only a band from the middle, about 2.7 times as
wide as it is tall, so the bar, the RPM readout and the rev lights sit in that
band, below a title. The single pages in `screenshots/` are the same panel's
card on each page, plus the first-run setup page.

All images use the production `MozaPanel.qml`, `MozaService.qml` and
`controls/`, loaded the way Omarchy's shell loads plugins, with Omarchy's own
`Commons` and `Ui` (including the real `KeyboardPanel` surface). The settings
pages come from Boxflat's existing demo model, built in a throwaway HOME.
Fixtures supply 6,420 RPM against a 6,800 RPM redline, eight illuminated LEDs,
−18° steering, throttle/brake/clutch inputs at 72%/26%/8%, and a connected
vibration module playing the brake's ABS and engine effects. These are
illustrative values, not measurements from a driving session. The optional
E-Stop row and handbrake group are hidden in the sample configuration.

The copied service's backend Process is switched off and fixtures pass through
its real `ingest` method, so the render never opens a serial port, a HID
device, Steam or a telemetry socket, and never applies device settings. The
harness also checks that simulated disconnection hides the icon and closes the
panel while the service stays ready, and that reconnection shows it again.

Each run uses Omarchy's stock Matte Black theme, generated with Omarchy's own
templates into a throwaway HOME, so the images never show the theme in use;
fonts come from the user's `~/.config`. Quickshell is scaled to draw at exactly
2x device pixels and the windows are grabbed directly, so nothing is
resampled. The render fails on QML script errors and on a software renderer.

It needs a running Wayland session (Hyprland), since the desktop is a
layer-shell surface: it is on screen for a few seconds and takes neither the
keyboard nor the pointer. On an Omarchy machine with the documented Python
dependencies, Quickshell and Pillow:

```sh
/usr/bin/python3 -B tools/capture/capture.py            # everything
/usr/bin/python3 -B tools/capture/capture.py --only hero
```

The background is Matte Black's `themes/matte-black/backgrounds/0-ship-at-sea.jpg`,
read from the installed Omarchy package and used under
[Omarchy's MIT license](Omarchy-LICENSE); it is not vendored. The composition
blurs and darkens it behind the title. No UI elements are painted over the
captured controls.

`pedals.png` shows the Throttle tab with live input, calibration and range
controls together, with a simulated 0–100% range and linear response curve.
`rev-lights.png` includes the separate shift-flash threshold and rate.
