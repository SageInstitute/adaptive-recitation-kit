"""math_marks.py: what the runner marks itself when an answer carries symbols, numbers or a term many cards share
(12-15-26, before the statistics set). No model is called: a stand-in records each call. FAKE cards, made and removed.

    python3 tests/math_marks.py
"""
import os, sys, tempfile, shutil, zipfile, datetime as dt
KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, KIT)
import runner
WORK = tempfile.mkdtemp(prefix="math-marks-", dir=(os.makedirs(os.path.expanduser("~/.cache"), exist_ok=True), os.path.expanduser("~/.cache"))[1])
ok = []
def chk(name, cond, detail=""): ok.append(bool(cond)); print(("PASS " if cond else "FAIL ") + name + ((" | " + str(detail)[:400]) if not cond else ""))
class Fake(runner.ClaudeCLI):
    def __init__(self): super().__init__("fake"); self.n = 0
    def reply(self, system, messages):
        if "copy editor" in system: return "CLEAN"
        self.n += 1; return "correct"
T = "repeated-measures t-test"
s = os.path.join(WORK, "FAKE stats"); os.makedirs(os.path.join(s, "materials"))
open(os.path.join(s, "manifest.md"), "w").write("# FAKE stats\n\n- course: FAKE\n- mode: study\n- exam: %s\n- units: L1\n- crash: yes\n" % (dt.date.today() + dt.timedelta(days=9)).isoformat())
open(os.path.join(s, "materials", "L1 bank.md"), "w").write("\n".join("**L1-%02d** · tier 1 · short · slide 1\n- Q: FAKE study %d measures the same people twice. Which test?\n- A: A %s.\n- Source: slide 1: \"same people measured twice\"\n" % (i, i, T) for i in (1, 2, 3)))
try:
    x = runner.Session.__new__(runner.Session); x.right_said = {}
    def own(key, ans): return x.settle({"id": "X", "a": key}, ans) is not None
    for key, ans in (("df = n − 1", "df = n + 1"), ("p < .05", "p > .05"), ("-1.5", "1.5"), ("H0: μ = 100", "H0: μ ≠ 100"), ("H0: μ = 100", "H0: σ = 100"),
                     ("s² = SS / (n − 1)", "s = SS / (n - 1)"), ("k − 1", "N − 1"), ("2.5", "25")):
        chk("the runner does not mark %r right for the key %r" % (ans, key), not own(key, ans))
    for key, ans in (("df = n − 1", "df=n-1"), ("2.5", "2.5"), ("t(18) = 2.10", "t(18)=2.10"), ("A repeated-measures t-test.", T)):
        chk("the runner still marks %r right for the key %r" % (ans, key), own(key, ans))
    x.right_said = {"X": {runner.said_key("df = n − 1")}}
    chk("a right answer with a minus is not a repeat of the same answer with a plus", x.settle({"id": "X", "a": "the sample size less one"}, "df = n + 1") is None)
    m = Fake(); S = runner.Session(runner.Box(s, mode="study"), m, 200000, rows=False); S.open_session()
    for _ in range(8):
        if S.open: break
        miss = [i for i in S.materials_check()["missing"] if i not in S.waived]
        if not miss: break
        S.turn("waive " + miss[0])
    first = S.open["card"]["id"]; S.turn(T); second = S.open["card"]["id"]; out = S.turn(T)
    chk("one term that answers two cards is graded on the second", second != first and "word for word" not in out and S.open and S.open["card"]["id"] not in (first, second), out)
    long_ = "the same people are measured at two times so the scores are not independent of each other"
    third = S.open["card"]["id"]; S.scored[runner.said_key(long_)] = first; out = S.turn(long_)
    chk("a long answer sent again to another card is still caught", "word for word" in out and S.open["card"]["id"] == third, out)
    p = os.path.join(WORK, "x.docx")
    with zipfile.ZipFile(p, "w") as z: z.writestr("word/document.xml", "<w:p><w:r><w:t>t(</w:t></w:r><w:r><w:t>39</w:t></w:r><w:r><w:t>) = 1.</w:t></w:r><w:r><w:t>15 &amp; p &lt; .05</w:t></w:r></w:p><w:p><w:r><w:t>one</w:t><w:tab/><w:t>two</w:t></w:r></w:p>")
    t = runner.read_text(p) or ""
    chk("a Word file's split words and numbers are read whole", "t(39) = 1.15 & p < .05" in t and "one\ttwo" in t, repr(t))
finally:
    shutil.rmtree(WORK, ignore_errors=True)
print("%d of %d" % (sum(ok), len(ok))); sys.exit(0 if all(ok) else 1)
