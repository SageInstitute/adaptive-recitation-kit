"""crash_course.py: the crash course option, driven over HTTP with the stand-in model on a set this file makes and removes.
The same six FAKE cards are walked twice, wrong then right: once as a normal study set, once with `- crash: yes`.

    python3 tests/crash_course.py
"""
import json, os, sys, time, subprocess, tempfile, shutil, urllib.request, datetime as dt
KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = tempfile.mkdtemp(prefix="crash-course-", dir=(os.makedirs(os.path.expanduser("~/.cache"), exist_ok=True), os.path.expanduser("~/.cache"))[1])
WORDS = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot"]
ok = []
def chk(name, cond, detail=""): ok.append(bool(cond)); print(("PASS " if cond else "FAIL ") + name + ((" | " + str(detail)[:400]) if not cond else ""))
def make(name, crash):
    s = os.path.join(WORK, "lib", "FAKE Course", name); os.makedirs(os.path.join(s, "materials"))
    open(os.path.join(s, "manifest.md"), "w").write("# %s\n\n- course: FAKE Course\n- mode: study\n- exam: %s\n- units: L1\n%s" % (name, (dt.date.today() + dt.timedelta(days=5)).isoformat(), "- crash: yes\n" if crash else ""))
    open(os.path.join(s, "materials", "L1 bank.md"), "w").write("# L1 bank (FAKE)\n\n" + "\n".join(
        "**L1-%02d** · tier 2 · slide %d · short\n- Q: FAKE question %d: which code word stands for the letter %s?\n- A: %s\n- Source: \"the code word for %s is %s\" (FAKE)\n- Concept: code word %s\n- Probe: FAKE probe %d: spell it backwards? → %s\n"
        % (i + 1, i + 1, i + 1, w[0].upper(), w, w[0].upper(), w, w, i + 1, w[::-1]) for i, w in enumerate(WORDS)))
    open(os.path.join(s, "materials", "L1 — FAKE — Transcript.md"), "w").write("\n".join("[%d:00] the code word for %s is %s" % (i, w[0].upper(), w) for i, w in enumerate(WORDS)))
    return s
def call(path, body=None):
    req = urllib.request.Request("http://127.0.0.1:8966" + path, data=json.dumps(body).encode() if body is not None else None, headers={"Content-Type": "application/json"} if body is not None else {})
    try:
        with urllib.request.urlopen(req, timeout=30) as r: return json.loads(r.read().decode())
    except urllib.error.HTTPError as e: return json.loads(e.read().decode() or "{}")
def last(st): return (st.get("shown") or [{}])[-1].get("text", "") if isinstance((st.get("shown") or [{}])[-1], dict) else str((st.get("shown") or [""])[-1])
make("FAKE normal", False); make("FAKE crash", True)
env = dict(os.environ); [env.pop(k, None) for k in ("KIT_CLOCK_URL", "KIT_LEDGER_URL", "KIT_PUBLIC_URL")]; env["KIT_INSTANCE"] = os.path.join(WORK, "none.json")
A = subprocess.Popen([sys.executable, os.path.join(KIT, "app.py"), os.path.join(WORK, "lib"), "--model", "stub", "--window", "200000", "--port", "8966"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(2)
try:
    sets = {s["name"]: s["id"] for s in call("/api/home")["sets"]}
    for name in ("FAKE normal", "FAKE crash"):
        sid = sets[name]; crash = name.endswith("crash")
        st = call("/api/set/%s/open" % sid, {"mode": "study"})
        while st.get("missing") and not st.get("gate"):      # the gate: each missing item waived by name, as a learner would
            st = call("/api/set/%s/say" % sid, {"text": "waive " + st["missing"][0]})
        first = last(st); chk("%s: a first card is posed" % name, "FAKE question" in first, first)
        n = int(first.split("FAKE question ")[1].split(":")[0]); w = WORDS[n - 1]
        st = call("/api/set/%s/say" % sid, {"text": "zzzz qqqq"}); t = last(st)
        if crash:
            chk("crash: a miss is corrected with its source and the next card follows, never the same one again", w in t and "again, until right" not in t and "FAKE question" in t and ("FAKE question %d:" % n) not in t.split(w)[-1], t)
        else:
            chk("normal: a miss is asked again at once", "again, until right" in t, t)
            st = call("/api/set/%s/say" % sid, {"text": w}); t = last(st)
        n2 = int(t.split("FAKE question ")[-1].split(":")[0]); w2 = WORDS[n2 - 1]
        st = call("/api/set/%s/say" % sid, {"text": "the code word is " + w2}); t = last(st)
        if crash:
            chk("crash: a right answer gets no probe and the next card follows", "FAKE probe" not in t and "FAKE question" in t, t)
        else:
            chk("normal: a right first answer gets its probe", "FAKE probe" in t, t)
        call("/api/set/%s/say" % sid, {"text": "end"}); call("/api/set/%s/say" % sid, {"text": "end"})
finally:
    A.terminate(); A.wait(); shutil.rmtree(WORK, ignore_errors=True)
print("%d of %d" % (sum(ok), len(ok))); sys.exit(0 if all(ok) else 1)
