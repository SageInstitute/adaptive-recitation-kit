#!/usr/bin/env python3
"""course.py: what a course asks, set beside what a study set holds (11-18-26). Standard library only.

Four things, each kept as files inside the set, none of them in the runner:

  the calendar     materials/.course/calendar.json   the syllabus read into weeks by the model, once; every reading it names
                                                      is checked against the syllabus's own words by code
  past questions   materials/assessments/<name>/     the files of a past quiz or exam, `items.json` (each question as read,
                                                      counted only after the learner's press) and `align.json` (each
                                                      question set against the cards)
  labeling         materials/labeling/               a picture with its marks unnamed, the same picture named, and `<stem>.key.json`
  essays           materials/essays.json             prompts, and each written answer marked against the points the sources hold

A model reads (a syllabus, a screenshot, a named picture) and judges (does a card cover a question; which points an essay
states). Code checks what can be checked: a reading's name against the syllabus, a card id against the bank, a quoted
line against the unit's files, a typed label against the key. The model is never asked to write the learner's essay.
"""
import datetime as dt, difflib, hashlib, json, os, re, subprocess, time

import intake, runner

IMG = (".png", ".jpg", ".jpeg", ".gif", ".webp")
VERDICTS = ("covered", "partly", "not")
FORMS = ("mc", "tf", "short", "label", "essay", "match", "fill")


# ---------------------------------------------------------------- small things

def _dir(b, *parts):
    return os.path.join(b.mat, *parts)


def _read(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)


def _log(b, line):
    line = dict(line, time=runner.now_iso())
    with open(b.log, "a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")


def clean(name):
    name = re.sub(r'[:<>"|?*\\/\x00-\x1f]', " ", os.path.basename(name or "")).strip(" .")
    return re.sub(r"\s+", " ", name)


def json_in(reply):
    """The first JSON value in a model's reply, fenced or bare. None when there is none."""
    if not reply:
        return None
    m = re.search(r"```(?:json)?\s*(.*?)```", reply, re.S)
    text = m.group(1) if m else reply
    pairs = [("[", "]"), ("{", "}")]
    pairs.sort(key=lambda pr: text.find(pr[0]) if pr[0] in text else len(text))      # the value that opens first is the reply
    for op, cl in pairs:
        i, j = text.find(op), text.rfind(cl)
        if i != -1 and j > i:
            try:
                return json.loads(text[i:j + 1])
            except ValueError:
                continue
    return None


def ask(model, system, user):
    """One call for a reading or a judgment. A claude -p model answers these at its default thinking level: the low level
    set for graded turns read a build table as empty on 11-10-26."""
    had = getattr(model, "effort", None)
    if had is not None:
        model.effort = ""
    try:
        return model.reply(system, [{"role": "user", "content": user}])
    finally:
        if had is not None:
            model.effort = had


def see(model, paths, instruction, timeout=600):
    """A model's reading of pictures, or None where the model cannot see, and the caller says so. The Claude CLI is given
    the paths and opens them with the Read tool, the only tool allowed; a model behind a server is sent the pictures."""
    if isinstance(model, runner.OpenAIChat):
        return model.see(paths, instruction)
    if not isinstance(model, runner.ClaudeCLI):
        if isinstance(model, runner.Stub):
            return getattr(model, "see_reply", None)
        return None
    dirs = sorted({os.path.dirname(p) for p in paths})
    bare = os.path.expanduser(os.environ.get("RUNNER_BARE_DIR", "~/.cache/kit-bare")); os.makedirs(bare, exist_ok=True)      # outside the volume, as every call is (11-23-26)
    prompt = instruction + "\n\nThe picture files, in order:\n" + "\n".join(paths) + "\n\nOpen each with the Read tool. Reply with the JSON only.\n"
    cmd = ["claude", "-p", "--model", model.name, "--tools", "Read", "--allowedTools", "Read", "--no-session-persistence"]
    for d in dirs:
        cmd += ["--add-dir", d]
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=timeout, cwd=bare)
    if r.returncode != 0:
        raise RuntimeError("the picture could not be read: " + (r.stderr or r.stdout)[-300:])
    return r.stdout


def norm(s):
    s = re.sub(r"\([^)]*\)", " ", (s or "").lower())
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(w for w in s.split() if w not in ("the", "a", "an", "of"))


def words_in(name, text_flat):
    """The share of a name's content words that the text carries. A reading named by the model is kept only if the
    syllabus holds its words."""
    ws = [w for w in re.findall(r"[a-z]{4,}", (name or "").lower()) if w not in runner.RSTOP]
    if not ws:
        return 0.0
    return sum(1 for w in ws if w in text_flat) / len(ws)


# ---------------------------------------------------------------- the calendar

CAL_SYS = """You read a course syllabus into its week-by-week calendar. You copy; you do not add. Reply with JSON only:
{"weeks": [{"week": 1, "date": "YYYY-MM-DD", "topic": "the row's topic in the syllabus's words",
            "readings": [{"name": "Author Year, Chapter N (chapter title)" or "Author Year (article title)", "optional": false}],
            "assessments": ["Quiz 2 due 9/23" ...], "meets": true}],
 "forms": {"<assessment name>": "its item forms in the syllabus's words"},
 "year": 2026}
Rules: one entry per row of the schedule. A row with an exam and no lecture, or a holiday, has "meets": false. A chapter is
named with its book's first author and year and its chapter number and title as printed. Readings listed under "Optional"
are "optional": true. A row whose date cannot be read has "date": null. Nothing that is not in the syllabus."""


def cal_path(b):
    return _dir(b, ".course", "calendar.json")


def calendar(b):
    return _read(cal_path(b))


def read_calendar(b, model):
    syl = b.find(b.unit, "syllabus")
    if not syl:
        return None, "No syllabus is in this set. Add it under Add materials."
    text = runner.read_text(os.path.join(b.mat, syl) if not os.path.isabs(syl) else syl, layout=True) or ""
    if len(runner.flat(text)) < 400:
        return None, "The syllabus could not be read as text."
    d = json_in(ask(model, CAL_SYS, "THE SYLLABUS\n" + text[:120000]))
    if not isinstance(d, dict) or not isinstance(d.get("weeks"), list) or not d["weeks"]:
        return None, "The syllabus was read and no calendar came back. Nothing was kept."
    flat = re.sub(r"[^a-z0-9]+", " ", text.lower())
    weeks, dropped = [], 0
    for w in d["weeks"]:
        try:
            n = int(w.get("week"))
        except (TypeError, ValueError):
            continue
        rs = []
        for r in w.get("readings") or []:
            nm = (r.get("name") or "").strip() if isinstance(r, dict) else str(r).strip()
            if not nm:
                continue
            if words_in(nm, flat) < 0.6:      # the model named something the syllabus does not hold
                dropped += 1
                continue
            rs.append({"name": nm[:200], "optional": bool(isinstance(r, dict) and r.get("optional"))})
        date = w.get("date") if re.match(r"\d{4}-\d{2}-\d{2}$", str(w.get("date") or "")) else None
        weeks.append({"week": n, "date": date, "topic": (w.get("topic") or "").strip()[:200], "readings": rs,
                      "assessments": [str(a)[:120] for a in (w.get("assessments") or [])][:6], "meets": w.get("meets") is not False})
    weeks.sort(key=lambda w: w["week"])
    out = {"weeks": weeks, "forms": {str(k)[:60]: str(v)[:300] for k, v in (d.get("forms") or {}).items()} if isinstance(d.get("forms"), dict) else {},
           "read": dt.date.today().isoformat(), "by": getattr(model, "label", "?"), "syllabus": os.path.basename(syl), "dropped": dropped}
    _write(cal_path(b), out)
    return out, None


def dismissed(b):
    return _read(_dir(b, ".course", "dismissed.json"), {}) or {}


def dismiss(b, key, on=True):
    d = dismissed(b)
    if on:
        d[key] = dt.date.today().isoformat()
    else:
        d.pop(key, None)
    _write(_dir(b, ".course", "dismissed.json"), d)


def reading_held(b, name):
    """The held file a named reading is, or None: the runner's own match first, then the name's words in a file's name."""
    hit = b.reading_match(name)
    if hit:
        return os.path.basename(hit) if isinstance(hit, str) else True
    ws = [w for w in re.findall(r"[a-z]{4,}", name.lower()) if w not in runner.RSTOP]
    ch = re.search(r"chapter\s+(\d+)", name, re.I)
    for p in b.reading_files():
        fn = os.path.basename(p).lower()
        if ws and ws[0] in fn and (not ch or re.search(r"(chapter|ch\.?)\s*%s\b" % ch.group(1), fn)):
            if ch or sum(1 for w in ws if w in fn) >= max(2, len(ws) // 3):
                return os.path.basename(p)
    return None


def course_map(b, units):
    """The calendar's rows, each with what the set holds for it, and the list of what is missing. `units` is the app's own
    description of the set's units. With no calendar read yet the rows are the set's lectures alone."""
    cal = calendar(b)
    by = {u["unit"]: u for u in units if u.get("kind") == "lecture"}
    gone = dismissed(b)
    today = dt.date.today().isoformat()
    rows, missing = [], []

    def lack(key, text, week):
        if key in gone:
            return {"key": key, "text": text, "said": gone[key]}
        missing.append({"key": key, "text": text, "week": week})
        return {"key": key, "text": text, "said": None}

    weeks = cal["weeks"] if cal else [{"week": int(u[1:]), "date": None, "topic": "", "readings": [], "assessments": [], "meets": True}
                                       for u in sorted(by, key=lambda x: int(x[1:])) if re.match(r"L\d+$", u)]
    for w in weeks:
        u = "L%d" % w["week"]
        h = by.get(u)
        row = {"week": w["week"], "unit": u, "date": w["date"], "topic": w["topic"], "meets": w["meets"], "assessments": w["assessments"],
               "past": bool(w["date"] and w["date"] <= today), "in_set": bool(h), "lacks": [], "readings": []}
        if h or (w["meets"] and row["past"]):      # a week with no class whose unit is in the set anyway is shown as held
            row.update({"slides": bool(h and h.get("slide_text")), "transcript": bool(h and h.get("transcript")),
                        "notes": bool(h and h.get("notes")), "cards": (h or {}).get("cards", 0),
                        "unreadable": bool(h and h.get("slides") and not h.get("slide_text"))})
            if not row["slides"]:
                row["lacks"].append(lack("%s slides" % u, "%s: the slides%s" % (u, " as a PDF (the file here cannot be read)" if row["unreadable"] else ""), w["week"]))
            if not row["transcript"]:
                row["lacks"].append(lack("%s transcript" % u, "%s: a recording or a transcript of the class" % u, w["week"]))
            if not row["notes"]:
                row["lacks"].append(lack("%s notes" % u, "%s: your notes" % u, w["week"]))
        for r in w["readings"]:
            held = reading_held(b, r["name"])
            e = {"name": r["name"], "optional": r["optional"], "held": held}
            if not held and not r["optional"]:
                e["lack"] = lack("reading " + norm(r["name"])[:80], r["name"], w["week"])
            row["readings"].append(e)
        rows.append(row)
    return {"calendar": bool(cal), "read": cal and cal.get("read"), "by": cal and cal.get("by"), "forms": (cal or {}).get("forms", {}),
            "dropped": (cal or {}).get("dropped", 0), "syllabus": bool(b.find(b.unit, "syllabus")), "rows": rows, "missing": missing,
            "said": [{"key": k, "day": v} for k, v in sorted(gone.items())]}


def said_in_class(folder, name="Practical — exams, homework, highlights.md"):
    """What the instructor said in class about exams and deadlines, from the course's running practical document that
    lecture processing keeps: each entry under its lecture, with its quotes, as filed. Read, never rewritten."""
    p = os.path.join(folder or "", name)
    if not folder or not os.path.isfile(p):
        return []
    out, unit = [], None
    for l in open(p, encoding="utf-8"):
        m = re.match(r"^## (L\d+)\b", l)
        if m:
            unit = m.group(1); continue
        m = re.match(r"^- \*\*(Exam|Deadline)\*\* · (.*)$", l.strip())
        if m and unit:
            body = re.sub(r"\s*\((L\d+-P\d+)\)\s*$", "", m.group(2))
            quotes = re.findall(r"\[([A-Z]? ?\d+:\d\d) \"([^\"]+)\"\]", body)
            out.append({"unit": unit, "kind": m.group(1), "text": re.sub(r"\s*\[[A-Z]? ?\d+:\d\d \"[^\"]+\"\]", "", body).strip(),
                        "quotes": [{"at": q[0], "words": q[1]} for q in quotes]})
    return out


# ---------------------------------------------------------------- past questions

READ_SYS = """You copy the questions of a quiz or exam out of pictures or text of it. You copy; you do not answer and you do not
correct. Reply with JSON only: a list, one entry per question:
{"file": "the file's name", "n": the question's number as printed or null, "form": "mc" | "tf" | "short" | "label" | "essay" | "match" | "fill",
 "question": "the question's words; for a labeling item, what is asked and what the picture shows",
 "choices": ["each choice as printed"] or [], "marked": what the page shows as the taker's answer, or null,
 "correct": what the page itself marks as the correct answer, or null}
An answer key printed in the same file counts as the page marking it. A page that holds only answers gives no entry.
A page that shows no question gives no entry. "correct" is filled only where the page marks it; never from your own knowledge."""


def assess_dir(b, name=None):
    return _dir(b, "assessments", clean(name)) if name else _dir(b, "assessments")


def bank_cards(b):
    """Every card of the set, with its unit, read from the banks as they stand."""
    out = []
    for u in (b.units() if b.manifest.get("units") else []):
        p = b.find(u, "bank")
        if p:
            for c in runner.parse_bank(p)[0]:
                out.append(dict(c, unit=u))
    return out


def bank_sig(cards):
    return hashlib.sha1("|".join(sorted(c["id"] + c["q"] for c in cards)).encode("utf-8")).hexdigest()[:12]


def assessments(b):
    d, out = assess_dir(b), []
    cards = bank_cards(b)
    sig = bank_sig(cards)
    for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        p = os.path.join(d, name)
        if not os.path.isdir(p):
            continue
        files = sorted(f for f in os.listdir(p) if not f.startswith(".") and not f.endswith(".json"))
        items = _read(os.path.join(p, "items.json"), {"items": [], "read_files": []})
        al = _read(os.path.join(p, "align.json"))
        its = items["items"]
        ok = [i for i in its if i.get("ok") is True]
        res = {v: 0 for v in VERDICTS}
        if al:
            okid = {i["id"] for i in ok}
            for r in al["rows"]:
                if r["item"] in okid:
                    res[r["verdict"]] += 1
        out.append({"name": name, "files": len(files), "unread": len([f for f in files if f not in items.get("read_files", [])]),
                    "items": len(its), "ok": len(ok), "wrong": len([i for i in its if i.get("ok") is False]),
                    "waiting": len([i for i in its if i.get("ok") is None]),
                    "aligned": bool(al), "aligned_on": al and al.get("on"), "stale": bool(al and al.get("bank") != sig),
                    "counted": sum(res.values()), "result": res})
    return out


def assessment(b, name):
    p = assess_dir(b, name)
    if not os.path.isdir(p):
        return None
    items = _read(os.path.join(p, "items.json"), {"items": [], "read_files": []})
    al = _read(os.path.join(p, "align.json")) or {"rows": []}
    by = {r["item"]: r for r in al["rows"]}
    cards = {c["id"]: c for c in bank_cards(b)}
    out = []
    for i in items["items"]:
        r = by.get(i["id"])
        c = cards.get(r["card"]) if r and r.get("card") else None
        out.append(dict(i, picture=i["file"] if i["file"].lower().endswith(IMG) else None,
                        align=(dict(r, card_q=c["q"] if c else None) if r else None)))
    return {"name": clean(name), "items": out}


def take_assessment(b, name, filename, data):
    name = clean(name)
    if not name:
        return "A past quiz or exam needs a name, such as Exam 1 Practice Exam."
    p = assess_dir(b, name)
    os.makedirs(p, exist_ok=True)
    fn = clean(filename) or "file"
    with open(os.path.join(p, fn + ".part"), "wb") as f:
        f.write(data)
    os.replace(os.path.join(p, fn + ".part"), os.path.join(p, fn))
    return "Filed under the past questions of %s. Press Read the questions there." % name


def read_assessment(b, name, model, note=None, batch=3):
    """Each unread file's questions copied out by the model. Pictures go three to a call. Returns a line for the page."""
    p = assess_dir(b, name)
    store = os.path.join(p, "items.json")
    S = _read(store, {"items": [], "read_files": []})
    files = sorted(f for f in os.listdir(p) if not f.startswith(".") and not f.endswith(".json") and f not in S["read_files"])
    if not files:
        return "Every file here has been read."
    for f in list(files):        # a scan, or a paper whose questions lean on its pictures, is read by eye, page by page (12-15-26)
        q = os.path.join(p, f)
        if f.lower().endswith((".docx", ".doc", ".odt", ".pptx", ".ppt")) and (not f.lower().endswith(".docx") or intake.doc_pictures(q)):
            q = intake.to_pdf(q, os.path.join(p, ".kept")) or q
        if q.lower().endswith(".pdf"):
            if intake.picture_pages(q):
                new = intake.as_pictures(q, p)
                S["read_files"].append(os.path.basename(q)); _write(store, S)
                files = [x for x in files if x != f] + new
            elif os.path.basename(q) != f:
                files = [os.path.basename(q) if x == f else x for x in files]
    files.sort()
    pics = [f for f in files if f.lower().endswith(IMG)]
    texts = [f for f in files if f not in pics]
    got, failed = 0, []

    def keep(rows, group):
        nonlocal got
        for r in rows if isinstance(rows, list) else []:
            if not isinstance(r, dict) or not (r.get("question") or "").strip():
                continue
            f = r.get("file") if r.get("file") in group else group[0]
            iid = "q%d" % (1 + max([int(i["id"][1:]) for i in S["items"]] or [0]))
            S["items"].append({"id": iid, "file": f, "n": r.get("n"), "form": r.get("form") if r.get("form") in FORMS else "short",
                               "question": str(r["question"])[:1500], "choices": [str(c)[:300] for c in (r.get("choices") or [])][:12],
                               "marked": r.get("marked"), "correct": r.get("correct"), "ok": None})
            got += 1
        S["read_files"] += [f for f in group if f not in S["read_files"]]
        _write(store, S)

    for i in range(0, len(pics), batch):
        group = pics[i:i + batch]
        if note:
            note("Reading pictures %d to %d of %d." % (i + 1, i + len(group), len(pics)))
        try:
            reply = see(model, [os.path.join(p, f) for f in group], READ_SYS)
        except Exception as ex:
            failed.append("%s (%s)" % (", ".join(group), str(ex)[:120]))
            continue
        if reply is None:
            return "This model cannot open a picture. It needs a model that can see."
        rows = json_in(reply)
        if rows is None:
            failed.append(", ".join(group))
            continue
        keep(rows, group)
    for f in texts:
        text = runner.read_text(os.path.join(p, f), layout=False) or ""
        if len(runner.flat(text)) < 40:
            failed.append("%s (no text could be read)" % f)
            continue
        parts, cur = [], ""          # a long paper is read in parts, cut between lines; what stood past 60,000 characters was lost
        for l in text.splitlines(True):
            if len(cur) + len(l) > 45000:
                parts.append(cur); cur = ""
            cur += l
        parts.append(cur)
        got_all = [json_in(ask(model, READ_SYS, "FILE %s%s\n%s" % (f, ", part %d of %d" % (n, len(parts)) if len(parts) > 1 else "", x))) for n, x in enumerate(parts, 1)]
        if any(r is None for r in got_all):
            failed.append(f)
            continue
        keep([r for rs in got_all for r in (rs if isinstance(rs, list) else [])], [f])
    line = "%d question%s read from %d file%s. Each counts once you have pressed that it was read right." % (
        got, "" if got == 1 else "s", len(files) - len(failed), "" if len(files) - len(failed) == 1 else "s")
    if failed:
        line += " Not read: " + "; ".join(failed) + "."
    return line


def confirm(b, name, item, ok):
    store = os.path.join(assess_dir(b, name), "items.json")
    S = _read(store)
    if not S:
        return "No such past quiz."
    n = 0
    for i in S["items"]:
        if item == "rest" and i.get("ok") is None:
            i["ok"] = True; n += 1
        elif i["id"] == item:
            i["ok"] = ok if ok in (True, False, None) else None; n += 1
    if not n:
        return "No such question."
    _write(store, S)
    return None


ALIGN_SYS = """You set real exam questions beside a bank of study cards. For each question decide whether a learner who can answer
the bank's cards from memory could answer the question. Reply with JSON only, one entry per question:
{"item": "q3", "verdict": "covered" | "partly" | "not", "card": "the id of the one card that best carries it, or null",
 "unit": "the unit whose topic the question belongs to, from the list of units, or null", "why": "one short line"}
covered: a card's answer is the question's answer. partly: a card carries part of it, or the fact without the judgment the
question asks. not: no card carries it. Never name a card id that is not in the bank. Judge by content, not by wording."""


def unit_topics(b):
    cal = calendar(b) or {"weeks": []}
    topic = {"L%d" % w["week"]: w["topic"] for w in cal["weeks"]}
    out = []
    for u in (b.units() if b.manifest.get("units") else []):
        if re.match(r"R\d+$", u):
            out.append("%s: the reading %s" % (u, b.manifest.get(u) or ""))
        else:
            out.append("%s: %s" % (u, topic.get(u) or runner.first_line("\n".join(list(b.slide_pages(u).values())[:1])) or "a lecture"))
    return out


def align(b, name, model, confirmed_only=True):
    p = assess_dir(b, name)
    S = _read(os.path.join(p, "items.json"))
    if not S or not S["items"]:
        return "No question has been read here yet."
    items = [i for i in S["items"] if (i.get("ok") is True if confirmed_only else i.get("ok") is not False)]
    if not items:
        return "No question here has been marked as read right yet."
    cards = bank_cards(b)
    ids = {c["id"]: c for c in cards}
    units = set(b.units() if b.manifest.get("units") else [])
    qs = "\n".join("%s [%s] %s%s%s" % (i["id"], i["form"], i["question"], (" | choices: " + " / ".join(i["choices"])) if i["choices"] else "",
                                       (" | correct: %s" % json.dumps(i["correct"], ensure_ascii=False)) if i.get("correct") else "") for i in items)
    bank = "\n".join("%s · Q: %s · A: %s" % (c["id"], c["q"][:220], c["a"][:260]) for c in cards) or "(the bank holds no card)"
    rows = json_in(ask(model, ALIGN_SYS, "THE UNITS\n%s\n\nTHE BANK\n%s\n\nTHE QUESTIONS\n%s" % ("\n".join(unit_topics(b)), bank, qs)))
    if not isinstance(rows, list):
        return "The comparison came back unreadable. Nothing was kept."
    have, out, bad = {i["id"] for i in items}, [], 0
    for r in rows:
        if not isinstance(r, dict) or r.get("item") not in have or r.get("verdict") not in VERDICTS:
            continue
        card = r.get("card") if r.get("card") in ids else None
        v = r["verdict"]
        if v != "not" and not card:      # a card was named that is not in the bank: the claim cannot be checked, so it is not kept
            v, bad = "not", bad + 1
        unit = (ids[card]["unit"] if card else None) or (r.get("unit") if r.get("unit") in units else None)
        out.append({"item": r["item"], "verdict": v, "card": card if v != "not" else None, "unit": unit, "why": str(r.get("why") or "")[:240]})
        have.discard(r["item"])
    _write(os.path.join(p, "align.json"), {"rows": out, "on": dt.date.today().isoformat(), "by": getattr(model, "label", "?"),
                                           "bank": bank_sig(cards), "cards": len(cards), "confirmed_only": confirmed_only, "unjudged": sorted(have)})
    n = {v: len([r for r in out if r["verdict"] == v]) for v in VERDICTS}
    line = "%d question%s set against %d cards: %d covered, %d partly, %d not." % (len(out), "" if len(out) == 1 else "s", len(cards), n["covered"], n["partly"], n["not"])
    if bad:
        line += " %d named a card that is not in the bank and were counted as not covered." % bad
    if have:
        line += " %d came back with no verdict." % len(have)
    return line


PAST_HEAD = """=== PAST QUESTIONS ===
Questions this instructor has asked on past quizzes and exams of this course, copied from the learner's own pictures of them.
What they are for: they show what this instructor asks and how fine the questions are. They are not a source and they are not cards.
- For each question under THIS UNIT whose answer the unit's materials hold, the bank carries a card whose answer is that
  question's answer, written from the materials, with its Source quoted from the materials as for any other card.
- A question whose answer the materials do not hold gets no card. Nothing is supplied from general knowledge to carry it.
- No card copies a past question's wording or its choices, and no Source line quotes a past question.
- The unit's other cards are written at the same grain: where the questions ask the members of a set, the name for a function, or which
  of two near things does what, the cards on the rest of the lecture ask that too, and the deck's units keep those facts.
- A question of form [label] points at a picture. The picture is practised elsewhere; the bank carries only what the materials
  say of the structure named (what it does, what it belongs to, what lies beside it).
- A copied question can hold a copying error, and its marked answer is the taker's. The materials decide every fact.
Questions under OTHER UNITS are shown only for how the questions are put; no card of this unit is written for them.
"""


def past_line(i):
    return "- [%s] %s%s%s" % (i["form"], i["question"][:700], (" | choices: " + " / ".join(i["choices"])) if i.get("choices") else "",
                             (" | marked correct on the page: %s" % json.dumps(i["correct"], ensure_ascii=False)) if i.get("correct") else "")


def past_block(b, unit, hold=(), others=12):
    """What the lecture pass is shown of past questions: those judged to belong to `unit`, and a few of other units for how
    the instructor asks. A question pressed as read wrong is never shown; one not yet pressed is shown and counted as
    unchecked. `hold` names questions kept back ("<assessment>::<id>"), so a comparison afterwards can be read on questions
    the pass never saw. Returns {"text", "unit", "other", "unchecked", "held"}; text is "" when nothing belongs to the unit
    and nothing else is held."""
    d, mine, rest, unchecked, held = assess_dir(b), [], [], 0, 0
    hold = set(hold or ())
    for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        S = _read(os.path.join(d, name, "items.json"))
        if not S:
            continue
        al = _read(os.path.join(d, name, "align.json")) or {"rows": []}
        where = {r["item"]: r.get("unit") for r in al["rows"]}
        for i in S["items"]:
            if i.get("ok") is False:
                continue
            if "%s::%s" % (name, i["id"]) in hold:
                held += 1
                continue
            (mine if where.get(i["id"]) == unit else rest).append((name, i))
    rest = rest[:others]
    if not mine and not rest:
        return {"text": "", "unit": 0, "other": 0, "unchecked": 0, "held": held, "keys": []}
    unchecked = len([1 for _, i in mine + rest if i.get("ok") is None])
    text = PAST_HEAD + "\nTHIS UNIT (%s): %s\n%s\n\nOTHER UNITS:\n%s\n" % (
        unit, "%d question%s" % (len(mine), "" if len(mine) == 1 else "s") if mine else "no past question has been judged to belong to it",
        "\n".join(past_line(i) for _, i in mine), "\n".join(past_line(i) for _, i in rest) or "(none)")
    return {"text": text, "unit": len(mine), "other": len(rest), "unchecked": unchecked, "held": held,
            "keys": ["%s::%s" % (n, i["id"]) for n, i in mine + rest]}


def studied(b, unit):
    """Whether the set's log holds any line naming a card of this unit: an answer, a strike, a grade."""
    p = os.path.join(b.path, "session_log.jsonl")
    if not os.path.isfile(p):
        return False
    pat = re.compile(r'"%s-[A-Za-z]?\d+"' % re.escape(unit))
    with open(p, encoding="utf-8") as f:
        return any(pat.search(l) and '"type": "pass"' not in l for l in f)


def merge_bank(old_path, new_path):
    """Cards written again for a unit that has been studied are added, never put in place of the old ones: the log knows a
    card by its id, so a new question under an old id would carry the old card's history.
    The old file stands whole. A new card is added under the next free number unless it asks what an old card asks
    (the two questions alike at 0.8, or the same answer and alike at 0.6). The merged file is written over `new_path`.
    Returns (kept, added, same)."""
    import difflib
    old_txt = open(old_path, encoding="utf-8").read()
    new_txt = open(new_path, encoding="utf-8").read()
    old, new = runner.parse_bank(old_path)[0], runner.parse_bank(new_path)[0]
    if not old:
        return 0, len(new), 0
    n = lambda t: re.sub(r"[^a-z0-9 ]", "", (t or "").lower()).strip()
    def alike(c):
        for o in old:
            r = difflib.SequenceMatcher(None, n(c["q"]), n(o["q"])).ratio()
            if r >= 0.8 or (r >= 0.6 and n(c["a"]) and n(c["a"]) == n(o["a"])):
                return True
        return False
    heads = [(m.start(), m.group(1)) for m in runner.CARD_HEAD.finditer(new_txt)]
    blocks = {cid: new_txt[st:(heads[i + 1][0] if i + 1 < len(heads) else len(new_txt))] for i, (st, cid) in enumerate(heads)}
    prefix = re.match(r"[A-Z]+\d+-[A-Za-z]?", old[0]["id"]).group(0)
    nxt = 1 + max(int(re.search(r"(\d+)$", o["id"]).group(1)) for o in old)
    add, same, ids = [], 0, {}
    for c in new:
        if alike(c):
            same += 1
            continue
        ids[c["id"]] = "%s%02d" % (prefix, nxt); nxt += 1
        add.append(c["id"])
    out = old_txt.rstrip("\n") + "\n"
    for cid in add:
        blk = blocks[cid].rstrip("\n")
        blk = re.sub(r"^- After:.*\n?", "", blk, flags=re.M)        # an order among the new cards does not carry over
        out += "\n" + blk.replace("**%s**" % cid, "**%s**" % ids[cid], 1) + "\n"
    with open(new_path + ".part", "w", encoding="utf-8") as f:
        f.write(out)
    os.replace(new_path + ".part", new_path)
    return len(old), len(add), same


def proof(b):
    """Per unit: how many real questions were judged to belong to it and how many its cards carry. A unit with cards and no
    real question is unproven: nothing held has been set against it."""
    per, total = {}, {v: 0 for v in VERDICTS}
    d = assess_dir(b)
    for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        al = _read(os.path.join(d, name, "align.json"))
        S = _read(os.path.join(d, name, "items.json"))
        if not al or not S:
            continue
        okid = {i["id"] for i in S["items"] if i.get("ok") is True}
        for r in al["rows"]:
            if r["item"] not in okid:
                continue
            total[r["verdict"]] += 1
            if r.get("unit"):
                e = per.setdefault(r["unit"], {v: 0 for v in VERDICTS})
                e[r["verdict"]] += 1
    units = []
    for u in (b.units() if b.manifest.get("units") else []):
        p = b.find(u, "bank")
        n = len(runner.parse_bank(p)[0]) if p else 0
        e = per.get(u)
        units.append({"unit": u, "cards": n, "questions": sum(e.values()) if e else 0, "result": e, "unproven": bool(n and not e)})
    return {"units": units, "total": total, "questions": sum(total.values())}


# ---------------------------------------------------------------- labeling

KEY_SYS = """You read the labels off an anatomy picture that has been labeled. Reply with JSON only:
{"asks": "what the item asks, in a few words", "answers": [{"mark": "the pin's number, or \\"pin\\" for an unnumbered pin",
 "where": "for an unnumbered pin, its place on the picture using only these words: the pin at top bottom left right center upper lower middle far most edge corner of picture; never a word of anatomy; else null",
 "name": "the structure's name as labeled", "also": ["an abbreviation or second name printed with it"],
 "status": "read" or "inferred"}]}
"status" is "inferred" where the picture itself says the label is inferred, and "read" otherwise. Copy the labels; add none."""


def label_dir(b):
    return _dir(b, "labeling")


def label_stem(filename):
    """("Q6 brainstem", "blank" | "key") from a file's name, or (stem, None)."""
    s = os.path.splitext(clean(filename))[0]
    m = re.match(r"(.*?)[\s_-]*\b(blank|unlabeled|unlabelled|labeled|labelled|key|answers?)\b\s*$", s, re.I)
    if not m:
        return s, None
    return m.group(1).strip(" -_") or s, ("blank" if m.group(2).lower() in ("blank", "unlabeled", "unlabelled") else "key")


def take_label(b, filename, data):
    fn = clean(filename)
    if not fn.lower().endswith(IMG):
        return "A labeling picture is a .png or .jpg."
    stem, side = label_stem(fn)
    if not side:
        return "Name the picture so it ends in \"blank\" or \"labeled\", such as \"Brainstem blank.png\" and \"Brainstem labeled.png\"."
    os.makedirs(label_dir(b), exist_ok=True)
    p = os.path.join(label_dir(b), fn)
    with open(p + ".part", "wb") as f:
        f.write(data)
    os.replace(p + ".part", p)
    return "Filed as the %s picture of \"%s\"." % ("unnamed" if side == "blank" else "named", stem)


def label_items(b):
    d, by = label_dir(b), {}
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if f.startswith(".") or not f.lower().endswith(IMG):
            continue
        stem, side = label_stem(f)
        if side:
            by.setdefault(stem, {})[side] = f
    last = {}
    if os.path.isfile(b.log):
        for l in open(b.log, encoding="utf-8"):
            if '"type": "label"' in l:
                try:
                    e = json.loads(l)
                except ValueError:
                    continue
                last.setdefault(e.get("item"), []).append(e)
    out = []
    for stem in sorted(by, key=lambda s: [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", s)]):
        key = _read(os.path.join(d, stem + ".key.json"))
        tries = last.get(stem, [])
        rounds = {}
        for e in tries:
            rounds.setdefault(e.get("round"), []).append(e)
        rl = [all(x["verdict"] == "correct" for x in v) for k, v in rounds.items()]
        out.append({"item": stem, "blank": by[stem].get("blank"), "named": by[stem].get("key"),
                    "key": key, "ready": bool(by[stem].get("blank") and key and key.get("ok") is True),
                    "tries": len(rl), "right": len([x for x in rl if x]), "last_right": rl[-1] if rl else None})
    return out


def read_key(b, stem, model):
    it = next((i for i in label_items(b) if i["item"] == stem), None)
    if not it or not it["named"]:
        return "No named picture is here for \"%s\"." % stem
    reply = see(model, [os.path.join(label_dir(b), it["named"])], KEY_SYS)
    if reply is None:
        return "This model cannot open a picture. Type the names in by hand."
    d = json_in(reply)
    if not isinstance(d, dict) or not d.get("answers"):
        return "The named picture was read and no label came back."
    ans = [{"mark": str(a.get("mark") or "pin")[:12], "name": str(a.get("name") or "").strip()[:120], "where": place_only(str(a.get("where") or "")[:80]),
            "also": [str(x)[:60] for x in (a.get("also") or []) if str(x).strip()][:4],
            "status": "inferred" if a.get("status") == "inferred" else "read"} for a in d["answers"] if isinstance(a, dict) and str(a.get("name") or "").strip()]
    if not ans:
        return "The named picture was read and no label came back."
    ans = unique_marks(ans)
    _write(os.path.join(label_dir(b), stem + ".key.json"), {"asks": str(d.get("asks") or "")[:200], "answers": ans, "ok": None,
                                                           "by": getattr(model, "label", "?"), "read": dt.date.today().isoformat()})
    return None


PLACE = set("the pin at on in near top bottom left right center centre upper lower middle far most edge corner side of picture and to just".split())


def place_only(where):
    """A pin's place as words of position alone, or nothing. The first keys read came back with "on the cerebellum" and
    "frontal pole of the brain" as the place, which is the answer handed over with the question (11-18-26)."""
    ws = re.findall(r"[a-z]+", (where or "").lower())
    return where.strip() if ws and all(w in PLACE for w in ws) else ""


def unique_marks(ans):
    """Each answer its own mark: a picture with several unnumbered pins came back with every one marked "pin", and the
    typed names were then all read from one field."""
    seen = {}
    for a in ans:
        seen[a["mark"]] = seen.get(a["mark"], 0) + 1
    count = {}
    for a in ans:
        if seen[a["mark"]] > 1:
            count[a["mark"]] = count.get(a["mark"], 0) + 1
            a["mark"] = "%s %s" % (a["mark"], "abcdefgh"[min(count[a["mark"]] - 1, 7)])
    return ans


def set_key(b, stem, answers, ok=True, asks=None):
    """The key as the learner leaves it: each name as typed in the field, and the press that says it is right."""
    p = os.path.join(label_dir(b), stem + ".key.json")
    old = _read(p, {"answers": [], "asks": ""})
    ans = []
    for a in answers or []:
        nm = str(a.get("name") or "").strip()
        if nm:
            ans.append({"mark": str(a.get("mark") or "pin")[:12], "name": nm[:120], "where": place_only(str(a.get("where") or "")[:80]),
                        "also": [str(x).strip()[:60] for x in (a.get("also") or []) if str(x).strip()][:4],
                        "status": "inferred" if a.get("status") == "inferred" else "read"})
    if not ans:
        return "A key needs at least one name."
    ans = unique_marks(ans)
    _write(p, dict(old, answers=ans, ok=bool(ok), asks=(asks if asks is not None else old.get("asks", ""))[:200], set=dt.date.today().isoformat()))
    return None


def grade_label(answer, key):
    """A typed name against the key, by code: the same words, or a recognizable misspelling of them (the Kit of 10-14-26:
    "a recognizable misspelling is correct"). Returns (verdict, how)."""
    a = norm(answer)
    if not a:
        return "no_answer", ""
    forms = [norm(key["name"])] + [norm(x) for x in key.get("also", [])]
    forms += [norm(x) for x in re.findall(r"\(([^)]+)\)", key["name"])]
    forms = [f for f in forms if f]
    if a in forms:
        return "correct", "exact"
    # A misspelling is judged word by word: the same number of words, each the key's word or within two letters of it.
    # Whole-name likeness took "lateral geniculate nucleus" for "medial geniculate nucleus", and "epithalamus" is one
    # prefix from "thalamus"; neither is a spelling of the other (found in the build's own probe, 11-18-26).
    def near(x, y):
        return x == y or (min(len(x), len(y)) >= 5 and abs(len(x) - len(y)) <= 2 and difflib.SequenceMatcher(None, x, y).ratio() >= 0.84)
    for f in forms:
        aw, fw = a.split(), f.split()
        if len(aw) == len(fw) and len(f) >= 6 and all(near(x, y) for x, y in zip(aw, fw)):
            return "correct", "spelling"
    return "wrong", ""


def answer_label(b, stem, answers):
    it = next((i for i in label_items(b) if i["item"] == stem), None)
    if not it or not it["ready"]:
        return None, "This picture has no key you have pressed as right."
    rnd = "%s-%d" % (stem, time.time_ns())
    out = []
    for k in it["key"]["answers"]:
        typed = str((answers or {}).get(k["mark"]) or "")
        v, how = grade_label(typed, k)
        out.append({"mark": k["mark"], "where": k.get("where", ""), "typed": typed, "verdict": v, "how": how, "name": k["name"], "also": k.get("also", []), "status": k["status"]})
        _log(b, {"type": "label", "item": stem, "round": rnd, "mark": k["mark"], "answer": typed[:200], "verdict": v, "how": how, "key_status": k["status"]})
    return {"item": stem, "named": it["named"], "marks": out, "right": all(o["verdict"] == "correct" for o in out)}, None


def next_label(b):
    """The picture to show next: one never tried, else one last missed, else the one tried least."""
    items = [i for i in label_items(b) if i["ready"]]
    if not items:
        return None
    return sorted(items, key=lambda i: (i["tries"] > 0, i["last_right"] is True, i["tries"]))[0]


# ---------------------------------------------------------------- essays

PROMPT_SYS = """You write essay prompts for a course's final exam, from the course's own material listed below. Reply with JSON only:
[{"text": "the prompt", "units": ["L9", "L10"]}]
Each prompt asks for an explanation, a comparison or an application that the listed material can answer. Each names only
units from the list. No prompt asks for anything the material does not hold. Write the prompts only: no answers, no outlines."""

MARK_SYS = """You mark a learner's essay answer against the course's own sources. You do not write, rewrite, improve or outline the
essay, and you give no model answer. Reply with JSON only:
{"points": [{"point": "one thing the sources say that the prompt calls for, in a short line",
             "quote": "the source's own words for it, copied exactly, 6 to 30 words", "unit": "L9",
             "status": "stated" | "partly" | "missing" | "contradicted",
             "answer": "the learner's own words where they state it, copied exactly, or null"}],
 "unsupported": [{"claim": "something the learner wrote that the sources given do not hold", "note": "one short line"}]}
A point is listed only if the SOURCE LINES below hold it; its quote is copied from them character for character.
"stated": the answer says it. "partly": the answer says part of it. "missing": the answer does not say it.
"contradicted": the answer says the opposite. List every point the prompt calls for that the sources hold, eight at most."""


def essays_path(b):
    return _dir(b, "essays.json")


def essays(b):
    d = _read(essays_path(b), {"prompts": [], "attempts": []})
    for p in d["prompts"]:
        mine = [a for a in d["attempts"] if a["prompt"] == p["id"]]
        p["attempts"] = len(mine)
        p["last"] = mine[-1]["counts"] if mine else None
    return d


def add_prompt(b, text, units, source="the instructor"):
    text = (text or "").strip()
    if len(text) < 12:
        return None, "A prompt needs its words."
    d = _read(essays_path(b), {"prompts": [], "attempts": []})
    have = set(b.units() if b.manifest.get("units") else [])
    us = [u for u in (units or []) if u in have]
    pid = "e%d" % (1 + max([int(p["id"][1:]) for p in d["prompts"]] or [0]))
    d["prompts"].append({"id": pid, "text": text[:2000], "units": us, "source": source, "added": dt.date.today().isoformat()})
    _write(essays_path(b), d)
    return pid, None


def drop_prompt(b, pid):
    d = _read(essays_path(b), {"prompts": [], "attempts": []})
    d["prompts"] = [p for p in d["prompts"] if p["id"] != pid]
    _write(essays_path(b), d)


def write_prompts(b, model, n=4):
    heads = []
    for u in (b.units() if b.manifest.get("units") else []):
        if re.match(r"R\d+$", u):
            continue
        pages = b.slide_pages(u)
        if pages:
            heads.append("%s: %s" % (u, "; ".join(x for x in (runner.first_line(t) for t in list(pages.values())[:60]) if x)[:1800]))
    if not heads:
        return "No lecture here has readable slides to write a prompt from."
    rows = json_in(ask(model, PROMPT_SYS, "Write %d prompts, spread over the material below.\n\nTHE MATERIAL, each lecture's slide headings\n%s"
                       % (n, "\n".join(heads))))
    if not isinstance(rows, list):
        return "No prompt came back."
    k = 0
    for r in rows[:n]:
        if isinstance(r, dict) and add_prompt(b, r.get("text"), r.get("units"), source="the tutor, not the instructor")[0]:
            k += 1
    return "%d prompt%s written by the tutor from the slide headings. None is the instructor's." % (k, "" if k == 1 else "s")


def mark_essay(b, pid, answer, model):
    d = _read(essays_path(b), {"prompts": [], "attempts": []})
    p = next((x for x in d["prompts"] if x["id"] == pid), None)
    if not p:
        return None, "No such prompt."
    answer = (answer or "").strip()
    if len(answer.split()) < 20:
        return None, "Write the answer first. Twenty words is the least that can be marked."
    units = p["units"] or [u for u in (b.units() if b.manifest.get("units") else [])]
    src = []
    for u in units:
        lines = b.source_lines(u, p["text"] + " " + answer, budget=2600 if len(units) <= 3 else 1200) if not re.match(r"R\d+$", u) else ""
        if lines:
            src.append("UNIT %s\n%s" % (u, lines))
    if not src:
        return None, "Nothing in this set's lectures carries the prompt's words, so there is nothing to mark against. Add the lecture's slides or transcript."
    r = json_in(ask(model, MARK_SYS, "THE PROMPT\n%s\n\nSOURCE LINES\n%s\n\nTHE LEARNER'S ANSWER\n%s" % (p["text"], "\n\n".join(src)[:60000], answer[:20000])))
    if not isinstance(r, dict) or not isinstance(r.get("points"), list):
        return None, "The mark came back unreadable. Nothing was kept; press Mark it again."
    flat_src = {u: re.sub(r"[^a-z0-9]+", " ", s.lower()) for u, s in ((x.split("\n", 1)[0][5:], x) for x in src)}
    flat_ans = re.sub(r"[^a-z0-9]+", " ", answer.lower())
    pts, cut = [], 0
    for x in r["points"][:8]:
        if not isinstance(x, dict) or x.get("status") not in ("stated", "partly", "missing", "contradicted"):
            continue
        q = re.sub(r"[^a-z0-9]+", " ", str(x.get("quote") or "").lower()).strip()
        unit = next((u for u, t in flat_src.items() if q and q in t), None)
        if not unit:          # the quoted line is not in the sources handed over: the point is not shown as a source's
            cut += 1
            continue
        mine = str(x.get("answer") or "").strip()
        if mine and re.sub(r"[^a-z0-9]+", " ", mine.lower()).strip() not in flat_ans:
            mine = ""           # words given as the learner's that the learner did not write
        pts.append({"point": str(x.get("point") or "")[:240], "quote": str(x["quote"])[:400], "unit": unit, "status": x["status"], "answer": mine[:400]})
    counts = {s: len([x for x in pts if x["status"] == s]) for s in ("stated", "partly", "missing", "contradicted")}
    un = [{"claim": str(u.get("claim") or "")[:300], "note": str(u.get("note") or "")[:200]} for u in (r.get("unsupported") or [])[:6] if isinstance(u, dict) and u.get("claim")]
    att = {"prompt": pid, "t": runner.now_iso(), "words": len(answer.split()), "answer": answer, "points": pts, "unsupported": un,
           "counts": counts, "cut": cut, "by": getattr(model, "label", "?"), "units": units}
    d["attempts"].append(att)
    _write(essays_path(b), d)
    _log(b, {"type": "essay", "prompt": pid, "words": att["words"], "counts": counts, "cut": cut})
    return att, None
