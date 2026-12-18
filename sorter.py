#!/usr/bin/env python3
"""sorter.py: what a file from a dropped folder is, and which lecture it belongs to, for any course (12-17-26).

No course, no subject and no file name of anyone's is named here. A file is read three ways, in
this order, and the first that is sure decides:

  1. where it sits: a folder named with a unit word and a number ("Module 3", "Week 03", "Lecture 3", "Unit 3", "Session 3",
     "Class 3") makes everything inside it that lecture. A number in a file's own name counts only beside such a word, or as
     L3; a chapter, a page range or a year is never a lecture.
  2. what it is called and what kind of file it is: a recording, a deck, captions, a syllabus, notes.
  3. what its first pages say: numbered questions with lettered choices or an answer key are past questions; a deck's
     wide pages are slides; a summary, a formula sheet, a glossary or a chapter is a reading; a PDF with no text is a scan.

What none of them settles is marked unsure. `ask_model` hands the unsure files, by name, folder and first lines, to the
Kit's own model, whichever that is. Whatever is decided, the learner sees it and can change it before anything is filed.
Standard library only; PDF text needs poppler's pdftotext, as the rest of the Kit does.
"""
import html, json, os, re, shutil, subprocess, zipfile

KINDS = ("slides", "recording", "transcript", "notes", "reading", "syllabus", "past", "skip")
AUDIO = (".m4a", ".mp3", ".wav", ".aac", ".flac", ".ogg", ".opus")
VIDEO = (".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi")
DECK = (".pptx", ".ppt", ".key", ".odp")
DOC = (".pdf", ".docx", ".doc", ".odt", ".rtf", ".md", ".txt", ".epub", ".html", ".htm", ".pages")
PIC = (".png", ".jpg", ".jpeg", ".heic", ".webp", ".gif", ".tif", ".tiff", ".bmp")

UNIT_WORD = r"(?:lecture|lec|module|mod|week|wk|unit|session|class|meeting|topic|day|part)"
# a unit word and its number: "Module 3", "week_03", "Lecture-3", "Wk3"; never a range such as "Week 3 - 5"
UNIT_RE = re.compile(r"(?i)(?:^|[^a-z])%s[\s._-]*0*(\d{1,3})(?![\d]|\s*[-–—]\s*\d|\s*(?:to|and|&)\s*\d)" % UNIT_WORD)
L_RE = re.compile(r"(?:^|[^A-Za-z0-9])[Ll]0*(\d{1,3})(?![0-9])")
NOT_UNIT = re.compile(r"(?i)\b(?:chapters?|ch|chap|pp?|pages?|vol|volume|edition|ed|section|sec|figure|fig|table)\b\.?[\s._-]*\d")

# "test" alone is often a topic (t-tests, testing effects), so it counts only beside a word that makes it a paper: practice test,
# test 2, test bank (12-17-26: "Module 3 - T-Tests" was taken for past questions)
QUESTION_NAME = re.compile(r"(?i)\b(quiz(?:zes)?|exams?|midterms?|finals?|(?:practice|mock|sample|unit|chapter|pre|post|final)[\s_-]*tests?|"
                           r"(?<![\w-])tests?[\s_-]*(?:\d+|bank)\b|practice[\s_-]*(?:questions?|problems?|sets?)|sample[\s_-]*questions?|"
                           r"question[\s_-]*bank|problem[\s_-]*sets?|worksheets?|review[\s_-]*questions?|answer[\s_-]*key|mock)\b")
READING_NAME = re.compile(r"(?i)\b(summar(?:y|ies)|chapters?|ch\.?\s*\d|study[\s_-]*guide|formulas?|formulae|cheat[\s_-]*sheet|glossary|"
                          r"definitions?|symbols|reference|reading|article|paper|textbook|handbook|notes? on|overview|concepts?)\b")
# a name that says what kind of reading it is outweighs a question word; "chapter" only says which part of the course it covers
READING_KIND = re.compile(r"(?i)\b(summar(?:y|ies)|study[\s_-]*guide|formulas?|formulae|cheat[\s_-]*sheet|glossary|definitions?|textbook|article|handbook)\b")
NOTES_NAME = re.compile(r"(?i)\b(my[\s_-]*notes|class[\s_-]*notes|lecture[\s_-]*notes|notes|handwritten)\b")
SLIDES_NAME = re.compile(r"(?i)\b(slides?|deck|presentation|powerpoint|ppt)\b")
SYLLABUS_NAME = re.compile(r"(?i)\b(syllabus|syllabi|course[\s_-]*(?:outline|schedule|calendar))\b")
SKIP_NAME = re.compile(r"(?i)^(thumbs\.db|desktop\.ini|\.ds_store)$|\.(zip|7z|rar|exe|dmg|pkg|py|js|css|json|jsonl|sh)$")


def unit_of(path):
    """The lecture a file belongs to, as L<n>, and where it was read: its own name first, then its folders, nearest first.
    None where nothing says."""
    segs = [s for s in re.split(r"[\\/]", path) if s]
    for depth, seg in enumerate(reversed(segs)):
        base = os.path.splitext(seg)[0] if depth == 0 else seg
        clean = NOT_UNIT.sub(" ", base)
        m = L_RE.search(clean) or UNIT_RE.search(clean)
        if m:
            return "L%d" % int(m.group(1)), ("its name" if depth == 0 else "its folder %s" % seg)
    return None, None


def text_of(path, chars=4000):
    """The first pages' words, as plain text; "" where none can be read (a scan, a picture, a file this cannot open)."""
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".pdf" and shutil.which("pdftotext"):
            r = subprocess.run(["pdftotext", "-l", "3", "-layout", path, "-"], capture_output=True, text=True, timeout=60)
            return r.stdout[:chars]
        if ext in (".docx", ".pptx", ".odt", ".odp"):
            with zipfile.ZipFile(path) as z:
                names = (["word/document.xml"] if ext == ".docx" else ["content.xml"] if ext in (".odt", ".odp") else
                         sorted((n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)), key=lambda n: int(re.sub(r"\D", "", n)))[:4])
                out = []
                for n in names:
                    x = z.read(n).decode("utf-8", errors="replace")
                    x = re.sub(r"</(?:w:p|a:p|text:p|text:h)>", "\n", x)
                    out.append(html.unescape(re.sub(r"<[^>]+>", "", x)))
                return re.sub(r"[ \t]+", " ", "\n".join(out))[:chars]
        if ext in (".md", ".txt", ".html", ".htm", ".rtf", ".vtt", ".srt"):
            return open(path, encoding="utf-8", errors="replace").read(chars)
    except (OSError, zipfile.BadZipFile, subprocess.SubprocessError, ValueError):
        return ""
    return ""


def wide_pages(path):
    """Whether a PDF's first page is wider than tall: decks are; readings and question papers mostly are not."""
    if not shutil.which("pdfinfo"):
        return None
    try:
        r = subprocess.run(["pdfinfo", path], capture_output=True, text=True, timeout=30)
        m = re.search(r"Page size:\s*([\d.]+) x ([\d.]+)", r.stdout)
        return bool(m) and float(m.group(1)) > float(m.group(2)) * 1.15
    except (OSError, subprocess.SubprocessError):
        return None


def looks_like_questions(text, deck=False):
    """Numbered items with lettered choices, or an answer key: what a quiz, an exam or a practice set looks like. A deck's
    numbered agenda and the questions a lecturer asks aloud are not enough there (12-17-26: a t-test deck's contents page,
    "01. ... What is it?", was taken for a quiz): a deck needs lettered choices or an answer key."""
    numbered = len(re.findall(r"(?m)^\s*(?:Q(?:uestion)?\s*)?\d{1,3}\s*[.)]\s+\S", text))
    lettered = len(re.findall(r"(?m)^\s*\(?[A-Ea-e][.)]\s+\S", text))
    asks = len(re.findall(r"(?i)\b(which of the following|true or false|select the|choose the|calculate|compute|what is the|answer key|correct answer)\b", text))
    key = bool(re.search(r"(?i)\banswer key\b", text))
    if deck:
        return key or (numbered >= 3 and lettered >= 4)
    return key or (numbered >= 3 and (lettered >= 4 or asks >= 2)) or (numbered >= 5 and text.count("?") >= 4)


def classify(rel, path=None):
    """One file: {"kind", "unit", "sure", "why"}. `rel` is its path inside the dropped folder; `path` the file on this disk,
    where its pages can be read. Nothing is decided from any one course's way of naming things."""
    name = os.path.basename(rel)
    stem, ext = os.path.splitext(name)
    ext = ext.lower()
    unit, where = unit_of(rel)
    said = lambda kind, sure, why: {"kind": kind, "unit": unit if kind in ("slides", "recording", "transcript", "notes") else None,
                                    "sure": sure, "why": why + ("; %s from %s" % (unit, where) if unit and kind in ("slides", "recording", "transcript", "notes") else "")}
    if name.startswith(".") or SKIP_NAME.search(name):
        return said("skip", True, "not a course file")
    if ext in AUDIO + VIDEO:
        return said("recording", bool(unit), "a recording" + ("" if unit else ", and nothing says which lecture"))
    if ext in (".vtt", ".srt") or re.search(r"(?i)\btranscript\b", stem):
        return said("transcript", bool(unit), "captions or a transcript" + ("" if unit else ", and nothing says which lecture"))
    text = text_of(path) if path else ""
    if SYLLABUS_NAME.search(stem) or (text and re.search(r"(?i)\bsyllabus\b", text[:600])):
        return said("syllabus", True, "named or headed a syllabus")
    # a deck is questions only where its pages are: "Exam Review" slides are a lecture
    if (QUESTION_NAME.search(stem) and not READING_KIND.search(stem) and ext not in DECK) or (text and looks_like_questions(text, deck=ext in DECK or (ext == ".pdf" and bool(path) and wide_pages(path)))):
        return said("past", True, "questions to answer" + (", by its name" if QUESTION_NAME.search(stem) else ", by its first page"))
    if ext in PIC:
        return said("notes" if NOTES_NAME.search(stem) else "skip", bool(NOTES_NAME.search(stem)), "a picture" + (" named as notes" if NOTES_NAME.search(stem) else ", maybe a screenshot or a page of notes"))
    if NOTES_NAME.search(stem) and not READING_NAME.search(stem.replace("notes", "")):
        return said("notes", bool(unit), "named as notes" + ("" if unit else ", and nothing says which lecture"))
    if READING_NAME.search(stem):
        return said("reading", True, "a summary, a chapter, a guide or a reference sheet, by its name")
    if ext in DECK or SLIDES_NAME.search(stem):
        if unit:
            return said("slides", True, "a deck")
        return said("reading", False, "a deck with no lecture named; read as a reading unless you say which lecture")
    if ext == ".pdf" and path:
        wide = wide_pages(path)
        if not text.strip():
            return said("notes" if unit else "reading", False, "a scan or pictures with no text: maybe notes, maybe a reading")
        if wide and unit:
            return said("slides", True, "wide pages like a deck")
        if wide:
            return said("reading", False, "wide pages like a deck, but no lecture named")
    if ext in DOC:
        return said("reading", not unit, "a document" + (", in a lecture's folder: a reading or that lecture's notes?" if unit else ""))
    return said("skip", False, "a kind of file the Kit does not read")


ASK = """You sort the files of a course a learner dropped into a study tool. For each file you get its path inside the folder and
the first lines it holds. Say what it is, one of:
slides (a lecture's deck), recording (audio or video of a class), transcript, notes (the learner's own notes),
reading (a chapter, an article, a summary, a guide, a formula or reference sheet), syllabus,
past (questions to answer: a quiz, an exam, a practice or sample question set), skip (not course material).
And for slides, recording, transcript and notes, the lecture it belongs to as L<number> where the path or the lines say it
(a module, week, unit, session or lecture number; never a chapter or a page), else null.
Reply with a JSON list only, one object per file, in the order given: [{"n": 1, "kind": "...", "unit": "L3" or null}]"""


def ask_model(model, items):
    """The unsure files, each {"rel", "text"}, to the Kit's model in one call. Returns [{"kind", "unit"}] in the same order,
    with None for any the reply did not settle. A model that cannot be reached leaves them all as they were."""
    if not items:
        return []
    body = "\n\n".join("FILE %d: %s\n%s" % (n + 1, x["rel"], (x.get("text") or "(no text could be read)").strip()[:700]) for n, x in enumerate(items))
    try:
        reply = model.reply(ASK, [{"role": "user", "content": body}])
    except Exception:
        return [None] * len(items)
    m = re.search(r"\[[\s\S]*\]", reply or "")
    try:
        rows = json.loads(m.group(0)) if m else []
    except ValueError:
        rows = []
    out = [None] * len(items)
    for r in rows if isinstance(rows, list) else []:
        try:
            n = int(r.get("n")) - 1
        except (TypeError, ValueError, AttributeError):
            continue
        if 0 <= n < len(items) and r.get("kind") in KINDS:
            u = r.get("unit")
            out[n] = {"kind": r["kind"], "unit": ("L%d" % int(re.sub(r"\D", "", u))) if isinstance(u, str) and re.search(r"\d", u) else None}
    return out
