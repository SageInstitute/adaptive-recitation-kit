"""cost_shape.py: what a graded answer sends to the model, and what the runner settles itself (11-23-26). No model is
called: a stand-in for the Claude CLI records each call. A set of FAKE cards is made and removed.

    python3 tests/cost_shape.py
"""
import json, os, sys, tempfile, shutil, datetime as dt
KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, KIT)
import runner
WORK = tempfile.mkdtemp(prefix="cost-shape-", dir=(os.makedirs(os.path.expanduser("~/.cache"), exist_ok=True), os.path.expanduser("~/.cache"))[1])
ok = []
def chk(name, cond, detail=""): ok.append(bool(cond)); print(("PASS " if cond else "FAIL ") + name + ((" | " + str(detail)[:500]) if not cond else ""))
WORDS = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot"]
s = os.path.join(WORK, "lib", "FAKE Course", "FAKE cost"); os.makedirs(os.path.join(s, "materials"))
open(os.path.join(s, "manifest.md"), "w").write("# FAKE cost\n\n- course: FAKE Course\n- mode: study\n- exam: %s\n- units: L1\n- crash: yes\n" % (dt.date.today() + dt.timedelta(days=5)).isoformat())
open(os.path.join(s, "materials", "L1 bank.md"), "w").write("# L1 bank (FAKE)\n\n" + "\n".join(
    "**L1-%02d** · tier 2 · slide %d · short\n- Q: FAKE question %d: which code word stands for the letter %s?\n- A: The code word %s.\n- Source: \"the code word for %s is %s\" (FAKE)\n%s- Concept: code word %s\n"
    % (i + 1, i + 1, i + 1, w[0].upper(), w, w[0].upper(), w, ("- Match: %s | %s\n" % (w, w.upper() + "X")) if i < 3 else "", w) for i, w in enumerate(WORDS)))
open(os.path.join(s, "materials", "L1 — FAKE — Transcript.md"), "w").write("\n".join("[%d:00] the code word for %s is %s" % (i, w[0].upper(), w) for i, w in enumerate(WORDS)))
json.dump({"L1-04": "delta | dee"}, open(os.path.join(s, "match.json"), "w"))

class Fake(runner.ClaudeCLI):
    """Records each call. Marks an answer `correct` when it holds the word RIGHT, `partly` otherwise."""
    def __init__(self): super().__init__("fake"); self.calls = []
    def reply(self, system, messages):
        self.calls.append((system, messages))
        if "copy editor" in system: return "CLEAN"
        return "correct" if "RIGHT" in messages[-1]["content"] else "partly\n\nMissing: the code word."
m = Fake()
try:
    S = runner.Session(runner.Box(s, mode="study"), m, 200000, rows=False)
    real_copyedit = S.copyedit; S.copyedit = lambda c, text: None      # the copyedit is tested apart, below
    S.open_session()
    def say(t): return S.turn(t)
    out = S.shown[-1]["text"] if S.shown else ""
    for _ in range(6):
        if S.open: break
        miss = [x for x in S.materials_check()["missing"] if x not in S.waived]
        if not miss: break
        out = say("waive " + miss[0])
    chk("a card is open", S.open is not None, out)
    def cid(): return S.open["card"]["id"] if S.open else None
    def word(c): return WORDS[int(c.split("-")[1]) - 1]
    seen = {}
    # 1. a card with a Match line, answered by naming the term: no call
    for _ in range(12):
        c = cid()
        if c is None: break
        n0 = len(m.calls); w = word(c); has = bool(S.open["card"].get("match"))
        if has and "named" not in seen:
            say("it is %s i think" % w); seen["named"] = (len(m.calls) - n0, S.events[-1] if S.events else None)
        elif has and "negated" not in seen:
            say("not %s" % w); seen["negated"] = len(m.calls) - n0
        elif not has and "key" not in seen:
            say("code word %s the" % w); seen["key"] = len(m.calls) - n0
        elif not has and "graded" not in seen:
            say("RIGHT it is %s, zebra" % w); seen["graded"] = (len(m.calls) - n0, m.calls[-1], c)
        else:
            say("RIGHT %s" % w)
    chk("an answer naming a Match term is marked correct with no call", seen.get("named", (9,))[0] == 0, seen.get("named"))
    chk("an answer with a `not` the key lacks goes to the grader", (seen.get("negated") or 0) >= 1, seen.get("negated"))
    chk("an answer in the key's own words is marked correct with no call", seen.get("key") == 0, seen.get("key"))
    g = seen.get("graded")
    chk("a graded answer makes one call", g and g[0] == 1, g and g[0])
    if g:
        system, msgs = g[1]
        chk("the system text is the fixed lead: no card in it", "\nOPEN CARD\nid:" not in system and "RULES FOR GRADING ANY CARD" in system, system[-300:])
        chk("the lead is the same on every graded call", len({c[0] for c in m.calls if "RULES FOR GRADING ANY CARD" in c[0]}) == 1)
        chk("the card rides in the runner's message", msgs[-2]["role"] == "runner" and "OPEN CARD\nid:" in msgs[-2]["content"] and g[2] in msgs[-2]["content"], [x["role"] for x in msgs])
        chk("a graded card is sent with no earlier turns", len(msgs) == 2, len(msgs))
    chk("the match.json line reached its card", S.by_id["L1-04"].get("match") == "delta | dee", S.by_id["L1-04"].get("match"))
    chk("the conversation is still kept", len(S.history) >= 4, len(S.history))
    # 2. a repeat of an answer marked correct is not graded twice
    S.right_said = {"L1-06": {runner.flat("RIGHT it is foxtrot, zebra")}}
    chk("the same answer, once marked correct on this card, is settled by the runner", S.settle(S.by_id["L1-06"], "Right, it is FOXTROT zebra") is not None)
    chk("on another card it is not", S.settle(S.by_id["L1-05"], "Right, it is FOXTROT zebra") is None)
    chk("the runner never settles a blank", S.settle(S.by_id["L1-01"], " ") is None)
    os.environ["RUNNER_SETTLE"] = "0"; chk("RUNNER_SETTLE=0 turns it off", S.settle(S.by_id["L1-01"], "alpha") is None); del os.environ["RUNNER_SETTLE"]
    # 3. the copyedit is asked only for a word the set does not know
    n0 = len(m.calls); r1 = real_copyedit(S.by_id["L1-01"], "the code word alpha")
    chk("known words: no copyedit call", len(m.calls) == n0 and r1 is None, len(m.calls) - n0)
finally:
    shutil.rmtree(WORK, ignore_errors=True)
print("%d of %d" % (sum(ok), len(ok))); sys.exit(0 if all(ok) else 1)
