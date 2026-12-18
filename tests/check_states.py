#!/usr/bin/env python3
"""check_states.py: the knowledge check (check.py), the deck page, and the one way in for a lecture's files (lecture.receive), through their
states on a FAKE library in a temporary folder, over HTTP, with a scripted model. No model is called and nothing real is touched.

    python3 -I tests/check_states.py [-v]
"""
import json, os, re, shutil, socket, sys, tempfile, threading, time, urllib.error, urllib.parse, urllib.request
KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KIT)
import runner, course, lecture, check, app as appmod

ok = []
def chk(name, cond, detail=""):
    ok.append(bool(cond)); print(("PASS " if cond else "FAIL ") + name + ((" | " + str(detail)[:300]) if (detail and not cond) or "-v" in sys.argv else ""))

class Fake:
    label = "fake"
    def __init__(self): self.script, self.seen, self.wait = [], [], 0
    def reply(self, system, messages):
        self.seen.append((system, messages[0]["content"])); time.sleep(self.wait)
        x = self.script.pop(0)
        if isinstance(x, Exception): raise x
        return x if isinstance(x, str) else json.dumps(x)
fake, looks = Fake(), []
def fake_see(model, paths, instruction, timeout=600):
    looks.append(paths); x = fake.script.pop(0); return x if x is None or isinstance(x, str) else json.dumps(x)
course.see = fake_see

WORK = tempfile.mkdtemp(prefix="check-", dir=(os.makedirs(os.path.expanduser("~/.cache"), exist_ok=True), os.path.expanduser("~/.cache"))[1]); lib = os.path.join(WORK, "lib"); os.makedirs(lib)
A = appmod.App(lib, lambda: fake, 8192)
with socket.socket() as s: s.bind(("127.0.0.1", 0)); PORT = s.getsockname()[1]
threading.Thread(target=appmod.serve, args=(A, "127.0.0.1", PORT), daemon=True).start(); time.sleep(.6)
def call(path, body=None, raw=False):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (PORT, path), data=(body if raw else json.dumps(body).encode()) if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=60) as r: return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e: return e.code, json.loads(e.read() or b"{}")
def settle():
    for _ in range(200):
        j = A.jobs.get(sid, [])
        if not j or j[-1]["state"] != "working": return j[-1] if j else None
        time.sleep(.05)
P = lambda act: "/api/set/%s/%s" % (sid, act)
get = lambda u="L1": call(P("check?unit=" + u))[1]["check"]
def act(name, **kw): c, r = call(P(name), dict({"unit": "L1"}, **kw)); return (settle() if c == 200 else None), r

# a new class is laid out as a course
c, r = call("/api/new", {"course": "FAKE Class", "name": "FAKE Final", "exam": "2099-12-01"}); sid = r["id"]
folder = os.path.join(lib, "FAKE Class"); mat = os.path.join(folder, "Directives", "FAKE Final", "materials")
chk("a new class's set is made in its Directives/, with a place for recordings", os.path.isdir(mat) and os.path.isdir(os.path.join(folder, "Lectures", "Recordings")))
os.makedirs(os.path.join(lib, "FAKE Bare", "Lectures"))
chk("a class folder with no set is offered by name, once", call("/api/home")[1]["courses"] == ["FAKE Bare", "FAKE Class"], call("/api/home")[1]["courses"])
r2 = call("/api/new", {"course": "FAKE Bare", "name": "FAKE Quiz", "exam": ""})[1]
chk("its first set goes in its own Directives/", os.path.isdir(os.path.join(lib, "FAKE Bare", "Directives", "FAKE Quiz")))

# nothing to write from
b = A.box(sid); b.set_manifest("units", "L1, L2")
chk("no deck, no slides: the page is told a check cannot be written", get()["none"] and get()["can"] is False)
j, r = act("check_build"); chk("and pressing anyway stops in words, with no model asked", j["state"] == "failed" and "too little" in j["note"] and not fake.seen, j)
chk("a lecture not in the set is refused", call(P("check?unit=L9"))[0] == 404 and call(P("check_build"), {"unit": "../x"})[0] == 400)
chk("a deck that is not there is said", call(P("deck?unit=L1"))[0] == 404)

FACTS = ["The hippocampus binds new memories into lasting form", "The amygdala weighs threat before awareness of it", "Broca found speech loss after a left frontal lesion",
         "Wernicke described fluent speech without sense", "The thalamus relays every sense except smell", "Dopamine loss in the substantia nigra slows movement", "The optic chiasm crosses fibres of the nasal retina"]
os.makedirs(b.slides, exist_ok=True); open(os.path.join(b.slides, "L1-s02.jpg"), "wb").write(b"\xff\xd8x")
open(os.path.join(mat, "L1 deck (pass).md"), "w").write("# L1 deck\n\n" + "\n".join("## Slide %d — Fact %d\nSaid: %s, and this line is long enough to be read as material.\n" % (n, n, f) for n, f in enumerate(FACTS, 1)) + "x " * 150)
def item(n, t, prompt, ans, **kw): return dict({"type": t, "where": "slide %d — Fact %d" % (n, n), "quote": FACTS[n - 1], "prompt": prompt, "answer": ans}, **kw)
ITEMS = [item(1, "mc", "What binds new memories?", "the hippocampus", options=["the hippocampus", "the amygdala", "the thalamus", "the insula"]),
         item(2, "short", "What weighs threat first?", "the amygdala", accept=["amygdala"]), item(3, "pair", "Broca: what is lost, after a lesion where?", "speech, left frontal"),
         item(4, "short", "Who described fluent speech without sense?", "Wernicke"), item(5, "short", "Which sense skips the thalamus?", "smell"),
         item(7, "bonus", "What would a cut chiasm cost?", "the outer fields of both eyes"),
         dict(item(6, "short", "Made up?", "x"), quote="a line that is nowhere in the material at all"), item(6, "mc", "No right option?", "nigra", options=["a", "b", "c"])]
fake.script = [RuntimeError("the model did not answer")]; j, r = act("check_build"); chk("a model that fails leaves no check behind", j["state"] == "failed" and get()["none"])
fake.script = [{"title": "T", "items": ITEMS[:2]}]; j, r = act("check_build"); chk("too few questions that rest on a line: no check is filed", j["state"] == "failed" and get()["none"], j)
fake.script = ["not json"]; j, r = act("check_build"); chk("a reply that is no check files nothing", j["state"] == "failed" and get()["none"])
fake.script = [{"title": "FAKE L1", "items": ITEMS}]; j, r = act("check_build"); v = get()
chk("six questions are kept; the made-up line and the choice with no right option are left out and counted", len(v["items"]) == 6 and "2 left out" in j["note"], j["note"])
raw = json.dumps(v); chk("no key and no quoted line is sent to the page", '"accept"' not in raw and "quote" not in raw and "Wernicke" not in raw and "left frontal" not in raw, raw)
d = check.load(b, "L1"); K = {i["n"]: i for i in d["items"]}; mc = next(i for i in d["items"] if i["type"] == "mc"); wrong_mc = next(x for x in "ABCD" if x != mc["answer"])
chk("the bonus is asked last and the choice's key follows its shuffled option", d["items"][-1]["type"] == "bonus" and mc["options"]["ABCD".index(mc["answer"])] == "the hippocampus")

# the notes are the ticket
n0 = len(fake.seen); ans = {"1": mc["answer"], "2": "Amygdala!", "3": "speech; left frontal", "4": "Broca", "5": "", "6": ""}
j, r = act("check_hand", answers=ans); chk("with no notes nothing is marked and no model is asked, and the answers are kept", "Not marked" in get()["said"] and get()["attempts"] == 0 and len(fake.seen) == n0 and get()["items"][3]["answer"] == "Broca", get()["said"])
up = lambda name, data, u="L1": call(P("check_notes?unit=%s&name=%s" % (u, urllib.parse.quote(name))), data, True)
chk("a picture kind that cannot be opened is refused in words", "JPEG" in up("a.heic", b"x")[1]["error"]); chk("an empty picture is refused", up("a.jpg", b"")[0] == 400)
chk("notes for a lecture with no check are refused", up("a.jpg", b"x", "L2")[0] == 400)
up("../../evil.jpg", b"\xff\xd8 typed"); chk("a picture is filed under a number, never its sender's path", os.listdir(os.path.join(mat, "knowledge", "L1 notes")) == ["01.jpg"])
fake.script = [{"handwritten": False, "on_this_material": True, "reason": "This is typed."}]; act("check_hand", answers=ans); chk("typed notes: nothing is marked, and why is said", "typed" in get()["said"] and get()["attempts"] == 0)
fake.script = [{"handwritten": True, "on_this_material": False, "reason": "Another lecture."}]; act("check_hand", answers=ans); chk("handwritten notes on another lecture are not the ticket", "Another lecture" in get()["said"] and get()["attempts"] == 0)
fake.script = [None]; j, r = act("check_hand", answers=ans)
# the refusal above was judged on the same picture; a None reading must not count as a yes
chk("notes no model could look at mark nothing", j["state"] == "failed" and get()["attempts"] == 0 and "kept" in j["note"], j)
call(P("check_notes_drop"), {"unit": "L1", "file": "01.jpg"}); chk("a page can be taken back", get()["notes"]["files"] == [])
up("n.jpg", b"\xff\xd8 hand")

# marking
fake.script = [{"handwritten": True, "on_this_material": True, "reason": ""}, [{"n": 4, "right": False, "reason": "The answer is Wernicke, not Broca."}]]; n0 = len(fake.seen)
j, r = act("check_hand", answers=ans); v = get(); m = {i["n"]: i["mark"] for i in v["items"]}
chk("a choice, a pair, the key's own words and a blank are marked by code; only the one open answer is read", len(fake.seen) == n0 + 1 and "ITEM 4" in fake.seen[-1][1] and "ITEM 2" not in fake.seen[-1][1])
chk("3 of 5 is not a pass", v["score"] == [3, 5] and not v["passed"] and j["note"].startswith("3 of 5"), v["score"])
chk("a reason that gives the answer away is cut to where to read again", "Wernicke" not in m[4]["why"] and "Read slide 4 again" in m[4]["why"], m[4])
fake.script = [[{"n": 9, "right": True}], [{"n": 4, "right": True}]]; j, r = act("check_hand", answers={"4": "Broca", "5": "taste", "6": ""}); chk("marks that leave a question out are not kept, and the answers are", j["state"] == "failed" and get()["attempts"] == 1 and get()["items"][4]["answer"] == "taste", j)

j, r = act("check_hand", answers={}); chk("nothing answered: nothing is marked and no attempt is spent", get()["attempts"] == 1 and "Nothing is answered" in get()["said"])
act_ans = {"4": "Broca", "5": "taste"}; fake.script = [[{"n": 4, "right": False, "reason": "x"}], [{"n": 5, "right": False, "reason": "y"}]]; j, r = act("check_hand", answers=act_ans); chk("a mark the model skipped is asked for once more", get()["attempts"] == 2 and j["state"] == "done", j)
# a contest
fake.script = [{"right": True, "quote": "Broca described everything, says no line here", "reason": "x"}]; act("check_contest", n=4)
chk("a contest with no line of the material behind it stands wrong", not get()["items"][3]["mark"]["right"] and "stands" in get()["items"][3]["mark"]["why"])
j, r = act("check_contest", n=4); chk("a mark is looked at again once", j["state"] == "failed" and "already" in j["note"]); j, r = act("check_contest", n=1); chk("a right answer cannot be contested", j["state"] == "failed")

# misses, and a fresh question on the third
for k in (3,):
    fake.script = [[{"n": 4, "right": False, "reason": "another name"}, {"n": 5, "right": False, "reason": "no"}]]
    if k == 3: fake.script += [{"items": [item(4, "short", "Whose patients spoke fluently without sense?", "Wernicke")]}]
    act("check_hand", answers={"4": "Broca", "5": "taste", "6": ""})
v = get(); chk("the third miss brings a fresh question in its place, unanswered", v["items"][3]["prompt"].startswith("Whose patients") and v["items"][3]["answer"] == "" and v["items"][3]["mark"]["fresh"], v["items"][3])
chk("right answers are never asked or marked again", v["items"][0]["mark"]["attempt"] == 1 and v["score"] == [3, 5]); chk("the notes are looked at once", len(looks) == 4, len(looks))

# the pass, the bonus, and a second check
fake.script = [[{"n": 6, "right": True, "reason": ""}]]; j, r = act("check_hand", answers={"4": "", "5": "", "6": "the outer visual fields"}); v = get()
chk("the bonus adds one: 4 of 5 is 80 and passes", v["score"] == [4, 5] and v["passed"] and "Passed" in j["note"], v["score"])
log = [json.loads(l) for l in open(b.log)] if os.path.isfile(b.log) else []; chk("the pass is in the set's log, once", len([e for e in log if e.get("type") == "check"]) == 1)
c, p = call(P("progress")); chk("the log still reads for progress", c == 200)
chk("the set's page carries it", next(u for u in call(P("about"))[1]["units"] if u["unit"] == "L1")["check"] == {"score": [4, 5], "passed": True, "open": False})
fake.script = [{"title": "T2", "items": ITEMS}]; j, r = act("check_build"); chk("questions asked before are not taken again", j["state"] == "failed" and get()["passed"], j)
I2 = [dict(i, prompt="Again: " + i["prompt"]) for i in ITEMS]; fake.script = [{"title": "T2", "items": I2}]; act("check_build"); v = get()
chk("a new check starts clean and the pass is kept", v["passed"] is None and v["finished"]["score"] == [4, 5] and v["attempts"] == 0)
fake.wait = .5; fake.script = [{"title": "T3", "items": I2}]; call(P("check_build"), {"unit": "L1"}); c, r = call(P("check_hand"), {"unit": "L1", "answers": {}}); chk("two presses at once: the second is refused in words", c == 400 and "already running" in r["error"], r)
chk("no notes are taken while a job runs", up("n.jpg", b"x")[0] == 400); settle(); fake.wait = 0
c, r = call(P("check_hand"), {"unit": "L1", "answers": ["not", "a", "dict"]}); j = settle(); chk("answers that are no answers do not break it", c == 200 and j["state"] == "done", j)
c, r = call(P("deck?unit=L1")); chk("the deck reads as sections with its slide's picture", len(r["sections"]) == 8 and r["sections"][2]["slide"] == "L1-s02.jpg", r)

# the way in: the Kit's page
up2 = lambda name, kind, data, u="L3": call(P("upload?name=%s&kind=%s&unit=%s" % (urllib.parse.quote(name), kind, u)), data, True)
rec = os.path.join(folder, "Lectures", "Recordings")
c, r = up2("class.m4a", "recording", b"one" * 1000); chk("a recording is filed on the course's shelf by the schema", os.listdir(rec) == ["L3 Recording 1.m4a"], r)
c, r = up2("again.m4a", "recording", b"one" * 1000); chk("the same recording twice is filed once, and said", "Nothing was added" in r["said"] and len(os.listdir(rec)) == 1, r["said"])
up2("part two.m4a", "recording", b"two" * 1000); up2("z.mp4", "recording", b"v" * 10); chk("a second part and a video take their own names", sorted(os.listdir(rec)) == ["L3 Recording 1.m4a", "L3 Recording 2.m4a", "L3 Zoom 1.mp4"], os.listdir(rec))
chk("an empty recording is refused", up2("e.m4a", "recording", b"")[0] == 400)
s = socket.create_connection(("127.0.0.1", PORT)); s.sendall(("POST %s HTTP/1.1\r\nHost: x\r\nContent-Length: 900000\r\n\r\n" % P("upload?name=cut.m4a&kind=recording&unit=L3")).encode() + b"z" * 1000); s.close(); time.sleep(.5)
chk("a recording cut off on the way leaves nothing", len(os.listdir(rec)) == 3 and os.listdir(os.path.join(mat, ".incoming")) == [], os.listdir(os.path.join(mat, ".incoming")))
s = socket.create_connection(("127.0.0.1", PORT)); s.sendall(("POST %s HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % (P("upload?name=big.m4a&kind=recording&unit=L3"), 5 << 30)).encode()); s.shutdown(socket.SHUT_WR); got = b''.join(iter(lambda: s.recv(4000), b'')).decode(); s.close(); chk("one over the limit is refused in words before it is sent", "over the 4 GB" in got, got[-200:])
up2("my notes.md", "notes", b"[ask about this] hi"); chk("notes given to a set reach the course's shelf, where the processing reads them", [f for f in os.listdir(os.path.join(folder, "Lectures")) if f.startswith("L3 Notes")], os.listdir(os.path.join(folder, "Lectures")))

# the way in: another door
door = os.path.join(WORK, "door"); os.makedirs(door)
def f(n, t): p = os.path.join(door, n); open(p, "w").write(t); return p
r = lecture.receive(folder, [f("L4 Recording 2.m4a", "bb"), f("L4 Recording 1.m4a", "aa"), f("deck.pdf", "%PDF"), f("cap.md", "hi")], None, "Memory: and/Learning")
chk("a door's files are named, ordered and shelved, the deck and notes first", r["unit"] == "L4" and r["filed"] == ["L4 Slides - Memory and Learning.pdf", "L4 Notes - Memory and Learning.md", "L4 Recording 1.m4a", "L4 Recording 2.m4a"], r)
chk("the recordings keep the order their names gave", open(os.path.join(rec, "L4 Recording 1.m4a")).read() == "aa"); chk("what is waiting is seen by the Binder's starter", lecture.pending(folder) == ["L3", "L4"], lecture.pending(folder))
r = lecture.receive(folder, [os.path.join(door, x) for x in os.listdir(door)], "L4"); chk("handed over twice: nothing is filed twice or written over", r["filed"] == [] and len(r["left"]) == 4, r)
r = lecture.receive(folder, [f("class.m4a", "q")], "L7"); chk("a name with no lecture in it takes the door's word", r["filed"] == ["L7 Recording 1.m4a"])
try: lecture.receive(folder, [f("what.m4a", "q")]); chk("no lecture told: refused", False)
except ValueError as ex: chk("no lecture told: refused in words", "could not be told" in str(ex))
r = lecture.receive(folder, [f("notes.jpg", "q")], "L8"); chk("a file that cannot be used is named, not lost quietly", r["left"] and "Kit's page" in r["left"][0][1], r)
chk("L1 is not taken for L10", lecture.unit_of(["L10 — x.pdf"]) == "L10" and lecture.unit_of(["923.pdf"]) is None)

shutil.rmtree(WORK, ignore_errors=True)
print("%d of %d held" % (sum(ok), len(ok)), flush=True); os._exit(0 if all(ok) else 1)
