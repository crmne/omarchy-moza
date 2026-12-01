// Renders MOZA on a made-up desktop for the README and marketplace images.
// The production MozaPanel.qml, MozaService.qml and controls/ are copied into
// the harness with the service's backend Process switched off, so nothing
// opens a serial port, a HID device or a telemetry socket. Fixtures from
// Boxflat's demo model reach the panel through the service's real ingest().
// The desktop is a full-screen layer holding the theme's wallpaper and a
// stand-in for the Omarchy bar with the MOZA icon in it; the panel opens
// beneath it as it does on a real bar. Run through tools/capture/capture.py,
// which sets the device scale.
//
// MOZA_PREVIEW_SHOTS lists the shots, each "<kind>:<page>":
//   desktop:Rev lights   the desktop and, separately, the panel on that page
//   page:Pedals          the panel's card on that page (grabbed)
//   setup:-              the card with the first-run setup page
import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "plugin" as Plugin

ShellRoot {
  id: shell

  readonly property string outDir: Quickshell.env("MOZA_PREVIEW_OUT")
  readonly property string wallpaper: Quickshell.env("MOZA_PREVIEW_WALLPAPER") || ""
  readonly property var shots: String(Quickshell.env("MOZA_PREVIEW_SHOTS") || "page:Rev lights").split(",")
  property var fixtures: ({})

  FileView {
    path: Quickshell.env("MOZA_PREVIEW_FIXTURES")
    onLoaded: shell.fixtures = JSON.parse(text())
  }

  // The production service, its backend Process disabled by capture.py.
  Plugin.MozaService { id: service }

  // ---- Stand-in for the bar the widget sits in.
  QtObject {
    id: fakeBar
    property string position: "top"
    property bool vertical: false
    property int barSize: Style.bar.sizeHorizontal
    property var activePopout: null
    property var clickTargets: []
    property color barForeground: Commons.Color.foreground
    property color foreground: Commons.Color.foreground
    property color background: Commons.Color.background
    property color urgent: Commons.Color.urgent
    property bool foregroundAnimationEnabled: false
    property bool transparent: false
    property string fontFamily: Style.font.family
    property var shell: QtObject {
      function serviceFor(id) { return service }
      function summon(id, args) {}
    }
    function run(command) {}
    function requestPopout(key) { activePopout = key }
    function releasePopout(key) { if (activePopout === key) activePopout = null }
    function targetBelongsToWindow(target, window) { return false }
    function switchPanelFrom(item, direction) { return false }
    function hideTooltip(item) {}
  }

  // A glyph in the bar, drawn the way Omarchy's status icons are.
  component BarGlyph: Text {
    property bool dim: false
    width: Style.bar.iconSlot
    height: fakeBar.barSize
    horizontalAlignment: Text.AlignHCenter
    verticalAlignment: Text.AlignVCenter
    color: Commons.Color.foreground
    opacity: dim ? 0.5 : 1
    font.family: Style.font.family
    font.pixelSize: Style.bar.iconFont
  }

  // The desktop: the wallpaper under a bar laid out like Omarchy's default
  // one, with MOZA before the status icons. A layer-shell surface that takes
  // neither the keyboard nor the pointer, so nothing on the real desktop is
  // retiled or interrupted while it is up.
  PanelWindow {
    id: desktop
    anchors { top: true; left: true; right: true; bottom: true }
    exclusionMode: ExclusionMode.Ignore
    color: Commons.Color.background
    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.namespace: "moza-preview"
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
    mask: Region {}

    Item {
      id: desktopContent
      anchors.fill: parent

      Image {
        anchors.fill: parent
        source: shell.wallpaper ? "file://" + shell.wallpaper : ""
        fillMode: Image.PreserveAspectCrop
        asynchronous: false
        smooth: true
        mipmap: true
      }

      Rectangle {
        id: barStrip
        anchors { top: parent.top; left: parent.left; right: parent.right }
        height: fakeBar.barSize
        color: Commons.Color.background

        Row {
          anchors { left: parent.left; leftMargin: Style.space(4); verticalCenter: parent.verticalCenter }
          BarGlyph { text: ""; font.family: "omarchy" }
          Repeater {
            model: 5
            BarGlyph {
              required property int index
              width: Style.space(20)
              text: index === 0 ? "󱓻" : String(index + 1)
              dim: index > 2
            }
          }
        }

        Text {
          anchors.centerIn: parent
          text: "Sunday 20:45"
          color: Commons.Color.foreground
          font.family: Style.font.family
          font.pixelSize: Style.font.body
        }

        Row {
          anchors { right: parent.right; rightMargin: Style.space(4); top: parent.top; bottom: parent.bottom }
          spacing: 0

          Plugin.MozaPanel {
            id: widget
            anchors.verticalCenter: parent.verticalCenter
            bar: fakeBar
          }
          BarGlyph { text: "󰂯" }
          BarGlyph { text: "󰕾" }
          BarGlyph { text: "󰈀" }
          BarGlyph { text: "" }
        }
      }
    }
  }

  function findByProperty(item, name) {
    if (!item) return null
    if (item[name] !== undefined && item.hasOwnProperty && item.hasOwnProperty(name)) return item
    var kids = item.data || item.children || []
    for (var i = 0; i < kids.length; i++) {
      var found = findByProperty(kids[i], name)
      if (found) return found
    }
    return null
  }

  function popup() { return shell.findByProperty(widget, "cardOrigin") }

  function cardItem() {
    var p = shell.popup()
    var card = p ? p.contentItem[0] : null
    while (card && card.borderSpec === undefined) card = card.parent
    return card
  }

  function show(kind, page) {
    if (kind === "setup") {
      service.rev = {connected: false}
      service.ingest(JSON.stringify(shell.fixtures.setup))
    } else {
      service.current = page
      service.ingest(JSON.stringify(shell.fixtures.pages[page]))
    }
  }

  // Grabs come out at the window's device scale, so as sharp as the screen.
  function grab(item, name, next) {
    item.grabToImage(function(result) {
      result.saveToFile(shell.outDir + "/" + name + ".png")
      next()
    })
  }

  function fileName(kind, page) {
    return kind + "-" + String(page).toLowerCase().replace(/[^a-z0-9]+/g, "-")
  }

  // Disconnecting the wheel and the vibration module hides the bar icon and
  // closes the panel; reconnecting brings the icon back.
  function checkConnection() {
    var rev = service.rev
    widget.open()
    service.rev = Object.assign({}, rev, {connected: false, haptics: Object.assign({}, rev.haptics || {}, {connected: false})})
    var hidden = {visible: widget.visible, open: widget.opened, ready: service.ready}
    service.rev = rev
    var shown = {visible: widget.visible, ready: service.ready}
    widget.close()
    console.log("MOZA-CONNECTION " + JSON.stringify({hidden: hidden, shown: shown}))
  }

  // One shot at a time: show it, let it settle, capture, move on.
  property int shot: -1
  function nextShot() {
    shot++
    if (shot >= shots.length) { widget.close(); Qt.quit(); return }
    var parts = String(shots[shot]).split(":")
    shell.show(parts[0], parts[1])
    // Never take the keyboard from the real desktop: a yielding panel draws
    // the same card but leaves focus where it is.
    var p = shell.popup()
    if (p) p.yielding = true
    widget.open()
    settle.start()
  }
  function capture() {
    var parts = String(shots[shot]).split(":")
    var kind = parts[0], page = parts[1]
    var card = shell.cardItem()
    if (!card || card.height < 100) { settle.start(); return }
    var name = shell.fileName(kind, page)
    if (kind !== "desktop") {
      shell.grab(card, name, shell.nextShot)
      return
    }
    // The desktop and the card are separate windows: grab both and log
    // where the card sits on the desktop, for capture.py to stack.
    var origin = desktopContent.mapToGlobal(0, 0)
    var g = card.mapToGlobal(0, 0)
    console.log("MOZA-GEOMETRY " + JSON.stringify({
      name: name,
      card: { x: g.x - origin.x, y: g.y - origin.y, width: card.width, height: card.height },
      desktop: { width: desktop.width, height: desktop.height }, bar: { height: barStrip.height }
    }))
    shell.grab(desktopContent, name, function() {
      shell.grab(card, name + "-card", shell.nextShot)
    })
  }

  Timer { id: settle; interval: 900; onTriggered: shell.capture() }
  Timer {
    interval: 1200; running: true
    onTriggered: {
      if (!shell.fixtures.pages) { restart(); return }
      shell.show("page", "Rev lights")
      shell.checkConnection()
      shell.nextShot()
    }
  }
}
