# -*- coding: utf-8 -*-
import os, io, re, sys, time, base64, json, math, hashlib, threading, subprocess
from http.server import HTTPServer, BaseHTTPRequestHandler
from socketserver import ThreadingMixIn, TCPServer
from urllib.parse import urlencode, urlparse, parse_qs
PORT = 8767
class Server(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    def server_bind(self):
        # skip the hostname lookup, which can stall startup on some Macs
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]
HERE = os.path.dirname(os.path.abspath(__file__))

JS = ("(function(){var q=function(s){return document.querySelector(s)};"
  "var md=navigator.mediaSession&&navigator.mediaSession.metadata;"
  "var all=[].slice.call(document.querySelectorAll('video,audio'));"
  "var m=all.filter(function(x){return !x.paused})[0]||all[0];var pos,play;"
  "if(location.host=='open.spotify.com'){var p=q('[data-testid=playback-position]');if(!p)return '';"
  "pos=p.textContent.split(':').reduce(function(a,b){return a*60+Number(b)},0);"
  "play=navigator.mediaSession.playbackState=='playing'}"
  "else{if(!m||!m.currentTime)return '';pos=m.currentTime;play=!m.paused}"
  "var t=md?md.title:document.title,a=md?md.artist:'';"
  "if(location.host=='www.youtube.com'&&t.indexOf(' - ')>0){var i=t.indexOf(' - ');a=t.slice(0,i);t=t.slice(i+3)}"
  "t=t.split(' (')[0].split(' [')[0].split(' |')[0];a=a.replace(' - Topic','').replace('VEVO','');"
  "return [t,a,pos,play?'playing':'paused',location.host=='open.spotify.com'?(q('[data-testid=playback-duration]')||{textContent:'0'}).textContent.split(':').reduce(function(a,b){return a*60+Number(b)},0):(m.duration||0)].join(String.fromCharCode(10))})()")

SITES = ("youtube.com", "open.spotify.com", "soundcloud.com", "music.apple.com", "bandcamp.com", "deezer.com", "tidal.com", "jiosaavn.com")

def script(app):
    if app in ("Spotify", "Music"):
        return ('tell application "%s"\nif player state is stopped then return ""\n'
                'return (name of current track) & linefeed & (artist of current track) & linefeed & '
                '(player position as text) & linefeed & (player state as text) & linefeed & ((duration of current track) as text)\nend tell') % app
    run = 'do JavaScript "%s" in t' if app == "Safari" else 'execute t javascript "%s"'
    test = " or ".join('u contains "%s"' % x for x in SITES)
    return ('tell application "%s"\nset keep to ""\nrepeat with w in windows\nrepeat with t in tabs of w\n'
            'set u to ""\ntry\nset u to (URL of t) as text\nend try\nif %s then\nset r to %s\n'
            'if r ends with "playing" then return r\nif r is not "" then set keep to r\n'
            'end if\nend repeat\nend repeat\nreturn keep\nend tell') % (app, test, run % JS)

LOCK = threading.Lock()
CACHE = [0, {}]

LAST = [None]
CAL = {}
WAKE = threading.Event()

def calibrate(d):
    # whole-second clocks: each reading narrows the range the true position can be in
    if not d["playing"]:
        CAL.clear()
        return
    lo, hi = d["pos"] - d["stamp"], d["pos"] + 1 - d["stamp"]
    if CAL.get("song") == d["title"] and max(lo, CAL["lo"]) < min(hi, CAL["hi"]):
        lo, hi = max(lo, CAL["lo"]), min(hi, CAL["hi"])
    CAL.update(song=d["title"], lo=lo, hi=hi)
    d["pos"] = d["stamp"] + (lo + hi) / 2

def wake():
    WAKE.set()
    WAKE.clear()

def media_key(cmd):
    import Quartz
    from AppKit import NSEvent
    if not getattr(Quartz, "CGPreflightPostEventAccess", lambda: True)():
        return "Allow Sonivo under Privacy & Security > Accessibility to control this player."
    code = {"play": 16, "next": 17, "prev": 18}[cmd]
    for s in (0xA, 0xB):
        e = NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(14, (0, 0), s << 8, 0, 0, None, 8, (code << 16) | (s << 8), -1)
        Quartz.CGEventPost(0, e.CGEvent())
    return ""

def control(cmd, val=0):
    app = read_now().get("app")
    if not app:
        if cmd in ("play", "next", "prev"):
            return media_key(cmd)
        return "That control needs a player Sonivo can read."
    if app in ("Spotify", "Music"):
        c = {"play": "playpause", "next": "next track", "prev": "previous track", "seek": "set player position to %f" % val,
             "shuffle": "set shuffling to not shuffling" if app == "Spotify" else "set shuffle enabled to not shuffle enabled",
             "repeat": "set repeating to not repeating" if app == "Spotify" else "if song repeat is off then\nset song repeat to all\nelse\nset song repeat to off\nend if"}[cmd]
        subprocess.check_call(["osascript", "-e", 'tell application "%s"\n%s\nend tell' % (app, c)])
        return ""
    act = {"play": "if(m.paused)m.play();else m.pause()", "seek": "m.currentTime=%f" % val,
           "next": "c('.ytp-next-button,[data-testid=control-button-skip-forward]')", "prev": "c('.ytp-prev-button,[data-testid=control-button-skip-back]')",
           "shuffle": "c('[data-testid=control-button-shuffle]')", "repeat": "if(location.host=='open.spotify.com')c('[data-testid=control-button-repeat]');else m.loop=!m.loop"}[cmd]
    if cmd == "play":
        act = "if(location.host=='open.spotify.com')c('[data-testid=control-button-playpause]');else{%s}" % act
    for need in (1, 0):
        js = ("(function(){var c=function(s){var e=document.querySelector(s);if(e)e.click()};var a=[].slice.call(document.querySelectorAll('video,audio'));"
              "var m=a.filter(function(x){return !x.paused})[0]||(%d?null:a.filter(function(x){return x.currentTime})[0]);if(!m)return '';%s;return 'ok'})()") % (need, act)
        run = 'do JavaScript "%s" in t' if app == "Safari" else 'execute t javascript "%s"'
        s = ('tell application "%s"\nrepeat with w in windows\nrepeat with t in tabs of w\ntry\nset u to (URL of t) as text\nif %s then\nif (%s) is "ok" then return "ok"\nend if\nend try\n'
             'end repeat\nend repeat\nend tell') % (app, " or ".join('u contains "%s"' % x for x in SITES), run % js)
        if subprocess.check_output(["osascript", "-e", s + '\nreturn "no"']).strip() != b"no":
            return ""
    return media_key(cmd) if cmd in ("play", "next", "prev") else "Nothing to control."

def now():
    with LOCK:
        d = CACHE[1]
        # poll browsers less often; the position is extrapolated in between
        if time.time() - CACHE[0] > (2 if d.get("playing") else 4 if d.get("title") else 10):
            CACHE[1] = d = read_now()
            CACHE[0] = time.time()
        d = dict(d)
        if d.get("playing"):
            d["pos"] += time.time() - d["stamp"]
        return d

def read_now():
    paused, error = {}, None
    for app in ("Spotify", "Music", "Google Chrome", "Brave Browser", "Microsoft Edge", "Arc", "Vivaldi", "Opera", "Chromium", "Safari"):
        if subprocess.call(["pgrep", "-x", app], stdout=open(os.devnull, "w")):
            continue
        p = subprocess.Popen(["osascript", "-e", script(app)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        start = time.time()
        out, err = p.communicate()
        stamp = (start + time.time()) / 2
        if p.returncode:
            e = err.decode("utf-8", "replace")
            fix = ("allow it in System Settings > Privacy & Security > Automation" if "-1743" in e
                   else "turn on Allow JavaScript from Apple Events" if "JavaScript" in e
                   else "check Automation and Allow JavaScript from Apple Events")
            error = "Sonivo cannot read %s: %s." % (app, fix)
            continue
        v = out.decode("utf-8").strip().split("\n")
        if len(v) == 5:
            d = {"title": v[0], "artist": v[1], "pos": float(v[2].replace(",", ".")), "playing": v[3] == "playing", "app": app, "stamp": stamp,
                 "dur": float(v[4].replace(",", ".") or 0) / (1000 if app == "Spotify" else 1)}
            if app not in ("Spotify", "Music") and d["pos"] == int(d["pos"]):
                calibrate(d)
            if d["playing"]:
                LAST[0] = app
                return d
            if not paused or app == LAST[0]:
                paused = d
    return paused or ({"error": error} if error else {})

def get(url, q):
    try:
        out = subprocess.check_output(["curl", "-sfL", "-m", "8", "-A", "Mozilla/5.0 Sonivo", url + "?" + urlencode(q)])
        return json.loads(out.decode("utf-8"))
    except Exception:
        return None

DATA = os.path.expanduser("~/Library/Application Support/Sonivo")
os.makedirs(os.path.join(DATA, "cache"), exist_ok=True)
SETTINGS = os.path.join(DATA, "settings.json")
STYLES = ["pop", "flip", "zoom", "wave", "slide", "bounce", "blur", "spin"]
CFG = {"style": "pop", "size": 1.0, "place": "bottom", "emoji": True, "offset": 0.0, "show": True, "rev": 0, "mood": "party", "login": False, "tr": False, "offsets": {}, "history": [], "setup": False, "font": "", "warn": ""}
flag = lambda v: isinstance(v, bool)
num = lambda v: type(v) in (int, float) and math.isfinite(v)
VALID = {"style": STYLES.__contains__, "place": ("top", "middle", "bottom").__contains__,
         "mood": ("party", "chill", "love", "auto", "sonivo", "neon", "sunset", "mono").__contains__,
         "size": lambda v: num(v) and 0.5 <= v <= 1.8, "rev": num, "font": lambda v: isinstance(v, str) and len(v) < 40,
         "show": flag, "emoji": flag, "tr": flag, "setup": flag}
SLOCK = threading.RLock()

def write(path, data):
    tmp = "%s.%d.tmp" % (path, threading.get_ident())
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)

def save():
    with SLOCK:
        write(SETTINGS, json.dumps(CFG).encode("utf-8"))

def update(new):
    CFG.update({k: v for k, v in new.items() if k in VALID and VALID[k](v)})

if os.path.exists(SETTINGS):
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            old = json.load(f)
        update(old)
        CFG.update({k: old[k] for k in ("offsets", "history", "login") if isinstance(old.get(k), type(CFG[k]))})
    except Exception:
        os.replace(SETTINGS, SETTINGS + ".broken-%d" % time.time())
        CFG["warn"] = "Your settings file was damaged, so defaults are in use. A copy is in the lyrics folder."
SONG = {}

def clean(t):
    return "".join(c for c in t.lower() if c.isalnum())

def lrc_name(title, artist):
    name = (artist + " - " + title) if artist else title
    return re.sub(r"[/\\:\x00]", " ", name).lstrip(". ")[:80] + ".lrc"

def mine(title, artist):
    files = {clean(f[:-4]): f for f in sorted(os.listdir(DATA)) if f.lower().endswith(".lrc")}
    for want in (clean(artist + title), clean(title + artist), clean(title)):
        if want and want in files:
            with io.open(os.path.join(DATA, files[want]), encoding="utf-8-sig", errors="replace") as f:
                return f.read()

def cached(key, fetch):
    path = os.path.join(DATA, "cache", hashlib.sha1(key.encode("utf-8")).hexdigest() + ".json")
    old = None
    try:
        with open(path, encoding="utf-8") as f:
            c = json.load(f)
        old = c["v"]
        if time.time() - c["t"] < 86400 * (7 if old else 1):
            return old
    except Exception:
        pass
    value = fetch()
    if value is None:
        return old
    write(path, json.dumps({"t": time.time(), "v": value}).encode("utf-8"))
    return value

def artwork(q):
    r = get("https://itunes.apple.com/search", {"term": q, "entity": "song", "limit": 1})
    if r is None:
        return None
    r = r.get("results")
    return {"u": r[0].get("artworkUrl100", "").replace("100x100", "600x600")} if r else {}

def probe():
    out = []
    for app in ("Spotify", "Music", "Google Chrome", "Brave Browser", "Microsoft Edge", "Arc", "Vivaldi", "Opera", "Chromium", "Safari"):
        if subprocess.call(["pgrep", "-x", app], stdout=subprocess.DEVNULL):
            continue
        p = subprocess.run(["osascript", "-e", script(app)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        e = p.stderr.decode("utf-8", "replace")
        out.append(app + ": " + ("OK" if not p.returncode else "blocked under Automation" if "-1743" in e
                   else "turn on Allow JavaScript from Apple Events" if "JavaScript" in e else e.strip()[:120]))
    try:
        import Quartz
        out.append("Accessibility (shortcuts, media keys): " + ("OK" if Quartz.CGPreflightPostEventAccess() else "not allowed"))
    except Exception:
        out.append("Accessibility: could not check")
    return "\n".join(out)

def netease(title, artist):
    r = get("https://music.163.com/api/search/get", {"s": title + " " + artist, "type": 1, "limit": 8})
    if r is None:
        return None
    base = lambda t: clean(re.split(r" [(\[]", t)[0])
    want = {clean(p) for p in [artist] + re.split(r",|&|;| feat\.? | ft\.? | x ", artist, flags=re.I)} - {""}
    for x in (r.get("result") or {}).get("songs") or []:
        if base(x.get("name", "")) == base(title) and want & {clean(a.get("name", "")) for a in x.get("artists", [])}:
            l = get("https://music.163.com/api/song/lyric", {"id": x["id"], "lv": 1, "tv": -1})
            if l is None:
                return None
            return [(l.get("lrc") or {}).get("lyric") or "", (l.get("tlyric") or {}).get("lyric") or ""]
    return []

def lrclib(title, artist):
    r = get("https://lrclib.net/api/search", {"track_name": title, "artist_name": artist})
    if not isinstance(r, list):
        return None
    out = {k: next((x[k] for x in r if x.get(k)), "") for k in ("syncedLyrics", "plainLyrics")}
    return out if any(out.values()) else {}

def lyrics(title, artist):
    key = clean(artist) + "|" + clean(title)
    res = {"lrc": mine(title, artist) or "", "plain": "", "tr": "", "from": "your file", "error": False}
    if not res["lrc"]:
        r = cached("lrclib|" + key, lambda: lrclib(title, artist))
        res.update(lrc=(r or {}).get("syncedLyrics", ""), plain=(r or {}).get("plainLyrics", ""), error=r is None)
        res["from"] = "LRCLIB"
    if not res["lrc"] or CFG["tr"]:
        n = cached("netease|" + key, lambda: netease(title, artist))
        if n:
            if not res["lrc"] and "[0" in n[0]:
                res["lrc"], res["from"] = n[0], "NetEase"
            res["tr"] = n[1] if CFG["tr"] else ""
        res["error"] = res["error"] or (n is None and not res["lrc"])
    res["error"] = res["error"] and not res["lrc"]
    return res

def store(title, artist, data):
    if not re.search(rb"\[\d+:[0-5]?\d(\.\d+)?\]", data) or len(data) > 1000000:
        return False
    # editing a saved file must overwrite it, not make a second copy
    name = title + ".lrc"
    if artist or name not in os.listdir(DATA):
        name = lrc_name(title, artist)
    write(os.path.join(DATA, name), data)
    CFG["rev"] += 1
    save()
    return True

def state():
    d = now()
    if d.get("title"):
        SONG.update(d)
        d["offset"] = CFG["offsets"].get(d["title"] + " | " + d["artist"], 0)
        item = [d["title"], d["artist"]]
        with SLOCK:
            if CFG["history"][:1] != [item]:
                CFG["history"] = [item] + [x for x in CFG["history"] if x != item][:19]
                save()
    d["cfg"] = CFG
    return d

class H(BaseHTTPRequestHandler):
    def events(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        last, sent = None, 0
        try:
            while True:
                d = state()
                sig = json.dumps([d.get(k) for k in ("title", "artist", "playing", "app", "stamp", "error", "offset", "cfg")])
                if sig != last or time.time() - sent > 15:
                    self.wfile.write(("data: %s\n\n" % json.dumps(d)).encode("utf-8"))
                    self.wfile.flush()
                    last, sent = sig, time.time()
                WAKE.wait(1)
        except OSError:
            pass
    def parse_request(self):
        if not BaseHTTPRequestHandler.parse_request(self):
            return False
        # blocks DNS rebinding
        if self.headers.get("Host") not in ("127.0.0.1:%d" % PORT, "localhost:%d" % PORT):
            self.send_error(403)
            return False
        return True
    def reply(self, code, text=""):
        self.send_response(code)
        self.end_headers()
        self.wfile.write(text.encode("utf-8"))
    def do_GET(self):
        if self.path == "/events":
            return self.events()
        if self.path == "/library":
            return self.reply(200, json.dumps(sorted((f for f in os.listdir(DATA) if f.lower().endswith(".lrc")), key=str.lower)))
        if self.path.startswith("/file?"):
            name = parse_qs(urlparse(self.path).query).get("name", [""])[0]
            if name not in os.listdir(DATA) or not name.lower().endswith(".lrc"):
                return self.reply(404)
            with io.open(os.path.join(DATA, name), encoding="utf-8-sig", errors="replace") as f:
                return self.reply(200, f.read())
        if self.path == "/check":
            return self.reply(200, probe())
        if self.path == "/now":
            body, kind = json.dumps(state()).encode("utf-8"), "application/json"
        elif self.path.startswith("/lyrics?"):
            q = parse_qs(urlparse(self.path).query)
            body, kind = json.dumps(lyrics(q.get("title", [""])[0], q.get("artist", [""])[0])).encode("utf-8"), "application/json"
        elif self.path.startswith("/search?") or self.path.startswith("/art?"):
            q = parse_qs(urlparse(self.path).query).get("q", [""])[0]
            if self.path[1] == "s":
                r = get("https://lrclib.net/api/search", {"q": q})
                out = [[x.get("id"), x.get("trackName"), x.get("artistName"), bool(x.get("syncedLyrics"))] for x in (r if isinstance(r, list) else [])[:25]]
            else:
                out = (cached("art|" + q, lambda: artwork(q)) or {}).get("u", "")
            body, kind = json.dumps(out).encode("utf-8"), "application/json"
        elif self.path in ("/home", "/setup"):
            page = "home.html" if self.path == "/home" and CFG["setup"] else "setup.html"
            body, kind = open(os.path.join(HERE, page), "rb").read(), "text/html; charset=utf-8"
        else:
            body, kind = open(os.path.join(HERE, "index.html"), "rb").read(), "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.end_headers()
        self.wfile.write(body)
    def do_POST(self):
        try:
            self.post()
        except (ValueError, KeyError, TypeError, AttributeError):
            self.reply(400, "That request was not understood.")
        except Exception as e:
            print(e)
            self.reply(500, "That did not work. Check the permissions in Setup.")
        finally:
            wake()
    def post(self):
        if self.headers.get("X-Sonivo") != "1":
            self.send_response(403)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 <= length <= 8000000:
            return self.reply(413)
        data = self.rfile.read(length)
        url = urlparse(self.path)
        if self.path == "/set":
            try:
                update(json.loads(data.decode("utf-8")))
            except (ValueError, AttributeError):
                return self.reply(400)
            save()
        elif self.path == "/offset" and SONG.get("title"):
            try:
                v = float(data)
            except ValueError:
                return self.reply(400)
            if not num(v):
                return self.reply(400)
            CFG["offsets"][SONG["title"] + " | " + SONG["artist"]] = max(-5, min(5, v))
            save()
        elif url.path == "/lrc":
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            title, artist, stem = q.get("title", ""), q.get("artist", ""), q.get("file", "")
            if stem:
                if not store(stem, "", data):
                    return self.reply(400, "No valid timestamps, so nothing was saved.")
                d = now()
                t, a = d.get("title", ""), d.get("artist", "")
                if t and clean(stem) in (clean(a + t), clean(t + a), clean(t)):
                    return self.reply(200, "Saved. It matches the current song.")
                return self.reply(202, "Saved as " + stem + ". It does not match the current song.")
            if not title:
                d = now()
                title, artist = d.get("title", ""), d.get("artist", "")
            if not title:
                return self.reply(409, "No song is playing, so nothing was saved.")
            if not store(title, artist, data):
                return self.reply(400, "No valid timestamps, so nothing was saved.")
            return self.reply(200, "Saved for " + title + (", " + artist if artist else ""))
        elif self.path == "/pick":
            p = json.loads(data.decode("utf-8"))
            x = get("https://lrclib.net/api/get/%d" % int(p["id"]), {})
            if not x or not store(p["title"], p["artist"], (x.get("syncedLyrics") or "").encode("utf-8")):
                return self.reply(502, "That match has no timed lyrics or could not be loaded.")
        elif self.path == "/delete":
            name = data.decode("utf-8")
            if name not in os.listdir(DATA) or not name.lower().endswith(".lrc"):
                return self.reply(404, "That file is no longer there.")
            os.makedirs(os.path.join(DATA, "trash"), exist_ok=True)
            os.replace(os.path.join(DATA, name), os.path.join(DATA, "trash", "%d %s" % (time.time(), name)))
            CFG["rev"] += 1
            save()
            return self.reply(200, "Moved to the trash folder inside your lyrics folder.")
        elif self.path == "/clearcache":
            for f in os.listdir(os.path.join(DATA, "cache")):
                os.remove(os.path.join(DATA, "cache", f))
            CFG["rev"] += 1
            save()
            return self.reply(200, "Downloaded lyrics cleared.")
        elif self.path == "/forget":
            CFG["history"] = []
            save()
            return self.reply(200, "History cleared.")
        elif self.path == "/folder":
            subprocess.call(["open", DATA])
            CFG["rev"] += 1
        elif self.path == "/control":
            c = json.loads(data.decode("utf-8"))
            if c.get("cmd") not in ("play", "next", "prev", "seek", "shuffle", "repeat"):
                return self.reply(400)
            problem = control(c["cmd"], float(c.get("val") or 0))
            CACHE[0] = 0
            if problem:
                return self.reply(409, problem)
        elif self.path == "/reset":
            subprocess.check_call(["tccutil", "reset", "AppleEvents", "local.sonivolyrics"])
        elif self.path == "/card":
            png = base64.b64decode(data)
            if not png.startswith(b"\x89PNG"):
                return self.reply(400)
            write(os.path.expanduser("~/Desktop/Sonivo-card-%d.png" % time.time()), png)
        elif self.path == "/show":
            SHOW.append(1)
        elif self.path == "/prefs":
            subprocess.call(["open", "x-apple.systempreferences:com.apple.preference.security?Privacy_" + ("Accessibility" if data == b"keys" else "Automation")])
        elif self.path == "/open":
            url = {"site": "https://sonivos.netlify.app/", "player": "https://sonivos.netlify.app/music",
                   "me": "https://g.dev/knowhow", "git": "https://github.com/KnowhowOrg"}.get(data.decode("utf-8"))
            if url:
                subprocess.call(["open", url])
        elif self.path == "/login":
            agent = os.path.expanduser("~/Library/LaunchAgents/local.sonivo.plist")
            CFG["login"] = data == b"1"
            if CFG["login"]:
                if not os.path.isdir(os.path.dirname(agent)):
                    os.makedirs(os.path.dirname(agent))
                open(agent, "w").write(('<?xml version="1.0"?><plist version="1.0"><dict><key>Label</key><string>local.sonivo</string>'
                    '<key>ProgramArguments</key><array><string>/usr/bin/open</string><string>%s</string></array>'
                    '<key>RunAtLoad</key><true/></dict></plist>') % os.path.dirname(os.path.dirname(HERE)).replace('&', '&amp;'))
            elif os.path.exists(agent):
                os.remove(agent)
            save()
        self.send_response(200)
        self.end_headers()
    def log_message(self, *a):
        pass

SHOW = []
print("1 starting server")
try:
    srv = Server(("127.0.0.1", PORT), H)
except Exception:
    subprocess.call(["curl", "-s", "-m", "3", "-H", "X-Sonivo: 1", "-d", "", "http://127.0.0.1:%d/show" % PORT])
    raise SystemExit
t = threading.Thread(target=srv.serve_forever); t.daemon = True; t.start()
print("2 server ready, loading macOS frameworks")
import objc
from AppKit import (NSEvent, NSApplication, NSWindow, NSScreen, NSColor, NSStatusBar, NSMenu, NSMenuItem)
from Foundation import NSTimer, NSObject, NSURL, NSURLRequest
objc.loadBundle("WebKit", globals(), bundle_path="/System/Library/Frameworks/WebKit.framework")

app = NSApplication.sharedApplication()
app.setActivationPolicy_(1)
app.finishLaunching()
frame = NSScreen.mainScreen().frame()
win = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(frame, 0, 2, False)
win.setOpaque_(False)
win.setBackgroundColor_(NSColor.clearColor())
win.setHasShadow_(False)
win.setIgnoresMouseEvents_(True)
win.setLevel_(25)
win.setCollectionBehavior_(1 | 16 | 256)
conf = objc.lookUpClass("WKWebViewConfiguration").alloc().init()
web = objc.lookUpClass("WKWebView").alloc().initWithFrame_configuration_(frame, conf)
try:
    web.setValue_forKey_(False, "drawsBackground")
except Exception:
    web._setDrawsTransparentBackground_(True)
web.loadRequest_(NSURLRequest.requestWithURL_(NSURL.URLWithString_("http://127.0.0.1:%d" % PORT)))
win.setContentView_(web)
win.orderFrontRegardless()

home = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(((90, 40), (1100, 720)), 15, 2, False)
home.setTitle_(u"Sonivo Lyrics")
home.setReleasedWhenClosed_(False)
page = objc.lookUpClass("WKWebView").alloc().initWithFrame_configuration_(((0, 0), (1100, 720)), objc.lookUpClass("WKWebViewConfiguration").alloc().init())
page.loadRequest_(NSURLRequest.requestWithURL_(NSURL.URLWithString_("http://127.0.0.1:%d/home" % PORT)))
home.setContentView_(page)

def openHome():
    app.activateIgnoringOtherApps_(True)
    home.makeKeyAndOrderFront_(None)

def toggle():
    CFG["show"] = not CFG["show"]
    save()

def command(cmd):
    def run():
        try:
            control(cmd)
        except Exception as e:
            print(e)
        CACHE[0] = 0
        wake()
    threading.Thread(target=run, daemon=True).start()

def key(e):
    if e.modifierFlags() & (1 << 18) and e.modifierFlags() & (1 << 19):
        if e.keyCode() == 37:
            toggle()
            wake()
        elif e.keyCode() in (49, 123, 124):
            command({49: "play", 123: "prev", 124: "next"}[e.keyCode()])

NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(1 << 10, key)
def local_key(e):
    key(e)
    return e
NSEvent.addLocalMonitorForEventsMatchingMask_handler_(1 << 10, local_key)
main = NSMenu.alloc().init()
holder = NSMenuItem.alloc().init()
edit = NSMenu.alloc().initWithTitle_("Edit")
for n, a, k in (("Undo", "undo:", "z"), ("Close Window", "performClose:", "w"), ("Quit", "terminate:", "q"), ("Cut", "cut:", "x"), ("Copy", "copy:", "c"), ("Paste", "paste:", "v"), ("Select All", "selectAll:", "a")):
    edit.addItemWithTitle_action_keyEquivalent_(n, a, k)
holder.setSubmenu_(edit)
main.addItem_(holder)
app.setMainMenu_(main)

class SonivoMenu(NSObject):
    def toggle_(self, sender):
        toggle()
    def home_(self, sender):
        openHome()
    def next_(self, sender):
        CFG["style"] = STYLES[(STYLES.index(CFG["style"]) + 1) % len(STYLES)]
        save()
    def applicationShouldHandleReopen_hasVisibleWindows_(self, a, flag):
        openHome()
        return False
    def play_(self, sender):
        command("play")
    def forward_(self, sender):
        command("next")
    def back_(self, sender):
        command("prev")
    def changed_(self, note):
        CACHE[0] = 0
        wake()
    def tick_(self, timer):
        if SHOW:
            del SHOW[:]
            openHome()
    def quit_(self, sender):
        app.terminate_(None)

target = SonivoMenu.alloc().init()
app.setDelegate_(target)
from Foundation import NSDistributedNotificationCenter
for n in ("com.spotify.client.PlaybackStateChanged", "com.apple.Music.playerInfo"):
    NSDistributedNotificationCenter.defaultCenter().addObserver_selector_name_object_(target, "changed:", n, None)
NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(0.5, target, "tick:", None, True)
item = NSStatusBar.systemStatusBar().statusItemWithLength_(-1)
item.button().setTitle_(u"\u266a Sonivo")
menu = NSMenu.alloc().init()
for name, action in (("Open Sonivo Lyrics", "home:"), (u"Play or pause (\u2303\u2325Space)", "play:"), (u"Next (\u2303\u2325\u2192)", "forward:"), (u"Previous (\u2303\u2325\u2190)", "back:"), (u"Show or hide lyrics (\u2303\u2325L)", "toggle:"), ("Change animation", "next:"), ("Quit Sonivo Lyrics", "quit:")):
    i = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(name, action, "")
    i.setTarget_(target)
    menu.addItem_(i)
item.setMenu_(menu)
openHome()
print("3 window open")
app.run()
