"""sitting_states.py: the bench's side of the sitting agreements, driven over HTTP with the stand-in model, a clock and a
ledger that are two small servers in this file, and a set this file makes and removes. Every state, the empty ones first:
the app with no clock and no ledger named, a set tied to nothing, both others down, then a sitting from each end.

    python3 tests/sitting_states.py
"""
import json, os, sys, time, subprocess, tempfile, shutil, threading, urllib.request, datetime as dt
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = tempfile.mkdtemp(prefix="sitting-states-", dir=os.path.expanduser("~/.cache") if os.path.isdir(os.path.expanduser("~/.cache")) else None)
SET = os.path.join(WORK, "lib", "FAKE Course", "FAKE set"); os.makedirs(os.path.join(SET, "materials"))
EXAM = (dt.date.today() + dt.timedelta(days=5)).isoformat()
open(os.path.join(SET, "manifest.md"), "w").write("# FAKE set\n\n- course: FAKE Course\n- mode: study\n- exam: %s\n- units: L1\n" % EXAM)
WORDS = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot"]
open(os.path.join(SET, "materials", "L1 bank.md"), "w").write("# L1 bank (FAKE)\n\n" + "\n".join(
    "**L1-%02d** · tier 2 · slide %d · short\n- Q: FAKE question %d: which code word stands for the letter %s?\n- A: %s\n- Source: \"the code word for %s is %s\" (FAKE)\n- Concept: code word %s\n" % (i, i, i, w[0].upper(), w, w[0].upper(), w, w) for i, w in enumerate(WORDS, 1)))
open(os.path.join(SET, "materials", "L1 — FAKE — Transcript.md"), "w").write("\n".join("[%d:00] the code word for %s is %s" % (i, w[0].upper(), w) for i, w in enumerate(WORDS)))
GOT = {"clock": [], "ledger": []}
UP = {"clock": True, "ledger": True}
SPAN = {"on": False}
def fake(role, port):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def answer(self, body):
            path = self.path.split("?")[0]
            GOT[role].append((self.command, path, body))
            if not UP[role]:
                self.send_response(503); self.end_headers(); return
            out = {"ok": True}
            if role == "clock":
                if path == "/api/sitting/open": SPAN["on"] = True
                if path in ("/api/sitting/close", "/api/sitting/pause"): SPAN["on"] = False
                if path == "/api/sitting": out = {"on": SPAN["on"], "paused": False, "since": SPAN.get("since"), "since_clock": "1.00 pm", "said": "FAKE 7 min", "spans": []}
            if role == "ledger":
                if path == "/api/pieces": out = {"pieces": [{"id": "px", "title": "FAKE other", "due": "2030-01-01"}, {"id": "p1", "title": "FAKE piece", "due": EXAM}]}
                if path == "/api/piece": out = {"id": "p1", "title": "FAKE piece", "due": EXAM, "days": 5, "status": "in progress", "status_word": "FAKE studying", "portion": {"said": "FAKE portion"}}
            b = json.dumps(out).encode(); self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        def do_GET(self): self.answer(None)
        def do_POST(self): self.answer(json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}"))
    s = ThreadingHTTPServer(("127.0.0.1", port), H); threading.Thread(target=s.serve_forever, daemon=True).start()
fake("clock", 8962); fake("ledger", 8963)
ok = []
def chk(name, cond, detail=""): ok.append(bool(cond)); print(("PASS " if cond else "FAIL ") + name + ((" | " + str(detail)[:300]) if (detail != "" and not cond) or "-v" in sys.argv else ""))
def start(port, joint):
    env = dict(os.environ); [env.pop(k, None) for k in ("KIT_CLOCK_URL", "KIT_LEDGER_URL", "KIT_PUBLIC_URL")]
    if joint: env.update(KIT_CLOCK_URL="http://127.0.0.1:8962", KIT_LEDGER_URL="http://127.0.0.1:8963", KIT_PUBLIC_URL="http://bench.test")
    env["KIT_INSTANCE"] = os.path.join(WORK, "no-instance.json"); env["KIT_LEDGER_FRESH"] = "0"
    p = subprocess.Popen([sys.executable, os.path.join(KIT, "app.py"), os.path.join(WORK, "lib"), "--model", "stub", "--window", "200000", "--port", str(port)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.5); return p
def call(port, path, body=None):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=60) as r: return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e: return e.code, json.loads(e.read() or b"{}")
def posts(role, path): return [b for m, p, b in GOT[role] if m == "POST" and p == path]
def settle(): time.sleep(0.6)
try:
    # ---- the app alone: no clock and no ledger named
    A = start(8964, False)
    c, h = call(8964, "/api/home"); sid = h["sets"][0]["id"]
    c, s = call(8964, "/api/set/%s/sitting" % sid); chk("alone: the strip is off and says so", c == 200 and s == {"on": False}, s)
    c, s = call(8964, "/api/sitting/serves"); chk("alone: it serves no piece", s["pieces"] == {}, s)
    c, s = call(8964, "/api/sitting/open", {"piece": "p1", "by": "clock"}); chk("alone: an open from a clock is answered no, in words", s["ok"] is False and s["error"], s)
    c, s = call(8964, "/api/set/%s/piece" % sid, {"piece": "p1"}); chk("alone: a set cannot be tied, and the manifest is not written", c == 400 and "piece" not in open(os.path.join(SET, "manifest.md")).read(), s)
    c, s = call(8964, "/api/set/%s/open" % sid, {"mode": "study"}); c, s = call(8964, "/api/set/%s/say" % sid, {"text": "end"})
    chk("alone: a session opens and ends as it always did, and nothing is sent anywhere", s.get("closed") and not GOT["clock"] and not GOT["ledger"], (GOT, s.get("closed")))
    A.terminate(); A.wait()
    # ---- a bench beside a clock and a ledger; the set tied to nothing
    A = start(8964, True)
    c, s = call(8964, "/api/set/%s/sitting" % sid)
    chk("not tied: the strip gives its own counts and the ledger's open pieces, the one due on the set's date marked", s["on"] and s["piece"] is None and s["bench"]["whole"].startswith("0 of 6 cards") and [p["id"] for p in s["pieces"] if p["likely"]] == ["p1"], s)
    GOT["clock"].clear(); GOT["ledger"].clear()
    c, s = call(8964, "/api/set/%s/open" % sid, {"mode": "study"}); settle()
    chk("not tied: a session starts no span and reports nothing", not posts("clock", "/api/sitting/open") and not posts("ledger", "/api/sitting/report"), GOT)
    call(8964, "/api/set/%s/say" % sid, {"text": "end"}); call(8964, "/api/set/%s/say" % sid, {"text": "end"})
    c, s = call(8964, "/api/set/%s/piece" % sid, {"piece": ""}); chk("tying to nothing is refused", c == 400, s)
    c, s = call(8964, "/api/set/%s/piece" % sid, {"piece": "p1"}); chk("tied: the manifest holds the piece and the strip names it", c == 200 and s["piece"] == "p1" and "- piece: p1" in open(os.path.join(SET, "manifest.md")).read(), s)
    c, s = call(8964, "/api/sitting/serves"); chk("tied: the bench says it serves the piece, where, and how large the work is", s["pieces"]["p1"] == {"url": "http://bench.test/#/session/%s" % sid, "unit": "cards", "size": 6, "seen": 0}, s)
    # ---- a sitting from the bench's end
    GOT["clock"].clear(); GOT["ledger"].clear()
    c, s = call(8964, "/api/set/%s/open" % sid, {"mode": "study"}); settle()
    o = posts("clock", "/api/sitting/open"); r = posts("ledger", "/api/sitting/report")
    chk("a session started here opens the clock's span on the piece, as the bench", len(o) == 1 and o[0]["piece"] == "p1" and o[0]["by"] == "bench", o)
    chk("and tells the ledger a sitting began, with no counts", len(r) == 1 and r[0]["piece"] == "p1" and "until" not in r[0] and "work" not in r[0], r)
    while s["missing"] and not s["gate"]: c, s = call(8964, "/api/set/%s/say" % sid, {"text": "waive " + s["missing"][0]})
    first = s["open"]["id"]; c, s = call(8964, "/api/set/%s/say" % sid, {"text": WORDS[int(first[-2:]) - 1]})
    c, st = call(8964, "/api/set/%s/sitting" % sid)
    chk("the strip shows this bench's counts beside the clock's minutes and the ledger's date and portion", st["bench"]["sitting"]["said"] == "1 answer on 1 card, 1 right" and st["clock"]["said"] == "FAKE 7 min" and st["ledger"]["portion"]["said"] == "FAKE portion" and st["ledger"]["status_word"] == "FAKE studying", st)
    A.terminate(); A.wait(); A = start(8964, True)
    c, s = call(8964, "/api/set/%s/state" % sid); c, st = call(8964, "/api/set/%s/sitting" % sid)
    chk("the app restarted mid-sitting: the session and the sitting are both still there", not s.get("none") and not s["closed"] and st["bench"]["sitting"] and st["bench"]["sitting"]["by"] == "bench", st)
    GOT["clock"].clear(); GOT["ledger"].clear()
    c, s = call(8964, "/api/set/%s/say" % sid, {"text": "end"})
    while not s.get("closed"): c, s = call(8964, "/api/set/%s/say" % sid, {"text": "end"})
    settle(); cl = posts("clock", "/api/sitting/close"); r = posts("ledger", "/api/sitting/report")
    chk("finishing here ends the span, with the counts handed to the clock", len(cl) == 1 and cl[0]["by"] == "bench" and cl[0]["work"]["met"] == 1 and cl[0]["work"]["size"] == 6, cl)
    chk("and the ledger receives what was done in cards, and the size of the whole", len(r) == 1 and r[0]["until"] and r[0]["work"]["unit"] == "cards" and r[0]["work"]["right"] == 1 and r[0]["work"]["seen"] == 1, r)
    chk("the sitting's record is gone once it ended", not os.path.exists(os.path.join(SET, ".sitting.json")))
    # ---- a sitting from the clock's end
    GOT["clock"].clear(); GOT["ledger"].clear()
    c, s = call(8964, "/api/sitting/open", {"piece": "p1", "by": "clock", "since": dt.datetime.now().isoformat(timespec="seconds")}); settle()
    c2, st = call(8964, "/api/set/%s/state" % sid)
    chk("a span opened at the clock opens a session here and answers where its page is", s["ok"] and s["url"].endswith(sid) and not st.get("none") and not st["closed"] and st["mode"] == "study", (s, st.get("closed")))
    chk("and the clock that opened it is not opened back", not posts("clock", "/api/sitting/open"), GOT["clock"])
    c, s = call(8964, "/api/sitting/close", {"piece": "p1", "by": "clock", "since": "2020-01-01T00:00:00", "until": "2020-01-01T01:00:00"}); c2, st = call(8964, "/api/set/%s/state" % sid)
    chk("a close for a span that ended before this sitting began ends nothing", s.get("later_sitting") and not st["closed"], s)
    c, s = call(8964, "/api/sitting/close", {"piece": "p1", "by": "clock", "until": (dt.datetime.now() + dt.timedelta(seconds=5)).isoformat(timespec="seconds")}); time.sleep(2.5)
    c2, st = call(8964, "/api/set/%s/state" % sid)
    chk("the span stopped at the clock finishes the session here and the answer carries the counts", s["ok"] and s["work"]["unit"] == "cards" and st["closed"], (s, st.get("closed")))
    chk("the clock that closed it is not closed back, and the ledger still gets the report", not posts("clock", "/api/sitting/close") and [x for x in posts("ledger", "/api/sitting/report") if x.get("until")], GOT)
    c, s = call(8964, "/api/sitting/close", {"piece": "p1", "by": "clock"}); chk("a second close finds nothing open and says so", s.get("already"), s)
    c, s = call(8964, "/api/sitting/open", {"piece": "nope", "by": "clock"}); chk("a piece no set is tied to is answered no", s["ok"] is False and s["serves"] is False, s)
    # ---- the pause (11-19-26): the clock stops, the session stays open on its card, the next answer starts it again
    GOT["clock"].clear(); GOT["ledger"].clear()
    c, s = call(8964, "/api/set/%s/pause" % sid, {}); chk("pause with no sitting running is refused in words", c == 400 and s["error"], s)
    c, s = call(8964, "/api/set/%s/open" % sid, {"mode": "study"}); settle()
    while s["missing"] and not s["gate"]: c, s = call(8964, "/api/set/%s/say" % sid, {"text": "waive " + s["missing"][0]})
    SPAN["since"] = (dt.datetime.now() - dt.timedelta(minutes=3)).isoformat(timespec="seconds"); card0 = s["open"]
    c, s = call(8964, "/api/set/%s/say" % sid, {"text": "an answer before the pause"}); card0 = s["open"]; GOT["clock"].clear(); GOT["ledger"].clear()
    UP["clock"] = False; c, st = call(8964, "/api/set/%s/pause" % sid, {}); UP["clock"] = True
    chk("a clock that does not answer: the pause is refused in words and nothing is kept to send later", c == 400 and "nothing was paused" in st["error"] and not os.path.exists(os.path.join(WORK, "lib", ".sitting-outbox.json")), st)
    GOT["clock"].clear(); SPAN["on"] = True
    c, st = call(8964, "/api/set/%s/pause" % sid, {}); settle(); pz = posts("clock", "/api/sitting/pause"); c2, s = call(8964, "/api/set/%s/state" % sid)
    chk("Pause pressed here stops the clock with what the span did, and the strip says paused", c == 200 and st["bench"]["sitting"]["paused"] and len(pz) == 1 and pz[0]["by"] == "bench" and pz[0]["work"]["unit"] == "cards", (st, pz))
    chk("the session is still open on the same card, and nothing was reported to the ledger or closed at the clock", not s["closed"] and s["open"] == card0 and not posts("ledger", "/api/sitting/report") and not posts("clock", "/api/sitting/close"), (s.get("open"), GOT))
    GOT["clock"].clear(); c, s = call(8964, "/api/set/%s/say" % sid, {"text": "an answer after the pause"}); settle(); o = posts("clock", "/api/sitting/open"); c2, st = call(8964, "/api/set/%s/sitting" % sid)
    chk("the next answer starts a new span of the same sitting, at once, with no gap claimed as work", len(o) == 1 and o[0]["by"] == "bench" and abs((dt.datetime.fromisoformat(o[0]["since"]) - dt.datetime.now()).total_seconds()) < 10 and not st["bench"]["sitting"]["paused"], (o, st["bench"]["sitting"]))
    since0 = st["bench"]["sitting"]["since"]
    c, p = call(8964, "/api/sitting/pause", {"piece": "p1", "by": "clock", "since": SPAN["since"], "until": dt.datetime.now().isoformat(timespec="seconds")}); c2, st = call(8964, "/api/set/%s/sitting" % sid); c3, s = call(8964, "/api/set/%s/state" % sid)
    chk("a pause from the clock: the counts of the span come back, the strip says paused, the session stays open", p["ok"] and p["work"]["met"] >= 1 and st["bench"]["sitting"]["paused"] and st["bench"]["sitting"]["since"] == since0 and not s["closed"], (p, st["bench"]["sitting"]))
    c, o = call(8964, "/api/sitting/open", {"piece": "p1", "by": "clock"}); c2, st = call(8964, "/api/set/%s/sitting" % sid)
    chk("resumed from the clock: the same sitting, no longer paused, no second session", o["ok"] and st["bench"]["sitting"]["since"] == since0 and not st["bench"]["sitting"]["paused"], st["bench"]["sitting"])
    call(8964, "/api/sitting/pause", {"piece": "p1", "by": "clock"}); GOT["ledger"].clear()
    c, s = call(8964, "/api/set/%s/say" % sid, {"text": "end"})
    while not s.get("closed"): c, s = call(8964, "/api/set/%s/say" % sid, {"text": "end"})
    settle(); r = [x for x in posts("ledger", "/api/sitting/report") if x.get("until")]
    chk("finished here while paused: one report for the whole sitting, both spans' answers in it", len(r) == 1 and r[0]["since"] == since0 and r[0]["work"]["met"] >= 1, r)
    c, p = call(8964, "/api/sitting/pause", {"piece": "nope", "by": "clock"}); chk("a pause for a piece not served is answered no", p["ok"] is False, p)
    # ---- the measures the ledger asks for
    now = dt.datetime.now()
    c, m = call(8964, "/api/sitting/measures", {"piece": "p1", "spans": [[(now - dt.timedelta(hours=1)).isoformat(), (now + dt.timedelta(minutes=1)).isoformat()]], "today": dt.date.today().isoformat()})
    chk("measures: progress, comprehension, and the answers that fell inside the clock's spans", m["serves"] and m["size"] == 6 and m["seen"] >= 1 and m["right_at_day_start"] == 0 and m["in_spans"]["made_right"] == m["right_now"] and m["in_spans"]["minutes"] == 61, m)
    c, m = call(8964, "/api/sitting/measures", {"piece": "p1", "spans": [], "today": (dt.date.today() + dt.timedelta(days=1)).isoformat()})
    chk("measures: with no span nothing is inside one; tomorrow starts from what is right now", m["in_spans"] == {"answers": 0, "made_right": 0, "minutes": 0} and m["right_at_day_start"] == m["right_now"], m)
    c, m = call(8964, "/api/sitting/measures", {"piece": "nope"}); chk("measures for a piece not served say so", m == {"serves": False}, m)
    last = [e for e in (json.loads(l) for l in open(os.path.join(SET, "session_log.jsonl")) if l.strip()) if e.get("type") == "attempt" and e.get("stage") != "probe"]
    c, m = call(8964, "/api/sitting/measures", {"piece": "p1", "spans": []})
    chk("measures carry the newest answer, the clock's last sign of work (11-22-26)", m["last_at"] and abs((dt.datetime.fromisoformat(m["last_at"]) - dt.datetime.now()).total_seconds()) < 600, m.get("last_at"))
    # ---- the idle close (11-22-26): the clock ends the sitting at the last answer, and the session here says why
    c, s = call(8964, "/api/sitting/open", {"piece": "p1", "by": "clock", "since": dt.datetime.now().isoformat(timespec="seconds")}); settle()
    c, s = call(8964, "/api/sitting/close", {"piece": "p1", "by": "clock", "until": (dt.datetime.now() + dt.timedelta(seconds=5)).isoformat(timespec="seconds"), "why": "idle"}); time.sleep(2.5)
    c2, st = call(8964, "/api/set/%s/state" % sid)
    chk("an idle close from the clock finishes the session here, which says no card was answered for a while", s["ok"] and st["closed"] and "No card was answered for a while" in json.dumps(st), (s, st.get("closed")))
    # ---- the others do not answer
    UP["clock"] = UP["ledger"] = False; GOT["clock"].clear(); GOT["ledger"].clear()
    t0 = time.time(); c, s = call(8964, "/api/set/%s/open" % sid, {"mode": "study"}); took = time.time() - t0
    while s["missing"] and not s["gate"]: c, s = call(8964, "/api/set/%s/say" % sid, {"text": "waive " + s["missing"][0]})
    c, s = call(8964, "/api/set/%s/say" % sid, {"text": "an answer"})
    chk("with the clock and the ledger both failing, a session opens and takes an answer without waiting", c == 200 and took < 2 and not s["closed"], took)
    c, st = call(8964, "/api/set/%s/sitting" % sid); chk("the strip says the clock did not answer, marks the ledger's last answer as old, and still gives its own counts", st["clock"] is None and st["ledger"]["stale"] is True and st["ledger"]["read_at"] and st["bench"]["whole"], st)
    while not s.get("closed"): c, s = call(8964, "/api/set/%s/say" % sid, {"text": "end"})
    settle(); box = json.load(open(os.path.join(WORK, "lib", ".sitting-outbox.json")))
    chk("what could not be sent is kept: the close for the clock and the report for the ledger", {(x["to"], x["path"]) for x in box} >= {("clock", "/api/sitting/close"), ("ledger", "/api/sitting/report")}, box)
    log = [json.loads(l) for l in open(os.path.join(SET, "session_log.jsonl")) if l.strip()]
    chk("the log holds every answer given through all of it", len([e for e in log if e.get("type") == "attempt"]) >= 2, len(log))
    A.terminate(); A.wait()
finally:
    try: A.terminate()
    except Exception: pass
    shutil.rmtree(WORK, ignore_errors=True)
print("%d of %d" % (sum(ok), len(ok)))
sys.exit(0 if all(ok) else 1)
