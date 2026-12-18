"""grade_notes.py: what the runner adds under a grade, and what an escalation records (11-23-26). No model is called: a
stand-in for the Claude CLI answers. A set of FAKE cards is made and removed.

    python3 tests/grade_notes.py
"""
import json, os, sys, tempfile, shutil, datetime as dt
KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, KIT)
import runner
WORK = tempfile.mkdtemp(prefix="grade-notes-", dir=(os.makedirs(os.path.expanduser("~/.cache"), exist_ok=True), os.path.expanduser("~/.cache"))[1])
ok = []
def chk(name, cond, detail=""): ok.append(bool(cond)); print(("PASS " if cond else "FAIL ") + name + ((" | " + str(detail)[:500]) if not cond else ""))
s = os.path.join(WORK, "lib", "FAKE Course", "FAKE notes"); os.makedirs(os.path.join(s, "materials"))
open(os.path.join(s, "manifest.md"), "w").write("# FAKE notes\n\n- course: FAKE Course\n- mode: study\n- exam: %s\n- units: L1\n- crash: yes\n" % (dt.date.today() + dt.timedelta(days=5)).isoformat())
BANK = """# L1 bank (FAKE)

**L1-01** · tier 1 · slide 1 · short
- Q: FAKE question 1: what is the zorblat gyrus important for?
- A: Prosodic processing of music.
- Source: [3:15] "It is important for prosthetic processing music, our ability to make sense of melody"
- Concept: zorblat

**L1-02** · tier 2 · slide 2 · short
- Q: FAKE question 2: why is the zorblat label called imprecise?
- A: Because it is old shorthand from sixty years ago.
- Source: [4:02] "which is really imprecise wording that comes from sixty years ago"
- Concept: imprecise

**L1-03** · tier 3 · slide 3 · short
- Q: FAKE question 3: in what share of left-handers is the zorblat dominant?
- A: Over 95% of right-handers; 60–70% of left-handers.
- Source: slide 3: "dominant in over 95% of right handers and 60-70% of left handers"
- Concept: share
"""
open(os.path.join(s, "materials", "L1 bank.md"), "w").write(BANK)
open(os.path.join(s, "materials", "L1 — FAKE — Transcript.md"), "w").write("[3:15] It is important for prosthetic processing music, our ability to make sense of melody\n[4:02] which is really imprecise wording that comes from sixty years ago\n")

class Fake(runner.ClaudeCLI):
    def __init__(self, name=None): super().__init__("fake"); self.calls = []
    def reply(self, system, messages):
        self.calls.append((system, messages))
        if "You answer one message a learner sent" in system: return "kind: mark\nThe answer gives another reason than the card's line.\nmark: L1-02 stands"
        if "copy editor" in system: return "CLEAN"
        if "You check one answer against one study card" in system: return "point: no\nopposite: no"
        return "correct" if "RIGHT" in messages[-1]["content"] else "no\n\nThe point: something else."
m = Fake(); real_cli = runner.ClaudeCLI
runner.ClaudeCLI = Fake            # the escalation and the copyedit make their own model
try:
    S = runner.Session(runner.Box(s, mode="study"), m, 200000, rows=False)
    S.open_session()
    for _ in range(14):
        if S.open: break
        miss = [x for x in S.materials_check()["missing"] if x not in S.waived]
        if not miss: break
        S.turn("waive " + miss[0])
    chk("a card is open", S.open is not None)
    c1, c2, c3 = S.by_id["L1-01"], S.by_id["L1-02"], S.by_id["L1-03"]
    # the figure held on another card
    t = S.held_elsewhere(c2, "it can be dominant in 60-70% of left handers")
    chk("a figure held on a card not yet asked names the card and not its answer", t and "L1-03" in t and "95%" not in t, t)
    S.attempted_ids.add("L1-03")
    t = S.held_elsewhere(c2, "it can be dominant in 60 to 70 percent of left handers")
    chk("once that card has been asked, its answer is shown", t and "Over 95%" in t, t)
    chk("a figure the open card itself holds adds nothing", S.held_elsewhere(c3, "60-70% of left handers") is None)
    chk("an answer with no figure adds nothing", S.held_elsewhere(c2, "language is in both hemispheres") is None)
    # an escalation names the card it is about
    while S.open and S.open["card"]["id"] != "L1-02": S.turn("RIGHT")
    if S.open:
        o1 = S.turn("it can be dominant in 60-70% of left handers")
        chk("a wrong answer with another card's figure shows where the figure is held", "The figure 60-70% is held on card L1-03" in o1, o1[-300:])
        S.turn("escalate: my answer should stand")
        row = json.loads(open(os.path.join(s, "escalations.jsonl")).read().strip().splitlines()[-1])
        chk("the escalation's row names the card ruled on", row.get("about") == "L1-02", row.get("about"))
        chk("and the card last graded", (row.get("last_graded") or {}).get("card") == "L1-02", row.get("last_graded"))
    else: chk("card L1-02 came up", False)
    # a crash course opens a later session with no review cards
    S.finish() if hasattr(S, "finish") else None
    S2 = runner.Session(runner.Box(s, mode="study"), m, 200000, rows=False); S2.open_session()
    for _ in range(14):
        if S2.open: break
        miss = [x for x in S2.materials_check()["missing"] if x not in S2.waived]
        if not miss: break
        S2.turn("waive " + miss[0])
    chk("a second session of a crash course is not the first", S2.sid != "s1", S2.sid)
    chk("it opens with no review set", not getattr(S2, "review_set", None) and not (S2.open and S2.open["stage"] == "review"), (getattr(S2, "review_set", None), S2.open and S2.open["stage"]))
    man = open(os.path.join(s, "manifest.md")).read().replace("- crash: yes\n", ""); open(os.path.join(s, "manifest.md"), "w").write(man)
    S3 = runner.Session(runner.Box(s, mode="study"), m, 200000, rows=False); S3.open_session()
    for _ in range(14):
        if S3.open: break
        miss = [x for x in S3.materials_check()["missing"] if x not in S3.waived]
        if not miss: break
        S3.turn("waive " + miss[0])
    chk("a normal course still opens with reviews", (S3.open and S3.open["stage"] == "review") or getattr(S3, "review_set", None), (S3.open and S3.open["stage"]))
finally:
    runner.ClaudeCLI = real_cli; shutil.rmtree(WORK, ignore_errors=True)
print("%d of %d" % (sum(ok), len(ok))); sys.exit(0 if all(ok) else 1)
