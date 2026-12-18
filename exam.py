#!/usr/bin/env python3
"""exam.py: practice in the forms an exam takes, for any subject (12-15-26). Standard library only.

  how it asks       the manifest's `- asks:` line: recall, choose, case, compare, work. With no line the material decides. It is
                    put in front of the pass that writes cards.
  worked problems   materials/problems.json    a model writes a problem with its numbers left open and the sum that answers it;
                    code draws the numbers, does the sum and marks the answer. Only where the material holds a calculation.
  mock exam         materials/mock.json        real past questions, half of them held back from the pass that writes cards, sat
                    whole and marked at the end.

No subject is named here, in the code or in what a model is told. What decides is the set's own material.
"""
import ast, datetime as dt, json, math, os, random, re, statistics

import runner, course

ASKS = ("recall", "choose", "case", "compare", "work")
ASK_TELL = {
    "recall": "recall: what a thing is, what it does, its parts, its order",
    "choose": "choose: which of several named things applies to a situation (a procedure, a category, a rule, a structure, a term)",
    "case": "case: a short situation, and the judgment a line of the material settles",
    "compare": "compare: what sets two near things apart",
    "work": "work: a calculation or a derivation, its rule stated or its result read",
}


def rows_in(reply):
    """The entries of a reply asked for as a list, however they came: a list, one entry alone, or one to a line. None where none came."""
    v = course.json_in(reply)
    if isinstance(v, list):
        return v
    got = []
    for m in re.finditer(r"\{[^{}]*\}", reply or ""):
        try:
            got.append(json.loads(m.group(0)))
        except ValueError:
            pass
    return got or ([v] if isinstance(v, dict) else None)


# ---------------------------------------------------------------- how the exam asks

def asks(b):
    return [a for a in re.split(r"[,\s]+", (b.manifest.get("asks") or "").lower()) if a in ASKS]


def set_asks(b, kinds):
    ks = [a for a in ASKS if a in (kinds or [])]
    b.set_manifest("asks", ", ".join(ks) or "the material decides")
    return None


def asks_block(b):
    """What the pass is told of the forms to write in. The last rule holds whatever the subject: a card asks for nothing the
    material does not settle."""
    ks = asks(b)
    said = ("The learner says this exam asks in these forms:\n" + "\n".join("- " + ASK_TELL[k] for k in ks)) if ks else (
        "What forms the exam takes has not been said. Where past questions are given, follow theirs; otherwise write the forms this material supports, among:\n" +
        "\n".join("- " + ASK_TELL[k] for k in ASKS))
    wants = set(ks or ASKS)
    L = ["=== HOW THE EXAM ASKS ===", said, "",
         "Recall cards are written as always. Beside them, and only where the material supports it:"]
    if wants & {"choose", "case"}:
        L += ["- Where the material sets out two or more named things and what decides between them, the bank carries, for each of them, "
              "one or two cards of format `scenario`. The Q is a made-up situation of one to three plain sentences that holds the deciding "
              "facts, then the question (which one applies, or what follows). It never uses the thing's name, and it shows the deciding fact happening and does not say it in the material's words: where the line reads `when the effect is needed within minutes`, the situation is someone collapsing in front of you. A learner who knows only the line's wording should not be able to match it. "
              "The A is the name, or the judgment, and nothing more. The Source quotes the line that settles it. Several cards may share one answer.",
              "- The situation's details are invented and ordinary; every fact that decides the answer is one a quoted line makes decisive. "
              "If the material does not say what decides between two things, no such card is written for them."]
    if "compare" in wants:
        L += ["- Where two things are easily taken for each other, one card of format `contrast` asks what sets them apart, its A one line for each."]
    if "work" in wants:
        L += ["- Where the material holds a rule for a calculation, a card asks for the rule, and one asks what a reported result says when it is "
              "read back. Sums to be done with numbers are practised elsewhere; a card poses none."]
    if ks and not wants & {"choose", "case"}:
        L += ["- This exam was not said to ask by situation. No `scenario` card is written."]
    L += ["Where the material is all description, the cards are recall, and that is right for it.", "=== END HOW THE EXAM ASKS ===", ""]
    return "\n".join(L)


# ---------------------------------------------------------------- worked problems

FUNCS = {"sqrt": math.sqrt, "abs": abs, "exp": math.exp, "ln": math.log, "log10": math.log10, "sin": math.sin, "cos": math.cos, "tan": math.tan,
         "min": min, "max": max, "sum": sum, "n": len, "mean": statistics.fmean, "median": statistics.median,
         "ss": lambda x: sum((v - statistics.fmean(x)) ** 2 for v in x), "var": lambda x: statistics.variance(x), "pvar": lambda x: statistics.pvariance(x),
         "sd": lambda x: statistics.stdev(x), "psd": lambda x: statistics.pstdev(x), "sumsq": lambda x: sum(v * v for v in x),
         "sumprod": lambda x, y: sum(p * q for p, q in zip(x, y))}
OPS = {ast.Add: lambda a, c: a + c, ast.Sub: lambda a, c: a - c, ast.Mult: lambda a, c: a * c, ast.Div: lambda a, c: a / c}


def work_out(expr, given):
    """A sum done by walking its tree. Numbers, the given names, + - * / **, and the functions above; anything else is refused,
    so no text a model writes is ever run as a program."""
    def go(n):
        if isinstance(n, ast.Expression):
            return go(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            return n.value
        if isinstance(n, ast.Name) and n.id in given:
            return given[n.id]
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            return -go(n.operand) if isinstance(n.op, ast.USub) else go(n.operand)
        if isinstance(n, ast.BinOp) and type(n.op) in OPS:
            return OPS[type(n.op)](go(n.left), go(n.right))
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Pow):
            a, p = go(n.left), go(n.right)
            if abs(p) > 400 or abs(p) * abs(math.log10(abs(a)) if a else 0) > 15:
                raise ValueError("a power too large")
            return a ** p
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in FUNCS and not n.keywords:
            return FUNCS[n.func.id](*[go(a) for a in n.args])
        raise ValueError("not a sum this reads: %s" % type(n).__name__)
    v = go(ast.parse(expr.replace("^", "**"), mode="eval"))
    if isinstance(v, (list, complex)) or not math.isfinite(v) or abs(v) > 1e12:
        raise ValueError("no plain number comes of it")
    return float(v)


def draw(given, rng):
    out = {}
    for k, g in given.items():
        if "choice" in g:
            out[k] = rng.choice(g["choice"]); continue
        lo, hi, step = float(g["min"]), float(g["max"]), float(g.get("step") or 1)
        one = lambda: round(lo + step * rng.randint(0, max(0, int(round((hi - lo) / step)))), 6)
        tidy = lambda v: int(v) if v == int(v) else v
        out[k] = [tidy(one()) for _ in range(int(g["list"]))] if g.get("list") else tidy(one())
    return out


def pose_text(q, vals):
    show = lambda v: ", ".join(map(str, v)) if isinstance(v, list) else str(v)
    return re.sub(r"\{(\w+)\}", lambda m: show(vals[m.group(1)]), q)


NUM = re.compile(r"[-+]?(?:\d[\d,]*\.?\d*|\.\d+)(?:\s*/\s*(?:\d+\.?\d*|\.\d+))?")


def number(text):
    """The one number a person wrote: 1,200 · -.5 · 3/4 · 12% (as 12) · x = 4. None where there is none, or more than one."""
    t = (text or "").replace("−", "-").replace("–", "-").strip()
    if "=" in t:
        t = t.rsplit("=", 1)[1]
    t = re.sub(r"[-+]\s+(?=[\d.])", lambda m: m.group(0).strip(), t)
    hits = NUM.findall(t)
    if len(hits) != 1:
        return None
    a = hits[0].replace(",", "").replace(" ", "")
    try:
        if "/" in a:
            p, q = a.split("/")
            return float(p) / float(q)
        return float(a)
    except (ValueError, ZeroDivisionError):
        return None


def near(x, right, places):
    """Right to the places asked for: rounded either way, and one step of rounding along the way forgiven."""
    if x is None:
        return False
    if places > 0:
        return abs(x - right) <= 1.05 * 10 ** -places + 1e-9
    return abs(x - right) <= (1e-6 if abs(right - round(right)) < 1e-9 else 0.5 + 1e-9)      # a count is that count


TERM = r"(?:[\w.%\u0370-\u03ff\u2080-\u2089]{1,24}|\([^()]{1,60}\))"
JOINED = re.compile("(" + TERM + r")(\s*[\u00d7\u00f7*^]\s*|\s*\+\s*|\s+[-\u2212\u2013]\s+|\s+/\s+)(?=(" + TERM + "))")


def sum_line(l):
    """Whether a line states a calculation: an equals sign with, on one side of it, two things joined by an operation. `df = n - 1`,
    `dose = rate x weight` and `x = \u221an` do. A list of parts (`CNS = brain + spinal cord`), a range (`1.13 (0.77 - 1.64)`),
    a hyphen, an arrow and `and/or` do not (the lines that were mistaken for sums on 12-15-26)."""
    if len(l.split()) > 40 or not re.search(r"(?<![<>=!])=(?![=>])|\u2248", l):
        return False
    number = lambda x: re.fullmatch(r"[\d.,%]+", x)
    symbol = lambda x: len(x) <= 3 or number(x) or x.startswith("(") or re.search(r"\d$", x)
    for side in re.split(r"=|\u2248", l, maxsplit=1):
        if re.search(r"\u221a|\u2211|\u03a3", side):
            return True
        for m in JOINED.finditer(side):
            a, op, c = m.group(1), m.group(2).strip(), m.group(3)
            if op in "\u00d7\u00f7*^" and not (op == "*" and "**" in l):
                return True
            if op in "+/" and (symbol(a) or symbol(c)) or op == "/" and len(l.split()) <= 12:
                return True
            if op in "-\u2212\u2013" and (symbol(a) or symbol(c)) and not (number(a) and number(c)):
                return True
    return False


def unit_text(b, u):
    if re.match(r"R\d+$", u):
        rp = b.reading_of(u)
        return b.text_of(rp) if rp else ""
    t = b.find(u, "transcript")
    return "\n".join("[slide %d]\n%s" % (n, x.strip()) for n, x in sorted(b.slide_pages(u).items())) + ("\n" + (runner.read_text(t) or "") if t else "")


def calculates(b, u):
    """Whether a unit's material holds a calculation: two lines or more where an equals sign stands with an operation."""
    return sum(1 for l in unit_text(b, u).splitlines() if sum_line(l)) >= 2


def units_of(b):
    return b.units() if b.manifest.get("units") else []


def problems_path(b):
    return course._dir(b, "problems.json")


def _problems(b):
    return course._read(problems_path(b), {"templates": [], "tries": [], "none": {}})


PROB_SYS = """You write calculation problems for a learner, from the study material given. Each problem is a template: its numbers are left
open, and a program fills them, does the sum and marks the answer. Write one for each kind of calculation the material itself teaches,
at most ten; where it teaches none, reply with [].
Reply with JSON only, a list:
{"title": "what it practises, in a few words",
 "q": "the problem in plain words, two to four sentences, with each open number as {name}. A list of scores is one {name}.",
 "given": {"name": {"min": 4, "max": 30, "step": 1}, "scores": {"list": 6, "min": 1, "max": 9, "step": 1}},
 "answers": [{"ask": "what is asked for, with its unit", "sum": "the sum over the names", "places": 2}],
 "steps": ["each step of the working in words and symbols, the names as {name}"],
 "quote": "the line of the material the rule stands on, copied character for character, one unbroken run", "unit": "the unit it is from"}
The sum uses + - * / ** ( ) and only these functions: sqrt abs exp ln log10 sin cos tan min max sum(list) n(list) mean(list) median(list)
ss(list, the squared deviations summed) sumsq(list) var(list, over n-1) pvar(list, over n) sd(list) psd(list) sumprod(list, list).
Rules: the ranges give sensible numbers for what the problem describes, whatever is drawn, and never a division by zero or a root of a
negative. The wording stays true for every draw: no "greater", "significant" or "rejects" that a draw could make false. At most three answers
a problem. "places" is the decimals asked for, 0 for a count. Only rules the material states; the setting is invented and ordinary."""

SOLVE_SYS = """You solve calculation problems. Each comes with the line of study material whose rule it uses. Work each out with care and reply with
JSON only: [{"id": "p1", "answers": [numbers, in the order asked, to the decimals asked]}]"""


def squash(s):
    return re.sub(r"\s+", "", re.sub(r"[−–—]", "-", s or ""))


def holds(text, quote):
    """Whether a text holds a quoted line, its symbols included: spaces and the kinds of minus aside, the same characters."""
    q = squash(quote)
    return len(q) >= 4 and q in squash(text)


def check_template(t, texts):
    """Why a template is not kept, or None."""
    if not isinstance(t, dict) or not isinstance(t.get("given"), dict) or not t["given"] or not isinstance(t.get("answers"), list) or not t["answers"]:
        return "it is not a problem in the shape asked"
    open_ = set(re.findall(r"\{(\w+)\}", str(t.get("q") or "")))
    if open_ != set(t["given"]):
        return "its open numbers and its ranges do not match"
    u = t.get("unit") if t.get("unit") in texts else next((k for k, x in texts.items() if holds(x, t.get("quote"))), None)
    if not u or not holds(texts[u], t.get("quote")):
        return "its quoted line is not in the material"
    t["unit"] = u
    rng = random.Random(7)
    try:
        seen = set()
        for _ in range(60):
            v = draw(t["given"], rng)
            seen.add(json.dumps(v))
            for a in t["answers"][:3]:
                work_out(str(a["sum"]), v); int(a.get("places") or 0)
        if len(seen) < 5:
            return "its ranges give almost no variety"
        if any(set(re.findall(r"\{(\w+)\}", s)) - set(t["given"]) for s in map(str, t.get("steps") or [])):
            return "its working names a number it does not give"
    except Exception as ex:
        return "its sum does not work for every draw (%s)" % str(ex)[:80]
    return None


def write_problems(b, unit, model, note=None):
    """Templates for one unit, each kept only if its line is in the material, its sum works for sixty draws, and a second
    reading, shown the problem and not the sum, comes to the same numbers."""
    text = unit_text(b, unit)
    P = _problems(b)
    if not calculates(b, unit):
        P["none"][unit] = dt.date.today().isoformat(); course._write(problems_path(b), P)
        return "%s holds no calculation, so there is no problem to write from it." % unit
    have = [t["title"] for t in P["templates"] if t["unit"] == unit]
    rows = course.json_in(course.ask(model, PROB_SYS, "UNIT %s\n\n%sTHE MATERIAL\n%s" % (
        unit, ("ALREADY WRITTEN, write none of these again: " + "; ".join(have) + "\n\n") if have else "", text[:160000])))
    if not isinstance(rows, list):
        return "No problem came back in a shape the app can read. Press it again."
    kept, why = [], []
    for t in rows[:10]:
        w = check_template(t, {unit: text})
        if w:
            why.append("%s: %s" % (str((t or {}).get("title") if isinstance(t, dict) else "one")[:60], w)); continue
        kept.append(t)
    if kept:
        if note:
            note("Checking %d problems by having them solved without the sums." % len(kept))
        rng, sheet, right = random.Random(), [], {}
        for i, t in enumerate(kept, 1):
            v = draw(t["given"], rng)
            right["p%d" % i] = [work_out(str(a["sum"]), v) for a in t["answers"][:3]]
            sheet.append("p%d\n%s\nAsked, in order: %s\nThe material's line: %s" % (i, pose_text(t["q"], v), "; ".join("%s (to %d decimals)" % (a["ask"], int(a.get("places") or 0)) for a in t["answers"][:3]), t["quote"]))
        got = course.json_in(course.ask(model, SOLVE_SYS, "\n\n".join(sheet)))
        got = {r.get("id"): r.get("answers") for r in got if isinstance(r, dict)} if isinstance(got, list) else {}
        ok = []
        for i, t in enumerate(kept, 1):
            g, r = got.get("p%d" % i), right["p%d" % i]
            agree = isinstance(g, list) and len(g) == len(r) and all(near(number(str(x)), y, int(a.get("places") or 0)) for x, y, a in zip(g, r, t["answers"]))
            if agree: ok.append(t)
            else: why.append("%s: solved apart, it came to other numbers" % str(t.get("title"))[:60])
        kept = ok
    n = max([int(t["id"][1:]) for t in P["templates"]] or [0])
    for t in kept:
        n += 1
        P["templates"].append({"id": "w%d" % n, "unit": t["unit"], "title": str(t.get("title") or "A problem")[:120], "q": t["q"], "given": t["given"],
                               "answers": [{"ask": str(a["ask"])[:160], "sum": str(a["sum"]), "places": max(0, min(6, int(a.get("places") or 0)))} for a in t["answers"][:3]],
                               "steps": [str(s)[:400] for s in (t.get("steps") or [])][:10], "quote": str(t["quote"])[:400], "made": dt.date.today().isoformat()})
    P["none"].pop(unit, None)
    course._write(problems_path(b), P)
    return "%d problem%s written for %s%s." % (len(kept), "" if len(kept) == 1 else "s", unit, ("; %d left out: %s" % (len(why), "; ".join(why))) if why else "")


def problems(b):
    P, out = _problems(b), []
    for t in P["templates"]:
        mine = [x for x in P["tries"] if x["id"] == t["id"]]
        out.append({"id": t["id"], "unit": t["unit"], "title": t["title"], "tries": len(mine), "right": sum(1 for x in mine if x["right"]), "last": mine[-1]["right"] if mine else None})
    us = [{"unit": u, "written": sum(1 for t in P["templates"] if t["unit"] == u)} for u in units_of(b) if calculates(b, u)]
    return {"items": out, "units": us}


def any_problem(b):
    return bool(_problems(b)["templates"]) or any(calculates(b, u) for u in units_of(b))


def pose_problem(b, pid=None):
    """A problem with fresh numbers: the one named, else the one missed last, then the one tried least. What is sent holds no answer."""
    L, P = problems(b)["items"], _problems(b)
    if not L:
        return None
    it = next((x for x in L if x["id"] == pid), None) or sorted(L, key=lambda x: (x["last"] is not False, x["tries"], random.random()))[0]
    t = next(x for x in P["templates"] if x["id"] == it["id"])
    seed = random.randrange(1, 10 ** 9)
    v = draw(t["given"], random.Random(seed))
    return {"id": t["id"], "unit": t["unit"], "title": t["title"], "seed": seed, "q": pose_text(t["q"], v), "asks": [{"ask": a["ask"], "places": a["places"]} for a in t["answers"]]}


def mark_problem(b, pid, seed, typed):
    P = _problems(b)
    t = next((x for x in P["templates"] if x["id"] == pid), None)
    if not t:
        return None, "No such problem."
    try:
        v = draw(t["given"], random.Random(int(seed)))
    except (TypeError, ValueError):
        return None, "That problem's numbers were lost. Take another."
    rows = []
    for i, a in enumerate(t["answers"]):
        right = work_out(a["sum"], v)
        said = str((typed or [])[i] if i < len(typed or []) else "").strip()
        x = number(said)
        rows.append({"ask": a["ask"], "said": said, "read": x is not None or not said, "right": near(x, right, a["places"]), "answer": ("%." + str(a["places"]) + "f") % right})
    if all(not r["said"] for r in rows):
        pass
    elif any(not r["read"] for r in rows):
        return None, "One answer could not be read as a single number: %s. Write the number alone; nothing was marked." % next(r["said"] for r in rows if not r["read"])
    ok = all(r["right"] for r in rows)
    P["tries"].append({"id": pid, "seed": int(seed), "right": ok, "t": runner.now_iso()})
    course._write(problems_path(b), P)
    course._log(b, {"type": "problem", "item": pid, "unit": t["unit"], "verdict": "correct" if ok else "wrong", "answer": [r["said"] for r in rows], "key": [r["answer"] for r in rows]})
    return {"rows": rows, "right": ok, "steps": [pose_text(s, v) for s in t["steps"]], "quote": t["quote"], "unit": t["unit"]}, None


def drop_problem(b, pid):
    P = _problems(b)
    P["templates"] = [t for t in P["templates"] if t["id"] != pid]
    course._write(problems_path(b), P)


# ---------------------------------------------------------------- the mock exam

MARKABLE = ("mc", "tf", "short", "fill", "match")


def mock_path(b):
    return course._dir(b, "mock.json")


def _mock(b):
    d = course._read(mock_path(b), {}) or {}
    return {"held": list(d.get("held") or []), "shown": list(d.get("shown") or []), "keys": dict(d.get("keys") or {}), "sittings": list(d.get("sittings") or []), "off": bool(d.get("off"))}


def questions(b):
    """Every past question of the set not pressed as read wrong, under its key `<quiz>::<id>`."""
    d, out = course.assess_dir(b), {}
    for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        for i in (course._read(os.path.join(d, name, "items.json")) or {}).get("items", []):
            if i.get("ok") is not False:
                out["%s::%s" % (name, i["id"])] = dict(i, quiz=name)
    return out


def seen_before(b, M):
    """Questions a card writer may have been shown before this kept a list: then none can be called unseen."""
    return not M["shown"] and any(e.get("type") == "pass" and (e.get("opened") or {}).get("past") for e in runner.analyze.load(b.log)[0]) if os.path.isfile(b.log) else False


def hold_back(b):
    """Before cards are written: of the questions no card writer has seen, every second one is set aside, quiz by quiz, so a
    mock exam can be sat on questions the cards were not written from. Under eight such questions nothing is held: half of
    them would measure nothing. Returns the held keys."""
    M, Q = _mock(b), questions(b)
    if M["off"]:
        return []
    if seen_before(b, M):
        M["shown"] = sorted(Q)      # which of them a writer saw was never written down, so all are counted as seen, for good
        course._write(mock_path(b), M)
    else:
        new = [k for k, i in Q.items() if i["form"] in MARKABLE and k not in M["held"] and k not in M["shown"]]
        if len(new) + len(M["held"]) >= 8:
            M["held"] += new[1::2]
            course._write(mock_path(b), M)
    return [k for k in M["held"] if k in Q]


def shown_to_pass(b, keys):
    M = _mock(b)
    if seen_before(b, M):
        keys = set(keys) | set(questions(b))
    M["shown"] = sorted(set(M["shown"]) | set(keys))
    course._write(mock_path(b), M)


def set_holding(b, on):
    """Holding turned off gives every held question to the next card writing; turned on again, only questions not yet shown can be held."""
    M = _mock(b)
    M["off"] = not on
    if not on:
        M["held"] = []
    course._write(mock_path(b), M)
    if on:
        hold_back(b)


KEY_SYS = """You find the answers to exam questions in the study material's own lines. For each question you are given lines that carry its
words. Reply with JSON only: one list, an entry per question:
[{"id": "the question's number", "answer": "the answer; for a question with choices, the choice exactly as printed; null where the lines do not settle it",
 "quote": "the line that settles it, copied character for character from the lines given", "unit": "the unit that line is under"}]
Never answer from your own knowledge: where the lines do not settle a question, its answer is null."""


def as_choice(answer, choices):
    """The choice an answer names, by its place: the printed words, the letter or number before them, or the letter alone. None where none or several fit."""
    f = lambda s: squash(re.sub(r"^\s*\(?[A-Za-z0-9]{1,2}[.)]\s+", "", str(s))).lower().rstrip(".")
    a = str(answer).strip()
    hit = [i for i, c in enumerate(choices) if f(c) == f(a)]
    if len(hit) == 1:
        return hit[0]
    m = re.match(r"^\(?([A-Za-z])[.)]?(?:\s|$)", a)
    if m and ord(m.group(1).lower()) - 97 < len(choices) and not hit:
        return ord(m.group(1).lower()) - 97
    return None


def key_of(i, M, k):
    """A question's key: what the page itself marked, else what the set's own lines settled. None where neither holds one."""
    for src, ans, more in (("the page it was copied from", i.get("correct"), {}), ("your own material", (M["keys"].get(k) or {}).get("answer"), M["keys"].get(k) or {})):
        if ans in (None, "", []):
            continue
        many = ans if isinstance(ans, list) else [ans]
        if i["form"] == "mc" or (i["form"] == "tf" and i.get("choices")):
            at = [as_choice(a, i["choices"]) for a in many]
            if not i["choices"] or None in at:
                continue
            return {"from": src, "at": sorted(set(at)), "text": "; ".join(i["choices"][x] for x in sorted(set(at))), "quote": more.get("quote"), "unit": more.get("unit")}
        if i["form"] == "tf":
            m = re.match(r"^\W*(t|f)(?:rue|alse)?\b", str(many[0]), re.I)
            if not m:
                continue
            return {"from": src, "at": [0 if m.group(1).lower() == "t" else 1], "text": "true" if m.group(1).lower() == "t" else "false", "quote": more.get("quote"), "unit": more.get("unit")}
        return {"from": src, "at": None, "text": "; ".join(map(str, many)), "quote": more.get("quote"), "unit": more.get("unit")}
    return None


def find_keys(b, model, note=None):
    """The questions whose page marks no answer are looked up in the set's own lines; an answer is kept only with a line that is there."""
    M, Q = _mock(b), questions(b)
    need = [(k, i) for k, i in Q.items() if i["form"] in MARKABLE and not key_of(i, M, k) and k not in M["keys"]]
    if not need:
        return "Every question here has an answer, or was looked for already."
    got, texts = 0, {u: unit_text(b, u) for u in units_of(b)}
    for s in range(0, len(need), 8):
        group = need[s:s + 8]
        if note:
            note("Looking for the answers to questions %d to %d of %d in your own material." % (s + 1, s + len(group), len(need)))
        blocks = []
        for n, (k, i) in enumerate(group, 1):
            words = i["question"] + " " + " ".join(i["choices"])
            lines = "\n".join("UNIT %s\n%s" % (u, l) for u, l in ((u, lines_for(b, u, texts[u], words)) for u in texts) if l)
            blocks.append("QUESTION %d\n%s%s\nLINES\n%s" % (n, i["question"], "\nCHOICES\n" + "\n".join(i["choices"]) if i["choices"] else "", lines[:9000] or "(none carries its words)"))
        rows = rows_in(course.ask(model, KEY_SYS, "\n\n".join(blocks)))
        for r in rows if isinstance(rows, list) else []:
            m = re.search(r"\d+", str(r.get("id"))) if isinstance(r, dict) else None
            if not m or not 1 <= int(m.group(0)) <= len(group):
                continue
            k, i = group[int(m.group(0)) - 1]
            u = next((u for u, t in texts.items() if holds(t, r.get("quote"))), None)
            M["keys"][k] = {"answer": r.get("answer") if u and r.get("answer") else None, "quote": str(r.get("quote") or "")[:400] if u else None, "unit": u, "by": getattr(model, "label", "?")}
            got += bool(key_of(i, M, k))
        course._write(mock_path(b), M)
    return "%d of %d answers found in your own material, each with the line it stands on. A question with no answer here is left out of the mock." % (got, len(need))


def lines_for(b, u, text, words, budget=1300):
    """A unit's lines that carry a question's words, the fullest first."""
    ws = runner.content_words(words) + re.findall(r"\b[A-Z][A-Z0-9]{1,6}\b", words)      # a short name in capitals says as much as a long word
    hits = []
    for n, l in enumerate(text.splitlines()):
        low = l.lower()
        k = sum(1 for w in ws if w.lower() in low)
        if k and len(l.split()) >= 3:
            hits.append((-k, n, re.sub(r"\s+", " ", l).strip()[:300]))
    out, used = [], 0
    for _, n, l in sorted(hits):
        if used + len(l) > budget:
            break
        out.append((n, l)); used += len(l)
    return "\n".join(l for _, l in sorted(out))


def ready(b):
    """What a mock can be made from: the questions with a key, the held ones apart."""
    M, Q = _mock(b), questions(b)
    old = seen_before(b, M)
    rows = {k: i for k, i in Q.items() if i["form"] in MARKABLE and key_of(i, M, k)}
    taken = {x["key"] for s in M["sittings"] for x in s["items"]}
    held = [k for k in rows if k in M["held"]]
    unseen = [k for k in rows if k not in M["shown"] and not old]
    return {"all": len(Q), "markable": sum(1 for i in Q.values() if i["form"] in MARKABLE), "keyed": len(rows), "held": held, "unseen": unseen, "rows": rows, "old": old, "off": M["off"],
            "unkeyed": sum(1 for k, i in Q.items() if i["form"] in MARKABLE and not key_of(i, M, k) and k not in M["keys"]), "taken": taken, "sittings": M["sittings"]}


def mock_view(b):
    r = ready(b)
    fresh = [k for k in (r["held"] or r["unseen"]) if k not in r["taken"]]
    S = [{k: s[k] for k in ("id", "t", "score", "of", "clean", "estimate")} for s in r["sittings"] if s.get("done")]
    now = next((s for s in reversed(r["sittings"]) if not s.get("done")), None)
    return {"questions": r["all"], "markable": r["markable"], "keyed": r["keyed"], "unkeyed": r["unkeyed"], "held": len(r["held"]), "fresh": len(fresh), "holding": not r["off"], "seen_before": r["old"],
            "sittings": S, "open": paper(b, now) if now else None}


def paper(b, s):
    """A sitting as it is put in front of the learner: no key, and no word of which quiz marked what."""
    Q = questions(b)
    return {"id": s["id"], "clean": s["clean"], "items": [{"n": n, "form": Q[x["key"]]["form"], "question": Q[x["key"]]["question"], "choices": Q[x["key"]]["choices"] if Q[x["key"]]["form"] in ("mc", "tf") else [],
            "bank": Q[x["key"]]["choices"] if Q[x["key"]]["form"] not in ("mc", "tf") else [], "many": x["many"]} for n, x in enumerate(s["items"]) if x["key"] in Q]}


def start_mock(b, n, clean=True):
    """A sitting drawn and kept, so a closed page loses nothing. Clean means questions no card writer was shown and no mock has posed."""
    M, r = _mock(b), ready(b)
    if any(not s.get("done") for s in M["sittings"]):
        return None, "A mock exam is already open. Hand it in, or put it away first."
    pool = [k for k in (r["held"] or r["unseen"]) if k not in r["taken"]] if clean else list(r["rows"])
    if not pool:
        return None, "No question is ready for that."
    random.shuffle(pool)
    s = {"id": "m%d" % (len(M["sittings"]) + 1), "t": runner.now_iso(), "clean": bool(clean), "items": []}
    for k in pool[:max(1, min(int(n or 20), 80))]:
        s["items"].append({"key": k, "many": len(key_of(r["rows"][k], M, k)["at"] or []) > 1})
    M["sittings"].append(s)
    course._write(mock_path(b), M)
    return paper(b, s), None


WRITTEN_SYS = """You mark short written answers to exam questions against their keys. Reply with JSON only: one list, an entry per question:
[{"n": 3, "mark": "right" | "part" | "wrong", "why": "one short line, only where it is not right"}]
right: the answer states what the question asks for and the key holds, in any words, a misspelling included. part: some of several things asked
for. wrong: anything else, a blank included. An answer whose symbols, sign or number differ from the key's in value is wrong."""


def hand_in(b, sid, answers, model, estimate=None):
    M, Q = _mock(b), questions(b)
    s = next((x for x in M["sittings"] if x["id"] == sid and not x.get("done")), None)
    if not s:
        return None, "That mock exam is not open."
    answers = answers if isinstance(answers, dict) else {}
    rows, ask = [], []
    for n, x in enumerate(s["items"]):
        i, k = Q.get(x["key"]), None
        if i:
            k = key_of(i, M, x["key"])
        if not k:
            continue
        said = answers.get(str(n))
        row = {"n": n, "key": x["key"], "question": i["question"], "quiz": i["quiz"], "right_answer": k["text"], "from": k["from"], "quote": k["quote"], "unit": k["unit"], "why": ""}
        if k["at"] is not None:
            ch = i["choices"] or ["true", "false"]
            at = sorted({int(a) for a in (said if isinstance(said, list) else [said]) if str(a).isdigit() and int(a) < len(ch)})
            row.update(said="; ".join(ch[a] for a in at), mark="right" if at == k["at"] else "wrong")
        else:
            t = str(said or "").strip()[:800]
            row.update(said=t, mark="wrong" if not t or runner.NO_ANSWER.match(t) else None)
            if row["mark"] is None:
                if runner.exact(t).lower() == runner.exact(k["text"]).lower():
                    row["mark"] = "right"
                else:
                    ask.append(row)
        rows.append(row)
    if ask:
        got = rows_in(course.ask(model, WRITTEN_SYS, "\n\n".join("n: %d\nQUESTION: %s\nKEY: %s\nANSWER: %s" % (r["n"], r["question"], r["right_answer"], r["said"]) for r in ask)))
        by = {r.get("n"): r for r in got if isinstance(r, dict)} if isinstance(got, list) else {}
        if any(by.get(r["n"], {}).get("mark") not in ("right", "part", "wrong") for r in ask):
            return None, "The written answers could not all be marked. Nothing was scored and your answers are still here; hand it in again."
        for r in ask:
            r["mark"], r["why"] = by[r["n"]]["mark"], str(by[r["n"]].get("why") or "")[:200]
    score = sum({"right": 1.0, "part": 0.5}.get(r["mark"], 0.0) for r in rows)
    s.update(done=runner.now_iso(), rows=rows, score=score, of=len(rows), estimate=estimate)
    course._write(mock_path(b), M)
    course._log(b, {"type": "mock", "id": sid, "score": score, "of": len(rows), "clean": s["clean"], "estimate": estimate})
    return s, None


def put_away(b, sid):
    M = _mock(b)
    M["sittings"] = [s for s in M["sittings"] if s["id"] != sid or s.get("done")]
    course._write(mock_path(b), M)


def strike(b, sid, key):
    """A question that was copied wrong: out of the score it was in, and out of every later use."""
    M = _mock(b)
    s = next((x for x in M["sittings"] if x["id"] == sid and x.get("done")), None)
    if not s or "::" not in key:
        return None, "No such sitting."
    quiz, iid = key.split("::", 1)
    s["rows"] = [r for r in s["rows"] if r["key"] != key]
    s["score"], s["of"] = sum({"right": 1.0, "part": 0.5}.get(r["mark"], 0.0) for r in s["rows"]), len(s["rows"])
    course._write(mock_path(b), M)
    course.confirm(b, quiz, iid, False)
    return s, None


def sitting(b, sid):
    return next((x for x in _mock(b)["sittings"] if x["id"] == sid and x.get("done")), None)
