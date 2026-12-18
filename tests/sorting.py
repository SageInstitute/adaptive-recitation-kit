#!/usr/bin/env python3
"""sorting.py: sorter.py on made-up folders of different shapes (12-17-26). Every file is written here, small and fake: no
real course is read. The folders are laid out the ways people keep a course, so that what is decided comes from the rules
and not from any one course's names:

  A  modules     Module 1/ ... Module 3/, each a deck and a recording; a folder of practice questions; summaries by chapter
  B  flat weeks  everything in one folder: "Week 3 Lecture Slides.pdf", "week3_audio.m4a", a syllabus, a past midterm
  C  by kind     Slides/Lec01.pdf, Recordings/Lecture 1.mp4, Readings/Chapter 2.pdf, Notes/notes L2.md
  D  no names    a.pdf that holds numbered questions, b.docx that is a summary, c.pdf with wide pages and no lecture
  E  topic words  "T-Tests", "Exam Review", "Testing Effects" are lectures; "Practice Test 2", "Test Bank" are questions

Unit words in the rules are English. A folder named in another language ("Sesión 3") is left unsure and goes to the Kit's
model, which placed it on 12-17-26; that is not tested here, since no model is called.

    python3 tests/sorting.py
"""
import os, sys, tempfile, zipfile

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
import sorter  # noqa: E402

N = [0, 0]


def chk(name, cond, detail=""):
    N[0] += 1; N[1] += bool(cond)
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " | %s" % (detail,)))


def pdf(path, lines, wide=False):
    """A one-page PDF holding the lines as text, portrait or landscape."""
    w, h = (792, 612) if wide else (612, 792)
    body = "BT /F1 11 Tf 50 %d Td 14 TL " % (h - 60) + " ".join("(%s) '" % l.replace("(", "[").replace(")", "]") for l in lines) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>" % (w, h),
            "<< /Length %d >>\nstream\n%s\nendstream" % (len(body), body), "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = "%PDF-1.4\n", []
    for i, o in enumerate(objs):
        offs.append(len(out)); out += "%d 0 obj\n%s\nendobj\n" % (i + 1, o)
    x = len(out)
    out += "xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + "".join("%010d 00000 n \n" % o for o in offs)
    out += "trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)
    open(path, "w", encoding="latin-1").write(out)


def docx(path, lines):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", "<w:document><w:body>%s</w:body></w:document>" % "".join("<w:p><w:r><w:t>%s</w:t></w:r></w:p>" % l for l in lines))


def pptx(path, lines):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("ppt/slides/slide1.xml", "<p:sld>%s</p:sld>" % "".join("<a:p><a:r><a:t>%s</a:t></a:r></a:p>" % l for l in lines))


QUESTIONS = ["1. Which of the following is a measure of spread?", "A. mean", "B. median", "C. variance", "D. mode",
             "2. A study reports r = .45. What is the shared variance?", "A. 20%", "B. 45%", "C. 4.5%", "D. 90%",
             "3. True or false: a larger sample narrows the interval.", "Answer key: 1 C, 2 A, 3 True"]
SUMMARY = ["Summary of the chapter", "The section defines the terms below and gives an example of each.", "Key terms: population, sample."]


def make(root, files):
    for rel, maker, *args in files:
        p = os.path.join(root, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
        if maker == "raw":
            open(p, "wb").write(b"\0" * 64)
        else:
            maker(p, *args)


def sort(root):
    out = {}
    for d, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f); rel = os.path.relpath(p, root)
            out[rel] = sorter.classify(rel, p)
    return out


def want(case, got, rel, kind, unit="any", sure=None):
    g = got.get(rel)
    ok = g and g["kind"] == kind and (unit == "any" or g["unit"] == unit) and (sure is None or g["sure"] == sure)
    chk("%s: %s is %s%s" % (case, rel, kind, "" if unit == "any" else " " + str(unit)), ok, g)


with tempfile.TemporaryDirectory() as T:
    A = os.path.join(T, "A")
    make(A, [("Module 1/Intro to the Course 2026.pptx", pptx, ["Introduction", "Describing data"]),
             ("Module 1/Module 1 Recording.mp4", "raw"),
             ("Module 2/Inference.pptx", pptx, ["Inference"]),
             ("Module 2/July Session - Module 2.mp4", "raw"),
             ("Module 3/Screenshot 2026-12-15 at 11.31.48 AM.png", "raw"),
             ("Practice Questions/Module 1 Practice Questions.docx", docx, QUESTIONS),
             ("Practice Questions/Sample Questions.pdf", pdf, QUESTIONS),
             ("Reference/Summaries Module 2 (Chapter 5 - 8).docx", docx, SUMMARY),
             ("Reference/Summaries Module 3 (Chapter 9 - 12).docx", docx, SUMMARY),
             ("Reference/List of Formulas.docx", docx, ["Mean = sum / n", "Variance = sum of squares / (n - 1)"]),
             ("Reference/Textbook 7th Edition.pdf", pdf, ["Chapter 1", "Introduction to statistics"])])
    g = sort(A)
    want("A", g, "Module 1/Intro to the Course 2026.pptx", "slides", "L1", True)
    want("A", g, "Module 1/Module 1 Recording.mp4", "recording", "L1", True)
    want("A", g, "Module 2/Inference.pptx", "slides", "L2", True)
    want("A", g, "Module 2/July Session - Module 2.mp4", "recording", "L2", True)
    want("A", g, "Practice Questions/Module 1 Practice Questions.docx", "past")
    want("A", g, "Practice Questions/Sample Questions.pdf", "past")
    want("A", g, "Reference/Summaries Module 2 (Chapter 5 - 8).docx", "reading", None)
    want("A", g, "Reference/Summaries Module 3 (Chapter 9 - 12).docx", "reading", None)
    want("A", g, "Reference/List of Formulas.docx", "reading")
    want("A", g, "Reference/Textbook 7th Edition.pdf", "reading")
    chk("A: a screenshot is not filed by itself", g["Module 3/Screenshot 2026-12-15 at 11.31.48 AM.png"]["kind"] == "skip", g["Module 3/Screenshot 2026-12-15 at 11.31.48 AM.png"])
    chk("A: no chapter number became a lecture", not any(x["unit"] in ("L5", "L9", "L7", "L2026") for r, x in g.items() if "Reference" in r), g)

    B = os.path.join(T, "B")
    make(B, [("Week 3 Lecture Slides.pdf", pdf, ["Week 3", "Attention"], True),
             ("week3_audio.m4a", "raw"),
             ("Week 4 - 5 Reading Smith 2019.pdf", pdf, ["Smith 2019", "An article about memory."]),
             ("PSY 101 Syllabus Fall.pdf", pdf, ["Syllabus", "Week 1 Introduction"]),
             ("Midterm 2025 with answers.pdf", pdf, QUESTIONS),
             ("lecture 12 transcript.txt", lambda p: open(p, "w").write("[00:00] Today we begin.\n"))])
    g = sort(B)
    want("B", g, "Week 3 Lecture Slides.pdf", "slides", "L3", True)
    want("B", g, "week3_audio.m4a", "recording", "L3", True)
    want("B", g, "Week 4 - 5 Reading Smith 2019.pdf", "reading", None)
    want("B", g, "PSY 101 Syllabus Fall.pdf", "syllabus")
    want("B", g, "Midterm 2025 with answers.pdf", "past")
    want("B", g, "lecture 12 transcript.txt", "transcript", "L12", True)

    C = os.path.join(T, "C")
    make(C, [("Slides/Lec01.pdf", pdf, ["Lecture one"], True), ("Slides/Lec02.pdf", pdf, ["Lecture two"], True),
             ("Recordings/Lecture 1.mp4", "raw"), ("Recordings/Lecture 2 part 2.mp4", "raw"),
             ("Readings/Chapter 2.pdf", pdf, ["Chapter 2", "Text of the chapter."]),
             ("Notes/notes L2.md", lambda p: open(p, "w").write("# my notes\n"))])
    g = sort(C)
    want("C", g, "Slides/Lec01.pdf", "slides", "L1", True)
    want("C", g, "Slides/Lec02.pdf", "slides", "L2", True)
    want("C", g, "Recordings/Lecture 1.mp4", "recording", "L1", True)
    want("C", g, "Recordings/Lecture 2 part 2.mp4", "recording", "L2", True)
    want("C", g, "Readings/Chapter 2.pdf", "reading", None)
    want("C", g, "Notes/notes L2.md", "notes", "L2", True)

    E = os.path.join(T, "E")      # names that carry exam words as topics (12-17-26)
    make(E, [("Module 3/Module 3 - T-Tests 2026.pptx", pptx, ["T-test: Comparing Two Means", "01.", "Hypothesis Testing Recap", "What is it? How is it found?",
                                                        "02.", "Statistical Significance", "Why does it matter?", "03.", "Types of T-tests", "When is each used?",
                                                        "04.", "Table of contents", "05.", "Effect size", "What does it tell us?"]),
             ("Week 9/Exam Review.pptx", pptx, ["What the exam covers", "Topics from weeks 1 to 8"]),
             ("Unit 4/Testing Effects in Memory.pdf", pdf, ["Testing effects", "Retrieval practice strengthens memory."], True),
             ("Practice Test 2.pdf", pdf, ["Name:", "Answer every part."]),
             ("Test Bank Chapter 3.docx", docx, ["Chapter 3 items"]),
             ("Quiz review deck.pptx", pptx, QUESTIONS)])
    g = sort(E)
    want("E", g, "Module 3/Module 3 - T-Tests 2026.pptx", "slides", "L3", True)
    want("E", g, "Week 9/Exam Review.pptx", "slides", "L9", True)
    want("E", g, "Unit 4/Testing Effects in Memory.pdf", "slides", "L4", True)
    want("E", g, "Practice Test 2.pdf", "past")
    want("E", g, "Test Bank Chapter 3.docx", "past")
    want("E", g, "Quiz review deck.pptx", "past")

    D = os.path.join(T, "D")
    make(D, [("stuff/a.pdf", pdf, QUESTIONS), ("stuff/b.docx", docx, SUMMARY), ("stuff/c.pdf", pdf, ["Some slide"], True),
             ("stuff/d.mp4", "raw"), ("stuff/e.zip", "raw")])
    g = sort(D)
    want("D", g, "stuff/a.pdf", "past")
    chk("D: b.docx, a document with no name to go on, is a reading the learner can change", g["stuff/b.docx"]["kind"] == "reading", g["stuff/b.docx"])
    chk("D: c.pdf, wide pages and no lecture, is unsure", g["stuff/c.pdf"]["sure"] is False, g["stuff/c.pdf"])
    chk("D: d.mp4, a recording of no named lecture, is unsure", g["stuff/d.mp4"]["kind"] == "recording" and g["stuff/d.mp4"]["sure"] is False, g["stuff/d.mp4"])
    chk("D: an archive is not course material", g["stuff/e.zip"]["kind"] == "skip", g["stuff/e.zip"])

    # the model's side: what it says is read back into kinds and lectures, and a broken or absent reply changes nothing
    class Fake:
        def __init__(self, reply): self.r = reply
        def reply(self, system, messages):
            if isinstance(self.r, Exception): raise self.r
            return self.r
    items = [{"rel": "stuff/c.pdf", "text": "Some slide"}, {"rel": "stuff/d.mp4", "text": ""}]
    got = sorter.ask_model(Fake('Here: [{"n": 1, "kind": "slides", "unit": "Lecture 4"}, {"n": 2, "kind": "recording", "unit": null}]'), items)
    chk("model: its kinds and lectures are read", got == [{"kind": "slides", "unit": "L4"}, {"kind": "recording", "unit": None}], got)
    chk("model: a kind it invents is dropped", sorter.ask_model(Fake('[{"n": 1, "kind": "homework"}]'), items) == [None, None])
    chk("model: no answer changes nothing", sorter.ask_model(Fake(RuntimeError("down")), items) == [None, None])
    chk("model: nothing unsure asks nothing", sorter.ask_model(Fake(RuntimeError("never called")), []) == [])

print("%d of %d held" % (N[1], N[0]))
sys.exit(0 if N[0] == N[1] else 1)
