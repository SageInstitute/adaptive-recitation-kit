#!/usr/bin/env python3
"""Tests for binder.py on a FAKE term in a temporary folder; nothing real is touched."""
import os, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import binder

ok = bad = 0
def check(what, cond):
    global ok, bad
    print(("PASS " if cond else "FAIL ") + what)
    ok, bad = ok + bool(cond), bad + (not cond)

# ---- the schema
good = {
    "L13 Recording 1.m4a": ("recording", "L13", None, 1),
    "L13 2026-11-18 Recording 2.m4a": ("recording", "L13", "2026-11-18", 2),
    "l13 recording 1.M4A": ("recording", "L13", None, 1),
    "L13 Zoom.mp4": ("zoom", "L13", None, None),
    "L13 Slides.pdf": ("slides", "L13", None, None),
    "L13 Slides - Sleep.pdf": ("slides", "L13", None, None),
    "L13 Slides — Sleep.pdf": ("slides", "L13", None, None),
    "L03 Notes.md": ("notes", "L3", None, None),
    "L13 Transcript.md": ("transcript", "L13", None, None),
    "Reading - Ardila 2000.pdf": ("reading", None, None, None),
    "Syllabus.pdf": ("syllabus", None, None, None),
    "Syllabus - revised.docx": ("syllabus", None, None, None),
}
for n, want in good.items():
    got, why = binder.parse(n)
    check("schema takes %r" % n, got == want)
for n, word in {"Recording 20261028170519.m4a": "not in the schema", "L13 Recording 1.pdf": "audio",
                "Reading.pdf": "title", "L13 2026-02-30 Slides.pdf": "not a real day", "Lecture 13 Slides.pdf": "not in the schema",
                "L13 Zoom.m4a": "video", "L13Recording.m4a": "not in the schema"}.items():
    got, why = binder.parse(n)
    check("schema refuses %r, saying %r" % (n, word), got is None and word in why)

# ---- a FAKE term
T = tempfile.mkdtemp(prefix="FAKE-binder-")
for c, shelves in {"FAKE Course A": ["Lectures", "Syllabus"], "FAKE Course B": ["Lecture Slides"], "FAKE emails": []}.items():
    os.makedirs(os.path.join(T, c))
    for s in shelves:
        os.makedirs(os.path.join(T, c, s))
check("courses are the folders with a shelf", [os.path.basename(c) for c in binder.courses(T)] == ["FAKE Course A", "FAKE Course B"])
A, B = os.path.join(T, "FAKE Course A"), os.path.join(T, "FAKE Course B")
binder.main(["--term", T, "--make", "--no-process"])
check("--make puts a Binder and its naming note in each course", all(os.path.isfile(os.path.join(c, "Binder", "_How to name files.md")) for c in (A, B)))
check("no Binder in a folder that is not a course", not os.path.exists(os.path.join(T, "FAKE emails", "Binder")))

def drop(course, rel, body=b"FAKE walk file", age=0):
    p = os.path.join(course, "Binder", rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "wb").write(body)
    t = time.time() - age
    os.utime(p, (t, t))
    return p

drop(A, "L13 Recording 1.m4a", age=300)
drop(A, "L13 Recording 2.m4a", age=5)                # still arriving
drop(A, "L13 Slides.pdf", age=300)
drop(A, "Reading - FAKE paper.pdf", age=300)
drop(A, "Recording 20261118.m4a", age=300)           # outside the schema
drop(A, ".DS_Store", age=300)
drop(A, "._L13 Slides.pdf", age=300)
drop(A, "L13 Notes.md", body=b"", age=300)           # empty
drop(A, "week 13/L13 Notes - FAKE.md", age=300)      # a dropped folder
open(os.path.join(A, "Syllabus", "Syllabus.pdf"), "wb").write(b"FAKE")
drop(A, "Syllabus.pdf", age=300)                      # a name already on the shelf
drop(B, "L4 Slides.pdf", age=300)

first = binder.one_pass(A)
check("the first sight of a file moves nothing (it may still be arriving)", first == [])
second = binder.one_pass(A)
names = sorted(n for n, _ in second)
check("the second pass moves what settled", names == ["L13 Notes - FAKE.md", "L13 Recording 1.m4a", "L13 Slides.pdf", "Reading - FAKE paper.pdf"])
check("a recording goes to Lectures/Recordings", os.path.isfile(os.path.join(A, "Lectures", "Recordings", "L13 Recording 1.m4a")))
check("slides go to Lectures", os.path.isfile(os.path.join(A, "Lectures", "L13 Slides.pdf")))
check("a reading goes to Readings", os.path.isfile(os.path.join(A, "Readings", "Reading - FAKE paper.pdf")))
check("a file in a dropped folder is sorted and the empty folder removed",
      os.path.isfile(os.path.join(A, "Lectures", "L13 Notes - FAKE.md")) and not os.path.exists(os.path.join(A, "Binder", "week 13")))
check("a file under a minute old waits", os.path.isfile(os.path.join(A, "Binder", "L13 Recording 2.m4a")))
check("a name outside the schema stays", os.path.isfile(os.path.join(A, "Binder", "Recording 20261118.m4a")))
check("the system's dotfiles are left alone", os.path.isfile(os.path.join(A, "Binder", ".DS_Store")) and os.path.isfile(os.path.join(A, "Binder", "._L13 Slides.pdf")))
check("an empty file stays", os.path.isfile(os.path.join(A, "Binder", "L13 Notes.md")))
check("a name already on the shelf stays and the shelf's file is untouched",
      os.path.isfile(os.path.join(A, "Binder", "Syllabus.pdf")) and open(os.path.join(A, "Syllabus", "Syllabus.pdf"), "rb").read() == b"FAKE")
note = open(os.path.join(A, "Binder", "_Binder note.md"), encoding="utf-8").read()
check("the note says why each file stayed", all(s in note for s in ("Recording 20261118.m4a", "not in the schema", "the file is empty", "already in `Syllabus`")))
check("the note lists what is still arriving", "## Still arriving" in note and "L13 Recording 2.m4a" in note)
check("the note lists what was filed, with a 12-hour time", "`L13 Recording 1.m4a` to `Lectures/Recordings/`" in note and (" AM ·" in note or " PM ·" in note))
m0 = os.stat(os.path.join(A, "Binder", "_Binder note.md")).st_mtime_ns
time.sleep(0.05)
binder.one_pass(A)
check("a pass with nothing new does not rewrite the note", os.stat(os.path.join(A, "Binder", "_Binder note.md")).st_mtime_ns == m0)
p = os.path.join(A, "Binder", "L13 Recording 2.m4a")
open(p, "ab").write(b" more")                         # it grew between passes
os.utime(p, (time.time() - 300, time.time() - 300))
binder.one_pass(A)
check("a file that grew since the last pass waits one more pass", os.path.isfile(p))
binder.one_pass(A)
check("then it moves", os.path.isfile(os.path.join(A, "Lectures", "Recordings", "L13 Recording 2.m4a")))
binder.one_pass(B); binder.one_pass(B)
check("a course with Lecture Slides and no Lectures shelves its decks there", os.path.isfile(os.path.join(B, "Lecture Slides", "L4 Slides.pdf")))
check("nothing is deleted: every dropped file is on a shelf or in the Binder",
      sum(len(fs) for _, _, fs in os.walk(A)) >= 11)

import shutil
shutil.rmtree(T)
check("the FAKE term is removed", not os.path.exists(T))
print("%d of %d held" % (ok, ok + bad))
sys.exit(1 if bad else 0)
