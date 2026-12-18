#!/usr/bin/env python3
"""binder.py — each course's Binder: a folder where class files are dropped and sorted onto the course's shelves.

A staging folder per course for "the slide deck downloads, lecture recordings when permissible,
Zoom recordings from lectures, announcement drops, revised syllabi, readings/articles, etc."; the name Binder approved.

The file name says everything; nothing is guessed. The schema (also written into each Binder as `_How to name files.md`):

    L13 Recording 1.m4a             a class meeting's audio, part 1
    L13 2026-11-18 Recording 2.m4a  the date is optional
    L13 Zoom.mp4                    the meeting's Zoom video
    L13 Slides.pdf                  the deck
    L13 Notes.md                    your notes
    L13 Transcript.md               a transcript already made
    Reading - Ardila 2000.pdf       a reading, with its title after " - "
    Syllabus.pdf                    the syllabus ("Syllabus - revised.pdf" too)

Anything after " - " is a free title and is kept. Case does not matter; an en or em dash counts as " - ".

Where each goes, inside the course folder: Recording and Zoom to `Lectures/Recordings/`; Slides, Notes and Transcript
to `Lectures/` (or `Lecture Slides/` where a course has that and no `Lectures/`); Reading to `Readings/`; Syllabus to
`Syllabus/`. A file is moved only once it has stopped growing (the same size and time on two passes, and a minute
old), so a copy still arriving over the share is left alone. A name outside the schema, a wrong kind of file for its
word, or a name already taken on the shelf stays in the Binder, and `_Binder note.md` says which and why. Nothing is
ever overwritten or deleted. Names starting with `.` or `_` are the system's or the Binder's own and are left alone.

    binder.py [--term /path/to/term] [--once]     one pass over every course's Binder (what a timer runs, or the app itself
                                                 where instance.json says "watch": true)
    binder.py --make                             make the Binder folders and their naming notes, and stop

A course is a folder of the term that has `Lectures/`, `Lecture Slides/`, `Syllabus/` or `Readings/`.
Standard library only. It runs where the library is.
"""
import argparse, datetime as dt, fcntl, json, os, re, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import settings

TERM = settings.folder(settings.read(), "library")      # the term's folder of courses, from instance.json; None where it names none
COURSE_MARKS = ("Lectures", "Lecture Slides", "Syllabus", "Readings")
SETTLE = 60          # seconds a file must sit unchanged before it is moved
# the path is LECTURE_PY: `LECTURE` below is the file-name pattern, and the two shared a name until 11-15-26,
# so every pass failed at start_processing after sorting
LECTURE_PY = os.path.join(HERE, "lecture.py")
LECTURE_LOCK = os.path.expanduser("~/.cache/lecture-process.lock")

EXT = {
    "recording": {"m4a", "mp3", "wav", "aac", "flac", "ogg", "opus", "caf", "aiff", "aif"},
    "zoom": {"mp4", "mov", "m4v", "mkv", "webm"},
    "slides": {"pdf", "pptx", "ppt", "key"},
    "notes": {"md", "txt", "pdf", "docx", "doc", "rtf", "pages"},
    "transcript": {"md", "txt", "vtt", "srt"},
    "reading": {"pdf", "epub", "docx", "doc", "md", "txt", "html"},
    "syllabus": {"pdf", "docx", "doc", "md", "txt"},
}
SAID = {"recording": "audio", "zoom": "video", "slides": "a deck", "notes": "a document", "transcript": "text",
        "reading": "a document", "syllabus": "a document"}

LECTURE = re.compile(r"^L(\d{1,2})(?:\s+(\d{4}-\d{2}-\d{2}))?\s+(recording|zoom|slides|notes|transcript)(?:\s+(\d{1,2}))?(?:\s+-\s+\S.*)?$", re.I)
COURSE_WIDE = re.compile(r"^(reading|syllabus)(?:\s+-\s+(\S.*))?$", re.I)

HOWTO = """# How to name files in this Binder

Drop a file here named like one of these, and it is sorted onto the course's shelves within a few minutes.

| Name | What it is | Where it goes |
|---|---|---|
| `L13 Recording 1.m4a` | Your audio of class meeting 13, part 1 | `Lectures/Recordings/` |
| `L13 Recording 2.m4a` | Part 2, recorded after part 1 | `Lectures/Recordings/` |
| `L13 Zoom.mp4` | The meeting's Zoom video | `Lectures/Recordings/` |
| `L13 Slides.pdf` | The deck | `Lectures/` |
| `L13 Notes.md` | Your notes | `Lectures/` |
| `L13 Transcript.md` | A transcript already made | `Lectures/` |
| `Reading - Ardila 2000.pdf` | A reading, titled after the dash | `Readings/` |
| `Syllabus.pdf` | The syllabus | `Syllabus/` |

- **L13** is the class meeting's number, counting from the first class, the midterm meeting included.
- **A date** may follow it: `L13 2026-11-18 Recording 1.m4a`.
- **The part number** sets the order of a meeting's recordings. It is needed only when there is more than one.
- **A title** may follow " - " on any name: `L13 Slides - Sleep.pdf`.
- Case does not matter.

A file named any other way stays here, and `_Binder note.md` says why. Nothing is overwritten or deleted.
"""


def parse(name):
    """(kind, unit, date, part, title) for a name in the schema, else (None, reason)."""
    stem, ext = os.path.splitext(name)
    ext = ext[1:].lower()
    stem = re.sub(r"\s*[–—]\s*", " - ", stem).strip()
    stem = re.sub(r"\s+", " ", stem)
    m = LECTURE.match(stem)
    if m:
        unit, date, kind, part = "L%d" % int(m.group(1)), m.group(2), m.group(3).lower(), m.group(4)
        if date:
            try:
                dt.date.fromisoformat(date)
            except ValueError:
                return None, "the date %s is not a real day" % date
        if ext not in EXT[kind]:
            return None, "a %s file is %s (%s), not .%s" % (kind.title(), SAID[kind], ", ".join("." + e for e in sorted(EXT[kind])[:4]), ext)
        return (kind, unit, date, int(part) if part else None), None
    m = COURSE_WIDE.match(stem)
    if m:
        kind = m.group(1).lower()
        if kind == "reading" and not m.group(2):
            return None, "a reading needs its title after \" - \", as `Reading - Ardila 2000.pdf`"
        if ext not in EXT[kind]:
            return None, "a %s file is %s, not .%s" % (kind.title(), SAID[kind], ext)
        return (kind, None, None, None), None
    return None, "the name is not in the schema (see `_How to name files.md`)"


def shelf(course, kind):
    if kind in ("recording", "zoom"):
        return os.path.join(course, "Lectures", "Recordings")
    if kind in ("slides", "notes", "transcript"):
        if not os.path.isdir(os.path.join(course, "Lectures")) and os.path.isdir(os.path.join(course, "Lecture Slides")):
            return os.path.join(course, "Lecture Slides")
        return os.path.join(course, "Lectures")
    return os.path.join(course, "Readings" if kind == "reading" else "Syllabus")


def courses(term):
    return sorted(os.path.join(term, d) for d in os.listdir(term)
                  if os.path.isdir(os.path.join(term, d)) and not d.startswith((".", "_"))
                  and any(os.path.isdir(os.path.join(term, d, m)) for m in COURSE_MARKS))


def write_if_changed(path, text):
    """Rewrite only when the words differ, so the share does not see a new file every pass."""
    try:
        if open(path, encoding="utf-8").read() == text:
            return False
    except OSError:
        pass
    tmp = os.path.join(os.path.dirname(path), ".%s.tmp" % os.path.basename(path))
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)
    return True


def make(course):
    b = os.path.join(course, "Binder")
    os.makedirs(b, exist_ok=True)
    write_if_changed(os.path.join(b, "_How to name files.md"), HOWTO)
    return b


def clock(t):
    d = dt.datetime.fromtimestamp(t)
    return d.strftime("%m-%d-%y ") + d.strftime("%I.%M %p").lstrip("0")


def one_pass(course, now=None):
    """Sort what has settled in one course's Binder. Returns the list of (name, where) moved this pass."""
    now = now if now is not None else time.time()
    b = make(course)
    state_path = os.path.join(b, ".binder-state.json")
    try:
        state = json.load(open(state_path, encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    seen, held, waiting, moved = {}, [], [], []
    for root, dirs, files in os.walk(b):
        dirs[:] = [d for d in dirs if not d.startswith((".", "_"))]
        for name in sorted(files):
            if name.startswith((".", "_")) or name in ("Thumbs.db", "desktop.ini"):
                continue
            p = os.path.join(root, name)
            rel = os.path.relpath(p, b)
            try:
                st = os.stat(p)
            except OSError:
                continue
            sig = [st.st_size, int(st.st_mtime)]
            seen[rel] = sig
            got, why = parse(name)
            if not got:
                held.append((rel, why)); continue
            if st.st_size == 0:
                held.append((rel, "the file is empty")); continue
            if state.get(rel) != sig or now - st.st_mtime < SETTLE:
                waiting.append(rel); continue
            kind = got[0]
            dest_dir = shelf(course, kind)
            dest = os.path.join(dest_dir, name)
            if os.path.exists(dest):
                held.append((rel, "a file named this is already in `%s`" % os.path.relpath(dest_dir, course))); continue
            os.makedirs(dest_dir, exist_ok=True)
            os.rename(p, dest)
            seen.pop(rel, None)
            moved.append((name, os.path.relpath(dest_dir, course)))
    for root, dirs, files in os.walk(b, topdown=False):     # a dropped folder emptied by the sort is removed
        if root != b and not os.listdir(root):
            try:
                os.rmdir(root)
            except OSError:
                pass
    tmp = state_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(seen, f)
    os.replace(tmp, state_path)
    log_path = os.path.join(b, ".binder-log.jsonl")
    if moved:
        with open(log_path, "a", encoding="utf-8") as f:
            for name, where in moved:
                f.write(json.dumps({"t": int(now), "file": name, "to": where}) + "\n")
    filed = []
    try:
        filed = [json.loads(l) for l in open(log_path, encoding="utf-8") if l.strip()][-20:]
    except OSError:
        pass
    note = ["# Binder note — %s" % os.path.basename(course), ""]
    note += ["## Not sorted", ""] + (["- `%s`: %s." % (r, w) for r, w in held] or ["Nothing."]) + [""]
    if waiting:
        note += ["## Still arriving", ""] + ["- `%s`" % r for r in waiting] + [""]
    note += ["## Filed, latest last", ""] + (["- %s · `%s` to `%s/`" % (clock(e["t"]), e["file"], e["to"]) for e in filed] or ["Nothing yet."])
    note += ["", "Naming: `_How to name files.md`."]
    write_if_changed(os.path.join(b, "_Binder note.md"), "\n".join(note) + "\n")
    return moved


def has_systemd():
    return bool(shutil.which("systemd-run")) and os.path.isdir("/run/user/%d/systemd" % os.getuid())


def start_processing(course):
    """Lecture processing (Recitation Kit, ruled Tier C 11-15-26): a lecture whose schema-named recordings are on the shelf
    and not yet processed is started, one lecture at a time across every course. Returns the unit started, or None."""
    if not os.path.isfile(LECTURE_PY):
        return None
    try:
        with open(LECTURE_LOCK, "a") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(lk, fcntl.LOCK_UN)
    except OSError:
        return None                       # a lecture is being processed; the next pass looks again
    r = subprocess.run([sys.executable, "-I", LECTURE_PY, "pending", "--course", course], capture_output=True, text=True, timeout=120)
    units = [u for u in r.stdout.split() if re.match(r"L\d+$", u)]
    if not units:
        return None
    shelf_ = os.path.join(course, "Lectures") if os.path.isdir(os.path.join(course, "Lectures")) or not os.path.isdir(os.path.join(course, "Lecture Slides")) else os.path.join(course, "Lecture Slides")
    log = os.path.join(shelf_, ".processing", "%s.log" % units[0])
    os.makedirs(os.path.dirname(log), exist_ok=True)
    # Its own transient user unit (11-15-26). A process this oneshot pass leaves behind is stopped with the pass
    # (systemd's default KillMode=control-group), so a Popen here would end with the pass, minutes into the PC stage.
    if not has_systemd():
        subprocess.Popen(["nice", "-n", "10", sys.executable, "-I", LECTURE_PY, "process", "--course", course, "--unit", units[0]],
                         cwd=HERE, stdout=open(log, "a"), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
        return units[0]
    slug = re.sub(r"[^a-z0-9]+", "-", os.path.basename(course.rstrip("/")).lower()).strip("-")[:30]
    r = subprocess.run(["systemd-run", "--user", "--collect", "--quiet", "--unit", "binder-lecture-%s-%s" % (slug, units[0].lower()),
                        "--nice=10", "--working-directory=" + os.path.dirname(LECTURE_PY), "--setenv=PATH=" + os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin")] + (["--setenv=KIT_INSTANCE=" + os.environ["KIT_INSTANCE"]] if os.environ.get("KIT_INSTANCE") else []) + [
                        "/bin/bash", "-c", 'log="$1"; shift; exec "$@" >>"$log" 2>&1', "lecture-log", log,
                        sys.executable, "-I", LECTURE_PY, "process", "--course", course, "--unit", units[0]],
                       capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, XDG_RUNTIME_DIR=os.environ.get("XDG_RUNTIME_DIR") or "/run/user/%d" % os.getuid()))
    if r.returncode != 0:
        print("%s: could not start %s: %s" % (os.path.basename(course), units[0], (r.stderr or r.stdout or "").strip()[:200]), file=sys.stderr)
        return None
    return units[0]


def main(argv=None):
    ap = argparse.ArgumentParser(description="sort each course's Binder onto its shelves")
    ap.add_argument("--term", default=TERM)
    ap.add_argument("--make", action="store_true", help="make the Binders and their naming notes, and stop")
    ap.add_argument("--once", action="store_true", help="one pass (the default; kept for the timer's line)")
    ap.add_argument("--no-process", action="store_true", help="sort only; start no lecture processing")
    a = ap.parse_args(argv)
    if not a.term:
        sys.exit("no library is named: give --term, or write \"library\" in instance.json")
    if not os.path.isdir(a.term):
        sys.exit("no such term folder: %s" % a.term)
    if a.make:
        for c in courses(a.term):
            print("Binder:", os.path.relpath(make(c), a.term))
        return 0
    sweep(a.term, process=not a.no_process)
    return 0


def sweep(term, process=True, say=print):
    """One pass over every course: what has settled is sorted, then the next waiting lecture is started."""
    for c in courses(term):
        for name, where in one_pass(c):
            say("%s: %s to %s/" % (os.path.basename(c), name, where))
    for c in courses(term) if process else []:
        u = start_processing(c)
        if u:
            say("%s: processing %s" % (os.path.basename(c), u))
            break


def watch(term, every=120):
    """The passes made by the app itself, for a machine with no timer (`"watch": true` in instance.json)."""
    while True:
        try:
            sweep(term, say=lambda l: print("binder: " + l, flush=True))
        except Exception as ex:
            print("binder: a pass stopped: %s" % ex, file=sys.stderr, flush=True)
        time.sleep(every)


if __name__ == "__main__":
    sys.exit(main())
