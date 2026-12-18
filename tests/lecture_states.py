#!/usr/bin/env python3
"""lecture_states.py: lecture processing (lecture.py) through its states on a FAKE course in a temporary folder, with a
scripted model and a made-up PC result, so no model is called and the PC is not asked. Nothing real is touched.

    python3 -I tests/lecture_states.py [-v]
"""
import json, os, re, shutil, sys, tempfile, datetime as dt
KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KIT)
import lecture, runner, app as appmod
lecture.JOB_C = lecture.JOB_C.replace("The %s's questions" % lecture.LEARNER, "The Learner's questions"); lecture.LEARNER = "Learner"      # the fixture's word, whoever's Kit this is

ok = []
def chk(name, cond, detail=""):
    ok.append(bool(cond)); print(("PASS " if cond else "FAIL ") + name + ((" | " + str(detail)[:300]) if (detail and not cond) or "-v" in sys.argv else ""))


def make_pdf(path, pages):
    """A small real PDF, one page per list of lines, readable by pdftotext."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for lines in pages:
        esc = lambda t: t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = "BT /F1 18 Tf 50 480 Td " + " ".join("(%s) Tj 0 -26 Td" % esc(l) for l in lines) + " ET"
        objs.append("<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
        objs.append("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 720 540] /Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % len(objs))
        kids.append(len(objs))
    objs[1] = "<< /Type /Pages /Kids [%s] /Count %d >>" % (" ".join("%d 0 R" % k for k in kids), len(kids))
    out, offs = "%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out.encode("latin-1"))); out += "%d 0 obj\n%s\nendobj\n" % (i, o)
    x = len(out.encode("latin-1"))
    out += "xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + "".join("%010d 00000 n \n" % o for o in offs)
    out += "trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)
    open(path, "wb").write(out.encode("latin-1"))


class Scripted:
    """Answers each job by the label it is asked under; records what it was sent."""
    label = "scripted (no model)"
    def __init__(self, replies):
        self.replies, self.sent = replies, []
    def reply(self, system, messages):
        lab = messages[-1]["content"]
        self.sent.append((lab, system))
        for k, v in self.replies.items():
            if lab.startswith(k):
                return v
        return ""


T = tempfile.mkdtemp(prefix="FAKE-lecture-", dir=(os.makedirs(os.path.expanduser("~/.cache"), exist_ok=True), os.path.expanduser("~/.cache"))[1])
C = os.path.join(T, "Term", "FAKE Course")
LEC = os.path.join(C, "Lectures")
os.makedirs(os.path.join(LEC, "Recordings")); os.makedirs(os.path.join(C, "Syllabus"))
make_pdf(os.path.join(LEC, "L3 Slides.pdf"), [["Anxiety Scales FAKE"], ["Multidimensional Anxiety Scale for Children", "MASC 2 ages eight to nineteen"], ["Behavior Assessment System", "BASC 3 parent and teacher forms"]])
make_pdf(os.path.join(C, "Syllabus", "FAKE Syllabus.pdf"), [["Week 3 09/09 Anxiety scales FAKE", "Quiz Three due 9/16"]])
open(os.path.join(LEC, "L3 2026-09-09 Notes.md"), "w").write("FAKE notes\n[[Recording 20260909171247.m4a]]\n- MASC is for kids [focus on the MASC cutoffs]\n- see [A/03:00] and [a link](http://x)\n- I asked about the BASC teacher form\n")
for n in ("L3 Recording 1.m4a", "L3 Recording 2.m4a"):
    open(os.path.join(LEC, "Recordings", n), "wb").write(b"FAKE audio")
SET = os.path.join(C, "Directives", "FAKE set")
os.makedirs(os.path.join(SET, "materials"))
open(os.path.join(SET, "manifest.md"), "w").write("# FAKE set\n\n- course: FAKE Course\n- mode: study\n- units: L3\n- exam: 2026-12-09\n")
open(os.path.join(SET, "materials", "L3 — old — Transcript.md"), "w").write("# old FAKE transcript\n\n[00:01] old line\n")

RES = os.path.join(T, "pc")
os.makedirs(RES)
seg_a = [[1.0, 4.0, "Today we look at anxiety scales."], [5.0, 9.0, "The mask is the multidimensional anxiety scale for children."],
         [10.0, 14.0, "It covers ages eight to nineteen."], [15.0, 18.0, "Could you say more about the bask teacher form?"],
         [19.0, 24.0, "Yes, the BASC has parent and teacher forms."]]
seg_b = [[2.0, 6.0, "After the brake, quiz three is due next week."], [7.0, 11.0, "Make sure you know the cutoffs."]]
spk_a = [[0.5, 14.5, "SPEAKER_00"], [14.6, 18.2, "SPEAKER_01"], [18.5, 24.5, "SPEAKER_00"]]
result = {"whisper": "large-v3", "diarization": "community-1", "errors": [], "recordings": [
    {"file": "a.m4a", "duration": 30, "video": False, "words": [], "segments": seg_a, "speakers": spk_a,
     "speaker_talk": {"SPEAKER_00": 20.0, "SPEAKER_01": 3.6}, "voice_match": {"SPEAKER_00": 0.1, "SPEAKER_01": 0.71}, "frames": None, "frame_step": 5},
    {"file": "b.m4a", "duration": 12, "video": False, "words": [], "segments": seg_b, "speakers": [[1.0, 12.0, "SPEAKER_00"]],
     "speaker_talk": {"SPEAKER_00": 11.0}, "voice_match": {"SPEAKER_00": 0.12}, "frames": None, "frame_step": 5}]}
json.dump(result, open(os.path.join(RES, "result.json"), "w"))

JOB_A = "\n".join([
    '{"line": 1, "slide": 1, "on": "Anxiety Scales FAKE"}',
    '{"line": 2, "slide": 3, "on": "Multidimensional Anxiety Scale for Children"}',   # quoted words are on slide 2 only: moved there
    '{"line": 99, "slide": 2, "on": "x y z"}',                                          # no such line: dropped
    '{"fix": 2, "heard": "mask", "write": "MASC", "source": "slide 2"}',
    '{"fix": 4, "heard": "bask", "write": "BASC", "source": "slide 1"}',                # not on slide 1; on slide 3 -> said as from the syllabus? no: topic unless on slide named
    '{"fix": 3, "heard": "seventeen", "write": "eighteen", "source": "topic"}',         # not in the line: dropped
    '{"fix": 6, "heard": "brake", "write": "[unintelligible]", "source": "none"}',
    'not json'])
JOB_B = "\n".join([
    '{"kind": "deadline", "text": "Quiz three is due next week", "when": "next week", "cite": ["B 00:02 \\"quiz three is due next week\\""], "replaces": "L2-P1"}',
    '{"kind": "highlight", "text": "Know the cutoffs", "when": null, "cite": ["B 00:07 \\"this was never said\\""], "replaces": null}'])
JOB_C = """### Depth
- The MASC took the most time [A 00:05 "multidimensional anxiety scale for children"] [slide 2 "MASC 2 ages eight to nineteen"]
### Signals
- Know the cutoffs [B 00:07 "Make sure you know the cutoffs"]
### The Learner's questions
- He asked about the BASC teacher form; it has parent and teacher forms [A 00:15 "teacher form"] [notes "I asked about the BASC teacher form"]
### Key ideas
- A bullet with no citation at all
### In detail
- Ages eight to nineteen [A 00:10 "ages eight to nineteen"]"""
JOB_D = """=== PRACTICAL ===
{"kind": "deadline", "text": "Quiz three is due next week", "when": "next week", "cite": ["B 00:02 \\"quiz three is due next week\\""], "replaces": "L2-P1"}
{"kind": "highlight", "text": "Know the cutoffs", "when": null, "cite": ["B 00:07 \\"make sure you know the cutoffs\\""], "replaces": null}
{"kind": "exam", "text": "a reread point still cited wrongly", "when": null, "cite": ["slide 2 \\"words not on the slide\\""], "replaces": null}
=== IMPORTANT ===
### Depth
- The MASC took the most time [A 00:05 "multidimensional anxiety scale for children"] [slide 2 "MASC 2 ages eight to nineteen"]
### Signals
- Know the cutoffs [B 00:07 "Make sure you know the cutoffs"]
### The Learner's questions
- He asked about the BASC teacher form [A 00:15 "teacher form"] [notes "I asked about the BASC teacher form"]
### Key ideas
- Scales by age [syllabus "Anxiety scales FAKE"]
### In detail
- Ages eight to nineteen [A 00:10 "ages eight to nineteen"]
- Still unfound after the reread [A 00:10 "words nobody said"]"""

# ---- the bracket notes
pn = lecture.processor_notes(open(os.path.join(LEC, "L3 2026-09-09 Notes.md")).read())
chk("bracket notes are his notes for the processor; embeds, time stamps and links are not", pn == ["focus on the MASC cutoffs"], pn)

# ---- inputs, by the schema
inp = lecture.inputs(C, "L3")
chk("recordings by the schema, in part order", [os.path.basename(p) for p in inp["recordings"]] == ["L3 Recording 1.m4a", "L3 Recording 2.m4a"], inp["recordings"])
chk("the deck, the notes and the syllabus are found", inp["deck"].endswith("L3 Slides.pdf") and len(inp["notes"]) == 1 and inp["syllabus"].endswith(".pdf"), inp)
open(os.path.join(LEC, "Recordings", "L3 Zoom.mp4"), "wb").write(b"FAKE video")
used, unused = lecture.schema_recordings(C, "L3")
chk("a Zoom recording of the meeting is used before audio recordings, and the audio is said as not used",
    [os.path.basename(p) for p in used] == ["L3 Zoom.mp4"] and len(unused) == 2, (used, unused))
os.remove(os.path.join(LEC, "Recordings", "L3 Zoom.mp4"))
chk("pending names a lecture with recordings and no processing", lecture.pending(C) == ["L3"], lecture.pending(C))

# ---- no recording, and the PC away
st = lecture.process(C, "L9", model=Scripted({}), say=lambda x: None)
chk("a lecture with no recording stops in words", st["stage"] == "failed" and "no recording" in st["error"], st)
real_ready = lecture.transcriber.ready
lecture.transcriber.ready = lambda: (False, "the PC did not answer")
st = lecture.process(C, "L3", model=Scripted({}), say=lambda x: None)
chk("the PC away: the lecture waits and says why", st["stage"] == lecture.WAITING and "did not answer" in st["why"], st)
chk("a lecture waiting for the PC stays pending, so the next pass tries again", lecture.pending(C) == ["L3"])
lecture.transcriber.ready = real_ready

# ---- the run, from a made-up PC result
open(os.path.join(C, lecture.PRACTICAL), "w").write("# Practical — exams, homework, highlights\n\nFAKE Course. One running document for the course, a section per lecture; kept by lecture processing (Recitation Kit).\n\n## L2 · FAKE\n\n- **Deadline** · 9/9 · Quiz three due Tuesday [B 00:01 \"x\"] (L2-P1)\n")
M = Scripted({"job a": JOB_A, "job b": JOB_B, "job c": JOB_C, "job d": JOB_D})
log = []
st = lecture.process(C, "L3", from_result=RES, model=M, today=dt.date(2026, 11, 15), say=log.append)
chk("the run ends done", st["stage"] == "done", st.get("error") or st.get("log"))
c = st.get("counts", {})
labels = [x[0] for x in M.sent]
chk("five model calls: slide places, then misheard words, then b, c, d", labels[:2] == ["job a: slide places, L3", "job a: misheard words, L3"] and [l.split(":")[0] for l in labels[2:]] == ["job b", "job c", "job d"], labels)
chk("the word fixes read the slides the first call placed", "(from the talk)" in M.sent[1][1] and "THE JOB: MISHEARD WORDS" in M.sent[1][1], M.sent[1][1][-600:])
sysa = M.sent[0][1]
order = [sysa.find(h) for h in ("1. THE COURSE", "2. THE LECTURE'S TOPIC", "3. THE SLIDE DECK", "4. THE LEARNER'S CLASS NOTES", "5. THE TRANSCRIPT", "THE JOB: SLIDE PLACES")]
chk("every call opens with the materials in order: course, topic, deck, notes, then the transcript, then the job", all(o >= 0 for o in order) and order == sorted(order), order)
chk("the learner's notes for the processor reach the model as instructions", "THE LEARNER'S NOTES FOR THE PROCESSOR" in sysa and "focus on the MASC cutoffs" in sysa)
chk("with no picture, every line is open for slide places", sysa.count("\n1 ? [") == 1 and "? [00:05]" in sysa)
chk("job a: slide moves kept; quoted words found on one other slide move the mark there; a line out of range dropped",
    c.get("placed") == 2 and c["moves"]["found"] == 1 and c["moves"]["moved"] == 1 and c["moves"]["dropped"] >= 2, c.get("moves"))
chk("job a: corrections applied; a word not in its line dropped; one marked unintelligible", c.get("fixes") == 2 and c.get("unintelligible") == 1, c)
tr = open(os.path.join(LEC, c["transcript"])).read()
chk("the transcript carries the corrected words", "The MASC is the multidimensional" in tr and "the BASC teacher form" in tr and "After the [unintelligible], quiz three is due" in tr, tr[:600])
chk("a correction whose word is not on the slide named is said as from the slide it is on, else the syllabus, the notes or the topic",
    'heard "mask", written "MASC" (from slide 2)' in tr and 'heard "bask", written "BASC" (from slide 3)' in tr, re.findall(r"- \[.*", tr))
chk("speakers: the instructor by talk time, the learner by their voice, labelled at each change only",
    "[00:01] Instructor: Today" in tr and "[00:15] Learner: Could you" in tr and "[00:19] Instructor: Yes" in tr and "[00:10] It covers" in tr, tr)
chk("two recordings, each under its own heading with its length, times starting again",
    "## Recording A (L3 Recording 1.m4a, 00:30)" in tr and "## Recording B (L3 Recording 2.m4a, 00:12)" in tr)
chk("slide marks from the talk are written and said as from the talk", "▌ Slide 1 — Anxiety Scales FAKE (from the talk)" in tr and "▌ Slide 2 — Multidimensional Anxiety Scale for Children (from the talk)" in tr)
box = runner.Box(SET)
lec = box.lecture("L3")
chk("the Kit reads the processed transcript: lines, slides, both recordings", len(lec["lines"]) == 7 and lec["anchored"] and len(lec["recordings"]) == 2 and lec["lines"][1][2] == 2, (len(lec["lines"]), lec["recordings"], lec["lines"][:3]))
chk("filed in the set: the old transcript kept aside, the new one and the important-content section in its place",
    os.path.basename(box.find("L3", "transcript")) == c["transcript"] and box.find("L3", "important") and os.listdir(os.path.join(SET, "materials", ".kept")))
pd = open(os.path.join(C, lecture.PRACTICAL)).read()
chk("practical: the entry whose citation failed was fixed in the reread and kept; the one still failing was removed",
    "Quiz three is due next week" in pd and "Know the cutoffs" in pd and "still cited wrongly" not in pd and c["practical"] == 2 and c["practical_removed"] == 1, pd)
chk("practical: an earlier entry this lecture changes is marked replaced, not deleted", "Quiz three due Tuesday" in pd and "(L2-P1) **Replaced by L3-P1.**" in pd, pd)
chk("practical: one running document, sections in lecture order", pd.index("## L2") < pd.index("## L3"))
idoc = open(os.path.join(C, lecture.IMPORTANT)).read()
chk("important content: one running document, a section for the lecture with its five parts", "## L3" in idoc and all(h in idoc for h in ("### Depth", "### Signals", "### The Learner's questions", "### Key ideas", "### In detail")), idoc)
chk("important content: a point whose words are not found is removed after the reread; a fixed one stays",
    "Still unfound" not in idoc and "Scales by age" in idoc and "with no citation" not in idoc and c["important_removed"] == 1, idoc)
chk("the first check's failures were sent to the reread", "CITATIONS NOT FOUND" in M.sent[4][1] and "A bullet with no citation at all" in M.sent[4][1] and "this was never said" in M.sent[4][1])
chk("pending no longer names a lecture processed on these same recordings", lecture.pending(C) == [])

# ---- processed again
M2 = Scripted({"job a": "", "job b": '{"kind": "homework", "text": "Read chapter FAKE", "when": null, "cite": ["notes \\"MASC is for kids\\""], "replaces": null}', "job c": "### Depth\n- Again [A 00:05 \"anxiety scale for children\"]", "job d": "nothing in two parts"})
st = lecture.process(C, "L3", from_result=RES, model=M2, today=dt.date(2026, 11, 16), say=lambda x: None)
pd2, id2 = open(os.path.join(C, lecture.PRACTICAL)).read(), open(os.path.join(C, lecture.IMPORTANT)).read()
chk("processed again: only the lecture's own sections are replaced, the old ones kept aside, its replaced marks taken back",
    st["stage"] == "done" and "Read chapter FAKE" in pd2 and "Quiz three is due next week" not in pd2 and "Replaced by L3-P1" not in pd2 and "## L2" in pd2
    and "Again" in id2 and len(os.listdir(os.path.join(C, ".kept"))) == 2, (pd2, os.listdir(os.path.join(C, ".kept"))))
chk("a reread that does not come back in its two parts keeps the checked drafts", any("two parts" in l for l in st["log"]), st["log"])

# ---- the app
A = appmod.App(os.path.join(T, "Term"), lambda: Scripted({}), 200000)
sid = [k for k, v in A.sets().items() if v == SET][0]
u = [x for x in A.describe(sid)["units"] if x["unit"] == "L3"][0]
chk("the app shows the lecture's recordings and its processing", u["process"]["recordings"] == ["L3 Recording 1.m4a", "L3 Recording 2.m4a"] and u["process"]["state"]["stage"] == "done" and u["process"]["fresh"], u["process"])
said = A.take(sid, "phone.m4a", "recording", "L4", b"FAKE audio")
chk("a recording added in the app goes to the course's recordings under the schema", os.path.isfile(os.path.join(LEC, "Recordings", "L4 Recording 1.m4a")) and "Press Transcribe on L4" in said, said)
said = A.take(sid, "phone2.m4a", "recording", "L4", b"FAKE audio 2")
chk("a second recording of the lecture is part 2", os.path.isfile(os.path.join(LEC, "Recordings", "L4 Recording 2.m4a")), said)
err = A.start_process(sid, "L7")
chk("processing a lecture with no recording is refused in words", err and "No recording of L7" in err, err)
# a lecture processed in the course and not in the set
lecture.process(C, "L5", recordings=[os.path.join(LEC, "Recordings", "L4 Recording 1.m4a")], from_result=RES, model=M, today=dt.date(2026, 11, 15), say=lambda x: None)
cl = A.describe(sid)["course_lectures"]
chk("a lecture processed in the course and not in this set is offered", [x["unit"] for x in cl] == ["L5"], cl)
said, err = A.bring(sid, "L5")
b2 = runner.Box(SET)
chk("bringing it in adds the lecture to the set with its transcript and important content", not err and "L5" in b2.units() and b2.find("L5", "transcript") and b2.find("L5", "important"), (said, err))

# a model that stops (a timeout) leaves the lecture failed, never stuck at a stage
class Stops(Scripted):
    def reply(self, system, messages):
        raise TimeoutError("FAKE: the model timed out")
st = lecture.process(C, "L3", from_result=RES, model=Stops({}), into=os.path.join(T, "stops"), today=dt.date(2026, 11, 15), say=lambda x: None)
chk("a model that times out leaves the state failed with the reason", st["stage"] == "failed" and "timed out" in st.get("error", ""), st)
saved = json.load(open(os.path.join(T, "stops", ".processing", "L3.json")))
chk("and the failure is on disk for the app to show", saved["stage"] == "failed", saved)
# a segment in which the speaker changes is cut at the change, by the words' times
wr = {"recordings": [{"segments": [[0.0, 6.0, "sometimes I've used the mask okay so the scale"]],
      "words": [[0.0, 0.5, "sometimes"], [0.6, 0.9, "I've"], [1.0, 1.3, "used"], [1.4, 1.6, "the"], [1.7, 2.0, "mask"],
                [3.0, 3.3, "okay"], [3.4, 3.6, "so"], [3.7, 3.9, "the"], [4.0, 4.5, "scale"]],
      "speakers": [[0.0, 2.1, "SPEAKER_01"], [2.9, 6.0, "SPEAKER_00"], [3.65, 3.95, "SPEAKER_01"]],
      "speaker_talk": {"SPEAKER_00": 100.0, "SPEAKER_01": 2.4}, "voice_match": {}}]}
bl = lecture.build_lines(wr)
chk("a segment is cut where the speaker changes", [(round(l[1], 1), l[2], l[3]) for l in bl] == [(0.0, "sometimes I've used the mask", "Student"), (3.0, "okay so the scale", "Instructor")], bl)

# job a reads the talk in parts of at most 20 minutes (measured 11-15-26: 3 of 8 marked words fixed whole, 7 of 8 in parts)
long_ = [["A", t, "FAKE line at %d" % t, None] for t in range(0, 3000, 30)] + [["B", t, "FAKE B line", None] for t in range(0, 600, 30)]
cuts = lecture.pieces(long_)
chk("a 50-minute recording and a 10-minute one are read in three parts of at most 20 minutes, B after A",
    [(round(long_[a][1]), long_[a][0]) for a, b in cuts] == [(0, "A"), (1200, "A"), (2400, "A")] and cuts[-1][1] == len(long_), cuts)
pl, fx, mv = {}, [], {"dropped": 0, "found": 0, "moved": 0, "unfound": 0, "blank": 0, "off": 0}
lecture.place_or_fix({"fix": 5, "heard": "FAKE", "write": "FAKED", "source": "topic"}, 40, 80, long_, set(), {}, {}, "", "", pl, fx, mv)
chk("a word a part names outside its own lines is dropped", fx == [] and mv["dropped"] == 1, (fx, mv))
num = lecture.numbered(long_[40:42], {}, {}, set(), start=40)
chk("a part keeps the whole transcript's line numbers and says where it begins", num.startswith("--- recording A, from 20:00 ---\n41 [20:00]"), num)

# a lecture that stopped goes on from where it was (12-16-26)
class Drops(Scripted):
    def reply(self, system, messages):
        if messages[-1]["content"].startswith("job c") and not getattr(self, "back", False): raise ConnectionResetError("FAKE crash")
        return Scripted.reply(self, system, messages)
INTO = os.path.join(T, "again"); D1 = Drops({"job a": JOB_A, "job b": JOB_B, "job c": JOB_C, "job d": JOB_D})
go = lambda: lecture.process(C, "L3", from_result=RES, model=D1, into=INTO, today=dt.date(2026, 11, 15), say=lambda x: None)
s1 = go(); n1 = [l for l, _ in D1.sent]; D1.back = True; D1.sent.clear(); s2 = go(); n2 = [l for l, _ in D1.sent]
chk("a lecture that stopped goes on from its last finished call", s1["stage"] == "failed" and s2["stage"] == "done" and any(l.startswith("job b") for l in n1) and not any(l.startswith(("job a", "job b")) for l in n2) and any(l.startswith("job c") for l in n2), (s1["stage"], n1, s2["stage"], n2))
D1.sent.clear(); go(); chk("and once done nothing is kept: the next run asks everything", any(l.startswith("job a") for l, _ in D1.sent) and not [f for f in os.listdir(os.path.join(INTO, ".processing")) if "calls" in f], os.listdir(os.path.join(INTO, ".processing")))

# the picture read at every change (12-16-26): words on one background told apart, a strip of faces, quick passes, an older result
import random
sa = lecture._anchor_module()
rnd = random.Random(7)
def page(n):
    px = bytearray([250] * (sa.SW * sa.SH))
    for y in range(22):
        for x in range(sa.SW):
            px[y * sa.SW + x] = 90 + (x * 60) // sa.SW
    r = random.Random(n)
    for line in range(6):
        for x in range(12, 12 + r.randint(30, 120)):
            for y in (30 + line * 9, 31 + line * 9):
                if r.random() < .8: px[y * sa.SW + x] = 60
    return bytes(px)
def frame(px, faces=False):
    out = bytearray(sa.FW * sa.FH)
    for y in range(sa.FH):
        for x in range(sa.FW):
            out[y * sa.FW + x] = px[(y * sa.SH // sa.FH) * sa.SW + x * sa.SW // sa.FW]
            if faces and x < 30 and 30 < y < 100: out[y * sa.FW + x] = 20 + (x * y) % 90
    return bytes(out)
DECK = [page(n) for n in range(8)]
asp = 1920 * 0.78 / 1200
got = [m[0] for m in sa.match([frame(p) for p in DECK], DECK, asp, 0.75, 0.03)]
chk("slides of words on one background are told apart", got == list(range(8)), got)
got = [m[0] for m in sa.match([frame(p, True) for p in DECK], DECK, asp, 0.75, 0.03)]
chk("and with a strip of faces over the left edge", got == list(range(8)), got)
noise = bytes(rnd.randrange(256) for _ in range(sa.FW * sa.FH))
chk("a picture of no slide is given none", sa.match([noise], DECK, asp, 0.75, 0.03)[0][0] is None)
M = lambda *xs: [(x, 1, 0) for x in xs]
a_, p_ = sa.holds(M(0, 1, 2, None, 2, 3), [0, 10, 10.5, 14, 15, 20], 30)
chk("a slide held is marked when it came; one gone in half a second is listed; a blink does not break a slide", a_ == [(0, 0), (10.5, 2), (20, 3)] and p_ == [(10, 1)], (a_, p_))
FR = tempfile.mkdtemp(prefix="fake-frames-")
seq_ = [frame(DECK[n]) for n in (0, 1, 2)]
open(os.path.join(FR, "a.gray"), "wb").write(b"".join([seq_[0]] * 3 + [seq_[2]] * 3))
open(os.path.join(FR, "a.chg.gray"), "wb").write(b"".join(seq_))
keep = sa.slide_grids, lecture._anchor_module
sa.slide_grids = lambda pdf: (DECK, ["t"] * 8); lecture._anchor_module = lambda: sa
import subprocess as sp_
run_ = sp_.run; lecture.subprocess.run = lambda *a, **k: type("R", (), {"stdout": "Page size: %s x 100" % (asp * 100)})()
new_ = {"recordings": [{"duration": 30, "frames": "a.gray", "frame_step": 5, "changes": "a.chg.gray", "change_times": [0.0, 12.0, 15.0]}]}
old_ = {"recordings": [{"duration": 30, "frames": "a.gray", "frame_step": 5}]}
n_, o_ = lecture.picture_marks(new_, FR, "x")["A"], lecture.picture_marks(old_, FR, "x")["A"]
cut_ = dict(new_["recordings"][0], change_times=[0.0, 12.0])
c_ = lecture.picture_marks({"recordings": [cut_]}, FR, "x")["A"]
lecture.subprocess.run = run_; sa.slide_grids, lecture._anchor_module = keep
chk("a slide up for three seconds is marked from the changes, at its second", n_["anchors"] == [(0.0, 1), (12.0, 2), (15.0, 3)] and n_["seen"] == 3, n_)
chk("a result made before is still read, every five seconds", o_["anchors"] == [(0, 1), (15, 3)], o_)
chk("pictures and times that do not agree fall back to every five seconds", c_["anchors"] == o_["anchors"], c_)
g_ = lecture.gone_by({"A": {"passed": [(60, 4), (61, 5), (90, 6)]}}, "A")
chk("slides passed quickly are listed by sweep", g_[2:] == ["- 01:00: 4, 5", "- 01:30: 6"] and lecture.gone_by({}, "A") == [], g_)
shutil.rmtree(FR)

shutil.rmtree(T)
chk("the FAKE course is removed", not os.path.exists(T))
print("%d of %d held" % (sum(ok), len(ok)))
sys.exit(0 if all(ok) else 1)
