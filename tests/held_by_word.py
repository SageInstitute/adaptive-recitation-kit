"""held_by_word.py: cards held back by the learner (the overlay's "held" list), driven over HTTP with the stand-in model on a
set this file makes and removes. Six FAKE cards, crash course on. Four are held while the session is open, one of them
already missed and waiting to come back. Only the two left are ever asked after that.

    python3 tests/held_by_word.py
"""
import json, os, sys, time, subprocess, tempfile, shutil, urllib.request, datetime as dt
KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = tempfile.mkdtemp(prefix="held-by-word-", dir=(os.makedirs(os.path.expanduser("~/.cache"), exist_ok=True), os.path.expanduser("~/.cache"))[1])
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
    req = urllib.request.Request("http://127.0.0.1:8967" + path, data=json.dumps(body).encode() if body is not None else None, headers={"Content-Type": "application/json"} if body is not None else {})
    try:
        with urllib.request.urlopen(req, timeout=30) as r: return json.loads(r.read().decode())
    except urllib.error.HTTPError as e: return json.loads(e.read().decode() or "{}")
def last(st): return (st.get("shown") or [{}])[-1].get("text", "") if isinstance((st.get("shown") or [{}])[-1], dict) else str((st.get("shown") or [""])[-1])
s = make("FAKE held", True)
env = dict(os.environ); [env.pop(k, None) for k in ("KIT_CLOCK_URL", "KIT_LEDGER_URL", "KIT_PUBLIC_URL")]; env["KIT_INSTANCE"] = os.path.join(WORK, "none.json")
A = subprocess.Popen([sys.executable, os.path.join(KIT, "app.py"), os.path.join(WORK, "lib"), "--model", "stub", "--window", "200000", "--port", "8967"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(2)
num = lambda t: int(t.split("FAKE question ")[-1].split(":")[0])
try:
    sid = call("/api/home")["sets"][0]["id"]
    st = call("/api/set/%s/open" % sid, {"mode": "study"})
    while st.get("missing") and not st.get("gate"):
        st = call("/api/set/%s/say" % sid, {"text": "waive " + st["missing"][0]})
    t = last(st); chk("a first card is posed", "FAKE question" in t, t)
    missed = num(t)
    st = call("/api/set/%s/say" % sid, {"text": "zzzz qqqq"}); t = last(st)      # a miss: in a crash course it waits to come back once
    chk("the next card follows the miss", "FAKE question" in t and num(t) != missed, t)
    now = num(t)
    keep = [n for n in range(1, 7) if n not in (missed, now)][:2]
    held = [n for n in range(1, 7) if n not in keep]                              # the missed card and the open card are both held
    time.sleep(1.1)
    json.dump({"held": ["L1-%02d" % n for n in held]}, open(os.path.join(s, "overlay.json"), "w"))
    asked = []
    st = call("/api/set/%s/say" % sid, {"text": "the code word is " + WORDS[now - 1]}); t = last(st)   # the open card is still answered
    for _ in range(8):
        if "FAKE question" not in t: break
        n = num(t); asked.append(n)
        st = call("/api/set/%s/say" % sid, {"text": "the code word is " + WORDS[n - 1]}); t = last(st)
    chk("after the hold, only the two cards left are asked", sorted(set(asked)) == sorted(keep), (asked, keep, t))
    chk("the missed card, held, never comes back", missed not in asked, asked)
    chk("the session reaches its end without an error", "FAKE question" not in t and "stopped" not in t.lower() and "error" not in t.lower(), t)
    st = call("/api/set/%s/say" % sid, {"text": "end"}); t2 = last(st); st = call("/api/set/%s/say" % sid, {"text": "end"})
    chk("the end pass asks no held card", not any(("FAKE question %d:" % n) in (t2 + last(st)) for n in held), t2)
    os.remove(os.path.join(s, "overlay.json"))
finally:
    A.terminate(); A.wait(); shutil.rmtree(WORK, ignore_errors=True)
print("%d of %d" % (sum(ok), len(ok))); sys.exit(0 if all(ok) else 1)
