"""course_states.py: the course's side of a set (course.py, 11-18-26) and the app's kept sessions, on a set the test
writes itself. No model is called: a scripted one stands in, and a scripted reading stands in for a picture's.

    python3 tests/course_states.py
"""
import json, os, shutil, sys, tempfile, threading, time, urllib.request, urllib.parse
KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KIT)
import runner, analyze, course, app as appmod

WORK = tempfile.mkdtemp(prefix="course-", dir=os.path.expanduser("~/.cache") if os.path.isdir(os.path.expanduser("~/.cache")) else None)
ok = []
def chk(name, cond, detail=""):
    ok.append(bool(cond)); print(("PASS " if cond else "FAIL ") + name + ((" | " + str(detail)) if detail and not cond else ""))

class Fake:
    label = "fake"
    def __init__(self): self.script, self.seen = [], []
    def reply(self, system, messages):
        self.seen.append((system, messages)); return self.script.pop(0)
fake = Fake()
seen_pics = []
def fake_see(model, paths, instruction, timeout=600):
    seen_pics.append(paths); return fake.script.pop(0)
course.see = fake_see

lib = os.path.join(WORK, "lib")
A = appmod.App(lib, lambda: fake, 8192)
sid, err = A.new_set("FAKE Course", "FAKE Final", "2099-12-01")
box = A.sets()[sid]
mt = open(os.path.join(box, "manifest.md")).read()
chk("a new set's manifest has no units line until a unit is added", "units" not in mt, mt)
b = lambda: runner.Box(box)

# ---- every page of an empty set
d = course.course_map(b(), A.describe(sid)["units"])
chk("empty set: the map has no rows, no calendar and says no syllabus", d["rows"] == [] and not d["calendar"] and not d["syllabus"] and d["missing"] == [])
chk("empty set: no past quiz, no proof row", course.assessments(b()) == [] and course.proof(b())["units"] == [] and course.proof(b())["questions"] == 0)
chk("empty set: no labeling picture and none next", course.label_items(b()) == [] and course.next_label(b()) is None)
chk("empty set: no prompt", course.essays(b()) == {"prompts": [], "attempts": []})
chk("empty set: the card writer is shown no past question", course.past_block(b(), "L2") == {"text": "", "unit": 0, "other": 0, "unchecked": 0, "held": 0, "keys": []})
cal, err = course.read_calendar(b(), fake)
chk("empty set: reading the calendar says no syllabus and calls no model", cal is None and "No syllabus" in err and not fake.seen)

# ---- materials
SYL = "Course Syllabus\n" + "Schedule of the course. " * 30 + "\nWeek 1 8/26 Brain history. Kolb and Whishaw 2021 Chapter 1 Development of Neuropsychology.\nWeek 2 9/2 Hippocampus and memory. Rosenstein 2025 Regulatory issues.\nWeek 3 9/9 Exam.\n"
A.take(sid, "Course Syllabus.md", "syllabus", "", SYL.encode())
TR = "# Lecture 2\n\n" + "\n".join("[%d:%02d] %s" % (i // 60, i % 60, s) for i, s in enumerate([
    "the hippocampus consolidates new declarative memories into long term storage",
    "damage to the hippocampus produces anterograde amnesia which is the loss of new learning",
    "the amygdala attaches emotional weight to a memory and is not where the memory is stored",
    "procedural memory is spared in amnesia because it depends on the basal ganglia and cerebellum"] * 3))
A.take(sid, "L2 lecture transcript.md", "transcript", "L2", TR.encode())
open(os.path.join(box, "materials", "L2 Bank (pass).md"), "w").write(
    "# bank L2\n\n**L2-01** · tier 2 · short · slide 1\n- Q: What does the hippocampus consolidate?\n- A: New declarative memories into long-term storage.\n- Source: [0:00] \"the hippocampus consolidates new declarative memories\"\n\n"
    "**L2-02** · tier 2 · short · slide 1\n- Q: What does hippocampal damage produce?\n- A: Anterograde amnesia.\n- Source: [0:01] \"damage to the hippocampus produces anterograde amnesia\"\n")

# ---- the calendar
fake.script = ["not json at all"]
cal, err = course.read_calendar(b(), fake)
chk("a calendar reply that is not JSON keeps nothing and says so", cal is None and "Nothing was kept" in err and course.calendar(b()) is None)
fake.script = [json.dumps({"weeks": [
    {"week": 1, "date": "2026-08-26", "topic": "Brain history", "readings": [{"name": "Kolb and Whishaw 2021, Chapter 1 (Development of Neuropsychology)"}, {"name": "Invented Author 1999, Chapter 40 (Zebrafish Genomics)"}]},
    {"week": 2, "date": "2026-09-02", "topic": "Hippocampus and memory", "readings": [{"name": "Rosenstein 2025 (Regulatory issues)", "optional": True}]},
    {"week": 3, "date": "2026-09-09", "topic": "Exam", "meets": False},
    {"week": "x", "topic": "junk row"}], "forms": {"Final Exam": "essays and labeling"}})]
cal, err = course.read_calendar(b(), fake)
chk("the calendar keeps three weeks and drops the row with no week number", cal and [w["week"] for w in cal["weeks"]] == [1, 2, 3])
chk("a reading the syllabus does not hold is dropped and counted", cal and len(cal["weeks"][0]["readings"]) == 1 and cal["dropped"] == 1)
M = course.course_map(b(), A.describe(sid)["units"])
r1, r2, r3 = M["rows"]
keys = [m["key"] for m in M["missing"]]
chk("week 1, held on a past date and not in the set: slides, transcript and notes are each listed missing", {"L1 slides", "L1 transcript", "L1 notes"} <= set(keys))
chk("week 2 holds a transcript and cards: only slides and notes are missing", r2["transcript"] and r2["cards"] == 2 and "L2 transcript" not in keys and "L2 slides" in keys)
chk("a week with no class asks for nothing", r3["meets"] is False and r3["lacks"] == [])
chk("an assigned reading not held is listed; an optional one is not", any(k.startswith("reading kolb") for k in keys) and not any("rosenstein" in k for k in keys))
course.dismiss(b(), "L1 notes")
M = course.course_map(b(), A.describe(sid)["units"])
chk("'I don't have it' takes the line off the missing list and keeps it under what was said", "L1 notes" not in [m["key"] for m in M["missing"]] and [s["key"] for s in M["said"]] == ["L1 notes"])
course.dismiss(b(), "L1 notes", on=False)
chk("asking for it again puts it back", "L1 notes" in [m["key"] for m in course.course_map(b(), A.describe(sid)["units"])["missing"]])

# ---- what was said in class
chk("no practical document: nothing said in class, no error", course.said_in_class(os.path.join(WORK, "nowhere")) == [] and course.said_in_class(None) == [])
os.makedirs(os.path.join(WORK, "crs"))
open(os.path.join(WORK, "crs", "Practical — exams, homework, highlights.md"), "w").write("# Practical\n\n## L13 · Topic\n\n- **Homework** · read it (L13-P1)\n- **Exam** · Know the difference between A and B. [A 65:30 \"You're going to get a question about this\"] (L13-P12)\n")
S_ = course.said_in_class(os.path.join(WORK, "crs"))
chk("an Exam entry is kept with its lecture and its quote; homework is not listed", len(S_) == 1 and S_[0]["unit"] == "L13" and S_[0]["text"] == "Know the difference between A and B." and S_[0]["quotes"][0]["at"] == "A 65:30")

# ---- past questions
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
chk("a past quiz with no name is refused in words", "needs a name" in A.take(sid, "a.png", "assessment", "", PNG))
A.take(sid, "shot 1.png", "assessment", "Quiz 1", PNG); A.take(sid, "shot 2.png", "assessment", "Quiz 1", PNG)
L = course.assessments(b())
chk("two files filed under one past quiz, none read", len(L) == 1 and L[0]["files"] == 2 and L[0]["unread"] == 2 and L[0]["items"] == 0)
chk("aligning before anything is read is refused in words", "No question has been read" in course.align(b(), "Quiz 1", fake))
fake.script = [json.dumps([{"file": "shot 1.png", "n": 1, "form": "mc", "question": "Which structure consolidates new declarative memories?", "choices": ["amygdala", "hippocampus"], "correct": "hippocampus"},
                           {"file": "shot 2.png", "n": 2, "form": "short", "question": "What is the role of the amygdala in memory?"},
                           {"file": "shot 2.png", "n": 3, "form": "tf", "question": "Procedural memory is lost in amnesia."}, {"question": ""}])]
line = course.read_assessment(b(), "Quiz 1", fake)
L = course.assessments(b())[0]
chk("three questions read, the empty entry dropped, every file marked read", L["items"] == 3 and L["unread"] == 0 and L["waiting"] == 3, line)
chk("reading again reads nothing twice", "Every file" in course.read_assessment(b(), "Quiz 1", fake) and course.assessments(b())[0]["items"] == 3)
chk("no question counts before a press: aligning is refused", "marked as read right" in course.align(b(), "Quiz 1", fake))
course.confirm(b(), "Quiz 1", "q1", True); course.confirm(b(), "Quiz 1", "q2", True); course.confirm(b(), "Quiz 1", "q3", False)
fake.script = [json.dumps([{"item": "q1", "verdict": "covered", "card": "L2-01", "unit": "L2", "why": "same fact"},
                           {"item": "q2", "verdict": "partly", "card": "L9-77", "unit": "L2", "why": "a card that does not exist"},
                           {"item": "q3", "verdict": "covered", "card": "L2-02", "why": "read wrong, must not count"},
                           {"item": "q9", "verdict": "covered", "card": "L2-01"}])]
line = course.align(b(), "Quiz 1", fake)
al = json.load(open(os.path.join(course.assess_dir(b(), "Quiz 1"), "align.json")))
rows = {r["item"]: r for r in al["rows"]}
chk("a verdict naming a card not in the bank is counted as not covered", rows["q2"]["verdict"] == "not" and rows["q2"]["card"] is None and "not in the bank" in line)
chk("a question pressed as read wrong and one never read get no row", set(rows) == {"q1", "q2"})
P = course.proof(b())
chk("the proof counts two real questions on L2: one covered, one not", P["questions"] == 2 and P["units"][0]["result"] == {"covered": 1, "partly": 0, "not": 1} and not P["units"][0]["unproven"])
open(os.path.join(box, "materials", "L2 Bank (pass).md"), "a").write("\n**L2-03** · tier 3 · short · slide 1\n- Q: What is spared in amnesia?\n- A: Procedural memory.\n- Source: [0:03] \"procedural memory is spared in amnesia\"\n")
chk("after a card is added the comparison is shown as older than the cards", course.assessments(b())[0]["stale"] is True)
one = course.assessment(b(), "Quiz 1")
chk("one past quiz as the page needs it: each item with its picture and its row", len(one["items"]) == 3 and one["items"][0]["picture"] == "shot 1.png" and one["items"][0]["align"]["card_q"])

# ---- past questions in front of the card writer (runner v0.17)
pb = course.past_block(b(), "L2")
chk("the writer is shown the unit's two questions; the one pressed as read wrong is left out", pb["unit"] == 2 and pb["other"] == 0 and pb["unchecked"] == 0 and "Procedural memory is lost" not in pb["text"] and "consolidates new declarative" in pb["text"])
pb = course.past_block(b(), "L2", hold=["Quiz 1::q1"])
chk("a held-back question is not shown and is counted", pb["unit"] == 1 and pb["held"] == 1 and "consolidates new declarative" not in pb["text"])
pb = course.past_block(b(), "L5")
chk("a unit no question belongs to is shown the others only for how they are asked, and told so", pb["unit"] == 0 and pb["other"] == 2 and "no past question has been judged to belong to it" in pb["text"])
course.confirm(b(), "Quiz 1", "q2", None)
chk("a question not yet pressed is shown and counted as unchecked", course.past_block(b(), "L2")["unchecked"] == 1)
course.confirm(b(), "Quiz 1", "q2", True)
A.take(sid, "L2 Slides.md", "slides", "L2", ("# Lecture 2 slides\n\n" + "Slide 1: the hippocampus consolidates new declarative memories. " * 12).encode())
s2 = runner.Session(b(), fake, 200000, unit="L2", mode="study"); s2.open_session()
s2.pass_extra = course.past_block(b(), "L2")
n0 = len(fake.seen)
fake.script = ["=== deck ===\n## Map\ncourse position: not known\n\n## Memory\nthe hippocampus", "=== bank ===\nTiers rest on the lecture alone: test.\n\n**L2-01** · tier 3 · short · slide 1\n- Q: What consolidates new declarative memories?\n- A: The hippocampus.\n- Source: slide 1: \"the hippocampus consolidates new declarative memories\"\n"]
out = s2.lecture_pass("L2")
calls = fake.seen[n0:]
chk("the pass check says the past questions were opened", "past questions yes (2 of this unit, 0 of other units)" in out, out[:600])
chk("both calls of the pass carry the questions and what they are for", len(calls) == 2 and all("=== PAST QUESTIONS ===" in c[0] and "What is the role of the amygdala in memory?" in c[0] for c in calls), len(calls))
pl = [json.loads(l) for l in open(os.path.join(box, "session_log.jsonl")) if '"type": "pass"' in l][-1]
chk("the pass line in the log records what was shown", pl["opened"]["past"] == {"unit": 2, "other": 0, "unchecked": 0, "held": 0}, pl["opened"])
s3 = runner.Session(b(), fake, 200000, unit="L2", mode="study"); s3.open_session()
n0 = len(fake.seen); fake.script = ["=== deck ===\n## Map\n\n## Memory\nx", "=== bank ===\n**L2-01** · tier 3 · short · slide 1\n- Q: What consolidates new declarative memories?\n- A: The hippocampus.\n- Source: slide 1: \"the hippocampus consolidates new declarative memories\"\n"]
out = s3.lecture_pass("L2")
chk("a pass with no past question says so and carries no such block", "past questions no" in out and not any("PAST QUESTIONS ===" in c[0] for c in fake.seen[n0:]))

t, n = runner.unframe_stems("- Q: Who wrote it, per this slide?\n- A: per the slides, him\n- Q: Per the slides, what gives it color?\n- Q: What is a slide rule?\n")
chk("a question framed by the slide loses the phrase; an answer line and a question that only holds the word are untouched", n == 2 and "- Q: Who wrote it?" in t and "- Q: What gives it color?" in t and "- A: per the slides, him" in t and "slide rule" in t, t)

# ---- a studied unit's cards are added to, never replaced
chk("a unit no card of which is in the log is not studied", course.studied(b(), "L2") is False)
open(os.path.join(box, "session_log.jsonl"), "a").write(json.dumps({"type": "row", "card": "L2-01", "correct": True}) + "\n")
chk("one answered card makes the unit studied; the pass's own lines do not", course.studied(b(), "L2") is True and course.studied(b(), "L9") is False)
bp = os.path.join(box, "materials", "L2 Bank (pass).md"); oldp = os.path.join(WORK, "old bank.md")
open(bp, "w").write("# bank L2\n\n**L2-01** · tier 2 · short · slide 1\n- Q: What does the hippocampus consolidate?\n- A: New declarative memories into long-term storage.\n- Source: s\n\n"
                    "**L2-02** · tier 2 · short · slide 1\n- Q: What does hippocampal damage produce?\n- A: Anterograde amnesia.\n- Source: s\n\n**L2-03** · tier 3 · short · slide 1\n- Q: What is spared in amnesia?\n- A: Procedural memory.\n- Source: s\n")
shutil.copy2(bp, oldp); before = open(bp).read()
open(bp, "w").write("Tiers rest on the lecture alone: test.\n\n**L2-01** · tier 3 · short · slide 1\n- Q: What does the hippocampus consolidate?\n- A: Something else entirely.\n- Source: s\n\n"
                    "**L2-02** · tier 3 · short · slide 2\n- Q: Which structure attaches emotional weight to a memory?\n- A: The amygdala.\n- Source: [0:02] \"the amygdala attaches emotional weight\"\n- After: L2-01\n")
k, a_, sm = course.merge_bank(oldp, bp)
mc = {c["id"]: c for c in runner.parse_bank(bp)[0]}
chk("merging keeps every old card as it was, adds the new question under the next free number, and leaves out the one already asked",
    (k, a_, sm) == (3, 1, 1) and open(bp).read().startswith(before.rstrip("\n")) and mc["L2-01"]["a"].startswith("New declarative") and mc["L2-04"]["q"].startswith("Which structure attaches") and not mc["L2-04"]["after"], (k, a_, sm, list(mc)))

# ---- a rewrite that comes back with no card costs nothing
had = len(runner.parse_bank(bp)[0])
fake.script = ["=== deck ===\n## Map\n\nUncovered: everything", "=== bank ===\nTiers rest on the lecture alone: test.\n\n**Terms**\nnone found\n", "=== bank ===\n**Terms**\nnone found\n"]
chk("cards written again is taken as a job", A.make_cards(sid, "L2") is None)
for _ in range(100):
    if A.jobs[sid][-1]["state"] != "working": break
    time.sleep(0.1)
chk("a rewrite that brings no new card leaves every card the lecture had, and the note claims none written", A.jobs[sid][-1]["state"] == "done" and len(runner.parse_bank(bp)[0]) == had and had >= 3 and "cards written" not in A.jobs[sid][-1]["note"], A.jobs[sid][-1])

chk("a challenge to how a card is built is a dispute, never an attempt; a plain answer is not",
    runner.DISPUTE.search("I challenge the answer on the grounds of poor question construction and model logic.") and runner.DISPUTE.search("the question is illogical") and not runner.DISPUTE.search("Parkinson's disease, a resting tremor"))

pp = os.path.join(WORK, "probe bank.md")
open(pp, "w").write("**L7-01** · tier 1 · list · slide 1\n- Q: What does TRAP stand for?\n- A: x\n- Source: s\n- Probe: a cue-free stem \u2192 the acronym\n\n**L7-02** · tier 1 · short · slide 1\n- Q: q\n- A: x\n- Source: s\n- Probe: Which pathway runs from the occipital lobe to the parietal lobe? \u2192 dorsal\n")
pc = runner.parse_bank(pp)[0]
chk("a probe that is the layout's own words is no probe; a real one stands", pc[0]["probe"] == "" and pc[0]["cue_free"] is False and pc[1]["probe"].startswith("Which pathway") and pc[1]["cue_free"] is True)
pq = os.path.join(WORK, "probe bank 2.md")
open(pq, "w").write("**L7-01** \u00b7 tier 1 \u00b7 short \u00b7 slide 1\n- Q: q one?\n- A: x\n- Source: s\n- Probe: a patient speaks in a flat voice with normal words \u2192 what construct is assessed? \u2192 prosody [1:00]\n\n**L7-02** \u00b7 tier 1 \u00b7 short \u00b7 slide 1\n- Q: q two?\n- A: x\n- Source: s\n- Probe: a patient denies a clear deficit after a stroke \u2192 anosognosia\n")
pc2 = runner.parse_bank(pq)[0]
chk("a probe written case, question, answer keeps its question in the stem", pc2[0]["probe"].split("\u2192")[0].strip().endswith("what construct is assessed?") and pc2[0]["probe"].count("\u2192") == 1 and pc2[0]["probe"].endswith("prosody [1:00]"))
chk("a probe that asks nothing is not posed", pc2[1]["probe"] == "" and pc2[1]["cue_free"] is False)

sx = runner.Session(b(), fake, 200000, unit="L2", mode="study")
shown = sx.plain("no\nwording: off\n\nThe point is missing.")
chk("a wording line that names no term is not shown", "Wording" not in shown and "The point is missing." in shown, shown)
shown = sx.plain("partly\nwording: off \u2014 anterograde\n\nx")
chk("a wording line that names its term shows the term", "Wording: the term off is anterograde" in shown, shown)
chk("the instructor's own wording still reads as before", "Wording: the instructor's own" in sx.plain("correct\nwording: exact\n\nx"))

chk("the grader's echo of the card's format is not shown", "[short]" not in sx.plain("correct\n\n[short]") and "[list]" not in sx.plain("correct\nwording: exact\n\n[list]\n"))
chk("per the lecture comes out of a question as per the slides does", runner.unframe_stems("- Q: What proportion have it, per the lecture?\n")[0] == "- Q: What proportion have it?\n")
chk("per the video and per the clip come out too", runner.unframe_stems("- Q: Per the video, where does it come from?\n- Q: What is it, per the clip?\n")[0] == "- Q: Where does it come from?\n- Q: What is it?\n")

# ---- labeling
chk("a picture named neither blank nor labeled is refused in words", "ends in" in A.take(sid, "brain.png", "label", "", PNG))
A.take(sid, "Q6 brainstem blank.png", "label", "", PNG)
it = course.label_items(b())[0]
chk("an unnamed picture alone is listed and not ready", it["item"] == "Q6 brainstem" and it["blank"] and not it["named"] and not it["ready"])
chk("reading a key with no named picture is refused in words", "No named picture" in course.read_key(b(), "Q6 brainstem", fake))
A.take(sid, "Q6 brainstem labeled.png", "label", "", PNG)
fake.script = [json.dumps({"asks": "Name this structure", "answers": [{"mark": "pin", "name": "lateral geniculate nucleus (LGN)", "status": "inferred"}]})]
course.read_key(b(), "Q6 brainstem", fake)
it = course.label_items(b())[0]
chk("the key is read, marked inferred, and not ready until pressed", it["key"]["answers"][0]["status"] == "inferred" and it["key"]["ok"] is None and not it["ready"])
out, err = course.answer_label(b(), "Q6 brainstem", {"pin": "LGN"})
chk("answering before the key is pressed is refused", out is None and "no key you have pressed" in err)
course.set_key(b(), "Q6 brainstem", it["key"]["answers"], ok=True)
k = course.label_items(b())[0]["key"]["answers"][0]
chk("exact name is correct", course.grade_label("Lateral geniculate nucleus", k) == ("correct", "exact"))
chk("the abbreviation in the key's parentheses is correct", course.grade_label("lgn", k)[0] == "correct")
chk("a recognizable misspelling is correct and marked as one", course.grade_label("lateral geniculite nucleous", k) == ("correct", "spelling"))
chk("another structure is wrong", course.grade_label("medial geniculate nucleus", k)[0] == "wrong" or course.grade_label("superior colliculus", k)[0] == "wrong")
chk("a neighbouring name one word off is not taken as a misspelling", course.grade_label("superior colliculus", k)[0] == "wrong")
chk("a different structure sharing two words is wrong, not a misspelling", course.grade_label("medial geniculate nucleus", k)[0] == "wrong")
chk("a name one prefix away is wrong, not a misspelling", course.grade_label("epithalamus", {"name": "thalamus", "also": []})[0] == "wrong" and course.grade_label("hypothalamus", {"name": "thalamus", "also": []})[0] == "wrong")
chk("one letter off a long word is a misspelling", course.grade_label("substantia niagra", {"name": "substantia nigra", "also": []}) == ("correct", "spelling"))
u_ = course.unique_marks([{"mark": "pin", "name": "a"}, {"mark": "pin", "name": "b"}, {"mark": "3", "name": "c"}])
chk("two unnumbered pins get a mark each; a numbered one keeps its number", [x["mark"] for x in u_] == ["pin a", "pin b", "3"])
chk("a pin's place is kept only when it is words of position", course.place_only("the pin at the top left") == "the pin at the top left" and course.place_only("right side, on the cerebellum") == "" and course.place_only("frontal pole of the brain") == "")
chk("a blank is no answer", course.grade_label("  ", k)[0] == "no_answer")
out, err = course.answer_label(b(), "Q6 brainstem", {"pin": "superior colliculus"})
out2, err = course.answer_label(b(), "Q6 brainstem", {"pin": "LGN"})
it = course.label_items(b())[0]
chk("two tries logged: one wrong, one right, the last right", out["right"] is False and out2["right"] is True and it["tries"] == 2 and it["right"] == 1 and it["last_right"] is True)
ev, problems = analyze.load(os.path.join(box, "session_log.jsonl"))
chk("the analyzer reads a log holding label lines without a problem", not problems and len([e for e in ev if e["type"] == "label"]) == 2)

# ---- essays
pid, err = course.add_prompt(b(), "short", [])
chk("a prompt with no words is refused", pid is None)
pid, err = course.add_prompt(b(), "Explain how the hippocampus and the amygdala differ in their role in memory.", ["L2", "L77"])
E = course.essays(b())
chk("a prompt is kept with only the units the set holds", E["prompts"][0]["units"] == ["L2"] and E["prompts"][0]["source"] == "the instructor")
att, err = course.mark_essay(b(), pid, "too short", fake)
chk("an answer under twenty words is refused and no model is called", att is None and "Twenty words" in err)
ANS = ("The hippocampus consolidates new declarative memories into long term storage, so damage there stops new learning. "
       "The amygdala stores the memory itself and gives it emotional weight. Procedural memory depends on the frontal lobe alone.")
fake.script = [json.dumps({"points": [
    {"point": "the hippocampus consolidates declarative memory", "quote": "the hippocampus consolidates new declarative memories into long term storage", "unit": "L2", "status": "stated", "answer": "The hippocampus consolidates new declarative memories into long term storage"},
    {"point": "the amygdala does not store the memory", "quote": "is not where the memory is stored", "unit": "L2", "status": "contradicted", "answer": "words the learner never wrote"},
    {"point": "an invented point", "quote": "the thalamus gates all memory retrieval through the pulvinar", "unit": "L2", "status": "missing"},
    {"point": "bad status", "quote": "the hippocampus consolidates", "status": "excellent"}],
    "unsupported": [{"claim": "Procedural memory depends on the frontal lobe alone.", "note": "the lines name the basal ganglia and cerebellum"}],
    "model_answer": "An ideal essay would say ..."})]
att, err = course.mark_essay(b(), pid, ANS, fake)
chk("a point whose quoted line is not in the sources is left out and counted", att and len(att["points"]) == 2 and att["cut"] == 1, err)
chk("words given as the learner's that the learner did not write are not shown as theirs", att and att["points"][1]["answer"] == "" and att["points"][0]["answer"])
chk("the counts are of the kept points only", att and att["counts"] == {"stated": 1, "partly": 0, "missing": 0, "contradicted": 1})
chk("nothing of a model answer is kept", att and "model_answer" not in att and "ideal essay" not in json.dumps(att))
chk("the marker is told to write no essay", "give no model answer" in course.MARK_SYS and "no answers, no outlines" in course.PROMPT_SYS)
fake.script = ["garbage"]
att2, err = course.mark_essay(b(), pid, ANS, fake)
chk("an unreadable mark keeps nothing and says so", att2 is None and "Nothing was kept" in err and len(course.essays(b())["attempts"]) == 1)

# ---- a session kept across a restart
A2 = appmod.App(lib, runner.Stub, 8192)
live = A2.open(sid, "study"); A2.keep(sid)
live["s"].on_learner("waive all"); live["s"].on_learner("the hippocampus consolidates new declarative memories into long-term storage"); A2.keep(sid)
shown = [x["text"] for x in live["s"].shown]; posed = live["s"].posed
chk("an open session is written beside the set", os.path.isfile(os.path.join(box, ".session.pkl")))
A3 = appmod.App(lib, runner.Stub, 8192)
back = A3.restore()
s3 = A3.live.get(sid, {}).get("s")
chk("a new start of the app takes the session up with everything shown and the same open card", back == ["FAKE Final"] and s3 and [x["text"] for x in s3.shown] == shown and s3.posed == posed and (s3.open or {}).get("card", {}).get("id") == (live["s"].open or {}).get("card", {}).get("id"))
s3.on_learner("anterograde amnesia"); A3.keep(sid)
chk("the session taken up answers a turn", len(s3.shown) > len(shown))
old = runner.VERSION; runner.VERSION = "0.0-other"
A4 = appmod.App(lib, runner.Stub, 8192)
chk("a session kept by another version is left closed and its file removed", A4.restore() == [] and not os.path.isfile(os.path.join(box, ".session.pkl")))
runner.VERSION = old
live = A2.open(sid, "study"); A2.keep(sid); live["s"].on_learner("end"); live["s"].on_learner("end")
if not live["s"].closed: live["s"].finish()
A2.keep(sid)
chk("a finished session leaves no file", live["s"].closed and not os.path.isfile(os.path.join(box, ".session.pkl")))

# ---- over HTTP, as the page asks
import socket
s_ = socket.socket(); s_.bind(("127.0.0.1", 0)); port = s_.getsockname()[1]; s_.close()
threading.Thread(target=appmod.serve, args=(A, "127.0.0.1", port), daemon=True).start(); time.sleep(0.6)
U = "http://127.0.0.1:%d" % port
def get(path):
    try:
        r = urllib.request.urlopen(U + path, timeout=20); return r.status, r.read(), r.headers.get("Content-Type")
    except urllib.error.HTTPError as e:
        return e.code, e.read(), None
def post(path, body):
    try:
        r = urllib.request.urlopen(urllib.request.Request(U + path, data=json.dumps(body).encode(), method="POST"), timeout=20); return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)
for page in ("map", "past", "labels", "essays"):
    c, body, _ = get("/api/set/%s/%s" % (sid, page))
    chk("GET %s answers for the set and 404 for no set" % page, c == 200 and json.loads(body)["name"] == "FAKE Final" and get("/api/set/nope/%s" % page)[0] == 404)
c, body, ct = get("/pic/%s/label/%s" % (sid, urllib.parse.quote("Q6 brainstem blank.png")))
chk("a labeling picture is served as a picture", c == 200 and ct == "image/png" and body == PNG)
c, body, ct = get("/pic/%s/past/%s/%s" % (sid, urllib.parse.quote("Quiz 1"), urllib.parse.quote("shot 1.png")))
chk("a past question's picture is served", c == 200 and body == PNG)
chk("a path out of the folder is not served", get("/pic/%s/label/%s" % (sid, urllib.parse.quote("../../manifest.md", safe="")))[0] == 404 and get("/pic/%s/past/..%%2F..%%2Fmanifest.md" % sid)[0] == 404)
c, d = post("/api/set/%s/label_answer" % sid, {"item": "Q6 brainstem", "answers": {"pin": "lgn"}})
chk("POST label_answer returns the marks and the named picture", c == 200 and d["result"]["right"] and d["result"]["named"] == "Q6 brainstem labeled.png")
c, d = post("/api/set/%s/label_answer" % sid, {"item": "no such", "answers": {}})
chk("POST label_answer on no such picture is an error in words", c == 400 and "no key" in d["error"])
c, d = post("/api/set/%s/essay_mark" % sid, {"id": pid, "answer": ""})
chk("POST essay_mark with nothing written is an error in words", c == 400 and "Write the answer first" in d["error"])
c, d = post("/api/set/%s/past_confirm" % sid, {"name": "Quiz 1", "item": "rest", "ok": True})
chk("POST past_confirm 'rest' with nothing waiting is an error in words", c == 400)
fake.script = [json.dumps({"weeks": [{"week": 1, "date": "2026-08-26", "topic": "Brain history"}]})]
c, d = post("/api/set/%s/calendar" % sid, {})
for _ in range(40):
    if not any(j["state"] == "working" for j in A.jobs.get(sid, [])): break
    time.sleep(0.1)
chk("POST calendar runs as a job with its own line and ends done", c == 200 and A.jobs[sid][-1]["state"] == "done" and A.jobs[sid][-1]["line"] and "1 weeks" in A.jobs[sid][-1]["note"], A.jobs[sid][-1])
c, body, _ = get("/api/set/%s/progress" % sid)
chk("where it stands carries the proof", c == 200 and json.loads(body)["proof"]["questions"] == 2)

# ---- an open session takes in what reaches its set
A.open(sid, "learn", None)
n0 = A.state(sid)["cards"]
open(bp, "a").write("\n**L2-77** · tier 3 · short · slide 1\n- Q: What does the amygdala attach to a memory?\n- A: Emotional weight.\n- Source: s\n")
os.utime(bp, (time.time() + 5, time.time() + 5))
st1 = A.state(sid)
op0 = A.live[sid]["s"].open
chk("a card written while a session is open is in the session at its next look, with no restart", st1["cards"] == n0 + 1 and not st1["closed"], (n0, st1["cards"]))
chk("the card being asked is still the card being asked", (A.live[sid]["s"].open or {}).get("card", {}).get("id") == (op0 or {}).get("card", {}).get("id"))
chk("nothing changed means nothing is reloaded", A.sync(sid) is False)
A.live[sid]["s"].closed = True

shutil.rmtree(WORK)
chk("the FAKE library is removed", not os.path.exists(WORK))
print("%d of %d held" % (sum(ok), len(ok)))
sys.exit(0 if all(ok) else 1)
