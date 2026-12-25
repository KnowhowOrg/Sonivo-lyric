import os, tempfile, threading, http.client
os.environ["HOME"] = tempfile.mkdtemp()
path = os.path.join(os.path.dirname(__file__), "..", "Sonivo Lyrics.app", "Contents", "Resources", "server.py")
g = {"__file__": os.path.abspath(path)}
exec(open(path, encoding="utf-8").read().split("SHOW = []\nprint")[0], g)
g.update(get=lambda u, q: None, read_now=lambda: {}, SHOW=[])
server = g["Server"](("127.0.0.1", g["PORT"]), g["H"])
threading.Thread(target=server.serve_forever, daemon=True).start()

def req(method, url, body=None, headers={}):
    c = http.client.HTTPConnection("127.0.0.1", g["PORT"], timeout=5)
    c.request(method, url, body, {"X-Sonivo": "1", **headers})
    return c.getresponse().status

assert req("GET", "/now") == 200
assert req("GET", "/home") == 200
assert req("GET", "/now", headers={"Host": "evil.test"}) == 403
assert req("POST", "/lrc?title=T&artist=A", "junk") == 400
assert req("POST", "/lrc?title=T&artist=A", "[00:01.00]x") == 200
assert g["mine"]("T", "A") and g["mine"]("Other", "A") is None
open(os.path.join(g["DATA"], "a: b.lrc"), "w").write("[00:01.00]x")
assert req("POST", "/lrc?file=a%3A+b", "[00:02.00]y") == 202
assert sorted(f for f in os.listdir(g["DATA"]) if f.endswith(".lrc")) == ["A - T.lrc", "a: b.lrc"]
assert req("GET", "/file?name=..%2Fsettings.json") == 404
assert req("POST", "/control", "{bad") == 400
print("All server tests passed")
