"""descent.py: the concept walk inside a Study session (11-23-26). No model is called: a stand-in for the Claude CLI
answers. A set of FAKE cards is made and removed.

    python3 tests/descent.py
"""
import json, os, re, sys, tempfile, shutil, datetime as dt
KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, KIT)
import runner
WORK = tempfile.mkdtemp(prefix="descent-", dir=(os.makedirs(os.path.expanduser("~/.cache"), exist_ok=True), os.path.expanduser("~/.cache"))[1])
ok = []
def chk(name, cond, detail=""): ok.append(bool(cond)); print(("PASS " if cond else "FAIL ") + name + ((" | " + str(detail)[:600]) if not cond else ""))
WORDS = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot"]
s = os.path.join(WORK, "lib", "FAKE Course", "FAKE descent"); os.makedirs(os.path.join(s, "materials"))
open(os.path.join(s, "manifest.md"), "w").write("# FAKE descent\n\n- course: FAKE Course\n- mode: study\n- exam: %s\n- units: L1\n- crash: yes\n" % (dt.date.today() + dt.timedelta(days=5)).isoformat())
open(os.path.join(s, "materials", "L1 bank.md"), "w").write("# L1 bank (FAKE)\n\n" + "\n".join(
    "**L1-%02d** · tier 2 · slide %d · short\n- Q: FAKE question %d: which code word stands for the letter %s?\n- A: The code word %s.\n- Source: \"the code word for %s is %s\" (FAKE)\n- Concept: code word %s\n"
    % (i + 1, i + 1, i + 1, w[0].upper(), w, w[0].upper(), w, w) for i, w in enumerate(WORDS)))
open(os.path.join(s, "materials", "L1 — FAKE — Transcript.md"), "w").write("\n".join("[%d:00] the code word for %s is %s" % (i, w[0].upper(), w) for i, w in enumerate(WORDS)))

class Fake(runner.ClaudeCLI):
    def __init__(self, name=None): super().__init__("fake"); self.calls = []
    def reply(self, system, messages):
        self.calls.append((system, messages)); u = messages[-1]["content"]
        if "Group them under four" in system: return "FAKE first letters :: L1-01, L1-02, L1-03\nFAKE later letters :: L1-04, L1-05"      # L1-06 is left unplaced
        if "Cut each concept into parts" in system: return "FAKE first letters >> the first two letters and their code words :: L1-01, L1-02\nFAKE first letters >> the third letter and its code word :: L1-03"
        if "free account of one concept" in system:
            acc = u.split("ACCOUNT\n", 1)[1]; out = []
            for cid in re.findall(r"^(L1-\d\d)$", u, re.M):
                w = WORDS[int(cid[-2:]) - 1]
                out.append("%s\t%s" % (cid, "against\tsays the word is not %s" % w if ("not " + w) in acc else "carried" if w in acc else "missing"))
            return "\n".join(out)
        if "copy editor" in system: return "CLEAN"
        if "You check one answer against one study card" in system: return "point: no\nopposite: no"
        if "No card is open" in system or any("No card is open" in x["content"] for x in messages): return "FAKE answer from the lecture's lines."
        return "correct" if "RIGHT" in u else "no\n\nThe point: something else."
m = Fake(); real = runner.ClaudeCLI; runner.ClaudeCLI = Fake
try:
    S = runner.Session(runner.Box(s, mode="study"), m, 200000, rows=False); S.open_session()
    for _ in range(14):
        if S.open: break
        miss = [x for x in S.materials_check()["missing"] if x not in S.waived]
        if not miss: break
        S.turn("waive " + miss[0])
    chk("a card is open before the walk", S.open is not None)
    out = S.turn("concepts")
    chk("with no lecture named, the lectures are offered", S.descent_choices() == ["L1"], (out, S.descent_choices()))
    out = S.turn("L1")
    chk("the map is shown, heaviest first, every card placed", "FAKE first letters" in out and "Other points of L1" in out and sum(len(x["cards"]) for x in S.descent["map"]) == 6, out)
    chk("the map is kept in the set", os.path.isfile(os.path.join(s, "concepts", "L1.json")))
    chk("the first concept waits for an account, with no card open", S.open is None and S.descent["stage"] == "account" and "Speak to: the first two letters" in out, out[-300:])
    chk("a concept of several parts lists them, and a part holds a few cards", "in 2 parts" in out and len(S.descent["steps"][0]["cards"]) == 2, out)
    chk("a concept the model left whole is still walked", any(st["concept"] == "FAKE later letters" for st in S.descent["steps"]), S.descent["steps"])
    ids = list(S.descent["steps"][S.descent["i"]]["cards"])
    n0 = len(m.calls); out = S.turn("is this about letters?")
    chk("a question is answered from the lines and the concept still waits", "FAKE answer" in out and "Speak to:" in out and S.descent["stage"] == "account", out)
    words = [WORDS[int(i[-2:]) - 1] for i in ids]
    att0 = sum(1 for e in S.events if e.get("type") == "attempt")
    out = S.turn("it has %s, and it is not %s" % (words[0], words[1])) if len(ids) >= 2 else S.turn(words[0])
    chk("the account's reading names what was carried, with the card's line", "Carried, 1" in out and words[0] in out, out)
    if len(ids) >= 2: chk("and what was stated against a line, with its source", "Against the lecture's lines, 1" in out and "Source:" in out, out)
    chk("an account logs no attempt", sum(1 for e in S.events if e.get("type") == "attempt") == att0)
    chk("the account is logged as a signal", any(e.get("kind") == "account" and e.get("carried") == [ids[0]] for e in S.events), [e for e in S.events if e.get("kind") == "account"])
    asked = []
    for _ in range(12):
        if not S.open: break
        asked.append(S.open["card"]["id"]); out = S.turn("RIGHT " + WORDS[int(asked[-1][-2:]) - 1])
    chk("the cards the account left out or stated against are asked, then the one-card part's own card", asked == ids[1:] + ["L1-03"], (asked, ids))
    chk("a part of one card is asked as the card, with no account of it", any("part 2 of 2 \u00b7 one card" in x["text"] for x in S.shown[-8:]), [x["text"][-200:] for x in S.shown[-3:]])
    chk("then the next part waits for its account", S.descent and S.descent["stage"] == "account" and S.descent["i"] == 2 and "concept 2 of 3" in out, out[-300:])
    ids2 = list(S.descent["steps"][S.descent["i"]]["cards"]); out = S.turn("unk")
    chk("no account: every card of the part is asked, with no call to read it", S.open and len(S.descent["queue"]) == len(ids2) - 1 and "Asked next, %d" % len(ids2) in out and "Carried: none" in out, out)
    while S.open: out = S.turn("RIGHT " + WORDS[int(S.open["card"]["id"][-2:]) - 1])
    for _ in range(12):
        if not getattr(S, "descent", None): break
        out = S.turn(" ".join(WORDS))
        while S.open and getattr(S, "descent", None): out = S.turn("RIGHT x")
    chk("after the last concept the walk closes with its tally", getattr(S, "descent", None) is None and "are walked" in "\n".join(x["text"] for x in S.shown[-6:]), out[-300:])
    out = S.turn("concepts L1"); out = S.turn("concepts stop")
    chk("the walk can be closed by word", getattr(S, "descent", None) is None and "closed" in out, out)
    json.dump({"held": ["L1-01"]}, open(os.path.join(s, "overlay.json"), "w")); S.box.refresh(); S.weigh()
    mm = S.concept_map("L1")
    chk("a card held after the map was drawn is in no part, and its part was drawn again", all("L1-01" not in pt["cards"] for x in mm for pt in x["parts"]) and sum(len(pt["cards"]) for x in mm for pt in x["parts"]) == 5, mm)
    os.remove(os.path.join(s, "overlay.json")); S.box.refresh(); S.weigh()
    json.dump([{"name": "FAKE by hand", "cards": ["L1-01"]}], open(os.path.join(s, "concepts", "L1.json"), "w"))
    mm = S.concept_map("L1")
    chk("a map mended by hand is used, and cards it leaves out are still placed", mm[0]["name"] in ("FAKE by hand", "Other points of L1") and sum(len(x["cards"]) for x in mm) == 6, mm)
finally:
    runner.ClaudeCLI = real; shutil.rmtree(WORK, ignore_errors=True)
print("%d of %d" % (sum(ok), len(ok))); sys.exit(0 if all(ok) else 1)
