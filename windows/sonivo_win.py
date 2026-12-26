"""Windows version of Sonivo Lyrics.

Reuses the lyrics engine and pages inside "Sonivo Lyrics.app" and replaces only
the Mac-specific parts: reading the song, controlling it, the windows, the tray
icon, the shortcuts and start-at-login.
"""
import asyncio, base64, datetime, hashlib, json, math, os, re, subprocess, sys, threading, time, traceback
import urllib.request, webbrowser
from http.server import HTTPServer, BaseHTTPRequestHandler
from socketserver import ThreadingMixIn, TCPServer
from urllib.parse import urlencode, urlparse, parse_qs

FROZEN = getattr(sys, "frozen", False)
ROOT = sys._MEIPASS if FROZEN else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, "app") if FROZEN else os.path.join(ROOT, "Sonivo Lyrics.app", "Contents", "Resources")
DATA = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "Sonivo")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
BROWSERS = ("chrome", "msedge", "firefox", "brave", "opera", "vivaldi")


def load_core():
    """Run the platform-independent part of server.py (everything before it starts the Mac app)."""
    path = os.path.join(RES, "server.py")
    with open(path, encoding="utf-8") as f:
        source = f.read()
    mac_data = 'os.path.expanduser("~/Library/Application Support/Sonivo")'
    if "SHOW = []\nprint" not in source or mac_data not in source:
        raise RuntimeError("server.py changed; update load_core() in sonivo_win.py")
    source = source.split("SHOW = []\nprint")[0].replace(mac_data, repr(DATA))
    g = {"__file__": path, "__name__": "sonivo_core"}
    exec(compile(source, path, "exec"), g)
    return g


def prepare_pages():
    """Copy the pages, swapping Mac wording and fonts for Windows ones."""
    out = os.path.join(DATA, "pages")
    os.makedirs(out, exist_ok=True)
    swaps = [("\u2303\u2325", "Ctrl+Alt+"), ('"Avenir Next Condensed"', '"Bahnschrift"'),
             ('"Avenir Next"', '"Segoe UI"'), ("Futura", "Century Gothic"), ('"Marker Felt"', '"Comic Sans MS"'),
             ("Chalkduster", "Segoe Print")]
    for name in ("index.html", "home.html", "setup.html"):
        with open(os.path.join(RES, name), encoding="utf-8") as f:
            text = f.read()
        for old, new in swaps:
            text = text.replace(old, new)
        if name == "home.html":
            # the permissions screen is only for macOS
            text = text.replace("<button onclick=\"location.href='/setup'\">Setup and permissions</button>", "")
        with open(os.path.join(out, name), "w", encoding="utf-8") as f:
            f.write(text)
    return out


# ---- reading and controlling the player (Windows 10 1809 or newer) ----

def manager_class():
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager
    return GlobalSystemMediaTransportControlsSessionManager


def tidy(title, artist, app):
    if any(b in app.lower() for b in BROWSERS) and " - " in title:
        artist, title = title.split(" - ", 1)
    title = re.split(r" [(\[|]", title)[0].strip()
    artist = artist.split(" \u2014 ")[0].replace(" - Topic", "").replace("VEVO", "").strip()
    return title, artist


async def read_session(s):
    status = int(s.get_playback_info().playback_status)  # 4 playing, 5 paused
    if status not in (4, 5):
        return None
    props = await s.try_get_media_properties_async()
    if not props or not props.title:
        return None
    app = s.source_app_user_model_id
    line = s.get_timeline_properties()
    pos = line.position.total_seconds()
    updated = line.last_updated_time
    # the position is only as fresh as the app's last report
    if status == 4 and updated.year > 2000:
        pos += max(0.0, (datetime.datetime.now(datetime.timezone.utc) - updated).total_seconds())
    title, artist = tidy(props.title, props.artist or "", app)
    return {"title": title, "artist": artist, "pos": pos, "playing": status == 4, "app": app,
            "stamp": time.time(), "dur": (line.end_time - line.start_time).total_seconds()}


async def read_all():
    mgr = await manager_class().request_async()
    current = mgr.get_current_session()
    current_id = current.source_app_user_model_id if current else None
    found = []
    for s in mgr.get_sessions():
        try:
            d = await read_session(s)
        except OSError:
            continue
        if d:
            found.append(d)
    found.sort(key=lambda d: (not d["playing"], d["app"] != current_id))
    return found[0] if found else {}


def read_now():
    try:
        return asyncio.run(read_all())
    except Exception as e:
        traceback.print_exc()
        return {"error": "Sonivo cannot read the Windows media controls: %s" % e}


def media_key(cmd):
    import ctypes
    code = {"play": 0xB3, "next": 0xB0, "prev": 0xB1}[cmd]
    ctypes.windll.user32.keybd_event(code, 0, 0, 0)
    ctypes.windll.user32.keybd_event(code, 0, 2, 0)
    return ""


async def send_control(app, cmd, val):
    mgr = await manager_class().request_async()
    for s in mgr.get_sessions():
        if s.source_app_user_model_id != app:
            continue
        if cmd == "play":
            return await s.try_toggle_play_pause_async()
        if cmd == "next":
            return await s.try_skip_next_async()
        if cmd == "prev":
            return await s.try_skip_previous_async()
        if cmd == "seek":
            return await s.try_change_playback_position_async(int(val * 10_000_000))
        info = s.get_playback_info()
        if cmd == "shuffle":
            return await s.try_change_shuffle_active_async(not info.is_shuffle_active)
        if cmd == "repeat":
            from winrt.windows.media import MediaPlaybackAutoRepeatMode as Mode
            off = info.auto_repeat_mode in (None, Mode.NONE)
            return await s.try_change_auto_repeat_mode_async(Mode.LIST if off else Mode.NONE)
    return False


def make_control(core):
    def control(cmd, val=0):
        app = core["read_now"]().get("app")
        if app and asyncio.run(send_control(app, cmd, val)):
            return ""
        if cmd in ("play", "next", "prev"):
            return media_key(cmd)
        return "This player does not allow that control."
    return control


# ---- other things the Mac code does differently ----

def get(url, q):
    try:
        req = urllib.request.Request(url + "?" + urlencode(q), headers={"User-Agent": "Mozilla/5.0 Sonivo"})
        with urllib.request.urlopen(req, timeout=8) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


def lrc_name(title, artist):
    name = (artist + " - " + title) if artist else title
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", name).lstrip(". ")[:80].rstrip(". ") + ".lrc"


def probe():
    d = read_now()
    if d.get("error"):
        return d["error"]
    return "Reading: %s (%s)" % (d["title"], d["app"]) if d.get("title") else "No player is reporting a song."


def set_login(on):
    import winreg
    command = '"%s" --background' % sys.executable
    if not FROZEN:
        command = '"%s" "%s" --background' % (sys.executable, os.path.abspath(__file__))
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if on:
            winreg.SetValueEx(key, "Sonivo Lyrics", 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(key, "Sonivo Lyrics")
            except FileNotFoundError:
                pass


def make_handler(core):
    class Handler(core["H"]):
        def post(self):
            if self.path not in ("/folder", "/open", "/login", "/prefs", "/reset"):
                return super().post()
            if self.headers.get("X-Sonivo") != "1":
                return self.reply(403)
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 <= length <= 1000:
                return self.reply(413)
            data = self.rfile.read(length)
            if self.path == "/folder":
                os.startfile(DATA)
                core["CFG"]["rev"] += 1
            elif self.path == "/open":
                url = {"site": "https://sonivos.netlify.app/", "player": "https://sonivos.netlify.app/music",
                       "me": "https://g.dev/knowhow", "git": "https://github.com/KnowhowOrg"}.get(data.decode("utf-8"))
                if url:
                    webbrowser.open(url)
            elif self.path == "/login":
                set_login(data == b"1")
                core["CFG"]["login"] = data == b"1"
                core["save"]()
            self.reply(200)
    return Handler


def setup_core():
    core = load_core()
    core.update(read_now=read_now, media_key=media_key, get=get, lrc_name=lrc_name, probe=probe,
                control=make_control(core), HERE=prepare_pages(), SHOW=[])
    core["CFG"]["setup"] = True
    # on Windows, address reuse would let two copies share the port
    core["Server"].allow_reuse_address = sys.platform != "win32"
    return core


def start_server(core):
    server = core["Server"](("127.0.0.1", core["PORT"]), make_handler(core))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def hotkeys(actions):
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    for i, (vk, _) in enumerate(actions):
        if not user32.RegisterHotKey(None, i, 0x0001 | 0x0002 | 0x4000, vk):  # Alt, Ctrl, no repeat
            print("Shortcut already used by another app:", hex(vk))
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == 0x0312:
            actions[msg.wParam][1]()


def run_app(core):
    from PySide6.QtCore import Qt, QTimer, QUrl
    from PySide6.QtGui import QIcon, QAction
    from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QMenu
    from PySide6.QtWebEngineWidgets import QWebEngineView

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    icon = QIcon(os.path.join(ROOT, "sonivo.ico") if FROZEN else os.path.join(RES, "icon.icns"))
    app.setWindowIcon(icon)
    base = "http://127.0.0.1:%d" % core["PORT"]

    overlay = QWebEngineView()
    overlay.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                           | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
    overlay.setAttribute(Qt.WA_TranslucentBackground)
    overlay.setAttribute(Qt.WA_ShowWithoutActivating)
    overlay.page().setBackgroundColor(Qt.transparent)
    # one pixel short, so Windows does not treat it as a full-screen app and hide the taskbar
    overlay.setGeometry(app.primaryScreen().geometry().adjusted(0, 0, 0, -1))
    overlay.load(QUrl(base))
    overlay.show()

    home = QWebEngineView()
    home.setWindowTitle("Sonivo Lyrics")
    home.resize(1100, 720)
    home.load(QUrl(base + "/home"))

    def open_home():
        home.showNormal()
        home.raise_()
        home.activateWindow()

    def toggle():
        core["CFG"]["show"] = not core["CFG"]["show"]
        core["save"]()
        core["wake"]()

    def command(cmd):
        def work():
            try:
                core["control"](cmd)
            except Exception:
                traceback.print_exc()
            core["CACHE"][0] = 0
            core["wake"]()
        threading.Thread(target=work, daemon=True).start()

    def next_style():
        styles = core["STYLES"]
        core["CFG"]["style"] = styles[(styles.index(core["CFG"]["style"]) + 1) % len(styles)]
        core["save"]()
        core["wake"]()

    tray = QSystemTrayIcon(icon)
    menu = QMenu()
    for name, fn in (("Open Sonivo Lyrics", open_home), ("Play or pause (Ctrl+Alt+Space)", lambda: command("play")),
                     ("Next (Ctrl+Alt+Right)", lambda: command("next")), ("Previous (Ctrl+Alt+Left)", lambda: command("prev")),
                     ("Show or hide lyrics (Ctrl+Alt+L)", toggle), ("Change animation", next_style), ("Quit Sonivo Lyrics", app.quit)):
        action = QAction(name, menu)
        action.triggered.connect(lambda _=False, f=fn: f())
        menu.addAction(action)
    tray.setContextMenu(menu)
    tray.setToolTip("Sonivo Lyrics")
    tray.activated.connect(lambda reason: open_home() if reason == QSystemTrayIcon.Trigger else None)
    tray.show()

    threading.Thread(target=hotkeys, args=([(0x4C, toggle), (0x20, lambda: command("play")),
                     (0x25, lambda: command("prev")), (0x27, lambda: command("next"))],), daemon=True).start()

    def tick():
        if core["SHOW"]:
            del core["SHOW"][:]
            open_home()
    timer = QTimer()
    timer.timeout.connect(tick)
    timer.start(500)
    if "--background" not in sys.argv:
        open_home()
    return app.exec()


def selftest(core):
    """Used by the build: checks that the packaged program has everything it needs."""
    from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: F401
    from winrt.windows.media import MediaPlaybackAutoRepeatMode  # noqa: F401
    asyncio.run(read_all())  # raises if the WinRT packages are incomplete
    server = start_server(core)
    for path in ("/", "/home", "/now"):
        with urllib.request.urlopen("http://127.0.0.1:%d%s" % (core["PORT"], path), timeout=10) as r:
            assert r.status == 200, path
    server.shutdown()
    print("Windows self-test passed")


def main():
    os.makedirs(DATA, exist_ok=True)
    if sys.stdout is None:  # no console in the packaged program
        sys.stdout = sys.stderr = open(os.path.join(DATA, "sonivo.log"), "w", encoding="utf-8", buffering=1)
    try:
        core = setup_core()
        if "--selftest" in sys.argv:
            selftest(core)
            return 0
        try:
            start_server(core)
        except OSError:
            # already running: ask that copy to open its window
            req = urllib.request.Request("http://127.0.0.1:%d/show" % core["PORT"], data=b"", headers={"X-Sonivo": "1"})
            urllib.request.urlopen(req, timeout=3)
            return 0
        return run_app(core)
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
