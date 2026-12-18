#!/usr/bin/env python3
"""lecture.py — lecture processing: a class meeting's recordings into the transcript the Kit reads, the course's running
practical document and its running important-content document.


    lecture.py process --course <course folder> --unit L10      one lecture, start to end (what the Binder and the app run)
        [--recording FILE ...]   recordings to use instead of those named by the schema in Lectures/Recordings
        [--from-result DIR]      a transcribing already made (result.json and frames), so it is not done again
        [--into DIR]             write everything into DIR instead of the course and its sets (a check run)
        [--model claude-cli --model-name sonnet | --model stub]
    lecture.py pending --course <course folder>                  the lectures whose schema-named recordings have no processing yet

What happens, in order (spec section 8):
  1. the inputs are found: recordings by the Binder's file names, the deck, the notes, the syllabus
  2. the machine instance.json names (transcriber.py) transcribes every recording in order with word timings, separates the speakers, and cuts the Zoom frames
  3. code puts slide marks from the Zoom picture (slide-anchor.py) and labels the speakers
  4. the model's jobs, one call each, every call opening with the same materials in this order (course, topic,
     deck, notes, transcript): a) slide places where the picture could not see, and misheard words; b) the practical;
     c) the important content; d) every quote checked by code, then the model rereads and fixes
  5. filed: the transcript in the course's Lectures/ and in every set of the course that holds the lecture; the two
     running documents in the course folder
Cards (job e) are written in the app, as before, now with the lecture's important-content section among the materials.
"""
import argparse, datetime as dt, fcntl, glob, hashlib, json, os, re, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import runner
import binder, settings, transcriber

INSTANCE = settings.read()
LEARNER = INSTANCE.get("learner") or "Learner"          # what the learner's own lines are labelled in a transcript
VOICE = settings.folder(INSTANCE, "voice")              # a recording of the learner's voice, or None: their lines then read as a student's
WAITING = "waiting to transcribe"
WAITS = (WAITING, "waiting for the PC")                 # the second is how it was written before 12-16-26
VOICE_MIN = 0.5          # cosine similarity to the voice sample for a speaker to be labelled as the learner; set from the first measured lecture
LOCK = os.path.expanduser("~/.cache/lecture-process.lock")
STEP = 5                 # seconds between Zoom frames, where a result carries no changes of the picture (made before 12-16-26)
PIECE = 1200             # seconds of talk per job-a reading (see pieces())
UNREAD = 12              # unmatched frames in a row (a minute) that make a stretch the picture could not read

PRACTICAL = "Practical — exams, homework, highlights.md"
IMPORTANT = "Important content.md"


def _anchor_module():
    import slide_anchor
    return slide_anchor


def mmss(s):
    s = int(round(s))
    return "%02d:%02d" % (s // 60, s % 60)


def secs(stamp):
    p = [int(x) for x in stamp.split(":")]
    return p[0] * 60 + p[1] if len(p) == 2 else p[0] * 3600 + p[1] * 60 + p[2]


def write_atomic(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = os.path.join(os.path.dirname(path), ".%s.tmp" % os.path.basename(path))
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def unit_pat(unit):
    return re.compile(r"(^|[^A-Za-z0-9])%s([^0-9]|$)" % re.escape(unit), re.I)


# ---------------------------------------------------------------- the inputs

def shelf(course):
    for d in ("Lectures", "Lecture Slides"):
        if os.path.isdir(os.path.join(course, d)):
            return os.path.join(course, d)
    return os.path.join(course, "Lectures")


def schema_recordings(course, unit):
    """The recordings of one meeting named by the Binder's schema: Zoom videos if there are any, else the audio
    recordings, each in part order. Returns (used, not_used_with_reason)."""
    d = os.path.join(shelf(course), "Recordings")
    zoom, audio = [], []
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        got, _ = binder.parse(f)
        if got and got[1] == unit and got[0] in ("zoom", "recording"):
            (zoom if got[0] == "zoom" else audio).append((got[3] or 0, f))
    zoom.sort(); audio.sort()
    if zoom:
        return [os.path.join(d, f) for _, f in zoom], [(f, "a Zoom recording of the meeting is used instead") for _, f in audio]
    return [os.path.join(d, f) for _, f in audio], []


def inputs(course, unit, recordings=None):
    lec = shelf(course)
    pat = unit_pat(unit)
    files = sorted(f for f in os.listdir(lec) if os.path.isfile(os.path.join(lec, f)) and not f.startswith(".")) if os.path.isdir(lec) else []
    mine = [f for f in files if pat.search(f)]
    decks = [f for f in mine if f.lower().endswith(".pdf") and re.search(r"slides?|deck", f, re.I) and not re.search(r"\(pass\)|transcript|notes", f, re.I)]
    decks.sort(key=lambda f: (not re.match(r"^%s(\s+\d{4}-\d{2}-\d{2})?\s+slides\b" % unit, f, re.I), f))
    notes = [os.path.join(lec, f) for f in mine if re.search(r"notes", f, re.I) and os.path.splitext(f)[1].lower() in (".md", ".txt")]
    sy = sorted(glob.glob(os.path.join(course, "Syllabus", "*")), key=lambda p: (not p.lower().endswith(".pdf"), p))
    sy = [p for p in sy if os.path.splitext(p)[1].lower() in (".pdf", ".docx", ".md", ".txt")]
    used, unused = (recordings, []) if recordings else schema_recordings(course, unit)
    dates = sorted(set(re.findall(r"\d{4}-\d{2}-\d{2}", " ".join([os.path.basename(p) for p in used] + mine))))
    return {"unit": unit, "course": course, "course_name": os.path.basename(course.rstrip("/")),
            "recordings": used, "not_used": unused, "deck": os.path.join(lec, decks[0]) if decks else None,
            "notes": notes, "syllabus": sy[0] if sy else None, "date": dates[0] if dates else None}


# ---------------------------------------------------------------- the way in (12-16-26)
# One set of rules for every door: the Binder's folder, the Kit's own page, and another program's drop. A door hands files over; what they are called and where they go is settled here, and the
# Binder's timer starts the processing, one lecture at a time, again when the transcribing machine was not ready.

AUDIO = (".m4a", ".mp3", ".wav", ".aac", ".flac", ".ogg", ".opus", ".caf", ".aiff", ".aif")
VIDEO = (".mp4", ".mov", ".m4v", ".mkv", ".webm")
SLIDES = (".pdf", ".pptx", ".ppt", ".key")


def safe_title(t):
    return re.sub(r"\s+", " ", re.sub(r'[:<>"|?*\\/\x00-\x1f]', " ", t or "")).strip(" .-—")[:80] or "lecture"


def unit_of(names, fallback=None):
    """The lecture a group of files is of: the first name in the Binder's schema, else the label one carries (L10), else what the door says."""
    for n in names:
        got, _ = binder.parse(os.path.basename(n))
        if got and got[1]:
            return got[1]
    for n in names:
        m = re.search(r"(^|[^A-Za-z0-9])L(\d{1,2})(?![0-9])", os.path.basename(n), re.I)
        if m:
            return "L%d" % int(m.group(2))
    return fallback


def in_order(paths):
    """Recordings by the part number the schema gives, then by name."""
    def key(p):
        got, _ = binder.parse(os.path.basename(p))
        part = got[3] if got and got[3] else None
        return (part is None, part or 0, os.path.basename(p).lower())
    return sorted(paths, key=key)


def _same(a, b):
    """The same file sent twice: one size, and the same first and last megabyte."""
    if os.path.getsize(a) != os.path.getsize(b):
        return False
    with open(a, "rb") as x, open(b, "rb") as y:
        if x.read(1 << 20) != y.read(1 << 20):
            return False
        at = max(0, os.path.getsize(a) - (1 << 20)); x.seek(at); y.seek(at)
        return x.read() == y.read()


def _put(src, dst, move=False):
    """Onto the shelf whole or not at all; a name already there is never written over."""
    if os.path.exists(dst):
        raise FileExistsError("%s is already on the shelf" % os.path.basename(dst))
    part = os.path.join(os.path.dirname(dst), ".%s.part" % os.path.basename(dst))
    try:
        (shutil.move if move else shutil.copyfile)(src, part)
        os.replace(part, dst)
    finally:
        if os.path.exists(part):
            os.remove(part)
    return dst


def shelve_recording(course, unit, src, move=False, ext=None):
    """A recording onto the course's shelf under the next part number. Returns (path, whether it is new)."""
    ext = (ext or os.path.splitext(src)[1]).lower()
    d = os.path.join(shelf(course), "Recordings"); os.makedirs(d, exist_ok=True)
    word, parts = "Zoom" if ext in VIDEO else "Recording", [0]
    for f in sorted(os.listdir(d)):
        got, _ = binder.parse(f)
        if got and got[1] == unit and got[0] in ("zoom", "recording"):
            if _same(src, os.path.join(d, f)):
                return os.path.join(d, f), False
            if got[0] == word.lower():
                parts.append(got[3] or 1)
    return _put(src, os.path.join(d, "%s %s %d%s" % (unit, word, max(parts) + 1, ext)), move), True


def shelve_material(course, unit, kind, src, title=""):
    """A deck or notes onto the shelf, where the processing looks for them, only where the lecture has none there. Returns the path or None."""
    have = inputs(course, unit, recordings=["-"])
    if have["deck" if kind == "slides" else "notes"]:
        return None
    ext = os.path.splitext(src)[1].lower()
    if (kind == "slides" and ext != ".pdf") or (kind == "notes" and ext not in (".md", ".txt")):
        return None
    os.makedirs(shelf(course), exist_ok=True)
    dst = os.path.join(shelf(course), "%s %s - %s%s" % (unit, "Slides" if kind == "slides" else "Notes", safe_title(title), ext))
    return None if os.path.exists(dst) else _put(src, dst)


def receive(course, files, unit=None, title=""):
    """What a door hands over, onto the course's shelves. Nothing there is written over. Returns {"unit", "filed", "left", "recordings"}."""
    if not os.path.isdir(course):
        raise ValueError("no course folder at %s" % course)
    files = [f for f in files if os.path.isfile(f)]
    unit = unit_of(files, unit)
    if not unit or not re.match(r"L\d{1,3}$", unit):
        raise ValueError("which lecture this is could not be told. Name a file with its number, such as L10 Recording 1.m4a")
    out = {"unit": unit, "filed": [], "left": [], "recordings": 0}
    rest = [f for f in files if os.path.splitext(f)[1].lower() not in AUDIO + VIDEO]
    for p in rest:                              # the deck and notes first: the processing may start as soon as a recording is there
        ext, name = os.path.splitext(p)[1].lower(), os.path.basename(p)
        got, _ = binder.parse(name)
        kind = got[0] if got and got[0] in ("slides", "notes") else "slides" if ext in SLIDES and not re.search(r"notes", name, re.I) else "notes"
        src, tmp = p, None
        try:
            if kind == "slides" and ext != ".pdf":
                import intake
                tmp = tempfile.mkdtemp(prefix="deck-")
                src = intake.to_pdf(shutil.copy2(p, os.path.join(tmp, name)))
                if not src or not src.lower().endswith(".pdf"):
                    out["left"].append([name, "it could not be turned into pages; export it as a PDF"]); continue
            to = shelve_material(course, unit, kind, src, title or re.sub(r"(?i)\b(slides?|notes)\b", "", re.sub(r"(?i)^\s*%s\b" % unit, "", os.path.splitext(name)[0])))
        finally:
            if tmp:
                shutil.rmtree(tmp, ignore_errors=True)
        if to:
            out["filed"].append(os.path.basename(to))
        elif kind == "notes" and ext not in (".md", ".txt"):
            out["left"].append([name, "notes are read here from a .md or .txt file; a picture or PDF of them goes in through the Kit's page"])
        else:
            out["left"].append([name, "%s already has %s on the shelf" % (unit, "its slides" if kind == "slides" else "notes")])
    for p in in_order([f for f in files if f not in rest]):
        to, new = shelve_recording(course, unit, p)
        if new:
            out["filed"].append(os.path.basename(to)); out["recordings"] += 1
        else:
            out["left"].append([os.path.basename(p), "already on the shelf as %s" % os.path.basename(to)])
    return out


BRACKET = re.compile(r"(?<!\[)\[(?!\[)([^\[\]\n]{1,400})\](?!\]|\()")


def processor_notes(text):
    """His notes for the processor: text in single brackets. Obsidian embeds [[...]], time stamps [A/03:00] or [03:00]
    and links [text](address) are not his notes for the processor (seen in his notes, 11-15-26)."""
    out = []
    for m in BRACKET.finditer(text or ""):
        s = m.group(1).strip()
        if re.match(r"^([A-H]/)?\d{1,3}:\d\d(:\d\d)?$", s) or re.match(r"^[xX ]$", s) or not s:
            continue
        out.append(s)
    return out


def deck_pages(pdf):
    """Slide number -> text, and slide number -> title (its first line)."""
    pages, titles = {}, {}
    if not pdf:
        return pages, titles
    r = subprocess.run(["pdfinfo", pdf], capture_output=True, text=True)
    m = re.search(r"Pages:\s+(\d+)", r.stdout)
    n = int(m.group(1)) if m else 0
    for i in range(1, n + 1):
        t = subprocess.run(["pdftotext", "-layout", "-f", str(i), "-l", str(i), pdf, "-"], capture_output=True, text=True).stdout
        pages[i] = t.strip()
        lines = [l.strip() for l in t.split("\n") if l.strip()]
        t0 = re.sub(r"\s+", " ", lines[0]) if lines else ""
        if len(lines) > 1 and re.search(r"\b(of|and|the|in|for|to|with|on|a|an|&|-|–|:)$", t0, re.I):
            t0 += " " + re.sub(r"\s+", " ", lines[1])       # a title broken across two lines ("Functional Neuroanatomy of / Amygdala in MH Conditions")
        titles[i] = t0[:90]
    return pages, titles


# ---------------------------------------------------------------- the transcript, by code

def speaker_names(rec):
    """SPEAKER_xx -> Instructor | the learner's label | Student, from talk time and the match to the voice sample."""
    talk, match = rec.get("speaker_talk") or {}, rec.get("voice_match") or {}
    if not talk:
        return {}
    inst = max(talk, key=talk.get)
    names = {s: "Student" for s in talk}
    names[inst] = "Instructor"
    cand = [(v, s) for s, v in match.items() if s != inst and v is not None and v >= VOICE_MIN]
    if cand:
        names[max(cand)[1]] = LEARNER
    return names


def word_speakers(words, turns, names):
    """Each word's speaker name: the turn holding its middle, else the nearest turn; a run of one or two words
    between the same speaker on both sides is taken as the diarizer's noise and given to that speaker."""
    if not turns:
        return [None] * len(words)
    ts = sorted(turns)
    out, j = [], 0
    for w in words:
        m = (w[0] + w[1]) / 2
        while j < len(ts) - 1 and ts[j][1] < m:
            j += 1
        best = min(ts[max(0, j - 1):j + 2], key=lambda t: 0 if t[0] <= m <= t[1] else min(abs(m - t[0]), abs(m - t[1])))
        out.append(names.get(best[2]))
    runs, k = [], 0
    while k < len(out):
        e = k
        while e < len(out) and out[e] == out[k]:
            e += 1
        runs.append([k, e, out[k]]); k = e
    for i in range(1, len(runs) - 1):
        if runs[i][1] - runs[i][0] <= 2 and runs[i - 1][2] == runs[i + 1][2]:
            for x in range(runs[i][0], runs[i][1]):
                out[x] = runs[i - 1][2]
    return out


def build_lines(result):
    """Each recording's segments as lines: (rec letter, start s, text, speaker name or None).
    A segment in which the speaker changes is cut at the change, by the words' times."""
    out = []
    for k, rec in enumerate(result["recordings"]):
        letter = "ABCDEFGH"[k]
        names = speaker_names(rec)
        turns = rec.get("speakers") or []
        words = rec.get("words") or []
        who_w = word_speakers(words, turns, names) if turns else []
        wi = 0
        for s, e, text in rec["segments"]:
            text = text.strip()
            if not text:
                continue
            while wi < len(words) and words[wi][0] < s - 0.05:
                wi += 1
            we = wi
            while we < len(words) and words[we][0] < e:
                we += 1
            seg_w, seg_who = words[wi:we], who_w[wi:we]
            wi = we
            if not turns:
                out.append([letter, s, text, None]); continue
            if not seg_w:
                ov = {}
                for a, b, sp in turns:
                    o = min(e, b) - max(s, a)
                    if o > 0:
                        ov[sp] = ov.get(sp, 0) + o
                out.append([letter, s, text, names.get(max(ov, key=ov.get)) if ov else None]); continue
            if len(set(seg_who)) == 1:
                out.append([letter, s, text, seg_who[0]]); continue
            a = 0
            for b in range(1, len(seg_w) + 1):
                if b == len(seg_w) or seg_who[b] != seg_who[a]:
                    piece = re.sub(r" (?=[-'][A-Za-z])", "", " ".join(str(w[2]).strip() for w in seg_w[a:b]))
                    out.append([letter, seg_w[a][0], piece, seg_who[a]]); a = b
    return out


def picture_marks(result, framedir, deck, say=print):
    """Per recording with frames: [(sec, slide)] at each change, the seconds the picture could not read, and counts."""
    sa = _anchor_module()
    grids, titles = sa.slide_grids(deck)
    r = subprocess.run(["pdfinfo", deck], capture_output=True, text=True)
    m = re.search(r"Page size:\s+([\d.]+) x ([\d.]+)", r.stdout)
    aspect = float(m.group(1)) / float(m.group(2)) if m else 4 / 3
    out = {}
    for k, rec in enumerate(result["recordings"]):
        if not rec.get("frames"):
            continue
        fp = os.path.join(framedir, rec["frames"])
        if not os.path.isfile(fp):
            say("frames for recording %s were not returned" % "ABCDEFGH"[k]); continue
        cp, times = os.path.join(framedir, rec.get("changes") or "-"), rec.get("change_times") or []
        if times and os.path.isfile(cp) and os.path.getsize(cp) == len(times) * sa.FW * sa.FH:
            ms = sa.match(sa.read_frames(cp), grids, aspect, 0.75, 0.03)      # a frame at every change of the picture (12-16-26)
            end = max(rec.get("duration") or 0, times[-1])
            anc, passed = sa.holds(ms, times, end)
        else:
            ms = sa.match(sa.read_frames(fp), grids, aspect, 0.75, 0.03)
            step = rec.get("frame_step") or STEP
            times, end, passed = [i * step for i in range(len(ms))], len(ms) * step, []
            anc = sa.runs(ms, step, 2)
        unread, i, seq = [], 0, [x[0] for x in ms]
        till = times[1:] + [end]
        while i < len(seq):          # a minute or more with no slide matched: the screen share off, the gallery, a break
            j = i
            while j < len(seq) and seq[j] is None:
                j += 1
            if j > i and till[j - 1] - times[i] >= UNREAD * STEP:
                unread.append((times[i], till[j - 1]))
            i = max(j, i + 1)
        shown = {idx for _, idx in anc}
        out["ABCDEFGH"[k]] = {"anchors": [(s, idx + 1) for s, idx in anc], "unread": unread, "passed": [(s, idx + 1) for s, idx in passed],
                              "matched": round(sum(b - a for a, b, x in zip(times, till, seq) if x is not None)), "frames": round(end - times[0]) if times else 0,
                              "seen": len(shown), "slides": len(grids),
                              "unseen": [n + 1 for n in range(len(grids)) if n not in shown and n not in {x for _, x in passed}]}
    return out


def open_lines(lines, marks):
    """The line numbers (0-based) the picture does not place: every line of a recording with no picture, and the lines
    of a Zoom recording said before its first mark or inside a stretch it could not read."""
    op = set()
    for i, (rec, s, _, _) in enumerate(lines):
        pm = marks.get(rec)
        if not pm:
            op.add(i); continue
        first = pm["anchors"][0][0] if pm["anchors"] else None
        if first is None or s < first or any(a <= s < b for a, b in pm["unread"]):
            op.add(i)
    return op


# ---------------------------------------------------------------- the model

def course_block(inp, today):
    sy = runner.read_text(inp["syllabus"]) if inp["syllabus"] else None
    return sy


def materials(inp, pages, titles, today, exam=None):
    """The opening every call shares, in this order: the course, the lecture's topic, the deck, the learner's notes."""
    sy = runner.read_text(inp["syllabus"]) if inp["syllabus"] else ""
    place = runner.syllabus_place(sy, inp["unit"], [inp["date"]] if inp["date"] else []) if sy else None
    notes = "\n\n".join("=== %s ===\n%s" % (os.path.basename(p), runner.read_text(p) or "") for p in inp["notes"])
    pn = processor_notes(notes)
    deck_title = titles.get(1, "") if titles else ""
    parts = ["1. THE COURSE\ncourse: %s\ntoday: %s%s\n=== syllabus: %s ===\n%s" % (
                 inp["course_name"], today.isoformat(), ("\nexam: %s" % exam) if exam else "",
                 os.path.basename(inp["syllabus"]) if inp["syllabus"] else "none held", (sy or "").strip()[:30000]),
             "2. THE LECTURE'S TOPIC\nlecture: %s%s\non the syllabus: %s\nthe deck's title: %s" % (
                 inp["unit"], (" of %s" % inp["date"]) if inp["date"] else "", place or "not found by name or date", deck_title or "no deck"),
             "3. THE SLIDE DECK (%s)\n%s" % (os.path.basename(inp["deck"]) if inp["deck"] else "none held",
                                            "\n".join("=== slide %d ===\n%s" % (k, re.sub(r"\n\s*\n+", "\n", pages[k]).strip()[:1500]) for k in sorted(pages)) or "(no deck)"),
             "4. THE %s'S CLASS NOTES\n%s%s" % (LEARNER.upper(), notes.strip() or "(no notes)",
                 ("\n\nTHE %s'S NOTES FOR THE PROCESSOR (written in brackets in the notes above; instructions from the learner):\n" % LEARNER.upper() + "\n".join("- " + x for x in pn)) if pn else "")]
    return "\n\n".join(parts), pn


def numbered(lines, marks, titles, op, placed=None, start=0):
    """The transcript as the model reads it: numbered lines, recording breaks, slide marks, speaker labels; a line the
    picture did not place begins with '?'. `lines` may be a piece of the whole, beginning at line `start`; numbers,
    `op` and `placed` stay those of the whole."""
    body, rec, cur, who = [], None, None, None
    pm_iter = {}
    for j, (r, s, text, sp) in enumerate(lines):
        i = start + j
        if r != rec:
            rec, who = r, None
            body.append("--- recording %s begins; its times start again ---" % r if j == 0 and start == 0 or j > 0
                        else "--- recording %s, from %s ---" % (r, mmss(s)))
            pm_iter = list((marks.get(r) or {}).get("anchors", []))
            last = None
            while pm_iter and pm_iter[0][0] <= s:
                last = pm_iter.pop(0)
            if last:
                body.append("▌ Slide %d — %s (from the picture)" % (last[1], titles.get(last[1], ""))); cur = last[1]
        while pm_iter and pm_iter[0][0] <= s:
            sec, n = pm_iter.pop(0)
            if n != cur:
                body.append("▌ Slide %d — %s (from the picture)" % (n, titles.get(n, ""))); cur = n
        if placed and i in placed:
            n = placed[i]
            body.append("▌ Slide %d — %s (from the talk)" % (n, titles.get(n, "")) if n else "▌ (on none of these slides, from the talk)")
        lab = ""
        if sp and sp != who:
            lab, who = sp + ": ", sp
        body.append("%d %s[%s] %s%s" % (i + 1, "? " if i in op else "", mmss(s), lab, text))
    return "\n".join(body)


def place_or_fix(o, a, b, lines, op, pages, fpages, sy_text, notes_text, placed, fixes, moves):
    """One object of job a's reply for the part of lines a..b: a slide move into `placed` or a word into `fixes`,
    checked against the slides; anything outside the part or malformed is counted as dropped."""
    try:
        if "fix" in o:
            i = int(o["fix"]) - 1
            heard, write, src = str(o["heard"]).strip(), str(o["write"]).strip(), str(o.get("source") or "topic").strip().lower()
            if not (a <= i < b) or not heard or not write or heard.lower() not in lines[i][2].lower():
                moves["dropped"] += 1; return
            if write != "[unintelligible]":
                m = re.match(r"slide\s+(\d+)", src)
                fw = runner.flat(write)
                on = [k for k in sorted(fpages) if fw and re.search(r"\b%s\b" % re.escape(fw), fpages[k])]
                if m and int(m.group(1)) in on:
                    src = "slide %s" % m.group(1)
                elif on:
                    src = "slide %d" % on[0]          # on another slide than the one named: said as from the slide it is on
                elif fw and fw in runner.flat(sy_text):
                    src = "syllabus"
                elif fw and fw in runner.flat(notes_text):
                    src = "notes"
                else:
                    src = "topic"
            else:
                src = "none"
            fixes.append((i, heard, write, src))
        elif "line" in o:
            i, n, on = int(o["line"]) - 1, int(o["slide"]), str(o.get("on") or "")
            if i not in op or not (a <= i < b) or not (0 <= n <= max(pages or {0: 0})):
                moves["dropped"] += 1; return
            fo = runner.flat(on)
            if n == 0:
                moves["off"] += 1
            elif len(fo.split()) < 2:
                moves["blank"] += 1
            elif fo in fpages.get(n, ""):
                moves["found"] += 1
            else:
                others = [k for k in fpages if fo in fpages[k]]
                if len(others) == 1:
                    n = others[0]; moves["moved"] += 1
                else:
                    moves["unfound"] += 1
            placed[i] = n
    except (KeyError, ValueError, TypeError):
        moves["dropped"] += 1


def pieces(lines, span=None):
    """The transcript cut into pieces of at most `span` seconds of one recording each: (first line, end line).
    Measured 11-15-26 on L10: read whole, job a fixed 3 of 8 marked content words; read in 20 minutes, 7."""
    span = span or PIECE
    run, off, last = [], 0.0, {}          # each line's time counted across recordings (B's times follow A's)
    for r, t, _, _ in lines:
        if r not in last and last:
            off = run[-1]
        last[r] = t
        run.append(off + t)
    out, a = [], 0
    for i in range(1, len(lines) + 1):
        if i == len(lines) or run[i] - run[a] >= span:
            out.append((a, i)); a = i
    return out


KEPT = {"path": None}          # where a lecture's finished calls wait until it is done, so one that stopped goes on from there (12-16-26)


def kept_calls():
    try:
        with open(KEPT["path"], encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def ask(model, system, label, say=print):
    t0 = time.time()
    key = hashlib.sha256("\0".join((getattr(model, "label", "?"), label, system)).encode("utf-8")).hexdigest()
    had = kept_calls().get(key) if KEPT["path"] else None
    if had:
        say("kept from the run that stopped: %s" % label)
        return had[0], had[1]
    say("model: %s" % label)
    old_t, old_e = getattr(model, "timeout", None), getattr(model, "effort", None)
    if old_t:
        model.timeout = 2400
    if old_e:
        model.effort = None
    try:
        reply = model.reply(system, [{"role": "user", "content": label}])
    finally:
        if old_t:
            model.timeout = old_t
        if old_e:
            model.effort = old_e
    took = round(time.time() - t0)
    if KEPT["path"] and reply.strip():
        write_atomic(KEPT["path"], json.dumps({**kept_calls(), key: [reply, took]}, ensure_ascii=False))
    return reply, took


def jsonl(reply):
    out, bad = [], 0
    for l in reply.splitlines():
        l = l.strip().rstrip(",")
        if l.startswith("{"):
            try:
                out.append(json.loads(l))
            except ValueError:
                bad += 1
    return out, bad


JOB_A1 = """THE JOB: SLIDE PLACES

The transcript above is Whisper's, from the recording. A line that begins with "?" was not placed on a slide by the Zoom picture (there was no picture, or the screen could not be read). Walk the transcript in order and mark each point, among those "?" lines, where the instructor moves to another slide: forward, skipping or back. What the instructor says is said in relation to the slides. A slide's own words, names, numbers and terms turning up in the talk are the evidence. Where the talk leaves the slides (a story, a question from the room, a break, housekeeping), the slide in front stays the same: write nothing. Where a stretch is plainly taught from material on none of these slides, give slide 0. Where a slide is a picture and the talk describes what is shown, place it with "on": "". Do not move on because time has passed; move when the talk does.
   {"line": <first line said from the slide>, "slide": <slide number>, "on": "<three to ten words copied exactly from that slide's text>"}

Reply with one JSON object per line and nothing else."""

JOB_A2 = """THE JOB: MISHEARD WORDS

The transcript above is Whisper's, from the recording, with the slide in front marked. Read it against the deck, the course, the notes and the talk around each word, and find the content words Whisper misheard: a term, a name, a test or scale (often said as letters, such as MASC), a number, a word that sounds like the right one. Leave small words that do not change the meaning. For each one:
   {"fix": <line number>, "heard": "<the word or words exactly as they stand in that line>", "write": "<what was said>", "source": "slide <n>" | "syllabus" | "notes" | "topic"}
When you are sure a word was misheard but cannot tell what was said, write "write": "[unintelligible]" and "source": "none". Do not correct a word that was heard right; when in doubt, leave it.

Reply with one JSON object per line and nothing else."""

JOB_B = """THE JOB: THE PRACTICAL

From this lecture, take every practical item:
- exam: a mention of what is on an exam or quiz, its form, its date
- homework: an assignment, a reading to do, a task
- deadline: a due date, or a change to one
- highlight: the instructor's own pointer to what matters ("make sure you know", "this will be on the exam")
- overview: the instructor's own agenda or summary of the lecture, if given

Each item:
{"kind": "exam"|"homework"|"deadline"|"highlight"|"overview", "text": "<the item, in plain words>", "when": "<date or time named, or null>", "cite": ["<citation>", ...], "replaces": "<id of an earlier entry this changes, or null>"}

A citation is one of: `A 12:34 "words copied exactly from the transcript line at that time"`, `slide 12 "words copied exactly from that slide"`, `notes "words copied exactly from the notes"`, `syllabus "words copied exactly from the syllabus"`. Every item needs at least one. Copy the words character for character; a program looks for them.
EARLIER ENTRIES in the course's running document are given below with their ids; when this lecture changes one (a moved deadline, a changed exam form), name its id in "replaces". Do not repeat an earlier entry that this lecture does not change.
Reply with one JSON object per line and nothing else."""

JOB_C = """THE JOB: THE IMPORTANT CONTENT

Grounded in the course (its syllabus, its exam, where this lecture sits), write what was important in this lecture, in these parts, as markdown bullets under these headings exactly:
### Depth
What the lecture spent the most time on, and what the instructor returned to. Use the slide marks and the times.
### Signals
What the slides or the talk marked as important: an opening agenda or closing summary, "this will be on the exam", "make sure you know", repetition, a return to a slide, a slide dwelt on.
### The %LEARNER%'s questions
Each question the learner asked (lines labelled "%LEARNER%:", and questions their notes record as their own), the instructor's answer, and the material it bears on. If the labels and their notes disagree, say so in the bullet. If they asked none, write "- None found."
### Key ideas
The lecture's main ideas, each in a sentence or two.
### In detail
The detailed content beneath the key ideas: definitions, mechanisms, names, numbers, distinctions, examples the instructor used.

Every bullet ends with one or more citations, each in square brackets: `[A 12:34 "words copied exactly from that transcript line"]`, `[slide 12 "words copied exactly from that slide"]`, `[notes "words copied exactly"]`, `[syllabus "words copied exactly"]`. Copy the words character for character; a program looks for them and removes a bullet whose words it cannot find.
Reply with the markdown only.""".replace("%LEARNER%", LEARNER)

JOB_D = """THE JOB: REREAD BEFORE FINALIZING

Below are your drafts of the practical items and the important content for this lecture, and the citations a program could not find in the materials. Reread both drafts against the materials. Fix each failed citation by copying the words exactly from the place named, or move the citation to where the words are, or remove the point if the materials do not carry it. Fill anything important that the drafts missed. Keep every rule of the two jobs.

Reply with exactly two parts:
=== PRACTICAL ===
<the practical items, one JSON object per line>
=== IMPORTANT ===
<the important content, markdown under the same five headings>"""


# ---------------------------------------------------------------- the checks, by code

CITE = re.compile(r'(?:\[)?(?:([A-H])\s+(\d{1,3}:\d\d(?::\d\d)?)|slide\s+(\d+)|(notes|syllabus))\s+"([^"]{3,400})"(?:\])?')


def checker(lines, pages, notes_text, sy_text):
    by_rec = {}
    for r, s, text, _ in lines:
        by_rec.setdefault(r, []).append((s, runner.flat(text)))
    fpages = {k: runner.flat(v) for k, v in pages.items()}
    fnotes, fsy = runner.flat(notes_text), runner.flat(sy_text)

    def ok(m):
        rec, stamp, slide, where, q = m.groups()
        fq = runner.flat(q)
        if not fq:
            return False
        if rec:
            t = secs(stamp)
            near = " ".join(x for s, x in by_rec.get(rec, []) if t - 90 <= s <= t + 90)
            return fq in near
        if slide:
            return fq in fpages.get(int(slide), "")
        return fq in (fnotes if where == "notes" else fsy)
    return ok


def check_practical(items, ok):
    good, failed = [], []
    for it in items:
        cites = [CITE.search(c) for c in (it.get("cite") or []) if isinstance(c, str)]
        if cites and all(c and ok(c) for c in cites):
            good.append(it)
        else:
            failed.append(it)
    return good, failed


def check_important(md, ok):
    """Bullets whose every citation is found are kept; the others are listed. Headings and the 'None found' line stay."""
    kept, failed = [], []
    for l in md.split("\n"):
        s = l.strip()
        if s.startswith(("- ", "* ")) and not re.match(r"^[-*]\s+None found", s):
            cs = list(CITE.finditer(s))
            if cs and all(ok(c) for c in cs):
                kept.append(l)
            else:
                failed.append(s)
        elif s.startswith("###") or re.match(r"^[-*]\s+None found", s) or not s:
            kept.append(l)
    return "\n".join(kept).strip(), failed


# ---------------------------------------------------------------- the running documents

def read_sections(path, title):
    """(head, {unit: text}) of a running document whose sections are '## L10 …'."""
    if not os.path.isfile(path):
        return "# %s\n" % title, {}
    text = open(path, encoding="utf-8").read()
    parts = re.split(r"(?m)^(?=## L\d+\b)", text)
    head, secs_ = parts[0], {}
    for p in parts[1:]:
        u = re.match(r"## (L\d+)", p).group(1)
        secs_[u] = p.rstrip() + "\n"
    return head, secs_


def write_sections(path, head, secs_):
    order = sorted(secs_, key=lambda u: int(u[1:]))
    write_atomic(path, head.rstrip() + "\n\n" + "\n".join(secs_[u] for u in order))


def keep_old(course, name, unit, text):
    d = os.path.join(course, ".kept")
    os.makedirs(d, exist_ok=True)
    write_atomic(os.path.join(d, "%s %s %s" % (time.strftime("%Y-%m-%d %H.%M"), unit, name)), text)


KIND = {"exam": "Exam", "homework": "Homework", "deadline": "Deadline", "highlight": "Highlight", "overview": "Overview"}


def practical_section(inp, items, heading):
    out = ["## %s" % heading, ""]
    for k, it in enumerate(items, 1):
        it["id"] = "%s-P%d" % (inp["unit"], k)
        when = (" · %s" % it["when"]) if it.get("when") else ""
        cites = " ".join("[%s]" % c for c in it.get("cite") or [])
        out.append("- **%s**%s · %s %s (%s)" % (KIND.get(it.get("kind"), "Note"), when, it.get("text", "").strip(), cites, it["id"]))
    if not items:
        out.append("- Nothing practical was said in this lecture.")
    return "\n".join(out) + "\n"


def mark_replaced(secs_, items, unit):
    """An earlier entry this lecture changes gets 'Replaced by …' appended; marks made by an earlier run of this lecture go first."""
    for u in list(secs_):
        secs_[u] = re.sub(r" \*\*Replaced by %s-P\d+\.\*\*" % re.escape(unit), "", secs_[u])
    n = 0
    for it in items:
        old = it.get("replaces")
        if not old or not isinstance(old, str):
            continue
        for u in secs_:
            if u != unit and re.search(r"\(%s\)\s*$" % re.escape(old), secs_[u], re.M):
                secs_[u] = re.sub(r"(\(%s\))\s*$" % re.escape(old), r"\1 **Replaced by %s.**" % it["id"], secs_[u], flags=re.M); n += 1
    return n


# ---------------------------------------------------------------- the job

class Job:
    def __init__(self, course, unit, into=None, say=None):
        self.course, self.unit, self.into = course.rstrip("/"), unit, into
        self.state_path = os.path.join(into or shelf(course), ".processing", "%s.json" % unit)
        self.state = {"unit": unit, "stage": "starting", "started": int(time.time()), "log": []}
        self._say = say or print

    def say(self, line):
        self._say(line)
        self.state["log"] = (self.state["log"] + [line])[-40:]
        self.save()

    def stage(self, name, **kw):
        self.state.update(stage=name, updated=int(time.time()), **kw)
        self.save()

    def finish(self, counts):
        """Done: the calls kept in case it stopped are taken away."""
        self.stage("done", done=int(time.time()), counts=counts)
        if KEPT["path"] and os.path.exists(KEPT["path"]):
            os.remove(KEPT["path"])

    def save(self):
        write_atomic(self.state_path, json.dumps(self.state, ensure_ascii=False, indent=1))


def sets_holding(course, unit):
    out = []
    for m in glob.glob(os.path.join(course, "Directives", "*", "manifest.md")):
        b = runner.Box(os.path.dirname(m))
        if unit in b.units():
            out.append(os.path.dirname(m))
    return out


def recording_sig(paths):
    return [[os.path.basename(p), os.path.getsize(p)] for p in paths]


def process(course, unit, recordings=None, from_result=None, into=None, model=None, today=None, say=None, ignore_picture=False, only_a=False):
    """Runs the processing; any stop (a model timeout, a bad file) is written to the state as failed, never left at a stage."""
    held = {}
    try:
        return _process(course, unit, recordings, from_result, into, model, today, say, ignore_picture, only_a, held)
    except Exception as ex:
        job = held.get("job")
        if job is None:
            raise
        job.stage("failed", error="stopped while %s: %s" % (job.state.get("stage"), str(ex)[:300]))
        return job.state


def _process(course, unit, recordings, from_result, into, model, today, say, ignore_picture, only_a, held):
    today = today or dt.date.today()
    job = Job(course, unit, into, say)
    held["job"] = job
    KEPT["path"] = os.path.join(os.path.dirname(job.state_path), ".%s calls.json" % unit)
    inp = inputs(course, unit, recordings)
    job.stage("found the inputs", recordings=recording_sig(inp["recordings"]))
    if not inp["recordings"] and not from_result:
        job.stage("failed", error="no recording of %s named by the schema in Lectures/Recordings" % unit); return job.state
    for f, why in inp["not_used"]:
        job.say("not used: %s (%s)" % (f, why))
    work = os.path.join(os.path.expanduser("~/.cache/lecture-process"), "%s %s" % (os.path.basename(course), unit))
    if from_result:
        result = json.load(open(os.path.join(from_result, "result.json"), encoding="utf-8")); framedir = from_result
    elif str(getattr(model, "label", "")).startswith("stub"):
        job.stage(WAITING, why="the stand-in model is running (a walk or a test), so nothing is transcribed"); return job.state
    else:
        fit, why = transcriber.ready()
        if not fit:
            job.stage(WAITING, why=why); return job.state
        job.stage("transcribing on %s (%d recording%s)" % (transcriber.conf()["name"], len(inp["recordings"]), "" if len(inp["recordings"]) == 1 else "s"))
        try:
            result = transcriber.run(inp["recordings"], work, voice=VOICE, say=job.say)
        except Exception as ex:
            job.stage("failed", error="the transcribing stopped: %s" % ex); return job.state
        framedir = work
    for e in result.get("errors") or []:
        job.say("transcribing: %s" % e)
    lines = build_lines(result)
    if not lines:
        job.stage("failed", error="the transcription returned no speech"); return job.state
    pages, titles = deck_pages(inp["deck"])
    marks = {}
    if inp["deck"] and any(r.get("frames") for r in result["recordings"]):
        job.stage("matching slides to the Zoom picture")
        marks = picture_marks(result, framedir, inp["deck"], say=job.say)
    if ignore_picture:          # a check: the picture's marks are kept aside as the key, and the model places every line
        json.dump({k: v for k, v in marks.items()}, open(os.path.join(into or work, "picture-key.json"), "w"))
        marks = {}
    op = open_lines(lines, marks) if pages else set()
    exam = None
    sets = [] if into else sets_holding(course, unit)
    if sets:
        exam = runner.Box(sets[0]).exam
    mats, pnotes = materials(inp, pages, titles, today, exam)
    notes_text = "\n".join(runner.read_text(p) or "" for p in inp["notes"])
    sy_text = runner.read_text(inp["syllabus"]) if inp["syllabus"] else ""
    model = model or runner.make_model(*settings_model())
    counts = {"lines": len(lines), "picture": {k: {x: v[x] for x in ("matched", "frames", "seen", "slides")} for k, v in marks.items()}}

    # ---- a: slide places and misheard words
    job.stage("placing slides and correcting words")
    fpages = {k: runner.flat(v) for k, v in pages.items()}
    placed, fixes, moves = {}, [], {"found": 0, "moved": 0, "unfound": 0, "blank": 0, "off": 0, "dropped": 0}
    took = 0
    # slide places: one call over the whole transcript, alone (measured 11-15-26 on L10 against the picture key: placed
    # together with the word fixes in 20-minute parts, 61% of lines on the slide; the follower's one call alone, 70%)
    if op:
        job.stage("placing slides")
        reply, t = ask(model, mats + "\n\n5. THE TRANSCRIPT\n" + numbered(lines, marks, titles, op) + "\n\n" + JOB_A1,
                       "job a: slide places, %s" % unit, job.say)
        took += t
        objs, bad = jsonl(reply)
        moves["dropped"] += bad
        for o in objs:
            if "line" in o:
                place_or_fix(o, 0, len(lines), lines, op, pages, fpages, sy_text, notes_text, placed, fixes, moves)
            else:
                moves["dropped"] += 1
    # misheard words: in parts of at most 20 minutes, the slides in front marked
    cuts = pieces(lines)
    for pk, (a, b) in enumerate(cuts):
        job.stage("correcting words (part %d of %d)" % (pk + 1, len(cuts)))
        head = ("This is part %d of %d of the transcript, lines %d to %d. Answer for these lines only.\n" % (pk + 1, len(cuts), a + 1, b)
                if len(cuts) > 1 else "")
        reply, t = ask(model, mats + "\n\n5. THE TRANSCRIPT\n" + head + numbered(lines[a:b], marks, titles, set(), placed=placed, start=a) + "\n\n" + JOB_A2,
                       "job a: misheard words, %s%s" % (unit, " (part %d of %d)" % (pk + 1, len(cuts)) if len(cuts) > 1 else ""), job.say)
        took += t
        objs, bad = jsonl(reply)
        moves["dropped"] += bad
        for o in objs:
            if "fix" in o:
                place_or_fix(o, a, b, lines, op, pages, fpages, sy_text, notes_text, placed, fixes, moves)
            else:
                moves["dropped"] += 1
    counts.update(parts=len(cuts))
    for i, heard, write, src in fixes:      # applied to the line, first occurrence, case kept as written
        r, s, text, sp = lines[i]
        at = text.lower().find(heard.lower())
        lines[i] = [r, s, text[:at] + write + text[at + len(heard):], sp]
    counts.update(a_took=took, moves=moves, placed=len(placed), fixes=len([f for f in fixes if f[2] != "[unintelligible]"]),
                  unintelligible=len([f for f in fixes if f[2] == "[unintelligible]"]))
    job.say("job a: %d slide moves from the talk, %d words corrected, %d marked unintelligible (%ds)" % (len(placed), counts["fixes"], counts["unintelligible"], took))

    # ---- the transcript, written
    tr_md = render(inp, result, lines, marks, titles, placed, fixes, counts, today)
    if only_a:                  # a check of job a alone: the transcript is written into the check folder and nothing else
        write_atomic(os.path.join(into or work, "%s Transcript - check.md" % unit), tr_md)
        job.finish(counts); return job.state
    tr_model = numbered(lines, marks, titles, set(), placed)
    ok = checker(lines, pages, notes_text, sy_text)

    # ---- b: the practical
    pdoc = os.path.join(into or course, PRACTICAL)
    phead, psecs = read_sections(pdoc, "Practical — exams, homework, highlights")
    earlier = "\n".join(v for u, v in sorted(psecs.items(), key=lambda x: int(x[0][1:])) if u != unit) or "(none yet)"
    job.stage("writing the practical entries")
    reply, took_b = ask(model, mats + "\n\n5. THE TRANSCRIPT\n" + tr_model + "\n\n" + JOB_B + "\n\nEARLIER ENTRIES\n" + earlier, "job b: the practical, %s" % unit, job.say)
    items, _ = jsonl(reply)
    items = [it for it in items if isinstance(it, dict) and it.get("text")]

    # ---- c: the important content
    job.stage("writing the important content")
    imp, took_c = ask(model, mats + "\n\n5. THE TRANSCRIPT\n" + tr_model + "\n\n" + JOB_C, "job c: the important content, %s" % unit, job.say)
    if not imp.strip():
        raise RuntimeError("the model sent nothing for the important content")

    # ---- d: checked by code, then reread by the model
    job.stage("checking and rereading")
    good, failed_p = check_practical(items, ok)
    imp_kept, failed_c = check_important(imp, ok)
    fails = ["practical: " + json.dumps(it, ensure_ascii=False) for it in failed_p] + ["important: " + b for b in failed_c]
    drafts = "PRACTICAL DRAFT\n" + "\n".join(json.dumps(it, ensure_ascii=False) for it in items) + "\n\nIMPORTANT DRAFT\n" + imp + \
             "\n\nCITATIONS NOT FOUND\n" + ("\n".join(fails) or "(none: every citation was found)")
    reply, took_d = ask(model, mats + "\n\n5. THE TRANSCRIPT\n" + tr_model + "\n\n" + JOB_B + "\n\n" + JOB_C + "\n\nEARLIER ENTRIES\n" + earlier +
                        "\n\n" + JOB_D + "\n\n" + drafts, "job d: reread, %s" % unit, job.say)
    m = re.search(r"=== PRACTICAL ===\s*(.*?)\s*=== IMPORTANT ===\s*(.*)$", reply, re.S)
    if m:
        items2, _ = jsonl(m.group(1))
        items2 = [it for it in items2 if isinstance(it, dict) and it.get("text")]
        good2, failed_p2 = check_practical(items2, ok)
        imp2, failed_c2 = check_important(m.group(2).strip(), ok)
    else:
        job.say("the reread did not come back in its two parts; the checked drafts are kept")
        good2, failed_p2, imp2, failed_c2 = good, failed_p, imp_kept, failed_c
    counts.update(practical=len(good2), practical_removed=len(failed_p2), important_bullets=len(re.findall(r"(?m)^\s*[-*] ", imp2)),
                  important_removed=len(failed_c2), first_failed=len(fails), b_took=took_b, c_took=took_c, d_took=took_d)

    # ---- filed
    job.stage("filing")
    title = titles.get(1, "") or ""
    heading = "%s%s%s" % (unit, (" · %s" % inp["date"]) if inp["date"] else "", (" · %s" % title) if title else "")
    out_dir = into or shelf(course)
    tname = "%s Transcript - processed %s.md" % (unit, today.strftime("%m-%d-%y"))
    write_atomic(os.path.join(out_dir, tname), tr_md)
    if unit in psecs:
        keep_old(into or course, PRACTICAL, unit, psecs[unit])
    psecs[unit] = practical_section(inp, good2, heading)
    rep = mark_replaced(psecs, good2, unit)
    if not phead.strip().startswith("#") or "kept by lecture processing" not in phead:
        phead = "# Practical — exams, homework, highlights\n\n%s. One running document for the course, a section per lecture; kept by lecture processing (Recitation Kit). An entry a later lecture changes is marked, never deleted. Each entry carries its quotes and its id.\n" % inp["course_name"]
    write_sections(pdoc, phead, psecs)
    idoc = os.path.join(into or course, IMPORTANT)
    ihead, isecs = read_sections(idoc, "Important content")
    if unit in isecs:
        keep_old(into or course, IMPORTANT, unit, isecs[unit])
    if "kept by lecture processing" not in ihead:
        ihead = "# Important content\n\n%s. One running document for the course, a section per lecture; kept by lecture processing (Recitation Kit). Every point carries the words it rests on, found in the transcript, the deck, the notes or the syllabus.\n" % inp["course_name"]
    isecs[unit] = "## %s\n\n%s\n" % (heading, imp2)
    write_sections(idoc, ihead, isecs)
    filed = []
    for sd in sets:
        b = runner.Box(sd)
        kept = os.path.join(b.mat, ".kept"); os.makedirs(kept, exist_ok=True)
        for f in b.unit_files(unit):
            if re.search(r"transcript|important content", f, re.I) or f == os.path.basename(b.follow_path(unit)):
                shutil.move(os.path.join(b.mat, f), os.path.join(kept, "%s %s" % (time.strftime("%Y-%m-%d %H.%M"), f)))
        shutil.copy2(os.path.join(out_dir, tname), os.path.join(b.mat, tname))
        write_atomic(os.path.join(b.mat, "%s — Important content.md" % unit), "# %s — Important content\n\nFrom `%s` in the course folder, made by lecture processing %s.\n\n%s\n" % (unit, IMPORTANT, today.isoformat(), imp2))
        if inp["deck"] and not b.find(unit, "slides"):
            shutil.copy2(inp["deck"], os.path.join(b.mat, os.path.basename(inp["deck"])))
        filed.append(os.path.basename(sd))
    counts.update(replaced=rep, sets=filed, transcript=tname)
    job.finish(counts)
    job.say("done: transcript %s; %d practical entries; %d important points; filed in %s" % (
        tname, counts["practical"], counts["important_bullets"], ", ".join(filed) if filed else ("the check folder" if into else "no study set")))
    return job.state


def gone_by(marks, r):
    """The slides of one recording shown for under a second, each with its time: shown to the class, nothing said from them."""
    p = (marks.get(r) or {}).get("passed") or []
    sweeps = []
    for t, n in p:                  # one press after another, within three seconds, is one sweep through the deck
        if sweeps and t - sweeps[-1][1] <= 3:
            sweeps[-1][1] = t; sweeps[-1][2].append(n)
        else:
            sweeps.append([t, t, [n]])
    return ["", "### Slides passed in under a second, recording %s" % r] + \
        ["- %s: %s" % (mmss(a), ", ".join(map(str, ns))) for a, _, ns in sweeps] if p else []


def render(inp, result, lines, marks, titles, placed, fixes, counts, today):
    recs = result["recordings"]
    fx = {}
    for i, heard, write, src in fixes:
        fx.setdefault(lines[i][0], []).append((lines[i][1], heard, write, src))
    pic = "; ".join("recording %s: a slide read for %d of %d minutes, %d of %d slides seen" % (k, round(v["matched"] / 60), round(v["frames"] / 60), v["seen"], v["slides"])
                    + ("; not recognised on screen: %s" % ", ".join(map(str, v["unseen"])) if v.get("unseen") else "") for k, v in sorted(marks.items()))
    spk = "labelled by voice (instructor by most talk; the learner by a match to a sample of their voice)" if any(r.get("speakers") for r in recs) else "not separated"
    head = ["# %s, %s%s (faster-whisper %s, processed %s)" % (inp["course_name"], inp["unit"], (", lecture of %s" % inp["date"]) if inp["date"] else "", result.get("whisper") or "large-v3", today.isoformat()),
            "",
            "Source: %s, in that order. Slide marks: %s%s. Speakers: %s. Misheard words: %d corrected, %d marked [unintelligible]; each recording's list of changes closes it. Made by lecture processing (Recitation Kit, lecture.py)." % (
                ", ".join(os.path.basename(p) for p in inp["recordings"]) or "a transcribing already made",
                ("from the Zoom picture (%s)" % pic) if pic else "none from a picture",
                ("; %d moves from the talk, marked \"(from the talk)\"" % len(placed)) if placed else "", spk, counts["fixes"], counts["unintelligible"])]
    out, cur, rec, who = head, None, None, None
    anc = {}
    for i, (r, s, text, sp) in enumerate(lines):
        if r != rec:
            if rec and fx.get(rec):
                out += ["", "### Changes to recording %s" % rec] + ['- [%s] heard "%s", written "%s" (%s)' % (mmss(t), h, w, "from " + src if src not in ("none",) else "nothing found") for t, h, w, src in fx[rec]]
            out += gone_by(marks, rec)
            k = "ABCDEFGH".index(r)
            rr = recs[k] if k < len(recs) else {}
            out += ["", "## Recording %s (%s, %s)" % (r, os.path.basename(inp["recordings"][k]) if k < len(inp["recordings"]) else rr.get("file", ""), mmss(rr.get("duration") or 0)), ""]
            rec, who, anc = r, None, list((marks.get(r) or {}).get("anchors", []))
        while anc and anc[0][0] <= s:
            sec, n = anc.pop(0)
            if n != cur:
                out += ["", "▌ Slide %d — %s" % (n, titles.get(n, "")), ""]; cur = n
        if i in placed:
            n = placed[i]
            out += ["", ("▌ Slide %d — %s (from the talk)" % (n, titles.get(n, ""))) if n else "▌ Slide 0 — on none of these slides (from the talk)", ""]
            cur = n
        lab = ""
        if sp and sp != who:
            lab, who = sp + ": ", sp
        out.append("[%s] %s%s" % (mmss(s), lab, text))
    if rec and fx.get(rec):
        out += ["", "### Changes to recording %s" % rec] + ['- [%s] heard "%s", written "%s" (%s)' % (mmss(t), h, w, "from " + src if src != "none" else "nothing found") for t, h, w, src in fx[rec]]
    out += gone_by(marks, rec)
    return "\n".join(out) + "\n"


def settings_model():
    """The model instance.json names, as make_model takes it; asked for only where the command line names none."""
    m = INSTANCE.get("model") or {}
    if not m.get("use"):
        sys.exit("no model is named: give --model, or write one under \"model\" in instance.json")
    return m["use"], m.get("name"), m.get("key_env")


def pending(course):
    """Units with schema-named recordings in Lectures/Recordings whose processing has not run on those same recordings.
    A run that failed is not tried again on the same recordings; one waiting to be transcribed is."""
    d = os.path.join(shelf(course), "Recordings")
    units = set()
    for f in os.listdir(d) if os.path.isdir(d) else []:
        got, _ = binder.parse(f)
        if got and got[0] in ("zoom", "recording"):
            units.add(got[1])
    out = []
    for u in sorted(units, key=lambda x: int(x[1:])):
        used, _ = schema_recordings(course, u)
        sp = os.path.join(shelf(course), ".processing", "%s.json" % u)
        st = json.load(open(sp, encoding="utf-8")) if os.path.isfile(sp) else {}
        if st.get("recordings") == recording_sig(used) and st.get("stage") not in WAITS:
            continue
        out.append(u)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="lecture processing for the Recitation Kit")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("process")
    p.add_argument("--course", required=True); p.add_argument("--unit", required=True)
    p.add_argument("--recording", action="append"); p.add_argument("--from-result"); p.add_argument("--into")
    p.add_argument("--model"); p.add_argument("--model-name"); p.add_argument("--key-env"); p.add_argument("--today")
    p.add_argument("--only-a", action="store_true", help="a check: run job a alone and write its transcript into --into")
    p.add_argument("--ignore-picture", action="store_true", help="a check: place every line from the talk; the picture's marks are written aside as the key")
    q = sub.add_parser("pending")
    q.add_argument("--course", required=True)
    v = sub.add_parser("receive", help="files a door hands over, onto the course's shelves")
    v.add_argument("--course", required=True); v.add_argument("--unit"); v.add_argument("--title", default=""); v.add_argument("files", nargs="+")
    a = ap.parse_args(argv)
    if a.cmd == "receive":
        try:
            print(json.dumps(receive(a.course, a.files, a.unit, a.title), ensure_ascii=False))
            return 0
        except (ValueError, OSError) as ex:
            print(json.dumps({"error": str(ex)}, ensure_ascii=False))
            return 1
    if a.cmd == "pending":
        print("\n".join(pending(a.course)))
        return 0
    os.makedirs(os.path.dirname(LOCK), exist_ok=True)
    lk = open(LOCK, "a")
    try:
        fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("another lecture is being processed; this one waits for the next pass")
        return 3
    model = runner.make_model(a.model, a.model_name, a.key_env) if a.model else runner.make_model(*settings_model())
    today = dt.date.fromisoformat(a.today) if a.today else None
    st = process(a.course, a.unit, a.recording, a.from_result, a.into, model, today, ignore_picture=a.ignore_picture, only_a=a.only_a)
    print(json.dumps({k: st.get(k) for k in ("stage", "error", "why", "counts")}, ensure_ascii=False, indent=1))
    return 0 if st.get("stage") in ("done",) + WAITS else 1


if __name__ == "__main__":
    sys.exit(main())
