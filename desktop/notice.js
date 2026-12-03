// Freehand's own notice for a reply that finished out of sight: a small card in the top right corner, in the app's
// look, that opens its session when clicked. macOS gives an app without an Apple team signature no notifications,
// and the system's grey banner is the system's look; this needs neither. It never takes focus from what the person
// is doing, and goes when they come back to the app.
const path = require("node:path");

const WIDTH = 384;                                    // the card is 344 wide; the rest is room for its shadow
const HEIGHT = 320;                                   // three cards, with room for their shadow
const GAP = 6;                                        // from the work area's corner

// The window keeps one size and one place while it shows: a transparent window that is resized as its cards come
// and go, or moved to a screen of another scale, can show a stale frame for a while (a card cut off at the bottom and
// the side). Where no card is, the pointer passes through to what is under it.
function createNotices({ BrowserWindow, screen, platform = process.platform, onOpen = () => {} }) {
  let win = null, ready = null;

  function place() {                                  // only while hidden: on the screen the person is using
    if (!win || win.isDestroyed()) return;
    const point = screen.getCursorScreenPoint();
    const area = screen.getDisplayNearestPoint(point).workArea;
    win.setBounds({ x: Math.round(area.x + area.width - WIDTH - GAP), y: Math.round(area.y + GAP),
                    width: WIDTH, height: HEIGHT });
  }

  function open() {
    if (win && !win.isDestroyed()) return ready;
    win = new BrowserWindow({
      width: WIDTH, height: HEIGHT, show: false, frame: false, transparent: true, backgroundColor: "#00000000",
      hasShadow: false, resizable: false, movable: false, minimizable: false, maximizable: false,
      fullscreenable: false, skipTaskbar: true, focusable: false, alwaysOnTop: true, acceptFirstMouse: true,
      title: "Freehand notice", ...(platform === "darwin" ? { type: "panel" } : {}),
      webPreferences: { preload: path.join(__dirname, "notice-preload.js"), contextIsolation: true,
                        nodeIntegration: false, sandbox: true,
                        autoplayPolicy: "no-user-gesture-required",     // its chime plays with no click first
                        backgroundThrottling: false },                    // and it paints as soon as it shows
    });
    win.freehandNotice = true;
    if (win.setAlwaysOnTop) win.setAlwaysOnTop(true, "floating");
    if (win.setVisibleOnAllWorkspaces) {
      // keep the app a foreground process on macOS so showing a notice does not drop its Dock icon
      win.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true, skipTransformProcessType: true });
    }
    if (win.setIgnoreMouseEvents) win.setIgnoreMouseEvents(true, { forward: true });
    win.on("closed", () => { win = null; ready = null; });
    ready = new Promise((resolve) => win.webContents.once("did-finish-load", resolve));
    win.loadFile(path.join(__dirname, "notice.html"));
    return ready;
  }

  return {
    async show(note) {
      await open();
      if (!win || win.isDestroyed()) return;
      win.webContents.send("notice", note);
    },
    // from the notice page: whether it has cards (it says none only once it has painted itself empty), whether the
    // pointer is over one, and which one was clicked
    resized(sender, value) {
      if (!win || win.isDestroyed() || sender !== win.webContents) return;
      if (!Number(value)) { win.hide(); return; }
      if (win.isVisible()) return;
      place();
      win.showInactive();
    },
    pointer(sender, over) {
      if (!win || win.isDestroyed() || sender !== win.webContents || !win.setIgnoreMouseEvents) return;
      win.setIgnoreMouseEvents(!over, { forward: true });
    },
    clicked(sender, id) {
      if (!win || win.isDestroyed() || sender !== win.webContents) return;
      onOpen(String(id || ""));
    },
    clear() {                                         // the person is back in the app: they see it there
      if (win && !win.isDestroyed()) win.webContents.send("clear");
    },
    get window() { return win; },
  };
}

module.exports = { createNotices };
