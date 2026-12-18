#!/usr/bin/env python3
"""app.py: the Recitation app. One page, opened in a browser, over the kit's runner. Standard library only.

    python3 app.py <library> --model claude-cli --model-name sonnet --window 200000 [--host 127.0.0.1] [--port 8921]

<library> is a folder; every folder under it that holds a `manifest.md` is a study set (a box). The app lists them, makes
new ones, takes materials in (slides, a transcript, a reading, a syllabus, notes, a recording), has cards written from a
lecture or a reading, runs a study, learn or ponder session on the runner, and shows what the log supports. Nothing in it
is typed as a command: a waiver, a mode, a practice set and the end of a session are buttons that send the runner the
same words a person would have typed. The runner is unchanged by it and still runs alone (`runner.py <box>`).
"""
import argparse, datetime as dt, hashlib, json, os, pickle, re, shutil, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import runner, analyze, course, exam, intake, settings, sorter, check as knowledge
try:
    import lecture      # lecture processing (11-15-26); the app runs without it
except Exception as ex:
    lecture = None
    print("lecture processing is off: %s" % ex, file=sys.stderr)

PAGE = os.path.join(HERE, "app.html")
BAD = re.compile(r'[:<>"|?*\\/\x00-\x1f]')      # no character a Mac or a Windows share cannot hold in a name
KINDS = ("slides", "transcript", "reading", "syllabus", "notes", "recording", "assessment", "label", "past")
MAX_UPLOAD = 400 * 1024 * 1024
MAX_RECORDING = 4 * 1024 * 1024 * 1024       # a recording is written to disk as it arrives and is never held in memory (12-16-26)


def clean_name(name):
    name = BAD.sub(" ", os.path.basename(name or "file")).strip(" .")
    return re.sub(r"\s+", " ", name) or "file"


def guess_kind(name, head=b""):
    """What an added file is, from its name and its first bytes. The person sees the guess and can change it."""
    n, ext = name.lower(), os.path.splitext(name.lower())[1]
    if ext in (".m4a", ".mp3", ".wav", ".mp4", ".aac", ".mov", ".m4v", ".webm"):
        return "recording"
    if "syllabus" in n:
        return "syllabus"
    if ext in (".vtt", ".srt") or "transcript" in n:
        return "transcript"
    if ext in (".pptx", ".ppt", ".key") or re.search(r"slides?|lecture|deck|week\s*\d", n):
        return "slides"
    if "notes" in n:
        return "notes"
    if ext in (".md", ".txt") and re.search(rb"\[\d{1,3}:\d\d", head):
        return "transcript"
    return "reading" if ext == ".pdf" else "notes"


def captions_to_lines(text):
    """A .vtt or .srt caption file as the timed lines the runner reads: `[mm:ss] what was said`."""
    out, t = [], None
    for l in text.replace("\r", "").split("\n"):
        m = re.match(r"\s*(?:(\d+):)?(\d\d):(\d\d)[.,]\d+\s*-->", l)
        if m:
            t = int(m.group(1) or 0) * 60 + int(m.group(2)), int(m.group(3))
            continue
        l = re.sub(r"<[^>]+>", "", l).strip()
        if not l or l == "WEBVTT" or l.isdigit() or t is None:
            continue
        out.append("[%d:%02d] %s" % (t[0], t[1], l))
    return "\n".join(out) + "\n"


class App:
    def __init__(self, library, make_model, window, model_spec=("claude-cli", "sonnet")):
        self.library, self.make_model, self.window = os.path.abspath(library), make_model, window
        self.model_spec = model_spec      # lecture processing runs on the model the app runs on
        self.live = {}      # set id -> {"s": Session, "lock": Lock}
        self.jobs = {}      # set id -> [ {what, unit, state, note, t} ]
        self.lock = threading.Lock()
        self._tally = {}
        self.joint = None   # sitting.Joint when this app is a bench beside a clock and a ledger (11-19-26); None alone

    # ---- a session kept on disk after every turn, so a restart of the app does not end it (11-18-26)
    def model_for(self, sid, session=False):
        """A model whose calls are counted under this set."""
        mk = getattr(self, "make_session_model", None) if session else None
        m = (mk or self.make_model)()
        try:
            m.tag = sid
        except AttributeError:
            pass
        return m

    def is_crash(self, path):
        """Whether a set is a crash course set: its manifest carries `- crash: yes` (11-23-26). Read from the file."""
        try:
            with open(os.path.join(path, "manifest.md"), encoding="utf-8") as f:
                return bool(re.search(r"^\s*-\s*crash:\s*(yes|on|true)\b", f.read(), re.I | re.M))
        except OSError:
            return False

    def keep_path(self, sid):
        p = self.sets().get(sid)
        return os.path.join(p, ".session.pkl") if p else None

    def keep(self, sid):
        live, p = self.live.get(sid), self.keep_path(sid)
        if not live or not p:
            return
        s = live["s"]
        if s.closed:
            if os.path.isfile(p):
                os.remove(p)
            return
        model, s.model = s.model, None          # the model is made again at restore; nothing of it is state
        try:
            with open(p + ".tmp", "wb") as f:
                pickle.dump({"v": runner.VERSION, "t": time.time(), "s": s}, f)
            os.replace(p + ".tmp", p)
        except Exception as ex:
            print("session of %s not kept: %s" % (sid, ex), file=sys.stderr)
        finally:
            s.model = model

    def restore(self):
        """Every session left open on disk, taken up again. One written by another version of the runner is left closed
        and its file removed: its answers are in the log already, which is written per answer."""
        back = []
        for sid, path in self.sets().items():
            p = os.path.join(path, ".session.pkl")
            if not os.path.isfile(p):
                continue
            try:
                with open(p, "rb") as f:
                    d = pickle.load(f)
                if d.get("v") != runner.VERSION or d["s"].closed:
                    raise ValueError("another version")
                s = d["s"]; s.model = self.model_for(sid, session=True)
                self.live[sid] = {"s": s, "lock": threading.Lock(), "since": time.time()}
                back.append(os.path.basename(path))
            except Exception as ex:
                print("session of %s not taken up again: %s" % (os.path.basename(path), ex), file=sys.stderr)
                os.remove(p)
        return back

    # ---- a job that runs behind the page: one at a time per set, its last line shown on the set's pages
    def job(self, sid, what, unit, line, fn):
        if any(j["state"] == "working" for j in self.jobs.get(sid, [])):
            return "Something is already running for this set. One at a time."
        job = {"what": what, "unit": unit, "state": "working", "note": "", "t": time.time(), "line": line}

        def work():
            try:
                job["note"] = fn(lambda s: job.__setitem__("note", s)) or ""
                job["state"] = "done"
            except Exception as ex:
                job["state"], job["note"] = "failed", "It stopped: %s" % ex
            job["took"] = round(time.time() - job["t"])
        self.jobs.setdefault(sid, []).append(job)
        threading.Thread(target=work, daemon=True).start()
        return None

    # ---- the library
    def sets(self):
        out = {}
        for root, dirs, files in os.walk(self.library):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in ("materials", "__pycache__", "node_modules"))
            if "manifest.md" in files:
                out[hashlib.sha1(root.encode("utf-8")).hexdigest()[:10]] = root
                dirs[:] = []
            elif root[len(self.library):].count(os.sep) >= 4:
                dirs[:] = []
        return out

    def box(self, sid, unit=None, mode=None):
        p = self.sets().get(sid)
        return runner.Box(p, unit, mode) if p else None

    def courses(self):
        """The folders a new set can be made in: every folder that already holds a set, by its course."""
        seen = {}
        for p in self.sets().values():
            b = runner.Box(p)
            seen.setdefault(b.course, os.path.dirname(p))
        # a class folder with no set yet is a course too: its first set goes in its Directives/, where its lectures reach it (12-16-26)
        taken = {os.path.dirname(x) if os.path.basename(x) == "Directives" else x for x in seen.values()}
        for d in sorted(os.listdir(self.library)) if lecture and os.path.isdir(self.library) else []:
            p = os.path.join(self.library, d)
            if not d.startswith((".", "_")) and p not in taken and any(os.path.isdir(os.path.join(p, m)) for m in lecture.binder.COURSE_MARKS):
                seen.setdefault(d, os.path.join(p, "Directives"))
        return seen

    def tally(self, b):
        """How many of a set's live cards have been seen and stand right, by each card's last scored answer. Kept until the log, a
        bank or the held list changes, so the home page does not read every log at every look (12-15-26)."""
        paths = [b.log, os.path.join(b.path, "overlay.json")] + [os.path.join(b.mat, f) for f in b.files if re.search(r"bank", f, re.I)]
        sig = tuple(os.path.getmtime(p) if os.path.isfile(p) else 0 for p in paths) + (len(paths),)
        hit = self._tally.get(b.path)
        if hit and hit[0] == sig:
            return hit[1]
        held = set((b.overlay or {}).get("held") or [])
        ids = {c["id"] for c in course.bank_cards(b)} - held
        last = {e["item"]: e.get("verdict") == "correct" for e in self.events(b)
                if e.get("type") == "attempt" and e.get("item") in ids and e.get("stage") not in ("again", "probe", "explain")}
        out = {"size": len(ids), "seen": len(last), "right_now": sum(last.values())}
        self._tally[b.path] = (sig, out)
        return out

    def home(self):
        rows, today = [], dt.date.today()
        for sid, p in self.sets().items():
            b = runner.Box(p)
            n = sum(len(runner.CARD_HEAD.findall(open(os.path.join(b.mat, f), encoding="utf-8", errors="replace").read()))
                    for f in b.files if re.search(r"bank", f, re.I) and f.endswith(".md"))
            last = dt.date.fromtimestamp(os.path.getmtime(b.log)).isoformat() if os.path.isfile(b.log) else None
            rows.append({"id": sid, "name": os.path.basename(p), "crash": self.is_crash(p), "course": b.course, "exam": b.exam,
                         "days": (dt.date.fromisoformat(b.exam) - today).days if b.exam else None,
                         "units": b.units() if b.manifest.get("units") else [], "cards": n, "tally": self.tally(b), "last": last,
                         "open": sid in self.live and not self.live[sid]["s"].closed, "preparing": self.preparing(b)})
        rows.sort(key=lambda r: (r["course"], r["last"] or "", r["name"]), reverse=False)
        return {"sets": rows, "courses": sorted(self.courses()), "model": getattr(self.make_model(), "label", "?"), "library": self.library}

    def new_set(self, course, name, exam):
        if not (course or "").strip() or not (name or "").strip():
            return None, "A course and a name are both needed."
        course, name = clean_name(course), clean_name(name)
        if not course or not name:
            return None, "A course and a name are both needed."
        if exam and not re.match(r"\d{4}-\d{2}-\d{2}$", exam):
            return None, "The exam date could not be read."
        # a new class is laid out as the others are, so its recordings can be processed and its lectures reach the set (12-16-26)
        home = os.path.join(self.library, course)
        parent = self.courses().get(course) or os.path.join(home, "Directives")
        p = os.path.join(parent, name)
        if os.path.exists(p):
            return None, "A set with that name is already there."
        os.makedirs(os.path.join(p, "materials", "readings"))
        if parent == os.path.join(home, "Directives") and not any(os.path.isdir(os.path.join(home, m)) for m in ("Lectures", "Lecture Slides")):
            os.makedirs(os.path.join(home, "Lectures", "Recordings"), exist_ok=True)
        with open(os.path.join(p, "manifest.md"), "w", encoding="utf-8") as f:
            f.write("# %s\n\n- course: %s\n- mode: study\n- exam: %s\n" % (name, course, exam or "not set"))
        return hashlib.sha1(p.encode("utf-8")).hexdigest()[:10], None

    # ---- one set, as a person needs to see it
    def describe(self, sid):
        b = self.box(sid)
        if not b:
            return None
        units = []
        for u in (b.units() if b.manifest.get("units") else []):
            bank = b.find(u, "bank")
            cards = len(runner.parse_bank(bank)[0]) if bank else 0
            if re.match(r"R\d+$", u):
                rp = b.reading_of(u)
                units.append({"unit": u, "kind": "reading", "file": os.path.basename(rp) if rp else None, "cards": cards, "check": knowledge.brief(b, u), "deck": bool(knowledge.deck_path(b, u)),
                              "look": len(intake.waiting(rp)) if rp else 0, "readable": bool(rp and len(runner.flat(b.text_of(rp))) >= 400)})
                continue
            sl, tr, rec = b.find(u, "slides"), b.find(u, "transcript"), b.find(u, "recording")
            imgs = len([f for f in (os.listdir(b.slides) if os.path.isdir(b.slides) else []) if f.startswith(u + "-s")])
            lec = b.lecture(u)
            units.append({"unit": u, "kind": "lecture", "slides": os.path.basename(sl) if sl else None, "pictures": imgs,
                          "look": sum(len(intake.waiting(p)) for p in self.picture_files(b, u)),
                          "slide_text": len(b.slide_pages(u)), "transcript": os.path.basename(tr) if tr else None,
                          "length": b.lecture_length(u), "headings": lec["anchored"], "recording": os.path.basename(rec) if rec else None,
                          "notes": bool(b.find(u, "notes")), "cards": cards, "check": knowledge.brief(b, u), "deck": bool(knowledge.deck_path(b, u)),
                          # v0.14: which slide each line was said from, by the model following along, where no video gave headings
                          "followed": (lec.get("follow") if lec["placed"] else None),
                          "can_follow": bool(lec["lines"] and b.slide_pages(u) and not lec["anchored"]),
                          "process": self.process_state(b, u)})
        names, where, sure = b.assigned_readings()
        wanted = [{"name": nm, "held": bool(b.reading_match(nm))} for nm in names] if sure else []
        loose = [os.path.basename(p) for p in b.reading_files() if os.path.basename(p) not in [b.manifest.get(k) for k in b.manifest if re.match(r"R\d+$", k)]]
        syl = b.find(b.unit, "syllabus")
        return {"id": sid, "name": os.path.basename(b.path), "crash": self.is_crash(b.path), "course": b.course, "exam": b.exam, "units": units, "preparing": self.preparing(b),
                "assigned": wanted, "assigned_from": where if names else None, "loose_readings": loose,
                "syllabus": os.path.basename(syl) if syl else None, "format": b.manifest.get("format"),
                "jobs": self.jobs.get(sid, [])[-6:], "outcomes": [e for e in self.events(b) if e.get("type") == "outcome"],
                "next_lecture": "L%d" % (1 + max([int(x[1:]) for x in b.units() if re.match(r"L\d+$", x)] or [0])),
                "course_lectures": self.course_lectures(b), "asks": exam.asks(b), "sums": exam.any_problem(b),
                "tally": self.tally(b), "open": sid in self.live and not self.live[sid]["s"].closed,
                "has": {"past": len(exam.questions(b)), "labels": len(course.label_items(b)), "essays": len(course.essays(b)["prompts"])}}

    def picture_files(self, b, unit):
        """The unit's PDFs whose pages may say something in a picture: the instructor's slides and the learner's notes."""
        return [p for p in (b.find(unit, "slides"), b.find(unit, "notes")) if p and p.lower().endswith(".pdf") and not re.search(r"deck \(pass\)", p, re.I)] if not re.match(r"R\d+$", unit) else [p for p in [b.reading_of(unit)] if p]

    def read_pictures(self, sid, unit):
        def run(note):
            b = self.box(sid)
            m = self.model_for(sid)
            out = [intake.read_pictures(p, lambda paths, how: course.see(m, paths, how), course.json_in, note) for p in self.picture_files(b, unit) if intake.waiting(p)]
            live = self.live.get(sid)
            if live and not live["s"].closed:
                with live["lock"]:
                    live["s"].box.refresh(); live["s"].load_bank()
            return " ".join(out) or "Every page here has been read."
        return self.job(sid, "look", unit, "Reading the pictures of %s" % unit, run)

    # ---- lecture processing (lecture.py): the course's recordings of a lecture, and where its processing stands
    def course_of(self, b):
        parent = os.path.dirname(b.path)
        return os.path.dirname(parent) if os.path.basename(parent) == "Directives" else None

    def process_state(self, b, unit):
        course = self.course_of(b)
        if not lecture or not course or not re.match(r"L\d+$", unit):
            return None
        used, unused = lecture.schema_recordings(course, unit)
        sp = os.path.join(lecture.shelf(course), ".processing", "%s.json" % unit)
        try:
            st = json.load(open(sp, encoding="utf-8")) if os.path.isfile(sp) else None
        except ValueError:
            st = None
        busy = bool(st and st.get("stage") not in ("done", "failed") + lecture.WAITS and time.time() - (st.get("updated") or st.get("started") or 0) < 3 * 3600)
        return {"recordings": [os.path.basename(p) for p in used], "state": st, "busy": busy,
                "fresh": bool(st and st.get("recordings") == lecture.recording_sig(used))}

    # ---- what is still being prepared
    STEPS = (("transcribing", "Transcribing"), ("matching slides", "Matching slides"), ("placing slides", "Placing slides"),
             ("correcting words", "Correcting words"), ("writing the practical", "Writing the practical notes"),
             ("writing the important", "Writing the important points"), ("checking", "Checking"), ("filing", "Filing"))

    def preparing(self, b):
        """Every lecture of the set's course whose recordings are on the shelf and that is not yet in the set with its
        transcript, with where it stands; and the set's readings and past questions that wait on a press. Empty when
        nothing waits."""
        cdir, out = self.course_of(b), {"lectures": [], "pictures": [], "questions": []}
        if lecture and cdir:
            d, units = os.path.join(lecture.shelf(cdir), "Recordings"), set()
            for f in os.listdir(d) if os.path.isdir(d) else []:
                got, _ = lecture.binder.parse(f)
                if got and got[0] in ("zoom", "recording"):
                    units.add(got[1])
            mine = set(b.units()) if b.manifest.get("units") else set()
            due = set(lecture.pending(cdir))      # what the Binder would start next: only these are "in line"
            for u in sorted(units, key=lambda x: int(re.sub(r"\D", "", x) or 0)):
                if u in mine and b.find(u, "transcript"):
                    continue
                ps = self.process_state(b, u) or {}
                st = ps.get("state") or {}
                stage = st.get("stage") or ""
                deck = sorted(f for f in os.listdir(lecture.shelf(cdir)) if re.search(r"(^|[^A-Za-z0-9])%s\b" % re.escape(u), f) and re.search(r"(?i)\bslides?\b", f))
                title = re.sub(r"(?i)\bslides?\b|\.\w+$", "", re.split(r"(^|[^A-Za-z0-9])%s\b" % re.escape(u), deck[0])[-1]) if deck else ""
                row = {"unit": u, "title": re.sub(r"(\s+[-—–])+\s+", " — ", " " + title + " ").strip(" -—–")}
                if stage == "done":
                    row.update(state="ready")
                elif stage == "failed":
                    row.update(state="failed", detail=st.get("error") or "")
                elif stage in lecture.WAITS:
                    row.update(state="waiting", detail=st.get("why") or "")
                elif ps.get("busy"):
                    step = next((i for i, (k, _) in enumerate(self.STEPS) if stage.startswith(k)), None)
                    heard = [m for m in (re.search(r"heard (\d+) of (\d+) minutes", x) for x in reversed(st.get("log") or [])) if m]
                    row.update(state="working", step=(step or 0) + 1, steps=len(self.STEPS), doing=self.STEPS[step][1] if step is not None else stage.capitalize(),
                               part=re.search(r"\(part (\d+) of (\d+)\)", stage) and [int(x) for x in re.search(r"\(part (\d+) of (\d+)\)", stage).groups()],
                               heard=[int(heard[0].group(1)), int(heard[0].group(2))] if heard and stage.startswith("transcribing") else None,
                               since=st.get("started"))
                elif u in due:
                    row.update(state="queued")
                else:
                    continue        # an old run left mid-way and not due again: nothing is coming for it, so it is not shown
                out["lectures"].append(row)
        for u in (b.units() if b.manifest.get("units") else []):
            if re.match(r"R\d+$", u):
                rp = b.reading_of(u)
                if rp and intake.waiting(rp):
                    out["pictures"].append({"unit": u, "file": os.path.basename(rp)})
        out["questions"] = [{"name": a["name"], "unread": a["unread"]} for a in course.assessments(b) if a["unread"]]
        return out if any(out.values()) else None

    def course_lectures(self, b):
        """Lectures processed in the course whose unit is not in this set: each can be brought in with one press."""
        course = self.course_of(b)
        if not lecture or not course:
            return []
        d, out = os.path.join(lecture.shelf(course), ".processing"), []
        for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            m = re.match(r"(L\d+)\.json$", f)
            # in the set already with a transcript: nothing to bring. In the set with slides or notes only (added before its
            # recording was processed, as L13 was on 11-18-26): its transcript can still be brought.
            if not m or (m.group(1) in b.units() and b.find(m.group(1), "transcript")):
                continue
            try:
                st = json.load(open(os.path.join(d, f), encoding="utf-8"))
            except ValueError:
                continue
            if st.get("stage") == "done" and (st.get("counts") or {}).get("transcript"):
                out.append({"unit": m.group(1), "transcript": st["counts"]["transcript"]})
        return sorted(out, key=lambda x: int(x["unit"][1:]))

    def bring(self, sid, unit):
        """A processed lecture of the course into this set: its transcript, its important-content section, its deck and notes."""
        b = self.box(sid)
        course = self.course_of(b) if b else None
        hit = [c for c in (self.course_lectures(b) if b else []) if c["unit"] == unit]
        if not hit:
            return None, "%s is not a processed lecture of this course outside the set." % unit
        inp = lecture.inputs(course, unit)
        shutil.copy2(os.path.join(lecture.shelf(course), hit[0]["transcript"]), os.path.join(b.mat, hit[0]["transcript"]))
        _, isecs = lecture.read_sections(os.path.join(course, lecture.IMPORTANT), "Important content")
        if unit in isecs:
            self.write(os.path.join(b.mat, "%s — Important content.md" % unit), ("# %s — Important content\n\nFrom `%s` in the course folder.\n\n" % (unit, lecture.IMPORTANT) + isecs[unit].split("\n", 1)[1]).encode("utf-8"))
        said = ["%s added: its transcript" % unit]
        had_notes = bool(b.find(unit, "notes"))
        for p in ([] if had_notes else inp["notes"]):
            shutil.copy2(p, os.path.join(b.mat, os.path.basename(p)))
        if inp["notes"] and not had_notes:
            said.append("your notes")
        us = [x.strip() for x in (b.manifest.get("units") or "").split(",") if x.strip()]
        if unit not in us:
            b.set_manifest("units", ", ".join(us + [unit]))
        if inp["deck"] and not b.find(unit, "slides"):      # slides already in the set are left as they are
            p = os.path.join(b.mat, "%s — %s" % (unit, os.path.basename(inp["deck"])) if not os.path.basename(inp["deck"]).startswith(unit) else os.path.basename(inp["deck"]))
            shutil.copy2(inp["deck"], p)
            n = self.render(runner.Box(b.path), unit, p)
            said.append("the slides (%d page pictures)" % n)
        return ", ".join(said) + ". Press Write cards to make its cards.", None

    def start_process(self, sid, unit):
        b = self.box(sid)
        course = self.course_of(b) if b else None
        if not lecture or not course:
            return "This set is not inside a course folder, so there is no course to process from."
        ps = self.process_state(b, unit)
        if not ps or not ps["recordings"]:
            return "No recording of %s is in the course's Lectures/Recordings, named like \"%s Recording 1.m4a\"." % (unit, unit)
        if ps["busy"]:
            return "%s is being processed now." % unit
        log = os.path.join(lecture.shelf(course), ".processing", "%s.log" % unit)
        os.makedirs(os.path.dirname(log), exist_ok=True)
        subprocess.Popen([sys.executable, "-I", os.path.join(HERE, "lecture.py"), "process", "--course", course, "--unit", unit,
                          "--model", self.model_spec[0]] + (["--model-name", self.model_spec[1]] if self.model_spec[1] else []) + (["--key-env", self.model_spec[2]] if len(self.model_spec) > 2 and self.model_spec[2] else []),
                         cwd=HERE, stdout=open(log, "a"), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
        return None

    def events(self, b):
        return analyze.load(b.log)[0] if os.path.isfile(b.log) else []

    # ---- taking a file in
    def take(self, sid, name, kind, unit, data):
        b = self.box(sid)
        if not b:
            return "No such set."
        name, ext = clean_name(name), os.path.splitext(name or "")[1].lower()
        if kind not in KINDS:
            return "Say what the file is: slides, a transcript, a reading, a syllabus, notes or a recording."
        said, kept = [], os.path.join(b.mat, ".kept")
        if kind == "assessment":      # a past quiz or exam: `unit` carries its name (11-18-26)
            return course.take_assessment(b, unit, name, data)
        if kind == "past":            # from a dropped folder (12-17-26): the file is a past quiz or exam under its own name
            return course.take_assessment(b, os.path.splitext(name)[0], name, data)
        if kind == "label":
            return course.take_label(b, name, data)
        if kind == "reading":
            d = os.path.join(b.mat, "readings"); os.makedirs(d, exist_ok=True)
            p = os.path.join(d, name)
            self.write(p, data)
            p, more = intake.settle(p, kept)
            b = runner.Box(b.path)
            u = b.reading_unit(p)
            said += ["Filed as reading %s." % u] + more
            if len(runner.flat(runner.Box(b.path).text_of(p))) < 400:
                said.append("Its words could not be read as they stand, so cards wait until its pictures are read.")
            return " ".join(said)
        if kind == "syllabus":
            self.write(os.path.join(b.mat, name if "syllabus" in name.lower() else "Syllabus — " + name), data)
            return "Filed as the syllabus."
        unit = clean_name(unit or "").replace(" ", "")
        if not re.match(r"[A-Z]+\d+$", unit) or re.match(r"R\d+$", unit):
            return "A lecture needs a label of a letter and a number, such as L12."
        us = [x.strip() for x in (b.manifest.get("units") or "").split(",") if x.strip()]
        if unit not in us:
            b.set_manifest("units", ", ".join(us + [unit]))
        stem = re.sub(r"(?i)\b(slides?|transcript|notes|recording)\b", "", os.path.splitext(name)[0]).strip(" -—_") or "lecture"
        stem = re.sub(r"(^|[^A-Za-z0-9])%s(?=[^0-9]|$)" % re.escape(unit), " ", stem).strip(" -—_") or "lecture"
        if kind == "slides":
            p = os.path.join(b.mat, "%s — %s — Slides%s" % (unit, stem, ext or ".pdf"))
            first = b.find(unit, "slides")       # a deck already here, unless it is one the pass built or the one now sent again
            if first and (re.search(r"deck \(pass\)", first, re.I) or not first.lower().endswith(".pdf") or os.path.splitext(first)[0] == os.path.splitext(p)[0]):
                first = None
            if first:       # made ready apart, so a deck that cannot be joined leaves the first as it was
                p = os.path.join(b.mat, ".incoming", os.path.basename(p)); os.makedirs(os.path.dirname(p), exist_ok=True)
            self.write(p, data)
            p, more = intake.settle(p, kept)
            if not p.lower().endswith(".pdf"):
                return "Filed for %s, but it could not be turned into pages. Export the slides as a PDF and add that." % unit if not first else "It could not be turned into pages, so it was not added. Export it as a PDF and add that."
            if first:
                if intake.same_deck(first, p):
                    os.remove(p)
                    return "%s already holds this deck (%s). Nothing was added." % (unit, os.path.basename(first))
                a, z = intake.join(first, p, kept)
                p, more = first, ["Its pages follow the deck already here, as slides %d to %d, so no slide's number changed." % (a, z)] + [m for m in more if "notes" in m]
                w = len(intake.waiting(p))
                if w:
                    more.append("%d page%s of the two wait%s to have %s pictures read." % (w, "" if w == 1 else "s", "s" if w == 1 else "", "its" if w == 1 else "their"))
            self.shelve(b, unit, "slides", p, stem)
            n = self.render(b, unit, p)
            words = len(runner.Box(b.path).slide_pages(unit))
            return " ".join(["Filed as the slides for %s: %d page pictures, text on %d pages." % (unit, n, words)] + more)
        if kind == "transcript":
            text = data.decode("utf-8", errors="replace")
            if ext in (".vtt", ".srt"):
                text = captions_to_lines(text)
            have = b.find(unit, "transcript")
            if have:
                old = open(have, encoding="utf-8").read()
                n = len(re.findall(r"^## Recording ", old, re.M))
                if not n:       # the first file gets its heading too, so each recording's length is read apart
                    m = re.search(r"^\[\d{1,3}:\d\d", old, re.M)
                    if m:
                        self.write(have, (old[:m.start()] + "## Recording A (the first file)\n" + old[m.start():]).encode("utf-8")); n = 1
                with open(have, "a", encoding="utf-8") as f:
                    f.write("\n## Recording %s (%s)\n%s" % ("BCDEFGH"[min(max(n - 1, 0), 6)], name, text))
                return "Added to the transcript for %s as a further recording." % unit
            self.write(os.path.join(b.mat, "%s — %s — Transcript.md" % (unit, stem)), text.encode("utf-8"))
            stamps = len(re.findall(r"^\[\d{1,3}:\d\d", text, re.M))
            return "Filed as the transcript for %s%s." % (unit, "" if stamps else "; it carries no times, so nothing can be said about how long anything was discussed")
        if kind == "notes":
            p = os.path.join(b.mat, "%s — %s — Notes%s" % (unit, stem, ext or ".md"))
            self.write(p, data)
            p, more = intake.settle(p, kept)
            self.shelve(b, unit, "notes", p, stem)
            return " ".join(["Filed as your notes for %s." % unit] + more)
        folder = self.course_of(b)
        if isinstance(data, (bytes, bytearray)):      # the page's recordings arrive as a file already on the disk
            p = os.path.join(b.mat, ".incoming", name); os.makedirs(os.path.dirname(p), exist_ok=True)
            self.write(p, data); data = p
        if lecture and folder:
            to, new = lecture.shelve_recording(folder, unit, data, move=True, ext=ext)
            if not new:
                return "%s already holds this recording (%s). Nothing was added." % (unit, os.path.basename(to))
            # the Binder's timer looks over one term's classes; anywhere else the press on the page starts it
            own = bool(lecture.binder.TERM) and os.path.realpath(os.path.dirname(folder)) == os.path.realpath(lecture.binder.TERM)
            return "Filed in the course's recordings as %s. %s" % (os.path.basename(to), "It is transcribed next; that starts by itself." if own else "Press Transcribe on %s." % unit)
        shutil.move(data, os.path.join(b.mat, "%s — %s — Recording%s" % (unit, stem, ext)))
        return ("Filed as the recording for %s. This set is not inside a course folder, so it cannot be processed here; "
                "cards can quote a lecture only from a transcript." % unit)

    def shelve(self, b, unit, kind, path, title):
        """A deck or notes given to a set also go on the course's shelf where it has none for the lecture: the processing looks there (12-16-26)."""
        folder = self.course_of(b)
        if lecture and folder and re.match(r"L\d+$", unit):
            try:
                lecture.shelve_material(folder, unit, kind, path, title)
            except OSError as ex:
                print("%s of %s not put on the course's shelf: %s" % (kind, unit, ex), file=sys.stderr)

    def check_job(self, sid, unit, what, line, fn):
        return self.job(sid, what, unit, line, lambda note: fn(self.box(sid), self.model_for(sid), note))

    def write(self, path, data):
        with open(path + ".part", "wb") as f:
            f.write(data)
        os.replace(path + ".part", path)

    def render(self, b, unit, pdf):
        """One picture per page into materials/slides/, named <unit>-s<NN>.jpg, as the runner looks for them."""
        if not shutil.which("pdftoppm"):
            return 0
        os.makedirs(b.slides, exist_ok=True)
        for f in os.listdir(b.slides):
            if f.startswith(unit + "-s") or f.startswith(".tmp-" + unit):
                os.remove(os.path.join(b.slides, f))
        subprocess.run(["pdftoppm", "-r", "100", "-jpeg", "-jpegopt", "quality=85", pdf, os.path.join(b.slides, ".tmp-" + unit)], capture_output=True, timeout=900)
        n = 0
        for f in sorted(os.listdir(b.slides)):
            m = re.match(r"\.tmp-%s-(\d+)\.jpg$" % re.escape(unit), f)
            if m:
                os.replace(os.path.join(b.slides, f), os.path.join(b.slides, "%s-s%02d.jpg" % (unit, int(m.group(1))))); n += 1
        return n

    # ---- cards written from a lecture or a reading, as a job the page watches
    def make_cards(self, sid, unit, hold=None):
        b = self.box(sid, unit, "study")
        if not b:
            return "No such set."
        if any(j["state"] == "working" for j in self.jobs.get(sid, [])):
            return "Cards are already being written for this set. One at a time."
        job = {"what": "cards", "unit": unit, "state": "working", "note": "", "t": time.time()}
        self.jobs.setdefault(sid, []).append(job)

        def work():
            try:
                have = b.find(unit, "bank")
                kept_copy = None
                if have:      # cards already here are kept before new ones are written over them
                    kept = os.path.join(b.mat, ".kept"); os.makedirs(kept, exist_ok=True)
                    kept_copy = os.path.join(kept, "%s %s" % (time.strftime("%Y-%m-%d %H.%M"), os.path.basename(have)))
                    shutil.copy2(have, kept_copy)
                was_studied = bool(have) and course.studied(b, unit)
                deck0 = os.path.join(b.mat, "%s deck (pass).md" % unit)      # the deck is kept too: a rewrite that fails must cost nothing
                deck_copy = None
                if have and os.path.isfile(deck0):
                    deck_copy = os.path.join(kept, "%s %s" % (time.strftime("%Y-%m-%d %H.%M"), os.path.basename(deck0)))
                    shutil.copy2(deck0, deck_copy)
                s = runner.Session(b, self.model_for(sid), self.window, unit=unit, mode="study")
                s.open_session()
                held_q = exam.hold_back(b)
                past = course.past_block(b, unit, list(hold or []) + held_q) if not re.match(r"R\d+$", unit or "") else {}
                s.pass_extra, s.pass_asks = past, exam.asks_block(b)
                if past.get("keys"):
                    exam.shown_to_pass(b, past["keys"])      # written down before the call: a question once shown is never called unseen
                out = (s.lecture_pass(unit) or "").split("\n\nCard ")[0]
                bank = runner.Box(b.path).find(unit, "bank")
                merged = None
                new_n = len(runner.parse_bank(bank)[0]) if bank else 0
                if new_n and was_studied and kept_copy and os.path.basename(bank) == os.path.basename(have):
                    merged = course.merge_bank(kept_copy, bank)     # a studied unit's cards are added to, never replaced
                n = len(runner.parse_bank(bank)[0]) if bank else 0
                put_back = False
                if kept_copy and not n and runner.parse_bank(kept_copy)[0]:
                    # 11-19-26: L8's cards written again came back with no card and the 35 it had were gone from the set.
                    shutil.copy2(kept_copy, os.path.join(b.mat, os.path.basename(have)))
                    if deck_copy:
                        shutil.copy2(deck_copy, deck0)
                    bank = runner.Box(b.path).find(unit, "bank"); n = len(runner.parse_bank(bank)[0]); put_back = True
                # in plain words: how many cards, what the runner's own check dropped or noted, and why nothing if nothing
                dropped = re.search(r"^Dropped by the runner's check.*$", out, re.M)
                noted = re.search(r"^filed with problems: (.*)$", out, re.M)
                unable = re.search(r"^able: deck no \((.*?)\)", out, re.M)
                lines = ["%d card%s written." % (n, "" if n == 1 else "s") if n else "No card was written."]
                if put_back:
                    lines = ["The new writing came back with no card, so the %d cards this lecture had were put back as they were." % n]
                if merged:
                    lines = ["%d new card%s added to the %d you have studied from; %d asked what a card here already asks and were left out. Nothing you have answered was changed." % (
                        merged[1], "" if merged[1] == 1 else "s", merged[0], merged[2])]
                if past.get("text") and n:
                    lines.append("The writer was shown %d past question%s of this lecture%s%s." % (
                        past["unit"], "" if past["unit"] == 1 else "s",
                        " and %d of other lectures for how they are asked" % past["other"] if past["other"] else "",
                        "; %d of them you have not yet pressed as read right" % past["unchecked"] if past["unchecked"] else ""))
                if held_q and not re.match(r"R\d+$", unit or ""):
                    lines.append("%d past question%s kept from the writer for a mock exam." % (len(held_q), " was" if len(held_q) == 1 else "s were"))
                if dropped: lines.append(dropped.group(0))
                if noted: lines.append("The runner's check of the file noted: %s." % noted.group(1))
                if unable: lines.append("Why: %s." % unable.group(1))
                if not n and not unable and not dropped: lines.append(out[-400:])
                lec = runner.Box(b.path).lecture(unit)       # a lecture with no slide headings is followed along its slides too
                if n and lec["lines"] and not lec["anchored"] and not lec["placed"] and b.slide_pages(unit):
                    lines.append((s.follow(unit) or "").strip())
                job["note"] = "\n".join(lines)
                job["state"] = "done"
            except Exception as ex:
                job["state"], job["note"] = "failed", "It stopped: %s" % ex
            job["took"] = round(time.time() - job["t"])
            live = self.live.get(sid)
            if live and not live["s"].closed:       # an open session takes the new cards in
                with live["lock"]:
                    live["s"].box.refresh(); live["s"].box.manifest = live["s"].box._manifest()
                    if live["s"].mode == "study":
                        live["s"].units = live["s"].scope(None, live["s"].unit)
                    live["s"].load_bank()
        threading.Thread(target=work, daemon=True).start()
        return None

    def check_grader(self, sid, n=10):
        b = self.box(sid)
        if not b:
            return "No such set."
        if any(j["state"] == "working" for j in self.jobs.get(sid, [])):
            return "Something is already running for this set. One at a time."
        job = {"what": "grader", "unit": "the grader check", "state": "working", "note": "", "t": time.time()}
        self.jobs.setdefault(sid, []).append(job)

        def work():
            try:
                s = runner.Session(b, self.model_for(sid, session=True), self.window, mode="study", rows=False)
                job["note"], job["state"] = s.grader_check(n), "done"
            except Exception as ex:
                job["state"], job["note"] = "failed", "It stopped: %s" % ex
            job["took"] = round(time.time() - job["t"])
        threading.Thread(target=work, daemon=True).start()
        return None

    def follow(self, sid, unit):
        """The model follows a lecture along its slides; the runner checks each move against the slide's own words."""
        b = self.box(sid, unit, "study")
        if not b or unit not in b.units():
            return "No such lecture in this set."
        if any(j["state"] == "working" for j in self.jobs.get(sid, [])):
            return "Something is already running for this set. One at a time."
        job = {"what": "follow", "unit": unit, "state": "working", "note": "", "t": time.time()}
        self.jobs.setdefault(sid, []).append(job)

        def work():
            try:
                s = runner.Session(b, self.model_for(sid), self.window, unit=unit, mode="study", rows=False)
                job["note"], job["state"] = (s.follow(unit) or "").strip(), "done"
            except Exception as ex:
                job["state"], job["note"] = "failed", "It stopped: %s" % ex
            job["took"] = round(time.time() - job["t"])
            live = self.live.get(sid)
            if live and not live["s"].closed:       # an open session weighs its cards again with the places
                with live["lock"]:
                    live["s"].box.refresh()
                    live["s"].load_bank()
        threading.Thread(target=work, daemon=True).start()
        return None

    # ---- a session
    def open(self, sid, mode, unit=None, joint_by=None):
        b = self.box(sid, unit, mode)
        if not b:
            return None
        old = self.live.get(sid)
        if old and not old["s"].closed:
            with old["lock"]:
                if old["s"].mode == mode and not unit:
                    return old
                old["s"].on_learner("end")
                if not old["s"].closed:
                    old["s"].finish()
            if self.joint:
                self.joint.ended(sid)       # the session it replaces was a sitting, and that sitting is over
        s = runner.Session(b, self.model_for(sid, session=True), self.window, unit=unit, mode=mode)
        s.open_session()
        self.live[sid] = {"s": s, "lock": threading.Lock(), "since": time.time()}
        if self.joint:
            self.joint.began(sid, by=joint_by or "bench")       # a session started here starts the clock (11-19-26)
        return self.live[sid]

    def sync(self, sid):
        """An open session takes in what has reached its set since it last looked: a file added, cards written, a lecture
        processed. Nothing is restarted and no answer is touched; cards are known by their ids, and the card being asked stays
        the card being asked."""
        live = self.live.get(sid)
        if not live or live["s"].closed:
            return False
        s = live["s"]
        try:
            names = sorted(os.listdir(s.box.mat))
            ov = os.path.join(s.box.path, "overlay.json")
            sig = (os.path.getmtime(os.path.join(s.box.path, "manifest.md")), os.path.getmtime(ov) if os.path.isfile(ov) else 0,
                   tuple((n, os.path.getmtime(os.path.join(s.box.mat, n))) for n in names if not n.startswith(".")))
        except OSError:
            return False
        if live.get("sig") == sig:
            return False
        with live["lock"]:
            s.box.refresh(); s.box.manifest = s.box._manifest()
            if s.mode == "study":
                s.units = s.scope(None, s.unit)
            s.load_bank()
            live["sig"] = sig
        return True

    def state(self, sid):
        live = self.live.get(sid)
        if not live:
            return {"none": True}
        s = live["s"]
        self.sync(sid)
        m = s.materials_check() if not s.gate_open and not s.closed else {"missing": [], "note": []}
        o = s.open
        return {"crash": self.is_crash(s.box.path), "shown": [{"who": x["who"], "text": x["text"], "t": x["t"],
                           "slide": ("/slide/%s/%s" % (sid, os.path.basename(x["slide"]))) if x.get("slide") else None} for x in s.shown],
                "mode": s.mode, "units": s.units, "closed": s.closed, "gate": s.gate_open,
                "missing": [x for x in m["missing"] if x not in s.waived], "cards": len(s.cards),
                "open": ({"id": o["card"]["id"], "stage": o["stage"]} if o else None), "locate": s.locate_card is not None,
                "choices": s.practice_choices() or (s.descent_choices() if hasattr(s, "descent_choices") else []), "practice": ("%d of %d" % (s.practice["i"] + 1, len(s.practice["items"]))) if s.practice else None,
                "skip": bool(o and o["stage"] == "again" and s.again_n.get(o["card"]["id"], 0) >= 2), "ending": s.ending,
                "model": getattr(s.model, "label", "?"), "order": s.order_line() if (s.gate_open and s.cards and s.mode == "study") else None}

    # ---- what the log supports, and no more
    def progress(self, sid):
        b = self.box(sid)
        if not b:
            return None
        s = runner.Session(b, runner.Stub(), self.window, mode="study", rows=False)
        R = s.R(); S = R["stats"]
        cards = [c for c in s.cards if not c.get("held")]
        seen = {k for k, it in R["items"].items() if it["attempts"]}
        boxes = {}
        for k, it in R["items"].items():
            if k in s.by_id:
                boxes[it["box"]] = boxes.get(it["box"], 0) + 1
        tw = sum(c["weight"] for c in cards) or 1.0
        est = sum(c["weight"] * s.predict(c, "retry" if c["id"] in seen else "cold") for c in cards) / tw if cards else None
        cover = []
        for u in s.units:
            mine = [c for c in s.cards if c["unit"] == u]
            if re.match(r"R\d+$", u):
                cover.append({"unit": u, "kind": "reading", "name": b.manifest.get(u), "cards": len(mine)})
            else:
                pages = b.slide_pages(u)
                cover.append({"unit": u, "kind": "lecture", "slides": len(pages), "with_card": len({c["slide"] for c in mine if c["slide"] in pages}), "cards": len(mine)})
        names, _, sure = b.assigned_readings()
        outcomes = [e for e in s.events if e.get("type") == "outcome"]
        used, F = s.forecast_state()
        rel = [e for e in s.events if e.get("type") == "reliability"]
        weak = [{"concept": c["concept"], "q": (s.by_id.get(c["concept"]) or {}).get("q"), "answers": c["n"], "last": c["last"]} for c in R["concepts"] if c["n"] >= 2 and c["non_correct"] >= 2][:6]
        return {"answers": {"first": S["cold"]["n"], "first_right": S["cold"]["acc"], "later": S["retry_short"]["n"] + S["retry_long"]["n"],
                            "later_right": (analyze.mean([S["retry_short"]["acc"]] * S["retry_short"]["n"] + [S["retry_long"]["acc"]] * S["retry_long"]["n"])
                                            if (S["retry_short"]["n"] + S["retry_long"]["n"]) else None),
                            "again": S.get("again", {}), "sure_wrong": S["calibration"]["sure_wrong"], "confidence_given": S["calibration"]["n"]},
                "cards": {"all": len(cards), "asked": len([c for c in cards if c["id"] in seen]), "held_back": len(s.cards) - len(cards), "boxes": boxes},
                "estimate": {"share": round(est, 3) if est is not None else None, "answers": S["cold"]["n"] + S["retry_short"]["n"] + S["retry_long"]["n"],
                             "exams_checked": len([o for o in outcomes if o.get("estimate") is not None])},
                "forecast": {"used": used, "n": F.get("n", 0), "brier": F.get("brier"), "base": F.get("brier_base"), "skill": F.get("skill"), "bins": F.get("bins", [])},
                "coverage": cover, "assigned": [{"name": n, "held": bool(b.reading_match(n))} for n in names] if sure else [],
                "weak": weak, "proof": course.proof(b), "grader": rel[-1] if rel else None, "jobs": self.jobs.get(sid, [])[-3:], "outcomes": outcomes, "exam": b.exam, "units_basis": [s.basis[u] for u in s.units if u in s.basis]}

    def outcome(self, sid, score, of, date, note):
        b = self.box(sid)
        if not b:
            return "No such set."
        try:
            score, of = float(score), float(of)
        except (TypeError, ValueError):
            return "The score could not be read."
        if of <= 0 or score < 0 or score > of:
            return "The score could not be read."
        P = self.progress(sid)
        line = {"type": "outcome", "date": date if re.match(r"\d{4}-\d{2}-\d{2}$", date or "") else dt.date.today().isoformat(),
                "score": score, "of": of, "share": round(score / of, 3),
                "estimate": P["estimate"]["share"] if P["estimate"]["answers"] else None, "estimate_answers": P["estimate"]["answers"],
                "note": (note or "")[:300]}
        with open(b.log, "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
        return None


def serve(app, host, port):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body, ctype="application/json"):
            if not isinstance(body, (bytes, bytearray)):
                body = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(body)

        def body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(n) if 0 < n <= MAX_UPLOAD else b""

        def recording(self, sid, q):
            """A recording written to disk as it arrives. A broken send leaves nothing behind."""
            b, n = app.box(sid), int(self.headers.get("Content-Length") or 0)
            why = ("No such set." if not b else "The file was empty." if n <= 0 else "That recording is over the %d GB a recording can be." % (MAX_RECORDING >> 30) if n > MAX_RECORDING
                   else "There is not enough room on the disk for that recording." if b and shutil.disk_usage(b.path).free < n + (2 << 30) else None)
            if why:
                self.close_connection = True
                return self.send(404 if not b else 400, {"error": why})
            d = os.path.join(b.mat, ".incoming"); os.makedirs(d, exist_ok=True)
            fd, p = tempfile.mkstemp(dir=d, suffix=".part")
            try:
                left = n
                with os.fdopen(fd, "wb") as f:
                    while left:
                        piece = self.rfile.read(min(left, 1 << 20))
                        if not piece:
                            break
                        f.write(piece); left -= len(piece)
                if left:
                    self.close_connection = True
                    try:
                        return self.send(400, {"error": "The recording did not arrive whole. Nothing was added."})
                    except OSError:
                        return          # whoever was sending it has gone
                said = app.take(sid, q.get("name"), "recording", q.get("unit"), p)
            finally:
                if os.path.exists(p):
                    os.remove(p)
            return self.send(200, {"said": said, "about": app.describe(sid)})

        def do_GET(self):
            u = urlparse(self.path); parts = [p for p in u.path.split("/") if p]
            if not parts:
                radio = json.dumps(str(settings.read().get("radio") or ""))[1:-1].replace("'", "\\'")
                return self.send(200, open(PAGE, "rb").read().replace(b"__RADIO_HOME__", radio.encode("utf-8")), "text/html; charset=utf-8")
            if parts in (["manifest.webmanifest"], ["favicon.ico"]) or (parts[0] == "icons" and len(parts) == 2):
                # the app's own icon and window (12-17-26): installed from the page's address, it opens as its own app
                name = "manifest.webmanifest" if parts[0] == "manifest.webmanifest" else "icon-32.png" if parts[0] == "favicon.ico" else os.path.basename(parts[1])
                p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons", name)
                kind = {".png": "image/png", ".svg": "image/svg+xml", ".webmanifest": "application/manifest+json"}.get(os.path.splitext(name)[1])
                return self.send(200, open(p, "rb").read(), kind) if (kind and os.path.isfile(p)) else self.send(404, {"error": "no such file"})
            if parts[0] == "slide" and len(parts) == 3:
                b = app.box(parts[1]); name = os.path.basename(parts[2])
                p = os.path.join(b.slides, name) if b else ""
                return self.send(200, open(p, "rb").read(), "image/jpeg") if (b and name.endswith(".jpg") and os.path.isfile(p)) else self.send(404, {"error": "no such picture"})
            if parts[0] == "pic" and len(parts) >= 4:      # a past question's picture, or a labeling picture
                b = app.box(parts[1])
                from urllib.parse import unquote
                rel = [course.clean(unquote(x)) for x in parts[3:]]
                base = course.assess_dir(b) if (b and parts[2] == "past") else course.label_dir(b) if b else ""
                p = os.path.join(base, *rel) if b and all(rel) else ""
                ext = os.path.splitext(p)[1].lower()
                if b and ext in course.IMG and os.path.isfile(p):
                    return self.send(200, open(p, "rb").read(), {".png": "image/png", ".gif": "image/gif", ".webp": "image/webp"}.get(ext, "image/jpeg"))
                return self.send(404, {"error": "no such picture"})
            if parts[:1] == ["api"]:
                if parts[1:] == ["home"]:
                    return self.send(200, app.home())
                if parts[1:] == ["sitting", "serves"]:      # the sitting agreements: which pieces this bench serves
                    return self.send(200, app.joint.serves() if app.joint else {"role": "bench", "pieces": {}})
                if len(parts) == 4 and parts[1] == "set" and parts[3] == "usage":     # the usage meter (11-22-26)
                    if parts[2] not in app.sets():
                        return self.send(404, {"error": "No such set."})
                    lv = app.live.get(parts[2]) or {}
                    midnight = time.mktime(dt.date.today().timetuple())
                    return self.send(200, {"sitting": runner.usage_since(lv.get("since", time.time()), parts[2]) if lv else None,
                                           "set_today": runner.usage_since(midnight, parts[2]),
                                           "kit_today": runner.usage_since(midnight),
                                           "kept_since": min([r["at"] for r in runner.USAGE] or [time.time()])})
                if len(parts) == 4 and parts[1] == "set" and parts[3] == "sitting":
                    if parts[2] not in app.sets():
                        return self.send(404, {"error": "No such set."})
                    return self.send(200, app.joint.strip(parts[2]) if app.joint else {"on": False})
                if len(parts) == 4 and parts[1] == "set" and parts[3] in ("check", "deck"):      # 12-16-26
                    b, un = app.box(parts[2]), (parse_qs(u.query).get("unit") or [""])[0]
                    if not b or un not in (b.units() if b.manifest.get("units") else []):
                        return self.send(404, {"error": "No such lecture or reading in this set."})
                    head = {"name": os.path.basename(b.path), "course": b.course, "unit": un, "jobs": app.jobs.get(parts[2], [])[-4:]}
                    if parts[3] == "deck":
                        d = knowledge.deck(b, un)
                        return self.send(200, dict(head, sections=d)) if d else self.send(404, {"error": "%s has no deck yet. It is made with its cards." % un})
                    return self.send(200, dict(head, check=knowledge.view(b, un)))
                if len(parts) == 4 and parts[1] == "set" and parts[3] in ("map", "past", "labels", "essays", "problems", "mock"):
                    b = app.box(parts[2])
                    if not b:
                        return self.send(404, {"error": "No such set."})
                    q = {k: v[0] for k, v in parse_qs(u.query).items()}
                    jobs = app.jobs.get(parts[2], [])[-4:]
                    head = {"name": os.path.basename(b.path), "course": b.course, "exam": b.exam, "jobs": jobs, "model": getattr(app.make_model(), "label", "?")}
                    if parts[3] == "map":
                        return self.send(200, dict(course.course_map(b, app.describe(parts[2])["units"]), said_in_class=course.said_in_class(app.course_of(b)), **head))
                    if parts[3] == "past":
                        one = course.assessment(b, q["name"]) if q.get("name") else None
                        if one:       # a question held for a mock exam is not shown here: reading it would spend it
                            kept = {k.split("::", 1)[1] for k in exam.ready(b)["held"] if k.split("::", 1)[0] == one["name"]} if not q.get("all") else set()
                            one["held"], one["items"] = len(kept), [i for i in one["items"] if i["id"] not in kept]
                        return self.send(200, dict(head, list=course.assessments(b), one=one, proof=course.proof(b), cards=len(course.bank_cards(b))))
                    if parts[3] == "problems":
                        return self.send(200, dict(head, **exam.problems(b)))
                    if parts[3] == "mock":
                        return self.send(200, dict(head, sitting=exam.sitting(b, q["id"]) if q.get("id") else None, **exam.mock_view(b)))
                    if parts[3] == "labels":
                        nxt = course.next_label(b)
                        return self.send(200, dict(head, items=course.label_items(b), next=nxt and nxt["item"]))
                    return self.send(200, dict(head, units=[x for x in (b.units() if b.manifest.get("units") else []) if not re.match(r"R\d+$", x)], **course.essays(b)))
                if len(parts) == 4 and parts[1] == "set":
                    fn = {"about": app.describe, "state": app.state, "progress": app.progress}.get(parts[3])
                    out = fn(parts[2]) if fn else None
                    return self.send(200, out) if out is not None else self.send(404, {"error": "No such set."})
            self.send(404, {"error": "not here"})

        def do_POST(self):
            u = urlparse(self.path); parts = [p for p in u.path.split("/") if p]; q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if len(parts) == 4 and parts[:2] == ["api", "set"] and parts[3] == "upload" and q.get("kind") == "recording":
                return self.recording(parts[2], q)
            if int(self.headers.get("Content-Length") or 0) > MAX_UPLOAD:
                self.close_connection = True
                return self.send(400, {"error": "That file is over the %d MB a file can be." % (MAX_UPLOAD >> 20)})
            raw = self.body()
            if parts == ["api", "new"]:
                d = json.loads(raw or b"{}"); sid, err = app.new_set(d.get("course"), d.get("name"), d.get("exam"))
                return self.send(200, {"id": sid}) if sid else self.send(400, {"error": err})
            if len(parts) == 3 and parts[:2] == ["api", "sitting"]:      # the clock and the ledger call these
                d = json.loads(raw or b"{}")
                if not app.joint:
                    return self.send(200, {"ok": False, "serves": False, "error": "this bench keeps no agreements"})
                piece = str(d.get("piece") or "")
                if parts[2] == "open":
                    return self.send(200, app.joint.open_from_clock(piece, d.get("since")))
                if parts[2] == "close":
                    return self.send(200, app.joint.close_from_clock(piece, d.get("since"), d.get("until"), d.get("why")))
                if parts[2] == "pause":
                    return self.send(200, app.joint.pause_from_clock(piece, d.get("since"), d.get("until")))
                if parts[2] == "measures":
                    return self.send(200, app.joint.measures(piece, d.get("spans"), d.get("today")))
                return self.send(404, {"error": "not here"})
            if len(parts) == 4 and parts[:2] == ["api", "set"]:
                sid, act = parts[2], parts[3]
                if sid not in app.sets():
                    return self.send(404, {"error": "No such set."})
                if act == "pause":      # the clock stopped from here; the session stays open on its card (11-19-26)
                    err = app.joint.pause(sid) if app.joint else "No clock is set for this app."
                    return self.send(400, {"error": err}) if err else self.send(200, app.joint.strip(sid))
                if act == "cancel":     # the model call running for this set is stopped; taken outside the session's lock (11-22-26)
                    lv = app.live.get(sid)
                    fn = getattr(lv["s"].model, "cancel", None) if lv else None
                    return self.send(200, {"cancelled": bool(fn and fn())})
                if act == "resume":     # the paused clock started again from here (11-22-26)
                    err = app.joint.resume(sid) if app.joint else "No clock is set for this app."
                    return self.send(400, {"error": err}) if err else self.send(200, app.joint.strip(sid))
                if act == "piece":      # this set tied to a piece on the ledger
                    if not app.joint:
                        return self.send(400, {"error": "No ledger is set for this app."})
                    err = app.joint.tie(sid, json.loads(raw or b"{}").get("piece"))
                    return self.send(400, {"error": err}) if err else self.send(200, app.joint.strip(sid))
                if act == "peek":       # a document from a dropped folder, kept aside and read for what it is (12-17-26)
                    b = app.box(sid)
                    d = os.path.join(b.mat, ".incoming", "staged"); os.makedirs(d, exist_ok=True)
                    for f in os.listdir(d):
                        if time.time() - os.path.getmtime(os.path.join(d, f)) > 86400:
                            os.remove(os.path.join(d, f))
                    if not raw:
                        return self.send(400, {"error": "The file was empty or too large to take."})
                    token = hashlib.sha1(raw).hexdigest()[:16] + os.path.splitext(clean_name(q.get("name") or "file"))[1].lower()
                    p = os.path.join(d, token)
                    if not os.path.exists(p):
                        app.write(p, raw)
                    return self.send(200, dict(sorter.classify(q.get("rel") or q.get("name") or "", p), token=token))
                if act == "sortnames":  # recordings and pictures, by their place and name alone
                    rels = json.loads(raw or b"{}").get("rels") or []
                    return self.send(200, {"rows": [sorter.classify(x) for x in rels]})
                if act == "sortask":    # the files nothing settled, to the Kit's own model in one call
                    b, items = app.box(sid), json.loads(raw or b"{}").get("items") or []
                    d = os.path.join(b.mat, ".incoming", "staged")
                    for x in items:
                        t = os.path.basename(str(x.get("token") or ""))
                        x["text"] = sorter.text_of(os.path.join(d, t)) if t and os.path.isfile(os.path.join(d, t)) else ""
                    return self.send(200, {"rows": sorter.ask_model(app.model_for(sid), items[:40])})
                if act == "upload":
                    if q.get("staged"):     # a document already sent for its first look: filed from where it waits
                        p = os.path.join(app.box(sid).mat, ".incoming", "staged", os.path.basename(q["staged"]))
                        if not os.path.isfile(p):
                            return self.send(400, {"error": "That file is no longer waiting here. Add it again."})
                        raw = open(p, "rb").read()
                        said = app.take(sid, q.get("name"), q.get("kind"), q.get("unit"), raw)
                        os.remove(p)
                        return self.send(200, {"said": said, "about": app.describe(sid)})
                    if not raw:
                        return self.send(400, {"error": "The file was empty or too large to take."})
                    return self.send(200, {"said": app.take(sid, q.get("name"), q.get("kind"), q.get("unit"), raw), "about": app.describe(sid)})
                if act == "check_notes":       # a picture of the learner's notes; one at a time, and not while the check is being marked
                    b = app.box(sid)
                    if any(j["state"] == "working" for j in app.jobs.get(sid, [])):
                        return self.send(400, {"error": "Something is running for this set. Add the notes when it is done."})
                    with app.lock:
                        err = knowledge.take_notes(b, q.get("unit") or "", q.get("name"), raw)
                    return self.send(400, {"error": err}) if err else self.send(200, {"check": knowledge.view(b, q["unit"])})
                d = json.loads(raw or b"{}")
                if act == "make":
                    if d.get("reading"):      # a reading that was in the set before the app: it becomes a unit, then its cards are written
                        b = app.box(sid)
                        rp = next((p for p in b.reading_files() if os.path.basename(p) == d["reading"]), None)
                        if not rp:
                            return self.send(404, {"error": "No such reading in this set."})
                        d["unit"] = b.reading_unit(rp)
                    err = app.make_cards(sid, d.get("unit"), d.get("hold"))
                    return self.send(400, {"error": err}) if err else self.send(200, app.describe(sid))
                if act == "open":
                    if d.get("mode") not in runner.MODES:
                        return self.send(400, {"error": "study, learn or ponder"})
                    app.open(sid, d["mode"], d.get("unit") or None)
                    app.keep(sid)
                    return self.send(200, app.state(sid))
                if act == "say":
                    live = app.live.get(sid)
                    if not live:
                        return self.send(400, {"error": "No session is open."})
                    with live["lock"]:
                        # several lines in one request ("Go on without all of them", 11-20-26): each is taken as its own
                        # turn, in order, exactly as if sent one by one, so the log holds the same entries; kept once
                        for text in (d["texts"] if isinstance(d.get("texts"), list) else [d.get("text", "")]):
                            live["s"].on_learner(str(text))
                        app.keep(sid)
                    if app.joint:       # an answer keeps the clock on; the session's end ends the span (11-19-26)
                        try:
                            app.joint.ended(sid) if live["s"].closed else app.joint.answered(sid)
                        except Exception as ex:
                            print("sitting: %s" % ex, file=sys.stderr)
                    return self.send(200, app.state(sid))
                b = app.box(sid)
                ok = lambda err, **more: self.send(400, {"error": err}) if err else self.send(200, dict({"ok": True}, **more))
                if act.startswith("check_"):
                    un = str(d.get("unit") or "")
                    if un not in (b.units() if b.manifest.get("units") else []):
                        return ok("No such lecture or reading in this set.")
                    if act == "check_build":
                        return ok(app.check_job(sid, un, "check", "Writing the check for %s" % un, lambda bx, m, note: knowledge.build(bx, un, m, note)))
                    if act == "check_hand":
                        return ok(app.check_job(sid, un, "marking", "Marking the check for %s" % un, lambda bx, m, note: knowledge.hand_in(bx, un, d.get("answers"), m, note)))
                    if act == "check_contest":
                        return ok(app.check_job(sid, un, "marking", "Looking again at question %s" % d.get("n"), lambda bx, m, note: knowledge.contest(bx, un, d.get("n"), m)))
                    if act == "check_notes_drop":
                        if any(j["state"] == "working" for j in app.jobs.get(sid, [])):
                            return ok("Something is running for this set.")
                        with app.lock:
                            knowledge.drop_notes(b, un, d.get("file"))
                        return ok(None, check=knowledge.view(b, un))
                if act == "calendar":
                    def run(note):
                        cal, err = course.read_calendar(app.box(sid), app.model_for(sid))
                        return err or "The syllabus was read into %d weeks.%s" % (len(cal["weeks"]), (" %d reading names were dropped because the syllabus does not hold their words." % cal["dropped"]) if cal["dropped"] else "")
                    return ok(app.job(sid, "calendar", "the syllabus", "Reading the syllabus into the course's weeks", run))
                if act == "dismiss":
                    course.dismiss(b, str(d.get("key") or "")[:200], d.get("on") is not False)
                    return ok(None)
                if act == "past_read":
                    nm = course.clean(d.get("name"))
                    if not os.path.isdir(course.assess_dir(b, nm)):
                        return ok("No such past quiz.")
                    return ok(app.job(sid, "past", nm, "Reading the questions of %s" % nm, lambda note: course.read_assessment(app.box(sid), nm, app.model_for(sid), note)))
                if act == "past_confirm":
                    return ok(course.confirm(b, d.get("name"), d.get("item"), d.get("ok")))
                if act == "past_align":
                    nm = course.clean(d.get("name"))
                    return ok(app.job(sid, "align", nm, "Setting the questions of %s against the cards" % nm, lambda note: course.align(app.box(sid), nm, app.model_for(sid))))
                if act == "label_key":
                    st = str(d.get("item") or "")
                    return ok(app.job(sid, "key", st, "Reading the names off the named picture of %s" % st, lambda note: course.read_key(app.box(sid), st, app.model_for(sid)) or "Read. Check each name and press that the key is right."))
                if act == "label_set":
                    return ok(course.set_key(b, str(d.get("item") or ""), d.get("answers"), d.get("ok") is not False))
                if act == "label_answer":
                    out, err = course.answer_label(b, str(d.get("item") or ""), d.get("answers"))
                    return ok(err, result=out)
                if act == "essay_add":
                    pid, err = course.add_prompt(b, d.get("text"), d.get("units"), "the instructor" if d.get("instructor") is not False else "you")
                    return ok(err, id=pid)
                if act == "essay_drop":
                    course.drop_prompt(b, d.get("id")); return ok(None)
                if act == "essay_write":
                    return ok(app.job(sid, "prompts", "essay prompts", "Writing essay prompts from the slide headings", lambda note: course.write_prompts(app.box(sid), app.model_for(sid))))
                if act == "essay_mark":
                    att, err = course.mark_essay(b, d.get("id"), d.get("answer"), app.model_for(sid))
                    return ok(err, attempt=att)
                if act == "look":
                    return ok(app.read_pictures(sid, str(d.get("unit") or "")))
                if act == "asks":
                    return ok(exam.set_asks(b, d.get("asks")))
                if act == "problem_write":
                    un = str(d.get("unit") or "")
                    if un not in exam.units_of(b):
                        return ok("No such lecture or reading in this set.")
                    return ok(app.job(sid, "problems", un, "Writing worked problems for %s" % un, lambda note: exam.write_problems(app.box(sid), un, app.model_for(sid), note)))
                if act == "problem_pose":
                    return ok(None, problem=exam.pose_problem(b, d.get("id")))
                if act == "problem_mark":
                    out, err = exam.mark_problem(b, d.get("id"), d.get("seed"), d.get("answers"))
                    return ok(err, result=out)
                if act == "problem_drop":
                    exam.drop_problem(b, d.get("id")); return ok(None)
                if act == "mock_keys":
                    return ok(app.job(sid, "keys", "the past questions", "Finding the answers to the past questions in your material", lambda note: exam.find_keys(app.box(sid), app.model_for(sid), note)))
                if act == "mock_hold":
                    exam.set_holding(b, d.get("on") is not False); return ok(None)
                if act == "mock_start":
                    out, err = exam.start_mock(b, d.get("n"), d.get("clean") is not False)
                    return ok(err, paper=out)
                if act == "mock_hand":
                    P = app.progress(sid)
                    out, err = exam.hand_in(b, d.get("id"), d.get("answers"), app.model_for(sid), P["estimate"]["share"] if P["estimate"]["answers"] else None)
                    return ok(err, sitting=out)
                if act == "mock_away":
                    exam.put_away(b, d.get("id")); return ok(None)
                if act == "mock_strike":
                    out, err = exam.strike(b, d.get("id"), str(d.get("key") or ""))
                    return ok(err, sitting=out)
                if act == "follow":
                    err = app.follow(sid, d.get("unit"))
                    return self.send(400, {"error": err}) if err else self.send(200, app.describe(sid))
                if act == "bring":
                    said, err = app.bring(sid, d.get("unit"))
                    return self.send(400, {"error": err}) if err else self.send(200, {"said": said, **app.describe(sid)})
                if act == "process":
                    err = app.start_process(sid, d.get("unit"))
                    return self.send(400, {"error": err}) if err else self.send(200, app.describe(sid))
                if act == "grader":
                    err = app.check_grader(sid)
                    return self.send(400, {"error": err}) if err else self.send(200, app.progress(sid))
                if act == "outcome":
                    err = app.outcome(sid, d.get("score"), d.get("of"), d.get("date"), d.get("note"))
                    return self.send(400, {"error": err}) if err else self.send(200, app.progress(sid))
                if act == "crash":      # the set made a crash course set, or returned to a normal one (11-23-26)
                    app.box(sid).set_manifest("crash", "yes" if d.get("on") else "no")
                    return self.send(200, app.describe(sid))
                if act == "exam":
                    if not re.match(r"\d{4}-\d{2}-\d{2}$", d.get("exam") or ""):
                        return self.send(400, {"error": "The date could not be read."})
                    app.box(sid).set_manifest("exam", d["exam"])
                    return self.send(200, app.describe(sid))
            self.send(404, {"error": "not here"})

    srv = ThreadingHTTPServer((host, port), H)
    print("the Recitation app is at http://%s:%d  (library: %s)" % (host, port, app.library), flush=True)
    back = app.restore()
    if back:
        print("sessions taken up again: %s" % ", ".join(back), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for live in app.live.values():
            if not live["s"].closed:
                live["s"].on_learner("end")


def main(argv=None):
    ap = argparse.ArgumentParser(description="the Recitation app over the kit's runner")
    inst = settings.read()
    m = inst.get("model") or {}
    ap.add_argument("library", nargs="?", default=settings.folder(inst, "library"), help="the folder of courses; instance.json's where none is given")
    ap.add_argument("--model", default=m.get("use"), help="openai:<base url> | claude-cli | stub; instance.json's where none is given")
    ap.add_argument("--model-name"); ap.add_argument("--key-env")
    ap.add_argument("--session-model-name", help="the model for a study session's turns, where it differs from the passes'")
    ap.add_argument("--window", type=int, default=m.get("window") or 16384)
    ap.add_argument("--host", default=inst.get("host") or "127.0.0.1"); ap.add_argument("--port", type=int, default=inst.get("port") or 8921)
    a = ap.parse_args(argv)
    if not a.model:
        sys.exit("no model is named: give --model, or write one under \"model\" in instance.json (instance.example.json shows how)")
    if a.model == m.get("use"):          # the rest of the settings belong to the model they were written beside
        a.model_name, a.key_env, a.session_model_name = a.model_name or m.get("name"), a.key_env or m.get("key_env"), a.session_model_name or m.get("session_name")
    if not a.library:
        sys.exit("no library is named: give its folder, or write \"library\" in instance.json")
    if not os.path.isdir(a.library):
        sys.exit("no such folder: %s" % a.library)
    app = App(a.library, lambda: runner.make_model(a.model, a.model_name, a.key_env), a.window, (a.model, a.model_name, a.key_env))
    app.session_model_name = a.session_model_name
    app.make_session_model = (lambda: runner.make_model(a.model, a.session_model_name, a.key_env)) if a.session_model_name else None
    try:        # the sitting agreements: a bench beside a clock and a ledger, where instance.json names them
        import sitting
        app.joint = sitting.Joint.from_instance(app, a.host, a.port)
        if app.joint.on:
            print("sitting: clock %s · ledger %s" % (app.joint.clock or "none", app.joint.ledger or "none"), flush=True)
    except Exception as ex:
        print("sitting: not kept (%s); the app runs alone" % ex, file=sys.stderr)
    if inst.get("watch") and lecture and a.model != "stub":      # no timer on this machine: the app sorts the Binders and starts the lectures
        lecture.binder.TERM = app.library
        threading.Thread(target=lecture.binder.watch, args=(app.library,), daemon=True).start()
    serve(app, a.host, a.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
