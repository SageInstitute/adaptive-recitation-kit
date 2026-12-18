#!/usr/bin/env python3
"""sitting.py: the bench's side of the sitting agreements. Standard library only.

Three roles keep
them: a LEDGER holds pieces of work and their dates, a CLOCK holds spans, a BENCH is where the work is done and counted.
This app is a bench. A set is tied to a piece by one line of its manifest, `- piece: <the ledger's id>`, and that line is
the whole of what makes a session here part of a sitting:

  - a session opened on a tied set opens the clock's span on the piece, and a span opened at the clock opens a session;
  - a session that ends closes the span, and a span that ends finishes the session;
  - the session page shows this bench's counts beside the clock's minutes and the ledger's date and portion, read from
    them each time and kept nowhere here;
  - at the end the ledger is told what was done, in this bench's unit, and the size of the whole.

Nothing here names a person, a course, a term or a set. Where the clock and the ledger answer is data: `instance.json`
beside app.py (`{"clock": {"url": ...}, "ledger": {"url": ...}, "public": "http://host:port", "name": "..."}`) or the
words KIT_CLOCK_URL, KIT_LEDGER_URL, KIT_PUBLIC_URL. With none of it the app is exactly what it was: `Joint.on` is false
and every hook returns at its first line. A call that fails is logged, kept and sent again; it never holds a session.
"""
import datetime as dt, json, os, sys, threading, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
UNIT = "cards"
RESEND_EVERY = 60          # seconds between passes over what did not land
ENSURE_EVERY = 30          # seconds between looks at the clock while answers are coming in
LEDGER_FRESH = float(os.environ.get("KIT_LEDGER_FRESH", "20"))   # seconds the ledger's last answer is shown before it is asked again


def local(s):
    """An ISO time, with or without an offset, as a naive local datetime; None when it cannot be read."""
    try:
        t = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return t.astimezone().replace(tzinfo=None) if t.tzinfo else t


def now_iso():
    return dt.datetime.now().isoformat(timespec="seconds")


def plural(n, w):
    return "%d %s" % (n, w if n == 1 else w + "s")


def read_instance(path=None):
    try:
        with open(path or os.path.join(HERE, "instance.json"), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


class Joint:
    def __init__(self, app, clock=None, ledger=None, public=None, name=None, wait=2.0, clock_name=None, ledger_name=None):
        self.app = app
        self.clock = (clock or "").rstrip("/")
        self.ledger = (ledger or "").rstrip("/")
        self.public = (public or "").rstrip("/")
        self.name = name or "the bench"
        self.clock_name, self.ledger_name = clock_name or "The clock", ledger_name or "The ledger"
        self.wait = wait
        self.on = bool(self.clock or self.ledger)
        self.mu = threading.Lock()
        self.ensured = {}           # set id -> when the clock was last looked at
        self.unclocked = {}         # set id -> when work began that the clock could not be told of
        self.ledger_seen = {}       # piece -> {"at", "val", "busy"}
        self.cards = {}             # set id -> (signature, ids)
        self.outbox = os.path.join(app.library, ".sitting-outbox.json")
        if self.on:
            threading.Thread(target=self.janitor, daemon=True).start()

    @classmethod
    def from_instance(cls, app, host, port, path=None):
        d = read_instance(path or os.environ.get("KIT_INSTANCE"))
        return cls(app, clock=os.environ.get("KIT_CLOCK_URL") or (d.get("clock") or {}).get("url"),
                   ledger=os.environ.get("KIT_LEDGER_URL") or (d.get("ledger") or {}).get("url"),
                   public=os.environ.get("KIT_PUBLIC_URL") or d.get("public") or "http://%s:%d" % (host, port),
                   name=d.get("name"), clock_name=(d.get("clock") or {}).get("name"), ledger_name=(d.get("ledger") or {}).get("name"))

    def say(self, line):
        print("sitting: %s" % line, file=sys.stderr, flush=True)

    # ---- the wire
    def call(self, base, path, body=None, wait=None):
        if not base:
            return None
        try:
            req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                         headers={"Content-Type": "application/json"} if body is not None else {})
            with urllib.request.urlopen(req, timeout=wait or self.wait) as r:
                return json.loads(r.read().decode())
        except Exception as ex:
            self.say("%s%s did not answer: %s" % (base, path.split("?")[0], str(ex)[:80]))
            return None

    def later(self, fn, *a):
        threading.Thread(target=fn, args=a, daemon=True).start()

    # ---- the tie between a set and a piece
    def piece_of(self, sid):
        b = self.app.box(sid)
        return (b.manifest.get("piece") or "").strip() or None if b else None

    def set_of(self, piece):
        for sid in self.app.sets():
            if self.piece_of(sid) == piece:
                return sid
        return None

    def tie(self, sid, piece):
        b = self.app.box(sid)
        if not b:
            return "No such set."
        if not self.ledger:
            return "No ledger is set for this app, so there is no piece to tie to."
        piece = (piece or "").strip()
        if not piece or len(piece) > 200 or "\n" in piece:
            return "The piece could not be read."
        other = self.set_of(piece)
        if other and other != sid:
            return "Another set is already tied to that piece."
        b.set_manifest("piece", piece)
        return None

    # ---- this bench's own counts, from the log and the cards and nothing else
    def card_ids(self, sid):
        live = self.app.live.get(sid)
        if live and not live["s"].closed:
            return {c["id"] for c in live["s"].cards if not c.get("held")}
        b = self.app.box(sid)
        try:
            sig = tuple(sorted((f, os.path.getmtime(os.path.join(b.mat, f))) for f in b.files if "bank" in f.lower()))
        except OSError:
            sig = None
        hit = self.cards.get(sid)
        if hit and sig is not None and hit[0] == sig:
            return hit[1]
        import runner
        s = runner.Session(b, runner.Stub(), self.app.window, mode="study", rows=False)
        ids = {c["id"] for c in s.cards if not c.get("held")}
        self.cards[sid] = (sig, ids)
        return ids

    def attempts(self, sid):
        """(when, card, right) for every answer in the log, oldest first. A struck mark is not handed on by the
        analyzer's reader; a probe is a second question on a card and is not an answer to the card."""
        import analyze
        b = self.app.box(sid)
        if not b or not os.path.isfile(b.log):
            return []
        out = []
        for e in analyze.load(b.log)[0]:
            if e.get("type") != "attempt" or e.get("stage") == "probe":
                continue
            t = local(e.get("t"))
            if not t:
                continue
            v = str(e.get("verdict", "none")).strip().lower()
            v = analyze.ALIASES.get(v, v)
            out.append((t, str(e.get("item")), v == "correct" and not analyze.as_list(e.get("error"))))
        out.sort(key=lambda x: x[0])
        return out

    def counts(self, sid, since=None, until=None, spans=None, today=None):
        """What the log supports. `since`/`until` bound one sitting; `spans` are the clock's, for the answers that fell
        inside them; `today` is the day whose start the portion is counted from."""
        ids = self.card_ids(sid)
        att = [a for a in self.attempts(sid) if a[1] in ids]
        last, first, later_n, later_right = {}, {}, 0, 0
        for t, c, ok in att:
            if c in first:
                later_n += 1; later_right += int(ok)
            else:
                first[c] = ok
            last[c] = ok
        day0 = dt.datetime.combine(local(today).date() if today and local(today) else dt.date.today(), dt.time())
        at_start = {}
        for t, c, ok in att:
            if t < day0:
                at_start[c] = ok
        out = {"unit": UNIT, "size": len(ids), "seen": len(last), "right_now": sum(last.values()),
               "right_at_day_start": sum(at_start.values()), "answers": len(att),
               "first_n": len(first), "first_right": sum(first.values()), "later_n": later_n, "later_right": later_right,
               # the newest answer, the clock's last sign of work (11-22-26: a sitting left open stops counting there)
               "last_at": att[-1][0].isoformat(timespec="seconds") if att else None,
               "whole": "%d of %s met, %d right now" % (len(last), plural(len(ids), "card"), sum(last.values()))}
        a, b = local(since) if since else None, local(until) if until else None
        if a:
            mine = [x for x in att if x[0] >= a and (not b or x[0] <= b)]
            lastm = {}
            for t, c, ok in mine:
                lastm[c] = ok
            out.update(met=len(lastm), right=sum(lastm.values()), sitting_answers=len(mine),
                       said="%s on %s, %d right" % (plural(len(mine), "answer"), plural(len(lastm), "card"), sum(lastm.values())))
        if spans is not None:
            win = [(local(x[0]), local(x[1])) for x in spans if len(x) == 2 and local(x[0]) and local(x[1])]
            inside = [x for x in att if any(p <= x[0] <= q for p, q in win)]
            made = {c for t, c, ok in inside if ok and last.get(c)}
            out["in_spans"] = {"answers": len(inside), "made_right": len(made),
                               "minutes": int(sum((q - p).total_seconds() for p, q in win) // 60)}
        return out

    def work(self, sid, since, until=None):
        c = self.counts(sid, since=since, until=until)
        return {"unit": UNIT, "met": c.get("met", 0), "right": c.get("right", 0), "size": c["size"], "seen": c["seen"],
                "said": c.get("said", ""), "whole": c["whole"]}

    # ---- one sitting's record on this bench: when it began and which end began it. Kept beside the set, so a restart
    # of the app does not lose it; removed when the sitting ends.
    def record_path(self, sid):
        p = self.app.sets().get(sid)
        return os.path.join(p, ".sitting.json") if p else None

    def record(self, sid):
        p = self.record_path(sid)
        try:
            return json.load(open(p, encoding="utf-8")) if p and os.path.isfile(p) else None
        except (OSError, ValueError):
            return None

    def write_record(self, sid, rec):
        p = self.record_path(sid)
        if not p:
            return
        if rec is None:
            if os.path.isfile(p):
                os.remove(p)
            return
        with open(p + ".tmp", "w", encoding="utf-8") as f:
            json.dump(rec, f)
        os.replace(p + ".tmp", p)

    # ---- what did not land, kept and sent again (agreement 8)
    def keep_unsent(self, to, path, body):
        with self.mu:
            try:
                box = json.load(open(self.outbox, encoding="utf-8")) if os.path.isfile(self.outbox) else []
            except (OSError, ValueError):
                box = []
            box.append({"to": to, "path": path, "body": body, "kept": now_iso()})
            with open(self.outbox + ".tmp", "w", encoding="utf-8") as f:
                json.dump(box[-200:], f)
            os.replace(self.outbox + ".tmp", self.outbox)

    def send(self, to, path, body, wait=None):
        base = self.clock if to == "clock" else self.ledger
        if not base:
            return None
        ans = self.call(base, path, body, wait)
        if not ans or not ans.get("ok"):
            self.keep_unsent(to, path, body)
            return None
        return ans

    def janitor(self):
        while True:
            time.sleep(RESEND_EVERY)
            try:
                with self.mu:
                    try:
                        box = json.load(open(self.outbox, encoding="utf-8")) if os.path.isfile(self.outbox) else []
                    except (OSError, ValueError):
                        box = []
                    if box:
                        os.remove(self.outbox)
                floor = (dt.datetime.now() - dt.timedelta(days=2)).isoformat(timespec="seconds")
                for x in box:
                    if (x.get("kept") or "") < floor:
                        self.say("dropped after two days unsent: %s %s" % (x.get("to"), x.get("path")))
                        continue
                    if x.get("to") == "clock" and x.get("path", "").endswith("/open"):
                        continue      # a late open would start a span on work long over; the next answer opens one
                    base = self.clock if x.get("to") == "clock" else self.ledger
                    ans = self.call(base, x["path"], x["body"], 20 if x.get("to") == "ledger" else None)
                    if not ans or not ans.get("ok"):
                        if ans and ans.get("error"):
                            self.say("refused, not sent again: %s %s: %s" % (x.get("to"), x.get("path"), ans["error"]))
                            continue
                        with self.mu:
                            try:
                                cur = json.load(open(self.outbox, encoding="utf-8")) if os.path.isfile(self.outbox) else []
                            except (OSError, ValueError):
                                cur = []
                            cur.append(x)
                            with open(self.outbox + ".tmp", "w", encoding="utf-8") as f:
                                json.dump(cur, f)
                            os.replace(self.outbox + ".tmp", self.outbox)
            except Exception as ex:
                self.say("resend pass failed: %s" % ex)

    # ---- the hooks the app calls
    def began(self, sid, by="bench", since=None):
        """A session was opened on this set. Tied to a piece, it is a sitting: the clock's span is opened unless the
        clock is what opened the session, and the ledger is told work began."""
        piece = self.piece_of(sid) if self.on else None
        if not piece:
            return
        rec = {"piece": piece, "since": since or now_iso(), "by": by}
        self.write_record(sid, rec)
        self.ensured[sid] = time.time()

        def out():
            if by != "clock":
                ans = self.call(self.clock, "/api/sitting/open", {"piece": piece, "by": "bench", "since": rec["since"]})
                if not (ans and ans.get("ok")):
                    self.ensured[sid] = 0        # the next answer tries again
            self.send("ledger", "/api/sitting/report", {"piece": piece, "by": self.name, "since": rec["since"]}, 20)
            self.ledger_seen.get(piece, {}).update(at=0.0)       # its status may have moved: the strip asks again
        self.later(out)

    def answered(self, sid):
        """An answer came in. A session with no sitting on record (taken up from before the joints, or left open when
        the clock stopped it) becomes one now; and where the clock shows no span on the piece, one is opened, carrying
        when the work here began so the gap is seen at the clock (agreement 3). Looked at no more than every
        ENSURE_EVERY seconds, and never waited for."""
        piece = self.piece_of(sid) if self.on else None
        live = self.app.live.get(sid)
        if not piece or not live or live["s"].closed:
            return
        rec = self.record(sid)
        if not rec or rec.get("piece") != piece:
            return self.began(sid)
        if rec.get("paused"):       # the pause ends at an answer: a new span of the same sitting, at once
            rec.pop("paused", None); self.write_record(sid, rec); self.ensured[sid] = 0
        if time.time() - self.ensured.get(sid, 0) < ENSURE_EVERY:
            return
        self.ensured[sid] = time.time()
        at = now_iso()

        def out():
            c = self.call(self.clock, "/api/sitting?piece=" + piece)
            if c is None:
                self.unclocked.setdefault(sid, at)       # the clock did not answer: work is running with no span from here
                return
            if not c.get("on"):
                # `since` is when work with no span began: this answer, or the first answer the clock failed to hear of.
                # Never the end of the last span: time between a stop or a pause and this answer was not work.
                ans = self.call(self.clock, "/api/sitting/open", {"piece": piece, "by": "bench", "since": self.unclocked.get(sid, at)})
                if ans and ans.get("ok"):
                    self.unclocked.pop(sid, None)
                else:
                    self.unclocked.setdefault(sid, at)
            else:
                self.unclocked.pop(sid, None)
        self.later(out)

    # ---- the pause: the clock stops, the session stays open on its card
    def pause_from_clock(self, piece, since=None, until=None):
        sid = self.set_of(piece)
        rec = self.record(sid) if sid else None
        if not sid:
            return {"ok": False, "serves": False, "error": "no material here is tied to that piece"}
        if not rec:
            return {"ok": True, "already": True}
        rec["paused"] = until or now_iso(); self.write_record(sid, rec)
        c = self.counts(sid, since=since or rec["since"], until=until)
        return {"ok": True, "work": {"unit": UNIT, "met": c.get("met", 0), "right": c.get("right", 0), "size": c["size"], "seen": c["seen"], "said": c.get("said", ""), "whole": c["whole"]}}

    def pause(self, sid):
        """Pause pressed here: the clock is told to stop, with what this span did. The session is not touched."""
        piece = self.piece_of(sid) if self.on else None
        rec = self.record(sid) if piece else None
        if not rec:
            return "No sitting is running on this set."
        if rec.get("paused"):
            return None
        # A pause is of this moment: it is asked once and waited for, never kept to be sent later, when it would stop a
        # clock he had started again. A clock that has no pause, or does not answer, leaves everything as it was.
        c = self.call(self.clock, "/api/sitting?piece=" + piece)
        if c is None:
            return "%s did not answer, so nothing was paused." % self.clock_name
        if "paused" not in c:
            return "%s has no pause yet." % self.clock_name
        if not c.get("on"):
            return "%s is not running on this piece." % self.clock_name
        at = now_iso()
        k = self.counts(sid, since=c.get("since"), until=at)
        work = {"unit": UNIT, "met": k.get("met", 0), "right": k.get("right", 0), "size": k["size"], "seen": k["seen"], "said": k.get("said", ""), "whole": k["whole"]}
        ans = self.call(self.clock, "/api/sitting/pause", {"piece": piece, "by": "bench", "work": work})
        if not (ans and ans.get("ok")):
            return "%s did not take the pause, so nothing was paused." % self.clock_name
        rec["paused"] = at; self.write_record(sid, rec)
        return None

    def resume(self, sid):
        """Resume pressed here: the clock is told to start
        the paused sitting again. Asked once and waited for, as the pause is."""
        piece = self.piece_of(sid) if self.on else None
        rec = self.record(sid) if piece else None
        if not rec:
            return "No sitting is on this set."
        ans = self.call(self.clock, "/api/sitting/resume", {"by": "bench"})
        if ans is None:
            return "%s did not answer, so nothing was resumed." % self.clock_name
        if not ans.get("ok"):
            return "%s did not resume: %s" % (self.clock_name, ans.get("error") or "no reason given")
        if rec.pop("paused", None):
            self.write_record(sid, rec)
        return None

    def ended(self, sid, by="bench", until=None):
        """The session closed. The span is ended unless the clock is what ended the session, and the ledger receives
        what was done (agreement 5). Returns the work, which the clock is also handed."""
        rec = self.record(sid) if self.on else None
        if not rec:
            return None
        until = until or now_iso()
        work = self.work(sid, rec["since"], until)
        self.write_record(sid, None)
        piece = rec["piece"]

        def out():
            if by != "clock":
                self.send("clock", "/api/sitting/close", {"piece": piece, "by": "bench", "work": work})
            self.send("ledger", "/api/sitting/report", {"piece": piece, "by": self.name, "since": rec["since"], "until": until, "work": work}, 20)
            self.ledger_seen.get(piece, {}).update(at=0.0)
        self.later(out)
        return work

    # ---- what the clock and the ledger ask of this bench
    def serves(self):
        out = {}
        for sid in self.app.sets():
            piece = self.piece_of(sid)
            if piece:
                try:
                    c = self.counts(sid)
                    out[piece] = {"url": "%s/#/session/%s" % (self.public, sid), "unit": UNIT, "size": c["size"], "seen": c["seen"]}
                except Exception as ex:
                    self.say("set %s not counted: %s" % (sid, ex))
        return {"role": "bench", "name": self.name, "pieces": out}

    def open_from_clock(self, piece, since=None):
        sid = self.set_of(piece)
        if not sid:
            return {"ok": False, "serves": False, "error": "no material here is tied to that piece"}
        live = self.app.live.get(sid)
        if not live or live["s"].closed:
            self.app.open(sid, "study", joint_by="clock")
            self.app.keep(sid)
        elif not self.record(sid):
            self.began(sid, by="clock", since=since)
        else:       # the sitting was paused and the clock resumed it: the same sitting, no longer paused
            rec = self.record(sid)
            if rec.pop("paused", None):
                self.write_record(sid, rec)
        return {"ok": True, "url": "%s/#/session/%s" % (self.public, sid)}

    def close_from_clock(self, piece, since=None, until=None, why=None):
        """The span ended at the clock, so the session here is finished. Answered at once with the counts; the
        session's own closing (its brief is written by the analyzer) runs behind the answer. A session begun after
        `until` is a later sitting and is left alone, so a close that arrives late ends nothing it should not."""
        sid = self.set_of(piece)
        if not sid:
            return {"ok": False, "serves": False, "error": "no material here is tied to that piece"}
        rec = self.record(sid)
        live = self.app.live.get(sid)
        if not rec or not live or live["s"].closed:
            return {"ok": True, "already": True}
        if until and rec["since"] > until:
            return {"ok": True, "already": True, "later_sitting": True}
        work = self.ended(sid, by="clock", until=until)

        def finish():
            with live["lock"]:
                s = live["s"]
                if not s.closed:
                    s.say("No card was answered for a while, so the clock ended this sitting at the last answer and this session is finished. Opening the set again starts a new one, and a new span with it."
                          if why == "idle" else
                          "The clock was stopped on this piece, so this session is finished. Opening the set again starts a new one, and a new span with it.")
                    s.on_learner("end")
                    if not s.closed:
                        s.finish()
                self.app.keep(sid)
        self.later(finish)
        return {"ok": True, "work": work}

    def measures(self, piece, spans=None, today=None):
        sid = self.set_of(piece)
        if not sid:
            return {"serves": False}
        return dict(self.counts(sid, spans=spans or [], today=today), serves=True, role="bench")

    # ---- the strip on the session page (agreement 4): this bench's counts, the clock's minutes, the ledger's date and
    # portion. The other two are read here and shown; no copy of either is kept past the reading.
    def ledger_view(self, piece):
        seen = self.ledger_seen.setdefault(piece, {"at": 0.0, "val": None, "busy": False})
        if time.time() - seen["at"] >= LEDGER_FRESH and not seen["busy"]:
            seen["busy"] = True

            def read():
                try:
                    val = self.call(self.ledger, "/api/piece?id=" + piece, wait=20)
                    if val is None and seen["val"] is not None:       # it did not answer: the last answer stays, marked
                        seen.update(at=time.time(), stale=True)
                    else:
                        seen.update(val=val, at=time.time(), read_at=now_iso(), stale=False)
                finally:
                    seen["busy"] = False
            t = threading.Thread(target=read, daemon=True)
            t.start()
            t.join(1.5)       # the ledger usually answers inside this; when it does not, its last answer is shown
        return (dict(seen["val"], stale=True, read_at=seen.get("read_at")) if seen.get("stale") and isinstance(seen["val"], dict) else seen["val"])

    def strip(self, sid):
        if not self.on:
            return {"on": False}
        piece = self.piece_of(sid)
        rec = self.record(sid)
        live = self.app.live.get(sid)
        c = self.counts(sid, since=rec["since"] if rec else None)
        out = {"on": True, "piece": piece, "name": self.name,
               "bench": {"unit": UNIT, "whole": c["whole"], "size": c["size"], "seen": c["seen"], "right_now": c["right_now"],
                         "sitting": ({"since": rec["since"], "by": rec.get("by"), "said": c.get("said", ""), "paused": rec.get("paused")} if rec else None),
                         "open": bool(live and not live["s"].closed), "turns": len(live["s"].shown) if live else None},
               "clock": None, "ledger": None, "has_clock": bool(self.clock), "has_ledger": bool(self.ledger),
               "clock_name": self.clock_name, "ledger_name": self.ledger_name, "can_pause": False}
        if not piece:
            got = self.call(self.ledger, "/api/pieces", wait=8)
            b = self.app.box(sid)
            # the piece offered first: one due on the set's own date, and among those one whose title holds the set's name
            ps = (got or {}).get("pieces", []) if got else None
            if ps is not None:
                same = [p for p in ps if b and b.exam and p.get("due") == b.exam]
                named = [p for p in same if os.path.basename(b.path).lower() in (p.get("title") or "").lower()]
                pick = (named or same or [None])[0]
                ps = [dict(p, likely=p is pick) for p in ps]
            out["pieces"] = ps
            return out
        out["clock"] = self.call(self.clock, "/api/sitting?piece=" + piece)
        out["can_pause"] = bool(out["clock"] and "paused" in out["clock"])       # only beside a clock that has a pause
        out["ledger"] = self.ledger_view(piece) if self.ledger else None
        return out
