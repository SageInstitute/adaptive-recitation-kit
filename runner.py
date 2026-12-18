#!/usr/bin/env python3
"""runner.py - a Kit session run by code around any chat model.

The model grades, corrects, teaches and converses. The runner does what the register asks of the model that code can
do: opens the materials and proves them, holds the gate and the stall, holds the bank and its keys, picks the next card,
keeps the lag and the boxes, writes the log as it happens, shows the slide, runs the analyzer at close. The model sees
no folder, no transcript and no tool: text in, text out.

    python3 runner.py BOX --model openai:http://host:port/v1 [--model-name NAME] [--key-env VAR] [--window 16384]
    python3 runner.py BOX --model claude-cli [--model-name haiku]
    python3 runner.py BOX --model stub                       a scripted tutor for exercising the runner itself
    options: --surface page|terminal  --port 8921  --unit L5  --mode study|learn|ponder  --today YYYY-MM-DD
             --no-rows   (by default every call to the model is kept in BOX/tutor_rows.jsonl: what it was given and
                          what it said, the data a tutor adapter is fitted from; the file holds keys)

BOX is a directive box (directive.py) or any folder holding materials/, overlay.json, brief.md, session_log.jsonl.

Python 3.8+, standard library only. The register is read from REGISTER.md beside this file.
"""
import argparse, datetime as dt, glob, html, json, os, random, re, shutil, subprocess, sys, tempfile, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import analyze  # noqa: E402
import intake  # noqa: E402
import settings  # noqa: E402

VERSION = "0.18"
MODES = ("study", "learn", "ponder")
STOP = set("about after again against because before being between could does doing during email every first found "
           "further having isn't other really right should since their there these thing think those three through "
           "under until using where which while would which what's that's there's relate related relation relationship "
           "means meaning difference different differ explain example examples something anything exactly".split())
QUESTION = re.compile(r"\?|^(how|what|why|when|where|which|who|is|are|does|do|can|could|would|should)\b", re.I)
VERDICTS = {"correct": "correct", "partly": "partial", "partial": "partial", "no": "wrong", "wrong": "wrong"}
ERRORS = ["no_answer", "intrusion", "misframe", "omission", "extra_unsupported", "wording", "format"]
SIGNALS = ["instruction", "reconcile", "source_request", "meaning_request", "example_request", "outside_definition",
           "integrate", "insight", "confusion", "locate", "parked", "pace_fast", "pace_slow", "waiver", "override",
           "override_request", "stall", "gate_hold", "mode"]
R7_KINDS = ("integrate", "reconcile", "example_request", "meaning_request", "outside_definition")
GRAINS = ("concept", "component", "process")
BRACKET = re.compile(r"\[(" + "|".join(SIGNALS) + r")\]")
CARD_HEAD = re.compile(r"^\*\*([A-Z]+\d+-[A-Za-z]?\d+)\*\*(.*)$", re.M)
CLAIM = re.compile(r"^claim\s+(learner|literature|model)\s*[·:]\s*([^:]+?):\s*(.+?)(?:\s*\(([^)]*)\))?\s*$", re.M | re.I)
TEXT = (".md", ".txt", ".json", ".jsonl", ".csv", ".tsv", ".srt", ".vtt")
# v0.4: the runner's own delimiters, cut from a reply that copies them; a study deck's unit header; no answer
MARKER_LINE = re.compile(r"^[ \t]*(?:OPEN CARD|END(?: CARD| SLIDE| SOURCE LINES| READING LINES)?|SLIDE \d+ TEXT|SOURCE LINES(?: FOR THE QUESTION)?|READING LINES)[ \t]*$\n?", re.M)
DECK_HEAD = re.compile(r"^[ \t]*\d+[ \t]*·[ \t]*Slides?[ \t]+(\d+)[ \t]*[—–-]", re.M)
# v0.15: a line in which the grader announces what comes next. The runner poses every card and probe; an announcement
# left in the conversation was read back by the grader as its own open promise, and the next card's answer was marked
# against the card before (the first sitting of the app, 11-11-26). No quoted line and no field line is ever matched.
ANNOUNCE = re.compile(r"^[ \t>*_-]*(?:(?:the |a )?probe|(?:the )?next (?:card|question)|card [A-Z]+\d+-[A-Za-z]?\d+(?: recall| probe)?)\b"
                      r"[^\":\n]{0,60}\b(?:follows?|to follow|next turn|comes? next|is next|later in (?:the |this )?session)\b[^\":\n]{0,30}$\n?"
                      r"|^[ \t>*_-]*(?:next )?card\s*<[^>\n]{0,30}>[ \t.*_]*$\n?", re.I | re.M)     # and a bare "Card <next>" (Sonnet, replay of 11-11-26)
# v0.15: a grade that says the answer does not address the probe, the card or the question, or is an answer to another one.
# A grade that merely has the word probe in it is not this: Haiku writes the probe out itself, and that is cut elsewhere.
OFF_CARD = re.compile(r"^\W*confusion\b|\b(?:does(?:n't| not)|did(?:n't| not)) match the open card\b|\balready scored on\b"
                      r"|\b(?:does(?:n't| not)|did(?:n't| not)|fails? to) (?:address|answer)\b[^.\n]{0,40}\b(?:probe|card|question)\b"
                      r"|\bnot (?:an? )?(?:answer|response|attempt) (?:to|at) (?:this|the|that) (?:probe|card|question)\b"
                      r"|\b(?:answers?|answered|addresses|restates) (?:to )?(?:the |a |an )?(?:previous|earlier|last|other|another|different) (?:probe|card|question)\b", re.I | re.M)
# v0.15: a message that
# disputes the grade or holds that the answer and the key say the same thing. Not an attempt. It goes to the model to think
# through against the source and answer in substance; the model then agrees or holds, and the learner may reply again.
DISPUTE = re.compile(r"\bi (?:argue|disagree|dispute|contend|maintain|would argue|don'?t agree|do not agree|think (?:that )?(?:this|that|my answer|it)(?:'s| is| was)? (?:not wrong|right|correct|the same(?: (?:point|thing|idea|claim|meaning)|\s*[.!]?\s*$)))"
                     r"|\b(?:it'?s|that'?s|this is|they'?re|they are|those are|these are|saying|say) (?:the )?same (?:underlying |basic |essential )?(?:point|thing|idea|claim|meaning)\b|\bsame underlying point\b|\b(?:my|that|the) answer (?:is|was) (?:right|correct|not wrong)\b"
                     r"|\b(?:isn'?t|is not|was not|wasn'?t) (?:wrong|a misframe|different|incorrect)\b|\bnot a misframe\b|\b(?:you|the grader|the key|the mark) (?:are|is|was|were) (?:wrong|mistaken|too strict)\b"
                     # 11-19-26: "I challenge the answer on the grounds of poor question construction" was graded as a wrong answer to the card
                     r"|\bi (?:challenge|object|protest|contest|reject)\b|\b(?:poor|bad|illogical|flawed|unfair|badly (?:built|made|written)|poorly (?:built|made|written|constructed)) (?:question|card)\b"
                     r"|\bquestion (?:construction|is (?:wrong|illogical|flawed|unfair|badly|poorly))\b|\b(?:the|this) (?:question|card) (?:is|was) (?:wrong|illogical|flawed|unfair|bad|poorly|badly)\b", re.I)
NO_ANSWER = re.compile(r"^\W*(?:unk|unknown|idk|i (?:do not|don'?t) know|no idea)?\W*$", re.I)
# v0.11: selection by weight, readings, the wording mark, the practice set
# v0.12: a missed card is asked again at once until the answer is right, then later
YESNO = re.compile(r"^\W*(yes|no|true|false|yep|nope|yeah|nah)\W*$", re.I)
ANCHOR = re.compile(r"^\u258c\s*Slide\s+(\d+)\b")
STAMP = re.compile(r"^\[(\d{1,3}):(\d{2})(?::(\d{2}))?\]")
RECORDING = re.compile(r"^#{1,3}\s*Recording\s+(\S+)(?:\s*\(([^)]*)\))?")
FLAG = re.compile(r"\b(on (?:the|your|this) (?:exam|quiz|test|midterm|final)|will be (?:on|tested|asked)|be tested on|need to know|know this|"
                  r"make sure you (?:know|understand)|this is important|remember this|i(?:'| wi)ll ask)\b", re.I)
NOT_ASKED = re.compile(r"\b(not (?:be )?on (?:the |your |this )?(?:exam|quiz|test|midterm|final)|won'?t be (?:on|tested|asked)|"
                       r"will not be (?:on|tested|asked)|not (?:going to be )?tested)\b", re.I)
READING_FILE = re.compile(r"reading|chapter|\bch\.?\s*\d|article|textbook|handbook", re.I)
NOT_A_READING = re.compile(r"bank|deck|slides?|transcript|notes|syllabus|checks|learner cards", re.I)
RSTOP = set("chapter chapters pages reading readings optional required edition press university journal".split())
NUMWORD = dict(zip("one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
                   "eighteen nineteen twenty".split(), range(1, 21)))
# What a card's weight is made of, each part 0 to 1. The shares are the kit's own and rest on no study; an
# overlay's `weights` entry changes them.
WEIGHTS = {"tier": 0.25, "dwell": 0.25, "said": 0.15, "flag": 0.10, "both": 0.15, "repeat": 0.10}
# The error tags in plain words, as the learner reads them; the log keeps the tags.
PLAIN = {"no_answer": "no answer given", "intrusion": "that belongs to another card or model",
         "misframe": "the idea is framed differently from the source", "omission": "part of the answer is missing",
         "extra_unsupported": "a part states the opposite of the card's own line", "wording": "a required term is off",
         "format": "not in the form the card asks for"}
WORDING = {"exact": "the instructor's own", "close": "your own, same meaning", "off": "a required term is off"}
LETTERS = "ABCD"
ESC_YES, ESC_NO = "Strike that mark", "Leave the mark"


def content_words(s):
    """A text's words of five letters or more, once each, in order, common words out."""
    return [w for w in dict.fromkeys(x.lower() for x in re.findall(r"[A-Za-z][A-Za-z-]{4,}", s or "")) if w not in STOP]


def flat(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


SMALL = set("that with from they have what does this into when then than were been will each such some more most only also over "
            "upon very much many them slide said says used uses".split())


def phrases(s):
    """A text's two-word phrases: neighbouring words of four letters or more, common words out. A phrase two texts share
    ("running commentary", "demographic corrections") ties them far more surely than two loose words do."""
    toks = re.findall(r"[a-z]+", (s or "").lower())
    ok = lambda w: len(w) >= 4 and w not in STOP and w not in SMALL
    return {toks[i] + " " + toks[i + 1] for i in range(len(toks) - 1) if ok(toks[i]) and ok(toks[i + 1])}


def carries(ph, terms, text, toks):
    """Whether a text (flattened) carries a card: it holds one of the card's two-word phrases. Two loose terms were tried
    and dropped on 11-11-26: "individual" and "significant" tied a card on hallucinations to an article on interpreters."""
    return any((" " + x + " ") in text for x in ph)


def tokens(s):
    return (len(s) + 3) // 4


VOCAB = {}       # a set's folder -> the words its copyedit knows
NEGATES = re.compile(r"\b(not|no|never|without|except|opposite|unlike|instead|rather than|isn'?t|aren'?t|doesn'?t|don'?t|cannot|can'?t)\b", re.I)
MATCH_STOP = set("a an the of to in on at by for and or with is are was were be it its as that this these those from into than then "
                 "which who whose their there here also both each per via".split())


def match_words(s):
    """A text as the words a match is made on: lower case, small words out, a plural or a verb ending taken off."""
    out = []
    for w in re.findall(r"[a-z0-9]+", (s or "").lower()):
        if w in MATCH_STOP:
            continue
        for suf in ("ies", "es", "s", "ing", "ed"):
            if len(w) > len(suf) + 3 and w.endswith(suf):
                w = w[:-len(suf)]
                break
        out.append(w)
    return out


MATH = re.compile(r"[=<>+*/^\u2260\u2264\u2265\u00b1\u221a\u00b2\u00b3\u00d7\u00f7%\u0370-\u03ff]|\.\d|(?<![A-Za-z0-9])[-\u2212\u2013]\s*\.?\d|\s[-\u2212\u2013]\s")


def exact(s):
    """A text with symbols as it is compared: spaces out, every minus one minus, nothing else changed. The case of a letter
    stands, since N and n are two things."""
    return re.sub(r"[.;,]+$", "", re.sub(r"\s+", "", re.sub(r"[\u2212\u2013\u2014]", "-", s or "")))


def said_key(s):
    """What an answer is known by when the runner asks whether it has seen it: its words, or, where it carries symbols, the
    exact text. `df = n - 1` and `df = n + 1` are the same words (12-15-26)."""
    return exact(s) if MATH.search(s or "") else flat(s)


def match_groups(line):
    """A card's Match line as groups of terms: groups parted by `;`, the terms of a group, any one of which will do, by `|`.
    `dopamine | DA ; substantia nigra | SN` is two groups. A line that is empty, or says none, is no groups."""
    if not line or re.match(r"^\W*(none|n/a)?\W*$", line, re.I):
        return []
    groups = [[t.strip() for t in g.split("|") if match_words(t)] for g in line.split(";")]
    return [g for g in groups if g]


def now_iso():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


# ---------------------------------------------------------------- model adapters

class OpenAIChat:
    """Any server with the OpenAI-style chat endpoint: POST {base}/chat/completions."""
    def __init__(self, base, name=None, key_env=None, timeout=600):
        self.base, self.name, self.timeout = base.rstrip("/"), name or "default", timeout
        self.key = os.environ.get(key_env) if key_env else None
        self.label = "openai-style at %s (%s)" % (self.base, self.name)
        # What this model's server takes beyond the common words, from instance.json beside the model it was written for:
        # "extra" goes with every call, "quick" with the calls of a graded turn (12-16-26: how long a model thinks is set so).
        m = settings.read().get("model") or {}
        mine = m if m.get("use") == "openai:" + base else {}
        self.extra, self.quick = dict(mine.get("extra") or {}), dict(mine.get("quick") or {})
        self.effort = "low"           # as the Claude adapter's: course.ask and the passes empty it for a call that should think

    def reply(self, system, messages):
        body = {"model": self.name, "temperature": 0.2,
                "messages": [{"role": "system", "content": system}] + [{**x, "role": "user" if x["role"] == "runner" else x["role"]} for x in messages],
                **self.extra, **(self.quick if self.effort else {})}
        req = urllib.request.Request(self.base + "/chat/completions", data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"}, method="POST")
        if self.key:
            req.add_header("Authorization", "Bearer " + self.key)
        data = self.post(req)
        got = data["choices"][0]
        # A model that thinks first sends its thoughts apart, or between <think> marks. Neither is the reply; a reply that is
        # all thought ran out of room before it began (12-16-26).
        text = re.sub(r"^\s*<think>.*?(</think>|\Z)", "", got["message"].get("content") or "", flags=re.S).strip()
        if not text and got.get("finish_reason") == "length":
            raise RuntimeError("the model sent no reply: it ran out of room while thinking")      # an empty reply it ended itself is the caller's to read
        return text

    WAITS = (5, 20, 60, 120)          # seconds before each further try

    def post(self, req):
        """The call, tried again when the server goes away in the middle or is not up yet: a model on one's own machine can
        stop and be started again, and one such stop lost a whole lecture on 12-16-26. A long call waits longer than a
        graded turn, where someone is sitting. An answer that is an error, and a time-out, are not tried again."""
        import http.client, urllib.error
        waits = list(self.WAITS[:1] if self.effort else self.WAITS)
        while True:
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    return json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as ex:
                if ex.code != 503 or not waits:          # 503: it is up and still loading its model
                    raise
            except TimeoutError:
                raise
            except (OSError, http.client.HTTPException) as ex:
                if isinstance(getattr(ex, "reason", None), TimeoutError) or not waits:
                    raise
            time.sleep(waits.pop(0))

    def see(self, paths, instruction):
        """A reading of pictures, sent inside the message. None when the server says this model cannot take one."""
        import base64, shutil, urllib.error
        kinds = {".jpg": "jpeg", ".jpeg": "jpeg", ".png": "png", ".webp": "webp", ".gif": "gif"}
        parts = [{"type": "text", "text": instruction + "\n\nThe pictures follow, each after its file's name. Reply with the JSON only."}]
        tmp = tempfile.mkdtemp(prefix="kit-see-")
        try:
            for p in paths:
                ext = os.path.splitext(p)[1].lower()
                pics = [p]
                if ext == ".pdf":
                    subprocess.run(["pdftoppm", "-r", "110", "-png", p, os.path.join(tmp, "p%d" % len(parts))], capture_output=True, timeout=600)
                    pics = sorted(os.path.join(tmp, f) for f in os.listdir(tmp) if f.startswith("p%d-" % len(parts)))
                elif ext not in kinds:
                    raise RuntimeError("a %s picture cannot be sent to this model" % (ext or "nameless"))
                parts.append({"type": "text", "text": "File: " + os.path.basename(p)})
                for x in pics:
                    with open(x, "rb") as f:
                        parts.append({"type": "image_url", "image_url": {"url": "data:image/%s;base64,%s" % (
                            kinds[os.path.splitext(x)[1].lower()], base64.b64encode(f.read()).decode("ascii"))}})
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        try:
            return self.reply("You read pictures exactly: what is on them, nothing added.", [{"role": "user", "content": parts}])
        except urllib.error.HTTPError as ex:
            why = ex.read().decode("utf-8", "replace")[:400]
            if re.search(r"image|vision|multimodal|mmproj", why, re.I):
                return None
            raise RuntimeError("the picture could not be read: " + why)


# The usage meter. Every model call the CLI
# reports is counted here with the set it was made for, so the page can show what this sitting has spent. Kept in memory:
# the meter starts again with the process.
USAGE_LOCK = threading.Lock()
USAGE = []          # {"at", "tag", "in", "out", "cache_read", "cache_write", "usd", "ms"}


def note_usage(tag, ev):
    u = ev.get("usage") or {}
    row = {"at": time.time(), "tag": tag or "kit", "in": int(u.get("input_tokens") or 0), "out": int(u.get("output_tokens") or 0),
           "cache_read": int(u.get("cache_read_input_tokens") or 0), "cache_write": int(u.get("cache_creation_input_tokens") or 0),
           "usd": float(ev.get("total_cost_usd") or 0), "ms": int(ev.get("duration_ms") or 0)}
    with USAGE_LOCK:
        USAGE.append(row)


def usage_since(since=0, tag=None):
    """Totals of the calls since a time, for one set or for the whole Kit."""
    with USAGE_LOCK:
        rows = [r for r in USAGE if r["at"] >= since and (tag is None or r["tag"] == tag)]
    tot = {"calls": len(rows)}
    for k in ("in", "out", "cache_read", "cache_write", "ms"):
        tot[k] = sum(r[k] for r in rows)
    tot["usd"] = round(sum(r["usd"] for r in rows), 4)
    tot["last"] = rows[-1]["at"] if rows else None
    return tot


class ClaudeCLI:
    """The headless Claude Code CLI under the subscription: no key, no tools, no session kept."""
    def __init__(self, name=None):
        self.name = name or "haiku"
        self.label = "claude -p (%s)" % self.name
        self.timeout = 900          # seconds per call; the lecture pass raises it
        self.effort = os.environ.get("RUNNER_EFFORT", "low")   # graded turns; the lecture pass runs at the default

    def cancel(self):
        """Stop the call that is running now, if one is. True if there was one to stop."""
        p = getattr(self, "_proc", None)
        if p is None or p.poll() is not None:
            return False
        self._cancelled = True
        p.kill()
        return True

    def __getstate__(self):       # a running call is never part of a kept session
        d = dict(self.__dict__); d.pop("_proc", None); d.pop("_cancelled", None)
        return d

    def reply(self, system, messages):
        who = {"user": "Learner", "assistant": "Tutor", "runner": "Runner (the rules and the material for this turn; not the learner)"}
        prompt = "\n\n".join("%s:\n%s" % (who.get(m["role"], "Tutor"), m["content"]) for m in messages)
        prompt += "\n\nTutor:"
        # The system text goes by file and the prompt by stdin: a single argument over 128 KB (a lecture pass's
        # transcript) fails on Linux with "Argument list too long".

        with tempfile.NamedTemporaryFile("w", suffix=".md", prefix="runner-sys-", delete=False, encoding="utf-8") as f:
            f.write(system); sysfile = f.name
        try:
            # stream-json, because a reply longer than one message's output cap arrives as several assistant
            # messages and the text format prints only the last one (a lecture pass lost its deck that way, 11-07-26).
            cmd = ["claude", "-p", "--output-format", "stream-json", "--verbose", "--no-session-persistence", "--tools", "",
                   "--model", self.name, "--system-prompt-file", sysfile]
            # Low thinking: a graded turn took 15-17 s at the default and 6-7 s at low, same reply length (11-10-26).
            if self.effort:
                cmd += ["--effort", self.effort]
            # Popen, held on the model while the call runs, so the call can be cancelled from the page. A cancelled call raises, and the card stays open.
            self._cancelled = False
            # THE CALL RUNS FROM A BARE FOLDER OUTSIDE THE VOLUME (measured 11-23-26). Run from the kit's own folder, the
            # CLI loaded the whole project around it, its instruction file, memory index, skills and tool lists: a
            # one-word call cost 57,001 tokens there and 163 from an empty folder. Nothing in a call reads a path.
            bare = os.path.expanduser(os.environ.get("RUNNER_BARE_DIR", "~/.cache/kit-bare")); os.makedirs(bare, exist_ok=True)
            self._proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=bare)
            try:
                out, errtxt = self._proc.communicate(prompt, timeout=self.timeout)
            except subprocess.TimeoutExpired:
                self._proc.kill(); self._proc.communicate()
                raise
            r = subprocess.CompletedProcess(cmd, self._proc.returncode, out, errtxt)
        finally:
            self._proc = None
            os.remove(sysfile)
        if getattr(self, "_cancelled", False):
            raise RuntimeError("cancelled")
        if r.returncode != 0:
            raise RuntimeError("claude -p failed: " + (r.stderr or r.stdout)[-500:])
        parts, err = [], None
        for line in r.stdout.splitlines():
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("type") == "assistant":
                for blk in (ev.get("message") or {}).get("content") or []:
                    if blk.get("type") == "text" and blk.get("text"):
                        parts.append(blk["text"])
            elif ev.get("type") == "result":
                note_usage(getattr(self, "tag", None), ev)
                if ev.get("is_error"):
                    err = ev.get("result") or ev.get("subtype")
        if err and not parts:
            raise RuntimeError("claude -p: %s" % err)
        return "\n".join(parts).strip()


class Stub:
    """A scripted tutor for exercising the runner: grades by overlap with the key it was handed, in the register's shape."""
    label = "stub tutor (no model)"

    def reply(self, system, messages):
        m = re.search(r"OPEN CARD\n(.*?)\nEND CARD", system, re.S)
        last = messages[-1]["content"] if messages else ""
        if "PASS MATERIALS" in system:
            return ("=== deck ===\n# Deck (stub)\n\n=== bank ===\n**U1-01** · tier 3 · short · slide 1\n- Q: stub?\n- A: stub.\n"
                    "- Source: slide 1: \"stub\"\n")
        if "FOLLOW MATERIALS" in system:     # two moves: one quoting a slide's own words, one quoting words on no slide
            sl = system.split("FOLLOW MATERIALS", 1)[1].split("TRANSCRIPT", 1)[0]
            pg = re.findall(r"^=== page (\d+) ===\n(.*?)(?=^=== page \d+ ===|\Z)", sl, re.M | re.S)
            real = [(int(n), " ".join(t.split())) for n, t in pg if len(t.split()) >= 3 and not t.lstrip().startswith("(")]
            n_lines = len(re.findall(r"^\d+ \[", system.split("TRANSCRIPT", 1)[1], re.M))
            out = []
            if real:
                out.append(json.dumps({"line": 1, "slide": real[0][0], "on": " ".join(real[0][1].split()[:4])}))
            if len(real) > 1 and n_lines > 1:
                out.append(json.dumps({"line": max(2, n_lines // 2), "slide": real[1][0], "on": "words that are on no slide at all"}))
            return "\n".join(out)
        if "READING MATERIALS" in system:
            body = system.split("READING MATERIALS", 1)[1]
            u = (re.search(r"unit (R\d+)", system) or [None, "R1"])[1]
            line = next((l.strip() for l in body.splitlines() if len(l.split()) >= 7 and not l.startswith("===")), "nothing")
            return ("=== bank ===\n**%s-01** · tier 2 · short · p. 1\n- Q: What does the reading state first?\n- A: %s\n- Source: p. 1: \"%s\"\n\n"
                    "**%s-02** · tier 3 · short · p. 1\n- Q: A stub card with a made-up line?\n- A: Made up.\n- Source: p. 1: \"this line was never in the reading at all\"\n"
                    % (u, line, line, u))
        if "=== practice ===" in system:      # a set in the asked shape, so the runner's own part of a practice set can be walked
            out = ["=== practice ==="]
            for i, pm in enumerate(re.finditer(r"^CARD (\S+)\nQ: (.*)\nA: (.*)\nSource: (.*)$", system, re.M)):
                q = quoted(pm.group(4))
                item = {"card": pm.group(1), "stem": "Stub item %d, written by no model. %s" % (i + 1, pm.group(2)), "quote": q[0] if q else pm.group(3), "where": "stub"}
                item.update({"type": "tf", "key": "true"} if i % 2 else
                            {"type": "mc", "options": ["the first choice", "the second choice", "the third choice", "the fourth choice"], "key": "ABCD"[i % 4]})
                out.append(json.dumps(item))
            return "\n".join(out)
        if m is None:
            if last.strip().endswith("?"):
                return "The source says nothing on that; nothing is held. [meaning_request]"
            return "Say the mode word, waive an item by name, or answer the open card."
        card = m.group(1)
        key = re.search(r"^A: (.*)$", card, re.M).group(1)
        src = (re.search(r"^Source: (.*)$", card, re.M) or [None, "slide ?"])[1]
        words = set(re.findall(r"[a-z]{4,}", key.lower()))
        got = set(re.findall(r"[a-z]{4,}", last.lower()))
        if last.strip().lower() in ("unk", "unk.", ""):
            return "no. no_answer.\n%s\nSource: %s" % (key, src[:160])
        if last.strip().endswith("?") and not got & words:
            return "The lecture ties that to the slide's own line; nothing more is held. [integrate]"
        hit = len(got & words) / max(1, len(words))
        if hit >= 0.6:
            return "correct.\nSource: %s" % src[:160]
        if hit >= 0.25:
            return "partly. omission (grain: component).\n%s\nSource: %s" % (key, src[:160])
        return "no. misframe (grain: concept).\n%s\nSource: %s" % (key, src[:160])


def make_model(spec, name, key_env):
    if spec == "stub":
        return Stub()
    if spec == "claude-cli":
        return ClaudeCLI(name)
    if spec.startswith("openai:"):
        return OpenAIChat(spec[len("openai:"):], name, key_env)
    sys.exit("unknown --model %r: use openai:<base url>, claude-cli or stub" % spec)


# ---------------------------------------------------------------- the register's text

def register_text():
    p = os.path.join(HERE, "REGISTER.md")
    return open(p, encoding="utf-8").read() if os.path.isfile(p) else ""


def register_version(reg=None):
    """The register's version as its first line gives it ("# Adaptive Recitation Register, v1.9" -> "1.9")."""
    m = re.search(r"v(\d+\.\d+)", (reg if reg is not None else register_text()).split("\n", 1)[0])
    return m.group(1) if m else "?"


def block_paragraphs(text):
    """Section 1's paragraphs, quote marks removed, keyed by their bold opening words."""
    m = re.search(r"## 1\. The block to paste\n\n(.*?)\n---\n", text, re.S)
    if not m:
        return {}
    out, key = {}, "head"
    for para in re.split(r"\n>\s*\n", m.group(1)):
        lines = [re.sub(r"^> ?", "", l) for l in para.split("\n")]
        t = "\n".join(lines).strip()
        k = re.match(r"^-?\s*\**`?([A-Za-z][^.*:`]*)", t)
        key = (k.group(1).strip().lower() if k else key)
        out[key] = t
    return out


def section(text, n):
    m = re.search(r"^## %d\. .*?$(.*?)(?=^## \d+\. |\Z)" % n, text, re.S | re.M)
    return m.group(1).strip() if m else ""


def brief_for_model(brief, overlay_placed):
    """The brief as the model reads it each turn: its opening and settings. A materials check written by the session
    before is cut: its file names are that session's unit's, and a model cited another unit's lines to them (battery
    of 11-08-26). The overlay's entries are cut where the overlay itself is placed, so they are read once."""
    out, skip = [], None
    for l in brief.split("\n"):
        if l.startswith("## "):
            skip = "section" if re.search(r"materials check", l, re.I) else None
        elif re.match(r"Register in force", l) and overlay_placed:
            skip = "list"; continue
        elif skip == "list" and not l.startswith("- "):
            skip = None
        if skip is None:
            out.append(l)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()[:1500]


def standing_text(reg, mode, overlay, brief):
    P = block_paragraphs(reg)
    want = {"study": ["locators", "outside material", "replying to a learner question", "replying to an attempt",
                      "teach mode", "confidence and the learner", "probes are cue-free", "no closing line", "guardrails"],
            "learn": ["locators", "outside material", "replying to a learner question", "replying to an attempt",
                      "teach mode", "confidence and the learner", "probes are cue-free", "no closing line", "guardrails"],
            "ponder": ["ponder", "locators", "outside material", "replying to a learner question", "no closing line", "guardrails"]}
    parts = ["You are the tutor of the Adaptive Recitation Register v%s, run by a program (the runner). You are a study "
             "partner, not an answer machine. Mode: %s." % (register_version(reg), mode)]
    if mode != "ponder":
        who = next((pt for pk, pt in P.items() if pk.startswith("who picks")), None)
        if not who:
            sys.exit("REGISTER.md has no 'Who picks' paragraph in section 1; this runner needs v1.8 or later")
        parts.append(re.sub(r"\n```\n?", "\n", who).replace("Without a runner (text alone, section 0) you carry every runner paragraph yourself, as the register read before v1.8.", "").strip())
        parts.append("Never print the key of the open card before the learner has attempted it, and never a key of any other card (you hold none).")
        parts.append("Where a rule below has you ask the card's probe, pose a card or name the next card, the runner does that after "
                     "your reply: you do not write the probe, the next card or any card's id.")
    if mode == "ponder":
        parts.append("Each ledger entry you make is also written as its own line, so the runner can log it:\n"
                     "claim <learner|literature|model> · <concept>: <text> (<source or none>)")
    for k in want[mode]:
        for pk, pt in P.items():
            if pk.startswith(k):
                parts.append(pt)
                break
    parts.append("Anti-sycophancy clauses, in force in every mode:\n" + section(reg, 7))
    regs = (overlay or {}).get("register") or {}
    if regs:
        parts.append("The learner's overlay, obeyed on top of the rules above:\n" +
                     "\n".join("- %s: %s" % (k, v) for k, v in regs.items()))
    b = brief_for_model(brief, bool(regs)) if brief else ""
    if b:
        parts.append("The last brief's opening and settings:\n" + b)
    return "\n\n".join(parts)


# ---------------------------------------------------------------- the box

def syllabus_place(text, unit, dates=()):
    """The syllabus line that names the unit by name (L5 as 'L5', 'Lecture 5', 'Week 5'), else the schedule block that
    carries one of the unit's dates (the day in the unit's file names, as 09/23 or 9/23 in the syllabus), else None.
    A bare number is not a name: '5. Communication skills' is a learning objective, and a wrong placing quoted to the
    model is worse than none (seen 11-09-26 on one course's syllabus). The date fallback came the same night: the runner said
    L5 was not found by name while the notes file was dated 2026-09-23 and the syllabus's week 5 read 09/23.
    With None the model places the unit from the syllabus file itself, or says not known."""
    n = re.sub(r"\D", "", unit)
    if not n:
        return None
    lines = text.splitlines()
    pats = [r"(^|[^A-Za-z0-9])%s([^0-9]|$)" % re.escape(unit), r"\b(lecture|lec\.?|class|meeting|session)\s*%s\b" % n,
            r"\bweek\s*%s\b" % n]
    for pat in pats:
        for line in lines:
            if re.search(pat, line, re.I) and line.strip():
                return re.sub(r"\s+", " ", line.strip())[:120]
    for d in dates:
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})$", d)
        if not m:
            continue
        mo, da = int(m.group(2)), int(m.group(3))
        dpat = re.compile(r"(^|[^0-9/])0?%d/0?%d([^0-9/]|$)" % (mo, da))
        for i, line in enumerate(lines):
            if dpat.search(line):
                # The schedule block: back up to the row that opens with a week number, at most five lines above.
                start = i
                for j in range(i, max(-1, i - 6), -1):
                    if re.match(r"^\s*\d{1,2}\s{2,}\S", lines[j]):
                        start = j
                        break
                block = " ".join(l.strip() for l in lines[start:i + 1] if l.strip())
                return re.sub(r"\s+", " ", block)[:160]
    return None


_READ = {}      # path -> ((modification time, size, layout), text): each file converted once per run of the app


def read_text(path, layout=True):
    """A file as text. `layout` keeps a PDF's page layout (slides, a syllabus table); without it a PDF is read in reading
    order, column after column, which is how a two-column article has to be read for its sentences to stay whole.
    A file is converted once and remembered until it changes (11-20-26): the materials check read every unit's slides,
    transcript and notes again on each waiver, running pdftotext 39 times for one press in a 15-unit session."""
    try:
        st = os.stat(path)
        sig = (st.st_mtime_ns, st.st_size, bool(layout), intake.stamp(path))
    except OSError:
        sig = None
    if sig is not None:
        hit = _READ.get((path, bool(layout)))
        if hit and hit[0] == sig:
            return hit[1]
    text = _read_text(path, layout)
    no_tool = text is None and os.path.splitext(path)[1].lower() == ".pdf" and not shutil.which("pdftotext")
    if sig is not None and not no_tool:       # a PDF unread for want of pdftotext is tried again when it is asked for
        _READ[(path, bool(layout))] = (sig, text)
    return text


def _read_text(path, layout=True):
    ext = os.path.splitext(path)[1].lower()
    if ext in TEXT:
        return open(path, encoding="utf-8", errors="replace").read()
    if ext == ".pdf" and shutil.which("pdftotext"):
        r = subprocess.run(["pdftotext"] + (["-layout"] if layout else []) + [path, "-"], capture_output=True, text=True)
        return intake.with_side(path, r.stdout) if r.returncode == 0 else None      # with what its pictures and notes say (12-15-26)
    if ext == ".docx":
        try:
            import zipfile
            with zipfile.ZipFile(path) as z:
                x = z.read("word/document.xml").decode("utf-8", "replace")
            # 12-15-26: Word cuts a line into runs, and a space put at each cut read "1.15" as "1 . 1 5".
            import html
            x = re.sub(r"<w:(?:tab|br)\b[^>]*/>", "\t", x.replace("</w:p>", "\n").replace("</w:tc>", "\t"))
            return html.unescape(re.sub(r"<[^>]+>", "", x))
        except Exception:
            return None
    return None


def quoted(text):
    """The lines a text quotes: double-quoted spans, or, where it has none, a span in single quotes (a bank's probe
    line quotes that way). An apostrophe inside a word is not a quotation mark."""
    q = re.findall(r"[\"\u201c]([^\"\u201c\u201d\n]{12,})[\"\u201d]", text)
    if not q:
        q = re.findall(r"(?<![A-Za-z])'(.{12,})'(?![A-Za-z])", text)
    return q


def first_line(text):
    for l in (text or "").splitlines():
        if l.strip():
            return l.strip()[:80]
    return ""


class Box:
    def __init__(self, path, unit=None, mode=None):
        self.path = os.path.abspath(path)
        self.mat = os.path.join(self.path, "materials") if os.path.isdir(os.path.join(self.path, "materials")) else self.path
        self.slides = os.path.join(self.mat, "slides")
        self.manifest = self._manifest()
        self.unit = unit or self.manifest.get("unit") or (self.manifest.get("units") or "").split(",")[0].strip() or "U1"
        self.mode = (mode or self.manifest.get("mode") or "study").lower()
        self.course = self.manifest.get("course") or os.path.basename(os.path.dirname(os.path.dirname(self.path)))
        ex = self.manifest.get("exam")
        self.exam = ex if ex and re.match(r"\d{4}-\d{2}-\d{2}", ex) else None
        self.log = os.path.join(self.path, "session_log.jsonl")
        self.overlay = self._json("overlay.json")
        bp = os.path.join(self.path, "brief.md")
        self.brief = open(bp, encoding="utf-8").read() if os.path.isfile(bp) else ""
        self.files = sorted(f for f in os.listdir(self.mat) if not f.startswith(".") and os.path.isfile(os.path.join(self.mat, f)))

    def _manifest(self):
        p = os.path.join(self.path, "manifest.md")
        d = {}
        if os.path.isfile(p):
            for l in open(p, encoding="utf-8"):
                m = re.match(r"^- (\w+): (.*)$", l.strip())
                if m:
                    d[m.group(1)] = m.group(2).strip()
        return d

    def _json(self, name):
        p = os.path.join(self.path, name)
        try:
            return json.load(open(p, encoding="utf-8")) if os.path.isfile(p) else {}
        except ValueError:
            return {}

    def refresh(self):
        """The box read again from disk: a pass files a deck and a bank while the session is open."""
        self.files = sorted(f for f in os.listdir(self.mat) if not f.startswith(".") and os.path.isfile(os.path.join(self.mat, f)))
        self.overlay = self._json("overlay.json")       # a card held back by the learner takes effect in an open session
        for k in ("_src", "_sp", "_flat", "_lec", "_rt"):
            if hasattr(self, k):
                delattr(self, k)

    def units(self):
        """The units the box was made for, in the manifest's order."""
        us = [u.strip() for u in (self.manifest.get("units") or "").split(",") if u.strip()]
        return us or [self.unit]

    def unit_files(self, unit):
        pat = re.compile(r"(^|[^A-Za-z0-9])%s([^0-9]|$)" % re.escape(unit))
        return [f for f in self.files if pat.search(f)]

    # ---- readings (v0.11)
    def reading_files(self):
        """The readings held, as paths: every file in materials/readings/, and a top-level file named as a reading that is
        no bank, deck, slides file, transcript, notes or syllabus."""
        out, d = [], os.path.join(self.mat, "readings")
        if os.path.isdir(d):
            out += [os.path.join(d, f) for f in sorted(os.listdir(d)) if not f.startswith(".") and os.path.isfile(os.path.join(d, f))]
        out += [os.path.join(self.mat, f) for f in self.files if READING_FILE.search(f) and not NOT_A_READING.search(f)]
        return out

    def reading_of(self, unit):
        """The reading a reading unit stands for. A reading is studied as a unit of its own, R1, R2 and on, named by the
        manifest's `- R1: <file name>` line; its cards are R1-01 and on."""
        name = self.manifest.get(unit) if re.match(r"R\d+$", unit or "") else None
        return next((p for p in self.reading_files() if os.path.basename(p) == name), None) if name else None

    def set_manifest(self, key, value):
        """One `- key: value` line of the manifest written or replaced, the file swapped whole."""
        p = os.path.join(self.path, "manifest.md")
        lines = open(p, encoding="utf-8").read().split("\n") if os.path.isfile(p) else ["# " + os.path.basename(self.path), ""]
        hit = [i for i, l in enumerate(lines) if re.match(r"^- %s: " % re.escape(key), l.strip())]
        if hit:
            lines[hit[0]] = "- %s: %s" % (key, value)
        else:
            while lines and not lines[-1].strip():
                lines.pop()
            lines += ["- %s: %s" % (key, value), ""]
        with open(p + ".tmp", "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        os.replace(p + ".tmp", p)
        self.manifest = self._manifest()

    def reading_unit(self, path):
        """The unit a held reading is studied as: the one the manifest already gives it, else the next free R number,
        written to the manifest and added to its units."""
        name = os.path.basename(path)
        for k, v in self.manifest.items():
            if re.match(r"R\d+$", k) and v == name:
                return k
        n = 1 + max([int(k[1:]) for k in self.manifest if re.match(r"R\d+$", k)] or [0])
        u = "R%d" % n
        self.set_manifest(u, name)
        us = [x.strip() for x in (self.manifest.get("units") or "").split(",") if x.strip()]
        self.set_manifest("units", ", ".join(us + [u]))
        return u

    def text_of(self, path):
        if not hasattr(self, "_rt"):
            self._rt = {}
        if path not in self._rt:
            self._rt[path] = read_text(path, layout=False) or ""
        return self._rt[path]

    def assigned_readings(self):
        """What the course assigns for the box's units, as names, and where the names were read: the manifest's `readings:`
        line (names separated by `;`), else the `readings:` line of a unit's deck map where the pass quoted any from the
        syllabus. Returns (names, where, sure). Names read by pattern from the syllabus rows around a unit's date are
        returned with sure False: the rows of a syllabus table do not split cleanly, so they are shown and stop nothing."""
        line = (self.manifest.get("readings") or "").strip()
        if line and not re.match(r"(none|not known)\b", line, re.I):
            return [x.strip() for x in line.split(";") if x.strip()], "the manifest", True
        names = []
        # A deck's readings line is the pass's own prose. On 11-19-26 the gate listed "none opened." and ", also heads Week 11
        # (11/4), which assigns" as assigned readings. A name is kept only where the syllabus holds its words, letters and
        # digits compared; with no syllabus in the box, only where it reads as a title (a chapter, or a year).
        syl0 = self.find(self.unit, "syllabus")
        sq = lambda t: re.sub(r"[^a-z0-9]", "", (t or "").lower())
        syl_sq = sq(self.text_of(syl0)) if syl0 else ""
        is_name = lambda x: len(sq(x)) >= 8 and (sq(x) in syl_sq if syl_sq else bool(re.search(r"(?i)\bchapters?\b|\b(19|20)\d\d\b", x)))
        for u in self.units():
            d = next((f for f in self.unit_files(u) if re.search(r"deck \(pass\)", f, re.I)), None)
            m = re.search(r"^\s*(?:\*\*)?readings(?:\*\*)?\s*:\s*(.+)$", open(os.path.join(self.mat, d), encoding="utf-8").read()[:6000], re.M | re.I) if d else None
            if m and not re.match(r"\W*(not known|none|not assigned|no )", m.group(1), re.I):
                q = quoted(m.group(1)) or [x.strip() for x in m.group(1).split(";") if x.strip()]
                names += [x for x in q if x not in names and is_name(x)]
        if names:
            return names, "the deck's map", True
        syl = self.find(self.unit, "syllabus")
        st = self.text_of(syl) if syl else ""
        if not st:
            return [], "no syllabus is in the box", False
        lines, found = st.splitlines(), []
        for u in self.units():
            for d in sorted(set(re.findall(r"\d{4}-(\d{2})-(\d{2})", " ".join(self.unit_files(u))))):
                dpat = re.compile(r"(^|[^0-9/])0?%d/0?%d([^0-9/]|$)" % (int(d[0]), int(d[1])))
                for i, l in enumerate(lines):
                    if dpat.search(l):
                        block = " ".join(x.strip() for x in lines[max(0, i - 8):i + 9])
                        for m in re.finditer(r"Chapters?\s+(?:\d+|[A-Z][a-z]+)(?:\s*(?:&|and|,)\s*(?:\d+|[A-Z][a-z]+))*", block):
                            found.append(m.group(0))
                        for m in re.finditer(r"([A-Z][a-z]{2,}),\s+[A-Z]\.[^()]{0,40}\((\d{4})\)", block):
                            found.append("%s %s" % (m.group(1), m.group(2)))
                        break
        found = list(dict.fromkeys(found))
        return found, "the syllabus rows around the units' dates, read by pattern", False

    def reading_match(self, name):
        """The held reading a name points at, or None: the chapter numbers the name gives are in the file's name or its
        opening, and so is at least half of the name's other words (one, where chapters are named)."""
        low = name.lower()
        nums = []
        for part in re.findall(r"(?:chapters?|ch\.?)\s*((?:\d+|[a-z]+)(?:\s*(?:&|and|,)\s*(?:\d+|[a-z]+))*)", low):
            for n in re.findall(r"\d+|[a-z]+", part):
                if n.isdigit() or n in NUMWORD:
                    nums.append(int(n) if n.isdigit() else NUMWORD[n])
        toks = [w for w in dict.fromkeys(re.findall(r"[a-z]{5,}", low)) if w not in RSTOP and w not in NUMWORD]
        back = {v: k for k, v in NUMWORD.items()}
        for p in self.reading_files():
            head = (os.path.basename(p) + " " + self.text_of(p)[:1500]).lower()
            if nums and not all(re.search(r"(?:chapters?|ch\.?)\s*(?:%d|%s)\b" % (n, back.get(n, "~")), head) for n in nums):
                continue
            got = sum(1 for w in toks if w in head)
            if toks and got < (1 if nums else max(1, (len(toks) + 1) // 2)):
                continue
            return p
        return None

    # ---- the lecture, read by code (v0.11)
    def lecture(self, unit):
        """What the unit's transcript gives without a model: every timed line with the slide that was up when it was said
        (where the transcript carries `\u258c Slide N` headings, as slide-anchor.py writes them), the seconds each slide was
        up, the recordings and where each one ends, and the file's own header, which is not speech. A lecture can be
        several recordings; a time restarts in each, so a length is a sum over them and never the last time read."""
        if not hasattr(self, "_lec"):
            self._lec = {}
        if unit in self._lec:
            return self._lec[unit]
        t = self.find(unit, "transcript")
        text = (read_text(t) or "") if t else ""
        out = {"file": os.path.basename(t) if t else None, "lines": [], "slides": {}, "recordings": [], "anchored": False, "placed": False, "header": ""}
        secs = []
        rec, slide, prev, head = None, None, None, []
        for raw in text.split("\n"):
            l = raw.strip()
            m = RECORDING.match(l)
            if m:
                rec, slide, prev = m.group(1), None, None
                out["recordings"].append([rec, 0, m.group(2) or ""])
                continue
            m = ANCHOR.match(l)
            if m:
                slide, out["anchored"] = int(m.group(1)) or None, True      # slide 0: talk on none of the deck's slides (lecture.py)
                continue
            m = STAMP.match(l)
            if not m:
                if not out["lines"] and l:
                    head.append(l)
                continue
            sec = (int(m.group(1)) * 60 + int(m.group(2))) if m.group(3) is None else (int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)))
            if not out["recordings"]:
                out["recordings"].append([None, 0, ""])
            out["recordings"][-1][1] = max(out["recordings"][-1][1], sec)
            if prev and prev[1] is not None and 0 < sec - prev[0] <= 600:
                out["slides"].setdefault(prev[1], {"sec": 0, "n": 0})["sec"] += sec - prev[0]
            if slide is not None:
                out["slides"].setdefault(slide, {"sec": 0, "n": 0})["n"] += 1
            out["lines"].append((rec, l[:m.end()], slide, l[m.end():].strip().lower()))
            secs.append((rec, sec))
            prev = (sec, slide)
        out["header"] = " ".join(head)
        if out["lines"] and not out["anchored"]:      # v0.14: no headings from a video, so the model's following is read
            fw = self.follow_read(unit)
            if fw and fw.get("transcript") == out["file"] and fw.get("lines") == len(out["lines"]) and fw.get("cuts"):
                cuts = sorted((int(c[0]), int(c[1])) for c in fw["cuts"])
                k, cur, lines, slides = 0, None, [], {}
                for i, x in enumerate(out["lines"]):
                    while k < len(cuts) and cuts[k][0] <= i + 1:
                        cur = cuts[k][1] or None; k += 1      # slide 0: talk from material on none of these slides
                    lines.append((x[0], x[1], cur, x[3]))
                    if cur is not None:
                        slides.setdefault(cur, {"sec": 0, "n": 0})["n"] += 1
                    # a gap over two minutes between two lines is a cut in an excerpt or a break, never time on a slide
                    if i and lines[i - 1][2] is not None and secs[i][0] == secs[i - 1][0] and 0 < secs[i][1] - secs[i - 1][1] <= 120:
                        slides.setdefault(lines[i - 1][2], {"sec": 0, "n": 0})["sec"] += secs[i][1] - secs[i - 1][1]
                out["lines"], out["slides"], out["placed"] = lines, slides, True
                out["follow"] = {q: fw.get(q) for q in ("moves", "found", "moved", "unfound", "blank", "off", "made", "model")}
                out["follow"]["unplaced"] = sum(1 for x in lines if x[2] is None)
        self._lec[unit] = out
        return out

    def follow_path(self, unit):
        return os.path.join(self.mat, "%s follow (pass).json" % unit)

    def follow_read(self, unit):
        """The filed following of a unit's lecture, or None: which slide the instructor was speaking from at each line."""
        fp = self.follow_path(unit)
        try:
            return json.load(open(fp, encoding="utf-8")) if os.path.isfile(fp) else None
        except ValueError:
            return None

    def slide_count(self, unit):
        """How many slides the unit's deck has: the last page with text, or the last picture, whichever is later."""
        nums = [int(m.group(1)) for m in (re.search(r"-s(\d+)\.jpg$", f) for f in glob.glob(os.path.join(self.slides, "%s-s*.jpg" % unit))) if m]
        return max(list(self.slide_pages(unit)) + nums + [0])

    def lecture_length(self, unit):
        """The lecture's length as the transcript shows it: '98:10 in 2 recordings (A to [73:35], B to [24:35])', or None."""
        lec = self.lecture(unit)
        recs = [r for r in lec["recordings"] if r[1]]
        if not recs:
            return None
        mmss = lambda s: "%d:%02d" % (s // 60, s % 60)
        if len(recs) == 1:
            return "to [%s], the last time in it" % mmss(recs[0][1])
        return "%s in %d recordings (%s)" % (mmss(sum(r[1] for r in recs)), len(recs),
                                             ", ".join("%s to [%s]" % (r[0], mmss(r[1])) for r in recs))

    def find(self, unit, kind):
        """The file of a kind for a unit: 'slides' (deck or slide text), 'transcript', 'notes', 'bank', 'syllabus', 'recording'."""
        pats = {"slides": r"deck|slides?|lecture.*\.pdf$", "transcript": r"transcript", "notes": r"notes", "bank": r"bank", "important": r"important content",
                "recording": r"\.(m4a|mp3|wav|mp4|aac)$", "checks": r"checks"}
        pool = self.unit_files(unit) if kind != "syllabus" else self.files
        if kind == "syllabus":
            c = [f for f in self.files if re.search(r"syllabus", f, re.I)]
        else:
            c = [f for f in pool if re.search(pats[kind], f, re.I)]
            if kind == "slides":
                c = [f for f in c if not re.search(r"transcript|notes|bank|checks", f, re.I)]
                # the instructor's own file before a deck the pass built from it: by name alone "L8 deck (pass).md" can
                # sort ahead of "L8 — … — Slides.pdf", and the pass then read its own deck as the slides (v0.13)
                c.sort(key=lambda f: (bool(re.search(r"deck \(pass\)", f, re.I)), not f.lower().endswith(".pdf")))
            if kind == "notes":
                c = [f for f in c if not re.search(r"bank|checks", f, re.I)]
        return os.path.join(self.mat, c[0]) if c else None

    def slide_image(self, unit, n):
        if not n:
            return None
        p = os.path.join(self.slides, "%s-s%02d.jpg" % (unit, int(n)))
        return p if os.path.isfile(p) else None

    def source_lines(self, unit, question, budget=1800):
        """Lines of the unit's transcript and slide text that carry the question's words, with their locators.
        Mechanical: a word match, no judgment. Empty when nothing matches or nothing is held."""
        words = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z-]{4,}", question)]
        words = [w for w in words if w not in STOP]
        if not words:
            return ""
        if not hasattr(self, "_src"):
            self._src = {}
        if unit not in self._src:
            lines = []
            t = self.find(unit, "transcript")
            if t:
                lec, at = self.lecture(unit), 0
                for l in (read_text(t) or "").split("\n"):
                    l = l.strip()
                    tail = ""
                    if STAMP.match(l) and not RECORDING.match(l) and not ANCHOR.match(l):
                        if lec["placed"] and at < len(lec["lines"]) and lec["lines"][at][2]:
                            tail = " (slide %d)" % lec["lines"][at][2]     # v0.14: where in the deck it was said
                        at += 1
                    if len(l) > 20:
                        lines.append((l if re.match(r"\[?\d+:\d\d", l) else "transcript: " + l) + tail)
            for n, page in sorted(self.slide_pages(unit).items()):
                for l in page.split("\n"):
                    l = re.sub(r"\s+", " ", l).strip()
                    if len(l) > 12:
                        lines.append("slide %d: %s" % (n, l))
            self._src[unit] = lines
        lows = [l.lower() for l in self._src[unit]]
        freq = {w: sum(1 for low in lows if w in low) for w in words}
        hits = []
        for l, low in zip(self._src[unit], lows):
            score = sum(1.0 / freq[w] for w in words if freq[w] and w in low)   # a rare word outweighs a common one
            if score:
                hits.append((-score, len(hits), l))
        hits.sort()
        out, used = [], 0
        for _, _, l in hits:
            if len(l) > 300:   # cut a long line around its first matching word, so the match is shown
                low = l.lower()
                at = min((low.find(w) for w in words if w in low), default=0)
                head = l[:l.find(" ") + 1] if re.match(r"\[?\d+:\d\d|slide \d+:|transcript:", l) else ""
                start = max(len(head), at - 120)
                l = head + ("…" if start > len(head) else "") + l[start:start + 280] + "…"
            if used + len(l) > budget:
                break
            out.append("- " + l); used += len(l) + 3
        return "\n".join(out)

    def slide_pages(self, unit):
        """The unit's slides PDF as slide number -> text. A lecture's own slides file is read page for slide. A study
        deck, whose units are headed "<n> · Slide <m> — title", is read unit for slide: a unit's text runs from its
        header to the next. Before v0.4 page 4 of a deck was handed over as slide 4 (the base's run of 11-09-26)."""
        if not hasattr(self, "_sp"):
            self._sp = {}
        if unit not in self._sp:
            out, p = {}, self.find(unit, "slides")
            if p and p.lower().endswith(".pdf") and shutil.which("pdftotext"):
                txt = read_text(p)
                if txt is not None:
                    heads = list(DECK_HEAD.finditer(txt))
                    if len(heads) >= 3:
                        for i, m in enumerate(heads):
                            en = heads[i + 1].start() if i + 1 < len(heads) else len(txt)
                            out.setdefault(int(m.group(1)), txt[m.start():en].replace("\f", "\n"))
                    else:
                        for n, page in enumerate(txt.split("\f"), 1):
                            if page.strip():
                                out[n] = page
            self._sp[unit] = out
        return self._sp[unit]

    def read_in(self, unit, quotes):
        """The unit's files a quoted line is found in, by name: the transcript, the slides file. A line found in neither
        is in the bank alone, and the caller cites the bank (the register's locator rule). Mechanical: the quotation with
        case, punctuation and line breaks flattened, looked for in the file's text with its timestamps taken out."""
        if not hasattr(self, "_flat"):
            self._flat = {}
        if unit not in self._flat:
            flat = lambda t: re.sub(r"[^a-z0-9]+", " ", re.sub(r"\[\d+:\d\d(?::\d\d)?\]", " ", t).lower())
            d = {}
            t = self.find(unit, "transcript")
            if t:
                d[os.path.basename(t)] = flat(read_text(t) or "")
            sl = self.find(unit, "slides")
            if sl and self.slide_pages(unit):
                d[os.path.basename(sl)] = flat("\n".join(self.slide_pages(unit).values()))
            rp = self.reading_of(unit)
            if rp:
                d[os.path.basename(rp)] = flat(self.text_of(rp))
            self._flat[unit] = d
        files, missing = [], 0
        for q in quotes:
            qn = re.sub(r"[^a-z0-9]+", " ", q.lower()).strip()
            hit = [name for name, text in self._flat[unit].items() if qn and qn in text]
            if hit:
                files += [h for h in hit[:1] if h not in files]
            else:
                missing += 1
        return files, missing

    def slide_text(self, unit, n):
        """The slide's text from the unit's slides PDF, for the open card; empty if none is held for that slide."""
        if not n:
            return ""
        return self.slide_pages(unit).get(int(n), "").strip()[:2500]


# ---------------------------------------------------------------- the bank

FORMAT_WORDS = ("short", "mc", "scenario", "list", "paired", "explain", "contrast", "compare", "tf", "essay", "label", "match", "fill")
STEM_FRAME = re.compile(r",?\s*\b(?:per|according to) (?:the|this) (?:review |quoted source on this |model given in the )?(?:slides?|lecture|deck|transcript|video|clip)\b,?", re.I)


def unframe_stems(bank):
    """A card's question asks the fact, as an exam does. Of 225 cards written 11-19-26, 56 asked it "per the slides" or
    "per this slide". That phrase is taken out of every `- Q:` line; the rest of the line is untouched. Returns (bank, n)."""
    n = 0

    def fix(m):
        nonlocal n
        q = STEM_FRAME.sub("", m.group(2))
        if q == m.group(2):
            return m.group(0)
        n += 1
        q = re.sub(r"\s+([?.])", r"\1", re.sub(r"\s{2,}", " ", q)).strip()
        return m.group(1) + (q[0].upper() + q[1:] if q else q)
    return re.sub(r"(?m)^(- Q: )(.*)$", fix, bank), n


def deck_problems(deck):
    """What a filed deck lacks of the register's shape: the map at the front, and its course lines (v1.10)."""
    out = []
    head = deck[:4000]
    if not re.search(r"^## Map", head, re.M | re.I):
        out.append("deck has no map at the front")
        return out
    for key in ("course position", "exam", "days left", "readings"):
        if not re.search(r"^\s*(\*\*)?%s(\*\*)?\s*:" % key, head, re.M | re.I):
            out.append("the map has no `%s:` line" % key)
    return out


BANK_LISTS = (("wording", r"wording"), ("excluded", r"excluded|will not be asked"),
              ("notes against the lecture", r"notes against|differs from the learner"), ("terms", r"^\**terms"))


def bank_problems(bank):
    """What a filed bank lacks: the four opening lists before the first card (the register's block, 'The bank opens with four lists')."""
    first = CARD_HEAD.search(bank)
    head = bank[:first.start()] if first else bank
    out = []
    for name, pat in BANK_LISTS:
        if not re.search(pat, head, re.M | re.I):
            out.append("bank has no %s list" % name)
    if not first:
        out.append("bank has no card in the section 8 layout")
    return out


def parse_bank(path):
    txt = open(path, encoding="utf-8").read()
    cards, pos = [], [(m.start(), m.group(1), m.group(2)) for m in CARD_HEAD.finditer(txt)]
    for i, (st, cid, head) in enumerate(pos):
        en = pos[i + 1][0] if i + 1 < len(pos) else len(txt)
        block = txt[st:en]

        def field(name):
            m = re.search(r"^(?:- )?%s:\s*(.*?)$" % name, block, re.M)
            return m.group(1).strip() if m else ""
        tier = (re.search(r"tier:?\s*(\d)", head) or [None, "3"])[1]
        slide = (re.search(r"slide:?\s*(\d+)", head) or [None, None])[1]
        fmt = (re.search(r"·\s*(short|mc|scenario|list|paired|explain|contrast)\b", head) or [None, "short"])[1]
        after = re.findall(r"[A-Z]+\d+-[A-Za-z]?\d+", field("After"))
        # 11-19-26: two cards carried the layout's own words as their probe ("a cue-free stem → ...") and the page posed
        # "Probe · a cue-free stem" with no question. A probe with no question of its own is no probe.
        probe = field("Probe")
        pstem = probe.split("\u2192")[0].strip()
        if probe.count("\u2192") >= 2:
            # 11-19-26: three probes were written `case \u2192 question? \u2192 answer`; the stem was read to the first arrow
            # and the page posed the case with its question cut off ("also didn't print next Q")
            segs = [x.strip() for x in probe.split("\u2192")]
            probe = ": ".join(segs[:-1]) + " \u2192 " + segs[-1]
            pstem = probe.split("\u2192")[0].strip()
        if re.match(r"(?i)(a |the )?cue-free (stem|question)\b", pstem) or len(re.sub(r"[^A-Za-z]", "", pstem)) < 12 or "?" not in pstem:
            probe = ""          # a probe is worded as a question; one that asks nothing is not posed
        cards.append({"id": cid, "tier": int(tier), "slide": int(slide) if slide else None, "format": fmt,
                      "q": field("Q"), "a": field("A"), "src": field("Source"), "probe": probe,
                      "trap": field("Trap"), "options": field("Options"), "match": field("Match"), "after": after,
                      "concept": field("Concept") or cid, "framework": field("Framework") or None,
                      "cue_free": bool(probe)})
    lists = {}
    for h in re.findall(r"^## (.+)$", txt, re.M):
        lists[h.strip()] = True
    terms = []
    m = re.search(r"^## Terms.*?$(.*?)(?=^## |\Z)", txt, re.S | re.M)
    if m:
        terms = [l.strip("- ").strip() for l in m.group(1).splitlines() if l.strip().startswith("-")]
    return cards, terms


def card_text(c, with_key=True):
    L = ["id: %s" % c["id"], "tier: %d" % c["tier"], "format: %s" % c["format"], "slide: %s" % (c["slide"] or "none"),
         "Q: %s" % c["q"]]
    if c["options"]:
        L.append("Options: %s" % c["options"])
    if with_key:
        L += ["A: %s" % c["a"], "Source: %s" % c["src"]]
        if c["probe"]:
            L.append("Probe: %s" % c["probe"])
        if c["trap"]:
            L.append("Trap: %s" % c["trap"])
    return "\n".join(L)


# ---------------------------------------------------------------- the session

class Session:
    def __setstate__(self, d):
        """A session taken up again grades by the register as it stands on disk, not the one it was saved with
        (11-19-26: a changed grading rule did not reach his open session through a restart)."""
        self.__dict__.update(d)
        try:
            self.reg = register_text()
            self.standing = standing_text(self.reg, self.mode, self.box.overlay, self.box.brief)
        except BaseException:
            pass

    def __init__(self, box, model, window, today=None, unit=None, mode=None, rows=True):
        self.box, self.model, self.window = box, model, window
        # every call to the model is kept as one line: what it was given and what it said. The rows are what a
        # tutor adapter is fitted from (context distillation); the file holds keys and is handed over unread.
        self.rows_path = os.path.join(box.path, "tutor_rows.jsonl") if rows else None
        self.reg = register_text()
        self.today = today or dt.date.today()
        self.mode = (mode or box.mode).lower()
        if self.mode not in MODES:
            self.mode = "study"
        self.unit = unit or box.unit
        self.units = self.scope(unit)      # v0.11: a study session with no unit named runs over every unit of the box
        self.unit = self.units[0]
        self.events, self.problems = (analyze.load(box.log) if os.path.isfile(box.log) else ([], []))
        self.sid = "s%d" % (len({e.get("session") for e in self.events if e.get("session")}) + 1)
        self.cfg = dict(analyze.DEFAULTS)
        self.cfg.update((box.overlay or {}).get("thresholds", {}))
        self.history = []          # messages for the model, this session
        self.shown = []            # (who, text, slide) for the surface
        self.open = None           # {"card": c, "stage": ..., "probe": bool, "presentation": ...}
        self.gate_open = False
        self.waived = []
        self.posed = 0
        self.missed = []           # card ids missed this session, in order, not yet returned
        self.since_miss = {}       # card id -> set of other ids attempted since its miss
        self.returned = set()
        self.confusions = {}
        self.parked = []
        self.teach_pending = None  # card id awaiting explain-back
        self.recall_due = []       # (card id, posed-count when due)
        self.locate_pending = None
        self.locate_card = None
        self.ending = False
        self.end_queue = []
        self.closed = False
        self.new_cards = []
        self.returns = {}          # card id -> times it came back this session; two, then the end-of-session pass
        self.again_n = {}          # card id -> times asked again at once since its last right answer (v0.12)
        self.locate_again = False  # the card behind the open locate question was missed and is asked again after it
        self.wording_close = []    # cards answered right in the learner's own words: once more in the end-of-session pass
        self.practice = None       # the practice set in progress
        self.locate_claim = ""
        self.scored = {}           # an answer, flattened -> the card it was scored on: the word-for-word repeat check
        self.load_bank()
        self.name_from_log()
        self.attempted_ids = set()
        self.review_left = 0
        self.standing = standing_text(self.reg, self.mode, box.overlay, box.brief)
        self.problem_lines = []

    def scope(self, unit, keep=None):
        """The units a session runs over: the one named; else, in study mode, every unit the box was made for, since an
        exam covers them together; else the unit already open, or the box's first."""
        if unit:
            return [unit]
        us = self.box.units()
        if self.mode == "study" and len(us) > 1:
            return us
        return [keep or self.box.unit]

    def load_bank(self):
        """Every unit's bank, each card marked with its unit, and the weights."""
        self.cards, self.terms, self.bank_paths = [], [], {}
        for u in self.units:
            bp = self.box.find(u, "bank")
            if bp:
                cs, ts = parse_bank(bp)
                for c in cs:
                    c["unit"] = u
                self.cards += cs
                self.terms += ts
                self.bank_paths[u] = bp
        self.bank_path = self.bank_paths.get(self.units[0])
        self.by_id = {c["id"]: c for c in self.cards}
        # Match lines written for a deck after it was made live beside it, in the set's match.json: card id -> the line
        try:
            extra = json.load(open(os.path.join(self.box.path, "match.json"), encoding="utf-8"))
            for cid, line in extra.items():
                if cid in self.by_id and line and not self.by_id[cid].get("match"):
                    self.by_id[cid]["match"] = line
        except (OSError, ValueError):
            pass
        self.weigh()

    def weigh(self):
        """Each card's weight, by code, from what the box holds; no model is asked. The parts, each 0 to 1:
        tier (the bank's own: 1 flagged by the instructor or the syllabus, 2 stayed on longest, 3 slide text alone);
        dwell (the seconds the card's slide was up, against the unit's longest, where the transcript carries slide headings);
        said (the lecture's timed lines that carry two of the card's less common words); flag (one of those lines, or a
        line said over the slide, says it will be asked); both (an assigned reading in the box carries one of the card's
        two-word phrases); repeat (another unit's slides do). A card whose own slide says it is not on the exam is held back. The shares are WEIGHTS."""
        b = self.box
        self.shares = dict(WEIGHTS)
        for k, v in ((b.overlay or {}).get("weights") or {}).items():
            if k in self.shares and isinstance(v, (int, float)):
                self.shares[k] = float(v)
        tot = sum(self.shares.values()) or 1.0
        # the readings that are weighed: the ones the course assigns, where a list names them and the box holds one; else all held
        names, _, sure = b.assigned_readings()
        assigned = [f for f in (b.reading_match(nm) for nm in names) if f] if sure else []
        prep = lambda txt: (" " + flat(txt) + " ", set(flat(txt).split()))
        readings = [(os.path.basename(rp),) + prep(b.text_of(rp)) for rp in (assigned or b.reading_files())]
        others = {u: prep("\n".join(b.slide_pages(u).values())) for u in b.units()}
        df = {}
        for c in self.cards:
            c["_w"] = content_words(c["q"] + " " + c["a"])
            for w in c["_w"]:
                df[w] = df.get(w, 0) + 1
        common = max(2, int(0.1 * len(self.cards)))
        by_word = set((b.overlay or {}).get("held") or [])
        self.basis = {}
        said_anywhere = [x for v in b.units() if not re.match(r"R\d+$", v) for x in b.lecture(v)["lines"]]
        for u in self.units:
            lec = b.lecture(u)
            if re.match(r"R\d+$", u):
                self.basis[u] = "%s: a reading (%s); its cards rest on tier and on whether a lecture or a slide in the box carries them too." % (u, os.path.basename(b.reading_of(u) or "no file"))
            elif not lec["file"]:
                self.basis[u] = "%s: no transcript in the box, so nothing said in lecture is weighed; its cards rest on tier, readings and repeats." % u
            elif lec["anchored"]:
                self.basis[u] = "%s: transcript %s, with slide headings; time on each slide is weighed." % (u, b.lecture_length(u) or "with no times")
            elif lec["placed"]:
                f = lec.get("follow") or {}
                self.basis[u] = ("%s: transcript %s, followed along the slides by the model in %s moves, %s of them checked against the slide's own words; "
                                 "what was said from each slide and about how long is weighed." % (u, b.lecture_length(u) or "with no times", f.get("moves"), f.get("found")))
            else:
                self.basis[u] = "%s: transcript %s, with no slide headings, so the slide each line was said from is not known; the lines said are weighed. `follow %s` has the model follow the lecture along the slides." % (u, b.lecture_length(u) or "with no times", u)
        for c in self.cards:
            u = c.get("unit", self.unit)
            lec = b.lecture(u)
            words = [w for w in c.pop("_w") if df.get(w, 0) <= common]
            ph, terms = phrases(c["q"]) | phrases(c["a"]), [w for w in words if len(w) >= 9]
            need = 2 if len(words) >= 3 else 1
            hit = (lambda low: sum(1 for w in words if w in low) >= need) if words else (lambda low: False)
            is_r = bool(re.match(r"R\d+$", u or ""))
            said_lines = [x for x in (said_anywhere if is_r else lec["lines"]) if hit(x[3])]
            over = [x for x in lec["lines"] if x[2] == c["slide"]] if ((lec["anchored"] or lec["placed"]) and c["slide"]) else []
            longest = max((v["sec"] for v in lec["slides"].values()), default=0)
            sec = lec["slides"].get(c["slide"], {}).get("sec", 0) if c["slide"] else 0
            said_n = len(said_lines) or (1 if (lec["file"] and re.search(r"\[\d+:\d\d", c["src"])) else 0)
            parts = {"tier": {1: 1.0, 2: 0.6}.get(c["tier"], 0.2),
                     "dwell": (sec / longest) if longest else 0.0,
                     "said": min(1.0, said_n / 4.0),
                     "flag": 1.0 if any(FLAG.search(x[3]) for x in said_lines + over) else 0.0}
            shared = lambda text: next((x for x in sorted(ph) if (" " + x + " ") in text), "")
            both = ["%s (\"%s\")" % (os.path.splitext(name)[0].split(" \u2014 ")[0][:40], shared(text)) for name, text, toks in readings if carries(ph, terms, text, toks)]
            rep_ = ["%s (\"%s\")" % (v, shared(text)) for v, (text, toks) in others.items() if v != u and carries(ph, terms, text, toks)]
            if is_r:      # for a reading's card the second source is the lecture side: a slide of any lecture unit
                both, rep_ = ["the slides of " + x for x in rep_], []
            parts["both"] = 1.0 if both else 0.0
            parts["repeat"] = 1.0 if rep_ else 0.0
            st = b.slide_text(u, c["slide"])
            c["held"] = bool(st and NOT_ASKED.search(st))
            # HELD BY THE LEARNER: the set's overlay
            # lists card ids under "held". A card there is not asked, new, again, or in the end pass. The bank keeps it.
            if c["id"] in by_word:
                c["held"] = True
            c["weight"] = round(sum(self.shares[k] * parts[k] for k in parts) / tot, 3)
            why = ["tier %d" % c["tier"]]
            if sec:
                why.append("%s%d:%02d on its slide" % ("about " if lec["placed"] else "", sec // 60, sec % 60))
            if said_n:
                why.append("%d lecture line%s" % (said_n, "" if said_n == 1 else "s"))
            if parts["flag"]:
                why.append("said it will be asked")
            if both:
                why.append("in " + "; ".join(both[:2]))
            if rep_:
                why.append("also in " + ", ".join(rep_))
            c["why"] = ", ".join(why)

    def unit_need(self):
        """How each unit is going, from the log: 1 where it is going well or too little is known, up to 2 where every
        attempt missed. A unit's weights are multiplied by it, so a weak unit's cards come sooner."""
        out, sc = {}, {"correct": 1, "partial": 0.5}
        for u in self.units:
            a = [e for e in self.events if e.get("type") == "attempt" and e.get("unit") == u and e.get("stage") not in ("probe", "again")]
            if len(a) >= self.cfg["min_n_tentative"]:
                out[u] = 2.0 - sum(sc.get(e.get("verdict"), 0) for e in a) / len(a)
        return out

    def order_line(self):
        held = [c["id"] for c in self.cards if c.get("held")]
        used, F = self.forecast_state()
        how = ("by weight and by the forecast of each answer, which has held on %d answers (skill %.2f)" % (F["n"], F["skill"]) if used else
               "by weight, raised for a unit going badly. The forecast of each answer is logged and not yet used: %s" % (
                   "%d answer%s so far, skill %s; it needs 30 answers and skill above 0" % (F.get("n", 0), "" if F.get("n", 0) == 1 else "s", "%.2f" % F["skill"] if F.get("skill") is not None else "not known")))
        L = ["Order: " + how + ". " + " ".join(self.basis[u] for u in self.units if u in self.bank_paths)]
        if held:
            L.append("Held back, %d: by the learner's word in the set's held list, or the card's own slide says it is not on the exam (%s)." % (len(held), ", ".join(held)))
        L.append("Say `weights` for the list, `practice` for a set in the quiz's form.")
        return "\n".join(L)

    def print_weights(self):
        if not self.cards:
            return "No cards are loaded."
        L = ["Weights, by code, from what the box holds. Shares: " + ", ".join("%s %d%%" % (k, round(100 * v / (sum(self.shares.values()) or 1))) for k, v in self.shares.items()) + "."]
        L += [self.basis[u] for u in self.units if u in self.basis]
        need = self.unit_need()
        if need:
            L.append("How the units are going, from the log (1 well, 2 every attempt missed): " + ", ".join("%s %.2f" % kv for kv in sorted(need.items())))
        rows = sorted((c for c in self.cards if not c.get("held")), key=lambda c: -c.get("weight", 0))
        L += ["%s · slide %s · %.2f · %s" % (c["id"], c["slide"] or "none", c["weight"], c["why"]) for c in rows[:20]]
        if len(rows) > 20:
            L.append("... and %d more, down to %.2f." % (len(rows) - 20, rows[-1]["weight"]))
        held = [c["id"] for c in self.cards if c.get("held")]
        if held:
            L.append("Held back (slide says not on the exam): " + ", ".join(held))
        return "\n".join(L)

    def reading_lines(self, text, budget=900):
        """Lines of the readings in the box that carry two or more of a text's words, with the file's name. Mechanical."""
        words = content_words(text)
        if not words:
            return ""
        hits = []
        for rp in self.box.reading_files():
            name = os.path.basename(rp)
            for l in self.box.text_of(rp).split("\n"):
                l = re.sub(r"\s+", " ", l).strip()
                low = l.lower()
                n = sum(1 for w in words if w in low)
                if len(l) > 30 and n >= min(2, len(words)):
                    hits.append((-n, len(hits), "%s: %s" % (name, l[:300])))
        hits.sort()
        out, used = [], 0
        for _, _, l in hits:
            if used + len(l) > budget:
                break
            out.append("- " + l)
            used += len(l)
        return "\n".join(out)

    def searched_line(self, unit):
        """What the runner searched for a claim and what it could not, in its own words, printed once (11-10-26: a claim the
        learner placed in lecture was called not found while no transcript was held)."""
        b, held, lack = self.box, [], []
        for kind, label in (("slides", "the slide text"), ("transcript", "the lecture transcript")):
            (held if b.find(unit, kind) else lack).append(label)
        (held if b.reading_files() else lack).append("the readings")
        s = ("Searched: %s." % ", ".join(held)) if held else ("Nothing is held for %s to search." % unit)
        if lack:
            s += " Not in the box for %s, so not searched: %s. A claim from there is not ruled out here; it is not confirmed." % (unit, ", ".join(lack))
        return s

    def name_from_log(self):
        """A card's concept and framework as the log already names them, so the analyzer's groupings hold across sessions."""
        for e in self.events:
            if e.get("type") == "attempt" and e.get("item") in self.by_id:
                c = self.by_id[e["item"]]
                if e.get("concept") and c["concept"] == c["id"]:
                    c["concept"] = str(e["concept"])
                if e.get("framework") and not c.get("framework"):
                    c["framework"] = str(e["framework"])

    # ---- log
    def log(self, e):
        e = dict(e)
        e.setdefault("session", self.sid)
        e.setdefault("t", now_iso())
        with open(self.box.log, "a", encoding="utf-8") as f:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
        e["_seq"] = len(self.events)
        self.events.append(e)

    def R(self):
        return analyze.build([dict(e) for e in self.events], self.cfg, self.today,
                             analyze.parse_date(self.box.exam) if self.box.exam else None)

    def say(self, text, slide=None, who="runner"):
        self.shown.append({"who": who, "text": text, "slide": slide, "t": now_iso()})
        return text

    # ---- open
    def materials_check(self):
        b = self.box
        present, missing, note = [], [], []
        if b.exam:
            present.append("dates (manifest: \"exam: %s\")" % b.exam)
        elif self.mode == "study":
            missing.append("dates")
        syl = b.find(self.unit, "syllabus")
        if syl:
            t = read_text(syl)
            present.append("syllabus (%s: \"%s\")" % (os.path.basename(syl), first_line(t))) if t else missing.append("syllabus (%s: could not be read)" % os.path.basename(syl))
        else:
            missing.append("syllabus")
        for u in self.units:
            if re.match(r"R\d+$", u):       # a reading studied as a unit: its file and its bank, no slides and no lecture
                rp = b.reading_of(u)
                if rp and b.text_of(rp).strip():
                    present.append("%s reading (%s: \"%s\")" % (u, os.path.basename(rp), first_line(b.text_of(rp))))
                else:
                    missing.append("%s reading (%s)" % (u, "the manifest names no file for it" if not rp else "%s: could not be read as text" % os.path.basename(rp)))
                if u in self.bank_paths:
                    present.append("bank (%s: %d cards)" % (os.path.basename(self.bank_paths[u]), sum(1 for c in self.cards if c.get("unit") == u)))
                elif self.mode != "ponder":
                    missing.append("bank for %s (the pass can write cards from the reading)" % u)
                continue
            for kind, label in (("slides", "%s slide text" % u), ("transcript", "%s transcript" % u), ("notes", "%s notes" % u)):
                p = b.find(u, kind)
                if p:
                    t = read_text(p)
                    if t and t.strip():
                        present.append("%s (%s: \"%s\")" % (label, os.path.basename(p), first_line(t)))
                    else:
                        missing.append("%s (%s: could not be read as text)" % (label, os.path.basename(p)))
                elif kind == "transcript" and b.find(u, "recording"):
                    missing.append("%s (a recording is boxed; the runner cannot play it)" % label)
                elif kind == "notes":
                    note.append("%s: none boxed; present only if the learner took none" % label)
                else:
                    missing.append(label)
            if u in self.bank_paths:
                present.append("bank (%s: %d cards)" % (os.path.basename(self.bank_paths[u]), sum(1 for c in self.cards if c.get("unit") == u)))
            elif self.mode != "ponder":
                missing.append("bank for %s (the lecture pass can build one from the raw materials)" % u)
        # v0.11: the readings the course assigns are named, each as held or missing, before any card (the quiz of
        # 11-10-26 drew 9 of 20 questions from readings the box did not hold, and nothing had said so)
        names, where, sure = b.assigned_readings()
        matched = set()
        for nm in names:
            f = b.reading_match(nm)
            if f:
                matched.add(f)
                present.append("reading: %s (%s: \"%s\"; named by %s)" % (nm, os.path.basename(f), first_line(b.text_of(f)), where))
            elif sure:
                missing.append("reading: %s (not in the box)" % nm)
            else:
                note.append("reading, perhaps: %s (%s; not in the box)" % (nm, where))
        extra = [os.path.basename(f) for f in b.reading_files() if f not in matched]
        if extra:
            note.append("readings in the box that no list names: " + "; ".join(extra))
        if not names:
            note.append("assigned readings: not known (%s)" % where)
        return {"present": present, "missing": missing, "waived": list(self.waived), "note": note}

    def check_lines(self, m):
        return ("present: %s\nmissing: %s\nwaived:  %s\nnote:    %s" % (
            " · ".join(m["present"]) or "nothing", " · ".join(m["missing"]) or "nothing",
            " · ".join(m["waived"]) or "none yet", " · ".join(m["note"]) or "none"))

    def open_session(self):
        m = self.materials_check()
        meta = {"type": "meta", "date": self.today.isoformat(), "register": register_version(self.reg), "mode": self.mode, "course": self.box.course,
                "unit": self.unit, "exam": self.box.exam, "runner": VERSION, "model": getattr(self.model, "label", "?"),
                "materials": {"present": m["present"], "missing": m["missing"], "waived": m["waived"]},
                "note": "; ".join(m["note"])}
        prev = sorted({str(e.get("unit")) for e in self.events if e.get("type") == "attempt" and e.get("unit") and str(e.get("unit")) not in self.units})
        if prev:
            meta["prev_unit"] = prev[-1]
        if len(self.units) > 1:
            meta["note"] = (meta["note"] + "; " if meta["note"] else "") + "scope: units " + ", ".join(self.units)
        self.log(meta)
        out = [self.check_lines(m)]
        regs = (self.box.overlay or {}).get("register") or {}
        out.append("open check: brief read %s · overlay read %s · standing rules: %s" % (
            "yes" if self.box.brief else "no", "yes" if regs else "no",
            " · ".join('"%s"' % v for v in regs.values()) or "none"))
        out.append("mode %s · unit %s · model %s · the runner picks the cards · window %s tokens" % (
            self.mode, ", ".join(self.units), getattr(self.model, "label", "?"),
            "{:,}".format(self.window)))
        hold = self.run_gate(m)
        if hold:
            out.append(hold)
        else:
            self.gate_open = True
            out.append(self.first_items())
        return self.say("\n\n".join(out))

    def run_gate(self, m):
        unwaived = [x for x in m["missing"] if x not in self.waived]
        R = self.R()
        if self.mode == "study":
            if unwaived:
                self.log({"type": "signal", "kind": "gate_hold", "concept": "all",
                          "note": "study gate closed: " + "; ".join(unwaived)})
                return ("The study gate is closed. Missing: %s.\nWaive an item by name (\"waive <item>\") or add it to the box; "
                        "learn and ponder are open. Nothing opens on silence." % "; ".join(unwaived))
        elif self.mode == "learn":
            if unwaived:
                g = R["gate"]
                if g.get("learn_stall"):
                    self.log({"type": "signal", "kind": "stall", "concept": "all", "note": "; ".join(unwaived)})
                    return ("Refusing to continue learn mode for %s.\nNeeded: %s.\nKnown from the log: %s at box 3+ on %s top cards.\n"
                            "An override needs a reason the runner can restate as valid; say it and wait." % (
                                self.unit, "; ".join(unwaived), g.get("prev_unit"), g.get("prev_known")))
                self.log({"type": "signal", "kind": "gate_hold", "concept": "all",
                          "note": "learn: %s materials missing: %s; prior unit not shown known" % (self.unit, "; ".join(unwaived))})
                return ("Learn mode for %s cannot run: missing %s. The prior unit is not shown known from the log, so study "
                        "on it is offered instead (\"study <unit>\"), or waive each missing item by name." % (self.unit, "; ".join(unwaived)))
        else:
            srcs = [x for x in m["present"] if "slide" in x or "transcript" in x or "notes" in x]
            if not srcs:
                return "Ponder has no sources open for %s: nothing was found to read from. Add the unit's materials to the box." % self.unit
        return None

    def first_items(self):
        if self.mode == "ponder":
            return "Ponder is open on %s. Say what you are holding; the sources are open." % self.unit
        if not self.cards:
            return "No bank for %s is in the box. Say \"pass %s\" to build one from the raw materials, or box a bank." % (self.unit, self.unit)
        lead = (self.order_line() + "\n\n") if self.mode == "study" else ""
        R = self.R()
        seen = {k for k, it in R["items"].items() if k in self.by_id and it["attempts"]}
        # 11-23-26: a crash course is one pass, and each
        # new session of one was spending up to five cards on reviews of what was last answered days before.
        if seen and self.sid != "s1" and not self.crash():
            revs = sorted(seen, key=lambda k: (R["items"][k]["last_date"] or "", k))
            self.review_left = min(5, max(3, min(5, len(revs))))
            self.review_set = revs[:self.review_left]
        else:
            self.review_set = []
        return lead + self.pose(self.pick())

    # ---- dispatch
    def box_of(self, cid, R=None):
        R = R or self.R()
        it = R["items"].get(cid)
        return (it["box"], it["retired"], it["last_date"]) if it else (0, False, None)

    def grader_check(self, n=10):
        """Whether the grader gives the same verdict twice (v0.13). Up to n logged answers, the latest first, one per
        card, are each graded twice more from a clean conversation, as a first asking of the card. Nothing is scored and
        no box moves. Reported: how often the two new verdicts agree, Cohen's kappa for them (agreement beyond what the
        mix of verdicts gives by chance), and how often a new verdict matches the one in the log. It grades without the
        runner's second looks, so it measures the model's own steadiness, which is what those guards exist to cover."""
        rows, seen = [], set()
        for e in reversed(self.events):
            if e.get("type") == "attempt" and e.get("stage") in ("cold", "retry", "review") and e.get("item") in self.by_id \
                    and e.get("item") not in seen and len(flat(e.get("answer") or "")) >= 4 and "no_answer" not in (e.get("error") or []):
                seen.add(e["item"]); rows.append(e)
            if len(rows) >= n:
                break
        if not rows:
            return self.say("No logged answer to check the grader on yet.")
        norm = lambda v: {"correct": "correct", "partial": "partial"}.get(v, "wrong")
        keep = (self.history, self.open, self.unit, getattr(self, "last_latency", None))
        out = []
        try:
            for e in rows:
                c = self.by_id[e["item"]]
                self.unit = c.get("unit", self.unit)
                sys_ = (self.standing + "\n\nOPEN CARD\n" + card_text(c) + "\nEND CARD" + self.files_line() +
                        "\nThe runner has checked that this message repeats no answer scored on another card: never reply `confusion`."
                        "\nThe runner has just posed this card's Q to the learner. The learner's message is the reply to it: an attempt at this card.")
                st = self.box.slide_text(self.unit, c["slide"])
                if st:
                    sys_ += "\n\nSLIDE %s TEXT\n%s\nEND SLIDE" % (c["slide"], st)
                sys_ += self.question_sources(e["answer"])
                rl = self.reading_lines(c["q"] + " " + c["a"] + " " + e["answer"])
                if rl:
                    sys_ += "\n\nREADING LINES\n%s\nEND READING LINES" % rl
                two = []
                for _ in (0, 1):
                    self.history, self.open = [], {"card": c, "stage": "check"}
                    two.append(norm(self.read_verdict(self.ask_model(sys_, e["answer"]))[0]))
                out.append((e["item"], norm(e.get("verdict")), two[0], two[1]))
        except Exception as ex:
            return self.say("The grader check stopped: %s" % ex)
        finally:
            self.history, self.open, self.unit, self.last_latency = keep
        N = len(out)
        agree = sum(1 for r in out if r[2] == r[3]) / N
        cats = ("correct", "partial", "wrong")
        pe = sum((sum(1 for r in out if r[2] == k) / N) * (sum(1 for r in out if r[3] == k) / N) for k in cats)
        kappa = round((agree - pe) / (1 - pe), 3) if pe < 1 else None
        with_log = sum((r[1] == r[2]) + (r[1] == r[3]) for r in out) / (2.0 * N)
        differ = [r[0] for r in out if r[2] != r[3]]
        self.log({"type": "reliability", "date": self.today.isoformat(), "model": getattr(self.model, "label", "?"), "n": N,
                  "agree": round(agree, 3), "kappa": kappa, "with_log": round(with_log, 3), "differ": differ})
        return self.say("Grader check on %d logged answer%s, each graded twice more: the two verdicts were the same on %d (%.0f%%)%s; "
                        "a new verdict matched the one in the log %.0f%% of the time.%s%s" % (
                            N, "" if N == 1 else "s", N - len(differ), 100 * agree,
                            ", kappa %.2f" % kappa if kappa is not None else ", kappa not defined (every verdict was the same one)",
                            100 * with_log, " Differed on: %s." % ", ".join(differ) if differ else "",
                            " Under 20 answers this is a first look and not a measurement." if N < 20 else ""))

    def predict(self, c, stage):
        """Before a card is posed: the chance it is answered right, from this learner's own log and nothing else. A first
        asking is forecast from how first askings have gone: all of them, then the card's unit, then its framework, each
        level pulled toward the one above it where it holds few answers. A later asking is forecast from how later askings
        have gone for cards whose last scored answer was the same as this card's. Answers given at once after a correction
        are no part of it. The number does two jobs. It orders the deck: a card likely to be tested and unlikely to be
        answered comes first. And it is logged with the answer that follows, so the forecast is checked against what
        happened, in order, on answers it had not seen (analyze.py: the forecast check)."""
        sc = {"correct": 1.0, "partial": 0.5}
        A = [e for e in self.events if e.get("type") == "attempt" and e.get("stage") in ("cold", "retry", "review")]
        rate = lambda rows, parent, k=4.0: (sum(sc.get(e.get("verdict"), 0.0) for e in rows) + k * parent) / (len(rows) + k)
        if stage == "cold":
            cold = [e for e in A if e["stage"] == "cold"]
            p = rate(cold, 0.5)
            p = rate([e for e in cold if e.get("unit") == c.get("unit")], p)
            if c.get("framework"):
                p = rate([e for e in cold if e.get("framework") == c["framework"]], p)
            return round(p, 3)
        p = rate([e for e in A if e["stage"] != "cold"], rate(A, 0.5))
        mine = [e for e in A if e.get("item") == c["id"]]
        if mine:
            last, prev, same = mine[-1].get("verdict"), {}, []
            for e in A:
                if e["stage"] != "cold" and prev.get(e.get("item")) == last:
                    same.append(e)
                prev[e.get("item")] = e.get("verdict")
            p = rate(same, p)
        return round(p, 3)

    def forecast_state(self):
        """Whether the forecast has earned a say in the order: it is used only once the log holds 30 answers that carry
        a forecast and its skill over the running share of right answers is above zero. Until then it is logged and
        checked, and the order is the weights', raised for a unit going badly. (Replayed over the one real log there was
        on 11-11-26, 28 answers, its skill was -0.07: it knew no more than the running share.)"""
        F = self.R()["stats"].get("forecast") or {}
        used = bool(F.get("n", 0) >= 30 and (F.get("skill") or 0) > 0)
        return used, F

    def eligible_new(self):
        """The next card not yet attempted. In study the heaviest first, a unit's weights raised where the log shows the
        unit going badly, the bank's order among equals; in learn the bank's order, which is the lecture's. A card held
        back by its own slide is not posed."""
        done = self.attempted_ids | {k for k, it in self.R()["items"].items() if it["attempts"]}
        recent = [e.get("unit") for e in self.events if e.get("type") == "attempt" and e.get("stage") in ("cold", "retry", "review")][-2:]
        use_fc = self.mode == "study" and self.forecast_state()[0]
        need = self.unit_need() if (self.mode == "study" and not use_fc) else {}
        best, bk = None, None
        for i, c in enumerate(self.cards):
            if c["id"] in done or c["id"] in self.parked or c.get("held"):
                continue
            if any(a not in done for a in c["after"]):
                continue
            if self.mode != "study":
                return c["id"]
            # v0.13: how likely it is to be tested, times how unlikely it is to be answered, once the forecast has earned
            # it (forecast_state); until then the weight, raised for a unit going badly. A third card in a row from one
            # unit gives way a little, so the units are mixed where their cards are near in priority.
            pr = c.get("weight", 0) * (2.0 * (1.0 - self.predict(c, "cold")) if use_fc else need.get(c.get("unit"), 1.0))
            if len(self.units) > 1 and len(recent) == 2 and recent[0] == recent[1] == c.get("unit"):
                pr *= 0.85
            key = (-round(pr, 3), i)
            if bk is None or key < bk:
                best, bk = c["id"], key
        return best

    def is_held(self, cid):
        """A card no longer asked: held back, or gone from the bank."""
        c = self.by_id.get(cid)
        return c is None or bool(c.get("held"))

    def eligible_return(self):
        for cid in self.missed:
            if cid in self.returned or cid in self.parked or self.is_held(cid):
                continue
            if self.returns.get(cid, 0) >= (1 if self.crash() else 2):
                continue        # back twice already: it waits for the end-of-session pass, so one card cannot hold the session
            if len(self.since_miss.get(cid, ())) >= 3:
                return cid
        return None

    def due_from_log(self):
        R = self.R()
        q = analyze.build_queue(R, self.today, analyze.parse_date(self.box.exam) if self.box.exam else None)
        for r in q:
            cid = r["item"]
            if r["due_now"] and not self.is_held(cid) and cid not in self.attempted_ids and cid not in self.parked and r["box"] >= 3:
                return cid
        return None

    def pick(self):
        d = getattr(self, "descent", None)
        if d and not self.ending:
            # inside a concept: the cards its account left out, in the map's order, and nothing else
            while d["queue"]:
                cid = d["queue"].pop(0)
                if not self.is_held(cid):
                    seen = any(e.get("type") == "attempt" and e.get("item") == cid for e in self.events)
                    return {"card": self.by_id[cid], "stage": "retry" if seen else "cold"}
            return None
        if getattr(self, "review_set", None):
            cid = self.review_set.pop(0)
            return {"card": self.by_id[cid], "stage": "review"}
        for cid, due_at in list(self.recall_due):
            if self.is_held(cid):
                self.recall_due.remove((cid, due_at)); continue
            if self.posed >= due_at:
                self.recall_due.remove((cid, due_at))
                return {"card": self.by_id[cid], "stage": "retry", "presentation": "source_first"}
        if self.ending:
            while self.end_queue:
                cid = self.end_queue.pop(0)
                if not self.is_held(cid):
                    return {"card": self.by_id[cid], "stage": "retry"}
            return None
        want_return = (self.posed % 2 == 1)
        r, n = self.eligible_return(), self.eligible_new()
        d = self.due_from_log()
        if want_return and r:
            return {"card": self.by_id[r], "stage": "retry"}
        if n:
            st = "cold"
            # v0.13: learn is the mode that teaches. Every new card there is asked first and then taught from the source;
            # before, teaching began only once cold accuracy fell under 35%, so a learn session was a quiz.
            return {"card": self.by_id[n], "stage": st, "teach": self.mode == "learn" or self.teach_now()}
        if r:
            return {"card": self.by_id[r], "stage": "retry"}
        if d:
            return {"card": self.by_id[d], "stage": "retry"}
        return None

    def teach_now(self):
        cold = [e for e in self.events if e.get("type") == "attempt" and e.get("stage", "cold") == "cold"]
        if len(cold) < self.cfg["min_n_tentative"]:
            return False
        sc = {"correct": 1, "partial": 0.5}
        acc = sum(sc.get(e.get("verdict"), 0) for e in cold) / len(cold)
        return acc < self.cfg["cold_low"]

    def pose(self, item):
        if item is None and getattr(self, "descent", None) and not self.ending:
            return self.descent_next()
        if item is None:
            if self.ending:
                return self.finish()
            return self.say("The queue for %s is empty: every card is attempted, parked or waiting its lag. Say end, or a mode word." % ", ".join(self.units))
        c = item["card"]
        if item["stage"] in ("cold", "retry", "review"):
            item["predicted"] = self.predict(c, item["stage"])     # logged with the answer, so the forecast can be checked
        self.open = item
        self.unit = c.get("unit", self.unit)     # the open card's unit: its slides, its files, its source lines
        self.posed += 1
        for k in self.since_miss:
            if k != c["id"]:
                self.since_miss[k].add(c["id"])
        if c["id"] in self.missed and item["stage"] == "retry":
            self.returned.add(c["id"])
            self.returns[c["id"]] = self.returns.get(c["id"], 0) + 1
        extra = ""
        # The reminder to say `log` every tenth card is the terminal's; on the page the record is under where it stands
        if self.posed % 10 == 0 and getattr(self, "surface", "page") == "terminal":
            extra = "Say log to print the log.\n\n"
        tag = {"review": " (review)", "retry": " (again)", "cold": "", "probe": ""}[item["stage"]]
        q = c["q"] + ("\nOptions: " + c["options"] if c["options"] else "")
        return extra + "Card %s%s · %s" % (c["id"], tag, q)

    def pose_again(self, c):
        """A missed card asked again at once, the same question, until the answer is correct.
        It is no new place in the session: nothing is counted as posed and no other card's lag moves. From the second
        time the learner is told the word that leaves it for the end, so a card the grader will not pass cannot hold
        the session."""
        self.open = {"card": c, "stage": "again"}
        self.unit = c.get("unit", self.unit)
        n = self.again_n[c["id"]] = self.again_n.get(c["id"], 0) + 1
        q = c["q"] + ("\nOptions: " + c["options"] if c["options"] else "")
        return "Card %s (again, until right%s) · %s" % (c["id"], "; say skip to leave it for the end" if n >= 2 else "", q)

    def pose_probe(self, c):
        self.open = {"card": c, "stage": "probe", "probe": True}
        self.unit = c.get("unit", self.unit)
        self.posed += 1
        stem = c["probe"].split("→")[0].strip()
        return "Probe · " + stem

    # ---- the learner's turn
    # ---- Escalate
    def capture(self, passes=3):
        """What the page has shown from three passes back to now, as text. A pass is one posing with the answer to it and
        the reply: a card asked again, and a probe, are each a pass of their own. Lines the page folds are included."""
        asked = [i for i, x in enumerate(self.shown) if x.get("who") == "learner"
                 and not re.match(r"(?i)^(escalate\b|weights$|%s$|%s$)" % (re.escape(ESC_YES), re.escape(ESC_NO)), x["text"].strip())]
        start = max(0, asked[-passes] - 1) if len(asked) >= passes else 0
        rows = self.shown[start:]
        if rows and rows[0].get("who") == "runner" and start > 0:
            # of the row before the first of the three answers, only the posing it ends with belongs to this capture
            ms = list(re.finditer(r"(?m)^(?:Card [A-Z]+\d+-[A-Za-z]?\d+|Probe \u00b7 |Practice \d+ of \d+ \u00b7 ).*$", rows[0]["text"]))
            if ms:
                rows = [dict(rows[0], text=rows[0]["text"][ms[-1].start():])] + rows[1:]
        return "\n\n".join("%s  %s\n%s" % ("LEARNER" if x.get("who") == "learner" else "KIT", x.get("t", ""), x["text"]) for x in rows)

    def escalate(self, message):
        """Escalate: the learner's message, with a capture of the last three passes. The message is never an answer: no attempt is logged and the open card stays open. The
        capture and the message are written as one row to `escalations.jsonl` in the set's folder, which wakes nothing.
        One separate model call, outside the grader and outside the conversation, answers in place: a question on the material, a disputed mark, or a fault or order for the Kit."""
        if not message:
            return self.say("Nothing was sent: write the message in the box, then press Escalate.")
        o = self.open
        cap = self.capture()
        ids = []
        for cid in re.findall(r"\b[A-Z]+\d+-[A-Za-z]?\d+\b", cap) + ([o["card"]["id"]] if o else []):
            if cid in self.by_id and cid not in ids:
                ids.append(cid)
        cards = "\n\n".join(card_text(self.by_id[c]) for c in ids[-6:])
        row = {"t": now_iso(), "session": self.sid, "message": message, "open": o and {"card": o["card"]["id"], "stage": o["stage"]},
               "state": {"posed": self.posed, "units": self.units, "cards": len(self.cards), "missed": list(self.missed)[-12:]},
               "capture": cap, "kind": None, "reply": None, "offer": None, "read": False}
        sys_ = ("You answer one message a learner sent from inside a flashcard study program, about what just happened on the "
                "page. You are not the grader and you grade nothing. You are given the page's record of the last three passes "
                "(KIT is the program, LEARNER is the learner), the cards those passes used with their keys and source lines, and "
                "the message. Decide which of three kinds the message is and write the first line as exactly one of:\n"
                "`kind: material` - a question about the subject matter. Answer it plainly and briefly. Say what the answer "
                "stands on: a card's line, quoted with its locator, where one carries it; and where none does, say in so many "
                "words that this part is from general knowledge and not from the course's lines.\n"
                "`kind: mark` - the learner holds that a mark on one of these passes was wrong. Read the learner's answer "
                "against that card's A and Source lines and say what you find, in substance. A card's point stated in the "
                "learner's own words is right; something the card's lines are silent on is not a contradiction of them. Then "
                "one line, exactly `mark: <card id> should be correct` or `mark: <card id> stands`. You change nothing.\n"
                "`kind: kit` - the message reports a fault in the program or asks for a change to it. Reply with the one line "
                "`Filed.` and nothing else: you do not diagnose, promise or explain the program.\n"
                "Write to the learner as `you`; never `the learner`, never `LEARNER`; the program is `the Kit`. Where the message asks "
                "whether an answer was right in terms of the science or the subject itself, answer that as well, apart from the "
                "card: first what the card's lines hold, then, marked as general knowledge and not from the course's lines, "
                "whether the answer is true of the subject. "
                "Never remark on the learner. No praise, no preamble, no closing line."
                "\n\nCARDS\n%s\nEND CARDS\n\nTHE PAGE, THE LAST THREE PASSES\n%s\nEND PAGE" % (cards or "none", cap[-14000:]))
        reply = ""
        try:
            m = ClaudeCLI(getattr(self.model, "name", None) or "sonnet") if isinstance(self.model, ClaudeCLI) else self.model
            m.timeout = 60          # past a minute the page says it is filed and no answer came
            reply = (m.reply(sys_, [{"role": "user", "content": message}]) or "").strip()
        except Exception as ex:
            row["error"] = str(ex)[:200]
        km = re.match(r"^\W*kind\W*:\W*(material|mark|kit)\b[^\n]*\n?", reply, re.I)
        kind = km.group(1).lower() if km else None
        body = reply[km.end():].strip() if km else reply
        offer = None
        mm = re.search(r"(?im)^\W*mark\W*:\W*([A-Z]+\d+-[A-Za-z]?\d+)\W+should be correct\W*$", body)
        if kind == "mark" and mm and mm.group(1) in self.by_id:
            last = next((e for e in reversed(self.events) if e.get("type") == "attempt" and e.get("item") == mm.group(1)
                         and e.get("session") == self.sid and e.get("verdict") != "correct"), None)
            if last:
                offer = {"item": mm.group(1), "at": last["t"]}
        # 11-23-26: an escalation on a mark is sent after the next card is already posed, so `open` named the wrong card.
        # The row also carries the card the reply ruled on, and the card last graded in this session.
        am = re.search(r"(?im)^\W*mark\W*:\W*([A-Z]+\d+-[A-Za-z]?\d+)\b", body)
        lastg = next((e for e in reversed(self.events) if e.get("type") == "attempt" and e.get("session") == self.sid), None)
        row["about"] = am.group(1) if kind == "mark" and am and am.group(1) in self.by_id else None
        row["last_graded"] = lastg and {"card": lastg.get("item"), "verdict": lastg.get("verdict"), "at": lastg.get("t")}
        body = re.sub(r"(?im)^\W*mark\W*:.*$\n?", "", body).strip()
        if kind == "kit" or not reply:
            shown = "Filed for the build. Nothing else is done with it here." if reply else "Filed. No answer came in time; the message and the capture are kept."
        elif kind == "mark":
            shown = "Filed. On the mark:\n\n" + body + ("\n\nThe mark on %s can be struck and that answer logged correct. Nothing changes without your tap." % offer["item"] if offer
                                                       else "\n\nNo mark is changed.")
        else:
            shown = "Filed. " + (body or "No answer came.")
        row.update({"kind": kind, "reply": body or None, "offer": offer})
        path = os.path.join(self.box.path, "escalations.jsonl")
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        try:
            rows = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
            kinds = {k: sum(1 for r in rows if r.get("kind") == k) for k in ("kit", "mark", "material")}
            with open(os.path.join(self.box.path, "escalations.count.txt"), "w", encoding="utf-8") as f:
                f.write("%d escalations: %d for the build, %d on a mark, %d on the material, %d unsorted; last %s\n" % (
                    len(rows), kinds["kit"], kinds["mark"], kinds["material"], len(rows) - sum(kinds.values()), rows[-1]["t"]))
        except Exception:
            pass
        self.esc_offer = offer
        return self.say(shown)

    def escalate_strike(self, offer):
        last = next((e for e in self.events if e.get("type") == "attempt" and e.get("item") == offer["item"] and e.get("t") == offer["at"]), None)
        if not last:
            return self.say("That mark was not found; nothing is changed.")
        self.log({"type": "strike", "item": offer["item"], "at": offer["at"], "note": "struck on the learner's tap after an escalation"})
        e = {k: v for k, v in last.items() if k not in ("_seq", "t", "session", "note", "wording")}
        e.update({"verdict": "correct", "error": [], "note": "corrected on the learner's tap after an escalation; the mark at %s is struck" % offer["at"]})
        self.log(e)
        cid = offer["item"]
        if cid in self.missed:
            self.missed.remove(cid)
        self.again_n.pop(cid, None)
        if self.open and self.open["card"]["id"] == cid and self.open["stage"] in ("again", "retry"):
            # the card was being asked again because of the mark now struck: it closes and the next card comes
            self.open = None
            return self.say("Struck. That answer on %s is logged correct.\n\n%s" % (cid, self.pose(self.pick())))
        return self.say("Struck. That answer on %s is logged correct." % cid)

    def last_posed(self):
        """The open card as it was last posed on the page, from its `Card ...` or `Probe \u00b7 ...` line to the end of that
        reply (the options of a choice card come with it)."""
        for x in reversed(self.shown):
            if x.get("who") != "runner":
                continue
            ms = list(re.finditer(r"(?m)^(?:Card [A-Z]+\d+-[A-Za-z]?\d+|Probe \u00b7 |Practice \d+ of \d+ \u00b7 ).*$", x["text"]))
            if ms:
                return x["text"][ms[-1].start():].strip()
        return ""

    def on_learner(self, text):
        """Whatever the runner prints while a card is open, the open question stands beneath it."""
        posed, n = self.last_posed(), len(self.shown)
        out = self.turn(text)
        if (posed and self.open is not None and self.open.get("stage") != "explain" and not self.closed and self.gate_open and len(self.shown) > n
                and self.shown[-1].get("who") == "runner" and self.last_posed() == posed
                and not self.shown[-1]["text"].rstrip().endswith(posed)):
            # nothing new was posed and the card is still open: the same question, again, as the last thing on the page
            self.shown[-1]["text"] = self.shown[-1]["text"].rstrip() + "\n\n" + posed
            out = self.shown[-1]["text"]
        return out

    def turn(self, text):
        text = (text or "").strip()
        if self.closed:
            return self.say("The session is closed. Start the runner again for the next one.")
        if not text:
            return self.say("Nothing received.")
        self.shown.append({"who": "learner", "text": text, "t": now_iso()})
        low = text.lower()
        first = low.split()[0] if low.split() else ""
        if first in MODES:
            return self.switch_mode(low)
        if low == "log":
            return self.say(self.print_log())
        if low == "end":
            return self.begin_end()
        if first == "waive":
            return self.waive(text[5:].strip())
        if first == "pass":
            return self.lecture_pass(low.split()[1].upper() if len(low.split()) > 1 else self.unit)
        if low.startswith("escalate:") or low == "escalate":
            return self.escalate(text.split(":", 1)[1].strip() if ":" in text else "")
        offer = getattr(self, "esc_offer", None)
        if offer:
            self.esc_offer = None           # an offer stands for one turn: taken, left, or passed by with an answer
            if low == ESC_YES.lower():
                return self.escalate_strike(offer)
            if low == ESC_NO.lower():
                return self.say("The mark stands as it was.")
        if first == "weights":
            # 11-19-26: one press of the button put the list on the page twice, a second apart. Asked for again with
            # nothing between, it is not printed again.
            prev = [x for x in self.shown[:-1] if x.get("who") == "runner"][-1:]
            if prev and prev[0]["text"].startswith("Weights, by code") and len(self.shown) >= 3 and self.shown[-3].get("text", "").strip().lower() == "weights":
                return self.say("The list is just above.")
            return self.say(self.print_weights())
        if first == "concepts":
            return self.descent_start(text)
        if getattr(self, "descent_pick", False):
            self.descent_pick = False
            if text.strip().upper() in self.units:
                return self.descent_start("concepts " + text.strip())
        if first == "practice":
            return self.practice_start(low)
        if first == "follow":
            return self.follow(low.split()[1].upper() if len(low.split()) > 1 else self.unit)
        if low.startswith("check grader"):
            return self.grader_check(int(low.split()[-1]) if low.split()[-1].isdigit() else 10)
        if self.practice is not None:
            return self.practice_turn(text)
        if low == "print bank":
            return self.say("The runner holds the bank and prints no key. A card's key is given after its attempt, in the correction.")
        if not self.gate_open:
            return self.say("The gate is closed. Waive a missing item by name, add it to the box, or say a mode word.")
        if self.mode == "ponder":
            return self.ponder_turn(text)
        return self.card_turn(text)

    def switch_mode(self, low):
        parts = low.split()
        mode = parts[0]
        named = parts[1].upper() if len(parts) > 1 and parts[1] != "all" else None
        was = self.mode
        self.mode = mode                      # the scope is read by the mode
        units = self.scope(named, None if (len(parts) > 1 and parts[1] == "all") else (self.unit if mode != "study" else None))
        if mode == was and units == self.units:
            return self.say("Already in %s on %s." % (mode, ", ".join(units)))
        self.log({"type": "signal", "kind": "mode", "concept": "all", "note": "%s %s" % (mode, ", ".join(units))})
        self.units, self.unit, self.open, self.gate_open, self.practice = units, units[0], None, False, None
        self.load_bank()
        self.name_from_log()
        self.standing = standing_text(self.reg, self.mode, self.box.overlay, self.box.brief)
        self.history = []
        m = self.materials_check()
        hold = self.run_gate(m)
        out = [self.check_lines(m)]
        if hold:
            out.append(hold)
        else:
            self.gate_open = True
            out.append(self.first_items())
        return self.say("\n\n".join(out))

    def waive(self, name):
        m = self.materials_check()
        hit = [x for x in m["missing"] if name and name.lower() in x.lower()]
        if not name or not hit:
            return self.say("Name the missing item to waive. Missing now: %s" % ("; ".join(m["missing"]) or "nothing"))
        self.waived += hit
        self.log({"type": "signal", "kind": "waiver", "concept": "all", "note": "; ".join(hit)})
        m = self.materials_check()
        self.log({"type": "meta", "date": self.today.isoformat(), "register": register_version(self.reg), "mode": self.mode, "course": self.box.course,
                  "unit": self.unit, "exam": self.box.exam, "materials": {"present": m["present"], "missing": m["missing"], "waived": m["waived"]},
                  "note": "revised check after a waiver"})
        hold = self.run_gate(m)
        if hold:
            return self.say(self.check_lines(m) + "\n\n" + hold)
        self.gate_open = True
        return self.say(self.check_lines(m) + "\n\nWaived: %s.\n\n%s" % ("; ".join(hit), self.first_items()))

    # ---- the model
    def ask_model(self, system, user_text, alone=False):
        """One call to the model. THE PRICE OF A CALL:
        about nine tenths of a graded answer's price was the text sent in, some 6,700 tokens written new on every call,
        because the card sat inside the system text and so no two calls began alike. Two things change that.
        The fixed lead: what is the same on every call (the standing text, and for a graded card the rules for grading any
        card) goes alone as the system text, which the service keeps and reads back at a tenth of the price; what belongs
        to this turn (the card, the stage, the slide and source lines) goes after it as the runner's own message.
        Alone: a card is graded against the card, never against the conversation, so a graded card is sent with no earlier
        turns. The conversation is still kept, and a question asked with no card open still reads it.
        RUNNER_LEAD=0 and RUNNER_ALONE=0 put either back as it was."""
        user = {"role": "user", "content": user_text}
        alone = alone and os.environ.get("RUNNER_ALONE", "1") != "0"
        msgs = ([] if alone else self.history) + [user]
        budget = self.window - tokens(system) - 1500
        while len(msgs) > 3 and sum(tokens(m["content"]) for m in msgs) > budget:
            msgs = msgs[2:]
        if sum(tokens(m["content"]) for m in msgs) > budget:
            raise RuntimeError("the open turn alone does not fit the window (%s tokens over)" % (sum(tokens(m["content"]) for m in msgs) - budget))
        lead, sent = system, msgs
        if isinstance(self.model, ClaudeCLI) and os.environ.get("RUNNER_LEAD", "1") != "0":
            for L in (getattr(self, "_lead", None), self.standing):
                if L and system.startswith(L) and system[len(L):].strip():
                    lead, sent = L, msgs[:-1] + [{"role": "runner", "content": system[len(L):].strip()}, user]
                    break
        t0 = time.time()
        raw = self.model.reply(lead, sent)
        self.last_latency = round(time.time() - t0, 1)
        reply = MARKER_LINE.sub("", raw).strip() or raw      # the runner's delimiters are not the model's to print
        self.history = (self.history[-80:] + [user] if alone else msgs) + [{"role": "assistant", "content": reply}]
        if self.rows_path:
            o = self.open
            row = {"t": now_iso(), "session": self.sid, "runner": VERSION, "register": register_version(self.reg),
                   "model": getattr(self.model, "label", "?"), "mode": self.mode, "unit": self.unit,
                   "card": o["card"]["id"] if o else None, "stage": o["stage"] if o else None,
                   "system": system, "messages": msgs, "reply": raw, "latency_s": self.last_latency}
            with open(self.rows_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return reply

    def files_line(self):
        """The unit's own files by name, so a locator names the file a line was read in and no other unit's."""
        names = []
        for kind, label in (("transcript", "transcript"), ("slides", "slide text"), ("notes", "notes")):
            p = self.box.find(self.unit, kind)
            if p:
                names.append("%s: %s" % (label, os.path.basename(p)))
        if not names:
            return ""
        return "\nFiles of unit %s, the only files a locator may name: %s." % (self.unit, "; ".join(names))

    def cut_runner_lines(self, shown, c, probe_too):
        """What the runner poses is cut where the model wrote it too: a line naming a card by id, and, after `correct`,
        the card's probe. The learner read the probe twice (battery of 11-08-26)."""
        q = re.sub(r"[^a-z0-9]+", " ", (c["probe"] or "").split("\u2192")[0].lower()).strip()
        lines = shown.rstrip().split("\n")
        for i, l in enumerate(lines):
            if i == 0:
                continue
            f = re.sub(r"^[\s>*#_`\-]+", "", l)
            if re.match(r"Card [A-Z]+\d+-[A-Za-z]?\d+\b", f) or (probe_too and (re.match(r"probe\b", f, re.I) or (
                    len(q) > 12 and q in re.sub(r"[^a-z0-9]+", " ", l.lower())))):
                return "\n".join(lines[:i]).rstrip()
        return shown

    def runner_correction(self, c, o):
        """The reply to a blank or "unk", printed by the runner with no call to the model. The verdict and the tag are known; the correction is the card's own lines as the bank holds
        them: A and Source, on a probe the Probe line's answer, in teach mode the Source alone with the explain-back
        request. The file a quoted line was read in is found by the runner; a line found in no file of the unit is cited
        as the bank. A listed term in the correction gets its pronunciation from the bank's Terms list, once a session."""
        regs = (self.box.overlay or {}).get("register") or {}
        probe = c["probe"] or ""
        teach = bool(o.get("teach") and not o.get("taught"))
        if teach:
            body = ["Source: " + c["src"]]
        elif o["stage"] == "probe" and "\u2192" in probe:
            body = [probe.split("\u2192", 1)[1].strip()]
            if not quoted(body[0]):          # a probe answer that quotes no line stands on the card's own source
                body.append("Source: " + c["src"])
        else:
            body = [c["a"], "Source: " + c["src"]]
        text = "\n".join(body)
        quotes = quoted(text)
        files, missing = self.box.read_in(self.unit, quotes)
        if files and not missing:
            where = "Read in: " + "; ".join(files)
        elif files:
            where = "Read in: %s; and the bank, card %s (a quoted line was not found in the unit's transcript or slide text)" % ("; ".join(files), c["id"])
        else:
            where = "Read in: the bank, card %s (%s)" % (c["id"], "the quoted line was not found in the unit's transcript or slide text" if quotes else "the card quotes no line")
        if not hasattr(self, "pron"):
            self.pron, self.pron_given = {}, set()
            for t in self.terms:
                m = re.match(r"\*\*(.+?)\*\*\s*\(([^)]+)\)", t)
                if m:
                    self.pron[m.group(1).strip().lower()] = "%s (%s)" % (m.group(1).strip(), m.group(2).strip())
        said = []
        for term, line in self.pron.items():
            if term not in self.pron_given and re.search(r"\b%s\b" % re.escape(term), text, re.I):
                self.pron_given.add(term); said.append(line)
        L = (["You gave no answer.", "no"] if regs.get("open") else ["no", PLAIN["no_answer"]]) + [text, where]
        if said:
            L.append("Pronunciation: " + "; ".join(said))
        if teach:
            L.append("Explain that back in your own words.")
        return "\n\n".join(L)

    def question_sources(self, text):
        """For a learner message shaped as a question: the unit's source lines that carry its words, found by the runner."""
        if not QUESTION.search(text.strip()):
            return ""
        lines = self.box.source_lines(self.unit, text)
        if not lines:
            return ("\n\nSOURCE LINES FOR THE QUESTION\nnone found by the runner for the question's words; say that no "
                    "line is held, and give no content from training knowledge.\nEND SOURCE LINES")
        return ("\n\nSOURCE LINES FOR THE QUESTION\nFound by the runner by the question's words in the unit's transcript "
                "and slide text; quote only from these lines or from the open card, with the locator shown, or say that "
                "no line is held.\n%s\nEND SOURCE LINES" % lines)

    def card_turn(self, text):
        o = self.open
        if o is None and self.locate_card is not None:
            # the answer to "where was that said?": logged as locate, read against the card and the source lines the
            # runner finds for it, then the next card. Never an attempt.
            c, self.locate_card, self.locate_pending = self.locate_card, None, None
            self.unit = c.get("unit", self.unit)
            lines = self.box.source_lines(self.unit, text + " " + self.locate_claim)
            rl = self.reading_lines(text + " " + self.locate_claim)
            if rl:
                lines = (lines + "\n" if lines else "") + rl
            sys_ = (self.standing + "\n\nOPEN CARD\n" + card_text(c) + "\nEND CARD" + self.files_line() + "\nThe learner's last answer to this card held an added "
                    "part that conflicts with the card's source, and the runner asked where that part came from. This message is the reply. "
                    "It is not an attempt: give no new error tag. Answer once, with no restatement before it, whatever the overlay says: "
                    "if the line the learner points to is in the card's source or in the lines below, say `found` with the locator and "
                    "re-issue the verdict from that line; if not, say `not found` in one line and stop. Say nothing about what was or "
                    "was not searched, and nothing about what was or was not said in lecture: the runner prints what it searched."
                    "\n\nSOURCE LINES\n%s\nEND SOURCE LINES" % (lines or "none found by the runner"))
            self.open = {"card": c, "stage": "locate"}      # so the kept row names the card
            try:
                reply = self.ask_model(sys_, text)
            except Exception as ex:
                reply = "The model did not answer: %s. The claim is dropped." % ex
            self.open = None
            head = " ".join([l for l in reply.strip().splitlines() if l.strip()][:3]).lower()
            found = bool(re.search(r"\bfound\b", head)) and not re.search(r"\bnot\s+found\b", head)
            self.log({"type": "signal", "kind": "locate", "concept": c["concept"],
                      "note": ("found: " if found else "not found: ") + text[:240]})
            if not found:      # one line from the model, then what the runner searched, once (the line came twice, 11-10-26)
                reply = next((l.strip() for l in reply.splitlines() if l.strip()), "not found") + "\n\n" + self.searched_line(self.unit)
            img = self.box.slide_image(self.unit, c["slide"])
            again, self.locate_again = (self.locate_again and not found), False
            return self.say(reply + "\n\n" + (self.pose_again(c) if again else self.pose(self.pick())), img)
        d = getattr(self, "descent", None)
        if o is None and d and d.get("stage") == "account" and not text.strip().endswith("?"):
            return self.descent_account(text)
        if o is None:
            # no card open: a question, answered from the source
            try:
                reply = self.ask_model(self.standing + "\n\nNo card is open." + self.files_line() + self.question_sources(text), text)
            except Exception as ex:
                return self.say("The model did not answer: %s" % ex)
            self.read_signal(reply)
            if d and d.get("stage") == "account":      # a question inside a concept: answered, and the concept still waits
                reply = reply.rstrip() + "\n\n" + self.descent_line()
            return self.say(reply)
        c = o["card"]
        if o["stage"] == "again" and text.strip().lower().rstrip(".") == "skip":
            # the learner's own way out of a card being asked again: it waits for the end-of-session pass
            if c["id"] not in self.parked:
                self.parked.append(c["id"])
            self.log({"type": "signal", "kind": "parked", "concept": c["concept"], "note": "%s: skipped by the learner while asked again" % c["id"]})
            self.open = None
            self.again_n.pop(c["id"], None)
            return self.say("Card %s waits for the end of the session.\n\n%s" % (c["id"], self.pose(self.pick())))
        conf = None
        said_unsure = bool(re.search(r"\bunsure\b", text, re.I))     # read before the confidence word is taken off the end
        m = re.search(r"\b(sure|unsure)\W*$", text, re.I)
        if m:
            conf = 1 if m.group(1).lower() == "sure" else 0
            text = text[:m.start()].strip()
        if o["stage"] != "probe" and DISPUTE.search(text):
            return self.dispute(o, c, text)
        if o["stage"] != "explain" and len(text.split()) > 8 and self.scored.get(said_key(text), c["id"]) != c["id"]:
            # 12-15-26: over eight words only. A term is the right answer to many cards ("repeated-measures t-test"), and the
            # second card it answered was refused and left open.
            # a word-for-word repeat of an answer already scored on another card: the register's `confusion`, checked by
            # the runner, which holds every scored answer; the model is not asked (v0.11)
            self.log({"type": "signal", "kind": "confusion", "concept": c["concept"], "open_item": c["id"],
                      "note": "repeats word for word the answer scored on %s; card %s stays open" % (self.scored[said_key(text)], c["id"])})
            return self.say("That is, word for word, your answer to card %s. Card %s is still open:\n\n%s" % (
                self.scored[said_key(text)], c["id"], c["q"]), self.box.slide_image(self.unit, c["slide"]))
        if NO_ANSWER.match(text.strip()):
            # a blank or "unk": the verdict, the tag and the correction are all known to the runner; the model is not called
            verdict, errs, grain, kind = "none", ["no_answer"], None, None
            shown = self.runner_correction(c, o)
            self.last_latency = None
            if o.get("teach") and not o.get("taught"):
                # v0.13: a blank on a card that is being taught. The verdict is the runner's; the teaching is the model's,
                # from the source, since the source line alone teaches nothing to someone who did not know it.
                st_ = self.box.slide_text(self.unit, c["slide"])
                tsys = (self.standing + "\n\nOPEN CARD\n" + card_text(c) + "\nEND CARD" + self.files_line() +
                        "\nTeach mode: the learner was asked this card before being taught it and gave no answer. The runner has "
                        "logged that; give no verdict and no error tag. Teach: put the source line up, then explain what it says "
                        "in two to four plain sentences drawn only from the source lines, the slide text and the reading lines "
                        "given here; then ask the learner to explain it back in their own words." +
                        ("\n\nSLIDE %s TEXT\n%s\nEND SLIDE" % (c["slide"], st_) if st_ else "") + self.question_sources(c["q"] + " " + c["a"]))
                h0_ = self.history
                try:
                    shown = "You gave no answer.\n\n" + self.plain(self.strip_new_card(self.ask_model(tsys, self.frame(o, c, text or "(no answer)"))))
                except Exception:
                    pass        # the runner's own lines stand: the source and the request to explain it back
                self.history = h0_     # the turn is put into the conversation once, just below
            self.history = self.history + [{"role": "user", "content": self.frame(o, c, text or "(no answer)")}, {"role": "assistant", "content": shown}]
            return self.after_attempt(o, c, text, conf, verdict, errs, grain, shown)
        if o["stage"] in ("cold", "retry", "review", "again") and not (o.get("teach") and not o.get("taught")):
            how = self.settle(c, text)
            if how:
                # the mark is the runner's and the model is not called (11-23-26)
                shown = "correct\n\n%s\n\nThe card's answer: %s" % (how, c["a"].strip())
                self.last_latency = None
                self.history = self.history[-80:] + [{"role": "user", "content": self.frame(o, c, text)}, {"role": "assistant", "content": shown}]
                self.locate_claim = text
                return self.after_attempt(o, c, text, conf, "correct", [], None, shown)
        sys_ = self.standing + "\n\nOPEN CARD\n" + card_text(c) + "\nEND CARD" + self.files_line()
        # 11-19-26: an answer naming the disease was marked partly for leaving out that it is "needed for the final".
        sys_ += ("\nA card is graded on its subject matter alone. Where the card's Q or A holds a part about when or whether something "
                 "is on an exam or a quiz, or what the instructor said will be asked, that part is not graded: an answer that gives "
                 "the subject-matter fact and leaves that part out is `correct`, never `partly` for the omission.")
        # The card's point is what is graded. One day an answer that stated the
        # key was marked wrong because the line was "appended but not integrated", with a remark on the learner's repeating.
        sys_ += ("\nBefore grading, establish the card's point: the one thing the A line asserts. Grade whether the learner's answer "
                 "states that point. Where in the answer it sits, what it leads with and what else is with it are not graded: an "
                 "answer that states the point is `correct`, and anything else beside it is listed as added, never held against "
                 "it. You do not judge an added part: list it in one line (`Added, not in this card: ...`) and say nothing on "
                 "whether it is right. `Contradicted` is said only where the answer states the opposite of the card's own Q, A or "
                 "Source line; a card line that is silent on something does not contradict it, and a cause, mechanism or detail "
                 "the card does not name is an added part, never a contradiction. If the answer does not state the point yet is a true answer to the Q as it is worded, supported by the lines "
                 "given here, the question failed to establish its point: the verdict is `partly`, never wrong, and you say in one "
                 "line that the question as worded admits that answer and what point the card is after. Say only what is missing "
                 "or wrong in the material. Never remark on the learner: not on repeating an answer, effort, manner or order. "
                 "When the wording mark is `off`, name the term on that line: `wording: off \u2014 <the term>`.")
        # the two paragraphs above are the same for every card: they lead, with the standing text, and the card follows
        head_ = self.standing + "\n\nOPEN CARD\n" + card_text(c) + "\nEND CARD" + self.files_line()
        self._lead = self.standing + "\n\nRULES FOR GRADING ANY CARD" + sys_[len(head_):]
        sys_ = self._lead + head_[len(self.standing):]
        if o["stage"] == "probe":
            sys_ += "\nThis turn is the card's probe, posed cue-free: grade the learner's answer against the Probe line's answer. Never ask for confidence on a probe."
        elif o["stage"] != "explain":
            sys_ += "\nThe runner has checked that this message repeats no answer scored on another card: never reply `confusion`."
            # v0.7: the model never sees the runner's posing in the conversation, and after a reply the runner printed
            # itself Haiku took the next answer for an answer to the card before (three runs of four, 11-09-26)
            sys_ += ("\nThe runner has just posed this card's Q to the learner. Every message of the "
                     "learner opens with the runner's own bracketed line naming what it posed; the open card is the one that line "
                     "names. The rest of the message is the reply to it: an attempt at this card, right or wrong, unless it is a question. Every earlier "
                     "card and probe in the conversation is closed. No probe is open. Never write that a probe, a recall or a "
                     "card follows.")
        if o["stage"] == "explain":
            sys_ += ("\nThis is the explain-back of a card just taught. It is `correct` when it carries the source's point in the "
                     "learner's own words. The example or illustration the source gives is not the key: its absence is not an "
                     "error, and other words for the same harm, cause or mechanism are the same meaning. Grade the point.")
        if o["stage"] == "again":
            sys_ += ("\nThis is the same card asked again at once: the learner missed it a moment ago and has just been shown the "
                     "correction. Grade this answer as any attempt, against the key, by the same rules; an answer that "
                     "gives the key, in the correction's words or the learner's own, is `correct`. If it is still not correct, "
                     "correct only the part still wrong or missing.")
        if o.get("teach") and not o.get("taught"):
            sys_ += ("\nTeach mode: the learner answered this card cold, before being taught it. Grade the guess. If it is `correct`, "
                     "say so and stop. Otherwise teach: put the source line up, then explain what it says in two to four plain "
                     "sentences drawn only from the source lines, the slide text and the reading lines given here, naming what the "
                     "guess had wrong or lacked; then ask the learner to explain it back in their own words.")
        st = self.box.slide_text(self.unit, c["slide"])
        if st:
            sys_ += "\n\nSLIDE %s TEXT\n%s\nEND SLIDE" % (c["slide"], st)
        sys_ += self.question_sources(text)
        rl = self.reading_lines(c["q"] + " " + c["a"] + " " + text)
        if rl:
            sys_ += ("\n\nREADING LINES\nFrom the readings in the box, found by the runner by the card's and the answer's words. A part "
                     "of the answer that one of these lines carries is in the source.\n%s\nEND READING LINES" % rl)
        if YESNO.match(text):
            sys_ += ("\nThe learner's whole answer is the word \"%s\". It is an answer to the card's question, right or wrong; it is "
                     "not a blank and never `no_answer`." % text.strip())
        edit = {}
        th = threading.Thread(target=lambda: edit.update(r=self.copyedit(c, text)), daemon=True)
        th.start()      # beside the grading call, so the reply waits no longer for it
        if o["stage"] != "explain":
            # 11-19-26: after a grading rule changed, the grader repeated its own earlier mark on the card ("Added part
            # contradicted by held material") because that reply was still in the conversation it was handed. An attempt
            # is graded against the card, never against what was said of an earlier attempt at it.
            self.history = self.without_card(c["id"])
        h0 = self.history; framed = self.frame(o, c, text)
        try:
            reply = self.ask_model(sys_, framed, alone=True)
        except Exception as ex:
            return self.say("The model did not answer: %s. The card stays open." % ex)
        verdict, errs, grain = self.read_verdict(reply)
        if "no_answer" in errs:
            # The runner answers every blank itself, so what reaches the model is an answer. Sonnet graded a correct "no"
            # as no_answer on 11-10-26. One re-ask, the fact named.
            self.history = h0
            try:
                reply = self.ask_model(sys_ + "\n\nYOUR LAST REPLY TAGGED THIS no_answer. The learner did answer: the message is the "
                                       "answer, word for word. Grade it against the card's key.", framed, alone=True)
            except Exception as ex:
                return self.say("The model did not answer: %s. The card stays open." % ex)
            verdict, errs, grain = self.read_verdict(reply)
            if "no_answer" in errs:
                errs = [x for x in errs if x != "no_answer"]
                verdict = "wrong" if verdict == "none" else verdict
        if verdict is None and re.match(r"^\W*confusion\b", reply.strip(), re.I):
            # Sonnet at low thinking called a new answer a word-for-word repeat (replay of 11-11-26). The repeat check is
            # the runner's and it found none. One re-ask, the fact named.
            self.history = h0
            try:
                reply = self.ask_model(sys_ + "\n\nYOUR LAST REPLY SAID confusion. The runner checked: this message repeats no answer "
                                       "scored on another card, and card %s is the open card. It is an attempt at that card. "
                                       "Grade it against the card's key." % c["id"], framed, alone=True)
            except Exception as ex:
                return self.say("The model did not answer: %s. The card stays open." % ex)
            verdict, errs, grain = self.read_verdict(reply)
        if o["stage"] != "probe" and OFF_CARD.search(re.sub(r"\"[^\"\n]*\"", "", ANNOUNCE.sub("", reply))):
            # v0.15: the grade speaks of a probe when none is open, or of an answer to some other question. Sonnet held its
            # own "Probe follows as the next turn" and marked the next card's answer against the card before (11-11-26).
            # One re-ask, the fact named; nothing of the first reply is kept.
            self.problem_lines.append("turn %d: the grade on card %s spoke of a probe or another card; asked again" % (self.posed, c["id"]))
            self.history = h0
            try:
                reply = self.ask_model(sys_ + "\n\nYOUR LAST REPLY GRADED THIS MESSAGE AGAINST A PROBE OR ANOTHER CARD. No probe is open "
                                       "and none was posed. The runner posed card %s, and its Q is: %s\nThe learner's message is the "
                                       "answer to that Q. Grade it against this card's key, the one in the OPEN CARD block above, and "
                                       "write of no other card and no probe." % (c["id"], c["q"]), framed, alone=True)
            except Exception as ex:
                return self.say("The model did not answer: %s. The card stays open." % ex)
            verdict, errs, grain = self.read_verdict(reply)
        second = self.second_verdict(reply, verdict)
        if second or (verdict == "correct" and re.search(r"wording\W*:\W*off\b", "\n".join(reply.strip().splitlines()[:3]), re.I)):
            # Two verdicts in one reply, or `correct` with a required term off: Sonnet at low thinking wrote "correct" and
            # then reasoned its way to "partly" (replay of 11-11-26), and the first word was what the runner read. One
            # re-ask; if two still come, the last one stated is taken, since it is where the reply settled.
            self.history = h0
            old_e = getattr(self.model, "effort", None)
            if old_e:
                self.model.effort = None       # the second look is taken at the default thinking level: the first was torn
            try:
                r2 = self.ask_model(sys_ + "\n\nYOUR LAST REPLY GAVE TWO VERDICTS OR CONTRADICTED ITSELF. Decide first, by the rules "
                                    "above: the verdict is on the judgment; an answer in the learner's own words with the same meaning "
                                    "is `correct` with `wording: close`; a change of words that changes the meaning is a misframe; an "
                                    "added part lowers the verdict only where it states the opposite of the card's own line, and otherwise is named in one "
                                    "line and the verdict stays where the core puts it; an answer that gives what the question asks is "
                                    "complete. Then reply with the one verdict word alone on the first line, the wording mark under it, "
                                    "and the rest.", framed, alone=True)
                reply = r2
            except Exception:
                pass
            finally:
                if old_e:
                    self.model.effort = old_e
            verdict, errs, grain = self.read_verdict(reply)
            second = self.second_verdict(reply, verdict)
            if second:
                verdict = second
                if verdict == "correct":
                    errs = []
        if verdict == "partial" and o["stage"] not in ("probe", "explain") and text:
            stated, opposite = self.point_check(c, text)
            if stated and opposite is False:
                # the narrow look found the card's point stated and nothing opposite to the card: the mark is `correct`,
                # and the reply is written again to that mark so the page does not argue for the one withdrawn
                self.problem_lines.append("turn %d: card %s marked partly; the point check found the point stated; marked correct" % (self.posed, c["id"]))
                self.history = h0
                try:
                    r3 = self.ask_model(sys_ + "\n\nA SEPARATE CHECK HAS SETTLED THIS ANSWER: it states the card's point and states "
                                        "nothing opposite to the card. The verdict is `correct`. Write the reply to that verdict: "
                                        "`correct` alone on the first line, the wording mark under it, then anything in the answer "
                                        "the card's lines do not contain in one line (`Added, not in this card: ...`) with no word "
                                        "on whether it is right. Nothing else.", framed, alone=True)
                except Exception:
                    r3 = ""
                if self.read_verdict(r3)[0] != "correct":
                    r3 = "correct"
                    self.history = h0 + [{"role": "user", "content": framed}, {"role": "assistant", "content": r3}]
                reply, verdict, errs = r3, "correct", []
        clean = ANNOUNCE.sub("", reply).rstrip()
        if clean.strip() and clean != reply:
            # v0.15: what the grader announced is not shown and is not kept where the grader reads it next turn
            reply = clean
            if self.history and self.history[-1]["role"] == "assistant":
                self.history = self.history[:-1] + [{"role": "assistant", "content": clean}]
        wording = self.read_wording(reply)
        kind = self.read_signal(reply)
        shown = self.plain(self.strip_new_card(reply))
        if verdict is None:
            if kind is None:
                self.problem_lines.append("turn %d: reply with no verdict and no [kind]; the card stays open" % self.posed)
                self.log({"type": "signal", "kind": "confusion", "concept": c["concept"], "note": "reply fit no shape; card %s stays open" % c["id"],
                          "open_item": c["id"]})
                self.confusions[c["id"]] = self.confusions.get(c["id"], 0) + 1
                if self.confusions[c["id"]] >= 2:
                    self.parked.append(c["id"])
                    self.log({"type": "signal", "kind": "parked", "concept": c["concept"], "note": c["id"]})
                    self.open = None
                    return self.say(shown + "\n\nCard %s is parked; it returns in the end-of-session pass.\n\n%s" % (c["id"], self.pose(self.pick())))
            return self.say(shown, self.box.slide_image(self.unit, c["slide"]))
        th.join(12)      # a copyedit later than that is left off this reply
        if edit.get("r") and verdict is not None:
            shown = self.cut_runner_lines(shown, c, verdict == "correct").rstrip() + "\n\nCopyedit: " + edit["r"]
        if said_unsure and o["stage"] not in ("probe", "explain") and c.get("a") and flat(c["a"]) not in flat(shown):
            # Where the answer says "unsure", the card's answer is added to the reply, whatever the
            # grade: two of three items and "unsure" had been marked correct, and the third item was never shown.
            # the grader's own trailing card line or probe is cut first, or the cut below takes this line with it
            shown = self.cut_runner_lines(shown, c, verdict == "correct").rstrip() + "\n\nYou said unsure. The card's answer: " + c["a"].strip()
        if verdict in ("partial", "wrong") and o["stage"] in ("cold", "retry", "review", "again"):
            extra = self.held_elsewhere(c, text)
            if extra:
                shown = shown.rstrip() + "\n\n" + extra
        self.locate_claim = text
        if verdict == "correct" and o["stage"] in ("cold", "retry", "review", "again") and len(flat(text)) >= 2:
            if not hasattr(self, "right_said"):
                self.right_said = {}
            self.right_said.setdefault(c["id"], set()).add(said_key(text))      # the same answer to this card is not graded twice
        return self.after_attempt(o, c, text, conf, verdict, errs, grain, shown, wording)

    def dispute(self, o, c, text):
        """The learner disputes the grade. The model is asked to think it through against the source and answer in substance,
        then to agree or hold. Agreed: the disputed mark is struck, the answer is logged correct, the card closes. Held: the
        reason stands on the screen, the card stays open, and the learner may reply again. Never a verdict against the learner."""
        st_ = self.box.slide_text(self.unit, c["slide"])
        sys_ = (self.standing + "\n\nOPEN CARD\n" + card_text(c) + "\nEND CARD" + self.files_line() +
                "\nDISPUTE. The learner's message disputes the last grade on this card, or holds that their answer and the key say the "
                "same thing. It is not an attempt: give no verdict word, no error tag, no correction and no request to explain back. "
                "Think it through as a person would who was asked to reconsider: read the learner's point against the card's source line, "
                "the slide text and the lines given here, and say in plain words, in substance, where the learner's point and the "
                "source's meet and where they part. An example or illustration the source gives is not the key; the point is. The "
                "learner may also dispute how the card itself is built. A card asks subject matter. Where a card's question or key holds "
                "a part that is not subject matter (when or whether something is on an exam or a quiz, what the instructor said will "
                "be asked, how many things the class is told to know), that part is no part of the answer: if the learner's answer gave "
                "the subject-matter fact, the learner's reading holds and you agree, and you never defend the card's wording. Then "
                "decide. If the learner's reading holds, the first line of your reply is `agreed`, and then the reasoning. If it does "
                "not, the first line is `held`, then the reasoning from the source, and the learner may answer you again. Address the "
                "learner directly and never restate the grade." +
                ("\n\nSLIDE %s TEXT\n%s\nEND SLIDE" % (c["slide"], st_) if st_ else "") + self.question_sources(c["q"] + " " + c["a"] + " " + text))
        rl = self.reading_lines(c["q"] + " " + c["a"] + " " + text)
        if rl:
            sys_ += "\n\nREADING LINES\n%s\nEND READING LINES" % rl
        try:
            reply = self.ask_model(sys_, "[the learner disputes the last grade on card %s]\n%s" % (c["id"], text))
        except Exception as ex:
            return self.say("The model did not answer: %s. The card stays open." % ex)
        first = (reply.strip().splitlines() or [""])[0].strip().strip("`*_ ").lower()
        agreed = first.startswith("agreed")
        shown = re.sub(r"^[ \t`*_]*(agreed|held)[ \t`*_.:]*\n+", "", reply.strip(), count=1, flags=re.I)
        shown = ("Agreed. " if agreed else "Held. ") + self.plain(self.strip_new_card(shown))
        self.log({"type": "claim", "holder": "learner", "concept": c["concept"], "text": text[:400], "source": None,
                  "status": "agreed" if agreed else "disputed", "note": "a dispute of the grade on card %s" % c["id"]})
        self.log({"type": "signal", "kind": "reconcile", "concept": c["concept"], "note": "%s: the learner disputed the grade; %s" % (c["id"], "agreed" if agreed else "held")})
        slide = self.box.slide_image(self.unit, c["slide"])
        if not agreed:
            return self.say(shown, slide)
        last = next((e for e in reversed(self.events) if e.get("type") == "attempt" and e.get("item") == c["id"] and e.get("session") == self.sid), None)
        if last:
            self.log({"type": "strike", "item": c["id"], "at": last["t"], "note": "the learner disputed this mark and the tutor agreed"})
            e = {k: v for k, v in last.items() if k not in ("_seq", "t", "session", "note")}
            e.update({"verdict": "correct", "error": [], "note": "the learner disputed the mark and the tutor agreed; the mark at %s is struck" % last["t"]})
            self.log(e)
        if c["id"] in self.missed:
            self.missed.remove(c["id"])
        self.again_n.pop(c["id"], None)
        self.open = None
        return self.say(shown + "\n\n" + self.pose(self.pick()), slide)

    def copyedit(self, c, text):
        """A copyedit. A separate small call, never the grader's: the answer comes back with its
        spelling and grammar corrected and nothing else changed, or CLEAN. Returns the corrected text, or None where the
        answer is clean, the call failed, or the model in use is not the Claude CLI. It changes no grade."""
        if not isinstance(self.model, ClaudeCLI) or len(flat(text)) < 4:
            return None
        # 11-23-26: the call ran on every answer, 3 to 9 seconds and $0.001 to $0.005 each. It is made only where the
        # answer holds a word that is in neither the set's own cards and slides nor an answer already passed as clean.
        # A slip of grammar among known words is no longer caught; RUNNER_COPYEDIT_ALL=1 asks on every answer again.
        mine = set(re.findall(r"[a-z]{3,}", text.lower()))
        if os.environ.get("RUNNER_COPYEDIT_ALL") != "1":
            try:
                known = self.known_words()
                if all(w in known or any(w.endswith(x) and w[:-len(x)] in known for x in ("s", "es", "ed", "ing", "ly")) for w in mine):
                    return None
            except Exception:
                known = None
        sys_ = ("You are a copy editor. You are given a learner's short answer to a study card, and the card's key only so you "
                "can see how its terms are spelled. Return the learner's answer with every misspelling and grammar slip "
                "corrected and nothing else changed: the same words in the same order, no rewording, no added or removed "
                "content, no correction of facts, a fragment left a fragment, capitals and end punctuation left as they are, "
                "abbreviations and shorthand (w/, b/c, PD, mo., hemi, Sx) left as they are. Do not judge whether the answer is right. "
                "If nothing needs correcting, reply with the single word CLEAN. Otherwise reply with the corrected answer "
                "alone, on one line, with no quotation marks and no comment.")
        try:
            m = ClaudeCLI("haiku"); m.timeout = 40
            r = (m.reply(sys_, [{"role": "user", "content": "KEY (for spelling of terms only)\n%s\nEND KEY\n\nANSWER\n%s\nEND ANSWER" % (c.get("a", ""), text)}]) or "").strip()
        except Exception:
            return None
        r = r.strip("\"'` \n")
        if re.match(r"^\W*clean\W*$", r, re.I) or (r and "\n" not in r and flat(r) == flat(text)):
            # passed as clean: its words are known from here on, for this set
            try:
                VOCAB.setdefault(self.box.path, set()).update(mine)
                with open(os.path.join(self.box.path, "copyedit_known.txt"), "a", encoding="utf-8") as f:
                    f.write(" ".join(sorted(mine)) + "\n")
            except Exception:
                pass
            return None
        if not r or "\n" in r:
            return None
        if abs(len(r.split()) - len(text.split())) > 2:      # more than a spelling or grammar change: not shown
            return None
        # only what changed is shown, as `was → is`: a long answer is not printed twice for one letter
        import difflib
        A, B = text.split(), r.split()
        core = lambda w: re.sub(r"[^a-z0-9]+", "", w.lower())
        out = []
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, [core(w) for w in A], [core(w) for w in B], autojunk=False).get_opcodes():
            if tag == "equal":
                continue
            if tag == "replace" and i2 - i1 == j2 - j1:
                for x, y in zip(A[i1:i2], B[j1:j2]):
                    cx, cy = core(x), core(y)
                    if cx == cy or cx == cy + "s" or cy == cx + "s":      # case, punctuation, or a plural: not a slip
                        continue
                    out.append("%s → %s" % (x.strip(".,;:"), y.strip(".,;:")))
            else:       # a word put in or taken out: shown with a word of the answer on each side
                was = " ".join(A[max(0, i1 - 1):i2 + 1]); now = " ".join(B[max(0, j1 - 1):j2 + 1])
                if core(was) != core(now):
                    out.append("%s → %s" % (was.strip(".,;:"), now.strip(".,;:")))
        return "; ".join(out[:6]) or None

    def point_check(self, c, text):
        """A second, narrow look at an answer marked `partly`: only whether the card's point is stated and whether anything
        in the answer states the opposite of the card. No conversation is handed over and no rule but these two. 11-19-26:
        with the grading rules as written, one answer that stated the point came back `partly` in two runs of four, each
        time for a cause the card did not name. Returns (stated, opposite), each True, False or None where the reply
        could not be read."""
        sys_ = ("You check one answer against one study card. Reply with exactly two lines and nothing else.\n"
                "Line 1: `point: yes` if the answer states what the card's A line asserts, in any words, anywhere in the "
                "answer, with whatever else beside it; for a card whose Q asks for several items, `yes` only if every item "
                "asked for is there. Otherwise `point: no`. A cause, mechanism, detail or example the A line does not mention "
                "does not make it `no`, whether or not you think it right.\n"
                "Line 2: `opposite: yes` only if some part of the answer states the opposite of what the card's Q or A line "
                "states. Something the card does not mention is not the opposite of it. Otherwise `opposite: no`.")
        user = "CARD\nQ: %s\nA: %s\nEND CARD\n\nANSWER\n%s\nEND ANSWER" % (c.get("q", ""), c.get("a", ""), text)
        old_e = getattr(self.model, "effort", None)
        if old_e:
            self.model.effort = None
        try:
            r = self.model.reply(sys_, [{"role": "user", "content": user}])
        except Exception:
            return None, None
        finally:
            if old_e:
                self.model.effort = old_e

        def read(k):
            m = re.search(r"(?im)^\W*%s\W*:\W*(yes|no)\b" % k, r or "")
            return None if not m else m.group(1).lower() == "yes"
        return read("point"), read("opposite")

    def settle(self, c, text):
        """An answer the runner can mark `correct` itself, with no model call. Returns the line
        shown to the learner, or None, and None always goes to the grader: the runner never marks an answer wrong here.
        Three cases, each off with RUNNER_SETTLE=0.
        A repeat: the same answer, word for word, that the grader marked correct on this card earlier in the session.
        The key: the answer's words are the key's words, in any order.
        The terms: the card carries a Match line (for a card whose whole answer is naming things) and the answer names one
        term of every group on it. NO DECK CARRIES MATCH LINES YET: lines a model wrote for the Neuro Final (match_lines.py)
        settled 37 of 239 recorded answers, and 6 of those 37 were not correct on record, so they were not placed and the
        lecture pass is not told to write them (11-23-26). An answer with a `not`, a `never` or the like that
        the key does not have goes to the grader, and so does a long one."""
        if os.environ.get("RUNNER_SETTLE", "1") == "0":
            return None
        f = said_key(text)
        if len(f) < 2:
            return None
        if f in getattr(self, "right_said", {}).get(c["id"], ()):
            return "The same answer you gave to this card before, which was marked correct."
        if MATH.search(text) or MATH.search(c.get("a") or ""):
            # 12-15-26: the words of a formula are the same whatever stands between them, and `df = n + 1` was marked right
            # for `df = n - 1`. Where either side carries a symbol or a decimal, only the exact text is the runner's to mark.
            return "Your answer is the card's answer." if exact(text) == exact(c.get("a")) else None
        key, ans = match_words(c.get("a")), match_words(text)
        if key and ans and set(key) == set(ans):
            return "Your answer is the card's answer."
        groups = match_groups(c.get("match"))
        if groups and len(ans) <= 25 and bool(NEGATES.search(text)) == bool(NEGATES.search(c.get("a") or "")):
            padded = " " + " ".join(ans) + " "
            named = [next((alt for alt in g if (" " + " ".join(match_words(alt)) + " ") in padded), None) for g in groups]
            if all(named):
                return "It names what the card asks for: %s." % ", ".join(named)
        return None

    def held_elsewhere(self, c, text):
        """A percentage in the answer that the open card's lines do not hold and another card's answer does (11-23-26: an
        answer to L5-06 carried "60-70% of left handers", which is card L5-07's line, and the grade never showed where
        that figure lives). The runner judges nothing: it shows the other card's answer if that card has been attempted,
        and names the card alone if it has not, since a card's answer is not shown before the card is asked."""
        figs = lambda t: {re.sub(r"\s*(?:\u2013|\u2014|-|to)\s*", "-", re.sub(r"\s*(?:%|percent)", "%", m.group(0).lower())).replace(" ", "")
                          for m in re.finditer(r"\d+(?:\.\d+)?(?:\s*(?:\u2013|\u2014|-|to)\s*\d+(?:\.\d+)?)?\s*(?:%|percent)", t or "")}
        mine = figs(text) - figs(" ".join([c.get("q") or "", c.get("a") or "", c.get("src") or ""]))
        if not mine:
            return None
        others = sorted((x for x in self.cards if x["id"] != c["id"] and not self.is_held(x["id"])), key=lambda x: x.get("unit") != c.get("unit"))
        for f in sorted(mine):
            for x in others:
                if f in figs(x.get("a")):
                    if x["id"] in self.attempted_ids or any(e.get("item") == x["id"] for e in self.events if e.get("type") == "attempt"):
                        return "The figure %s is held on card %s: %s" % (f, x["id"], (x.get("a") or "").strip())
                    return "The figure %s is held on card %s, which has not been asked yet." % (f, x["id"])
        return None

    def known_words(self):
        """Every word of three letters or more in the set's own cards and slide text, with the words of answers a copyedit
        has already passed as clean. Built once per set per run of the app."""
        v = VOCAB.get(self.box.path)
        if v is None:
            v = set()
            for c in self.cards:
                for k in ("q", "a", "src", "probe", "trap", "options"):
                    v.update(re.findall(r"[a-z]{3,}", (c.get(k) or "").lower()))
            for u in self.units:
                try:
                    for page in self.box.slide_pages(u).values():
                        v.update(re.findall(r"[a-z]{3,}", page.lower()))
                except Exception:
                    pass
            try:
                v.update(open(os.path.join(self.box.path, "copyedit_known.txt"), encoding="utf-8").read().split())
            except OSError:
                pass
            VOCAB[self.box.path] = v
        return v

    # ---------------------------------------------------------------- the descent, concept by concept
    # Big concepts first, then the material within them, with a model held to the material. Inside a Study session,
    # `concepts <lecture>` walks that lecture's big concepts, heaviest first. For each: the learner gives an account in
    # their own words; one model call reads it against the concept's cards; what the account left out or stated
    # against the lecture's lines is then asked as cards, and graded as cards always are. A message that ends in a
    # question mark is a question, answered from the lecture's lines. An account marks no card right in the log
    #: it only decides which cards are asked.

    def concept_map(self, unit):
        """A lecture's big concepts, each with the ids of its cards, kept in the set at concepts/<unit>.json so it can be
        read and mended by hand. Made once by the model from the lecture's own cards; a card the file does not place
        goes under a last concept, so no card is left out."""
        cards = [c for c in self.cards if c.get("unit") == unit and not self.is_held(c["id"])]
        ids = [c["id"] for c in cards]
        path = os.path.join(self.box.path, "concepts", "%s.json" % unit)

        def whole(m):
            m = [{"name": str(x["name"]).strip(), "cards": [i for i in x["cards"] if i in ids], "parts": x.get("parts") or []} for x in m]
            m = [x for x in m if x["cards"] and x["name"]]
            placed = set()
            for x in m:
                x["cards"] = [i for i in x["cards"] if i not in placed and not placed.add(i)]
            rest = [i for i in ids if i not in placed]
            if rest and m:
                m.append({"name": "Other points of %s" % unit, "cards": rest})
            w = lambda x: -sum(self.by_id[i].get("weight", 0) or 0 for i in x["cards"])
            m = sorted([x for x in m if x["cards"]], key=w)
            for x in m:         # a concept's parts hold each of its cards once; cards no part holds make a last part
                seen, parts = set(), []
                stale = False
                for pt in x.get("parts") or []:
                    cs = [i for i in (pt.get("cards") or []) if i in x["cards"] and i not in seen and not seen.add(i)]
                    # 11-23-26: a cue went on asking for a card that had since been held ("what two body systems ...",
                    # with one card left under it). A part that has lost a card is drawn again with its concept.
                    if len(cs) < len(pt.get("cards") or []):
                        stale = True
                    if cs and str(pt.get("name") or "").strip():
                        parts.append({"name": str(pt["name"]).strip(), "cards": cs})
                if stale:
                    parts, seen = [], set(x["cards"])
                rest = [i for i in x["cards"] if i not in seen]
                if rest and parts:
                    parts.append({"name": "the rest of %s" % x["name"], "cards": rest})
                x["parts"] = parts
            return m

        def keep(m):
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path + ".new", "w", encoding="utf-8") as f:
                    json.dump(m, f, indent=1, ensure_ascii=False)
                os.replace(path + ".new", path)
            except OSError:
                pass

        def parted(m):
            """11-23-26, his first walk: "I'm going to need more guidance through this than name every brain
            structure/support system you can think of". A concept of 21 cards asked for one account. Each concept is
            cut into parts of a few cards, and each part's name is a cue: what to speak to, never the answer."""
            if all(x.get("parts") for x in m):
                return m
            sysp = ("You are given the big concepts of one lecture, each with its study cards (id, question, answer). Cut each "
                    "concept into parts a student can speak to one at a time. A part holds two to five cards that belong "
                    "together, so that one spoken account can cover them; a part holds a single card only where the concept "
                    "has one card, or one card truly stands apart. A concept of five cards or fewer is usually one part. Every "
                    "card of the concept is in exactly one part. A part's name is a cue of five to fourteen words "
                    "that tells the student what to speak about: which things to name, list, locate, define or explain. It "
                    "asks; it never states an answer, a number or a name that is a card's answer. Write cues the way a tutor "
                    "prompts aloud, such as `the layers that cover the brain, in order, and what each does`. Reply with one "
                    "line per part and nothing else: the concept's name exactly as given, then ` >> `, the cue, then ` :: `, "
                    "then the ids of its cards separated by commas.")
            body = "\n\n".join("CONCEPT: %s\n%s" % (x["name"], "\n".join("%s | Q: %s | A: %s" % (i, self.by_id[i]["q"], self.by_id[i]["a"]) for i in x["cards"])) for x in m)
            try:
                r = self.model.reply(sysp, [{"role": "user", "content": body}])
            except Exception:
                r = ""
            by = {x["name"]: x for x in m}
            for x in m:
                x["parts"] = []
            for line in (r or "").splitlines():
                if ">>" in line and "::" in line:
                    cn, rest = line.split(">>", 1)
                    cue, idl = rest.rsplit("::", 1)
                    x = by.get(cn.strip(" -*`#"))
                    if x is not None:
                        x["parts"].append({"name": cue.strip(" -*`"), "cards": re.findall(r"[A-Z]+\d+-[A-Za-z]?\d+", idl)})
            m = whole(m)
            for x in m:         # parts of one card each are the cards again: they are joined three at a time, their cues with them
                ps = x["parts"]
                if len(x["cards"]) >= 3 and ps and sum(1 for pt in ps if len(pt["cards"]) == 1) >= 0.7 * len(ps):
                    x["parts"] = [{"name": "; ".join(pt["name"].rstrip(".") for pt in ps[k:k + 3]), "cards": [i for pt in ps[k:k + 3] for i in pt["cards"]]}
                                  for k in range(0, len(ps), 3)]
            for x in m:         # a concept the reply left whole is cut by fives, named by its own name
                if not x["parts"]:
                    cs = x["cards"]
                    x["parts"] = [{"name": x["name"] + (", part %d" % (k // 5 + 1) if len(cs) > 5 else ""), "cards": cs[k:k + 5]} for k in range(0, len(cs), 5)]
            keep(m)
            return m
        try:
            m = whole(json.load(open(path, encoding="utf-8")))
            if m:
                return parted(m)
        except (OSError, ValueError, KeyError, TypeError):
            pass
        if not cards:
            return []
        sys_ = ("You are given the study cards of one lecture, each with an id, a question and its answer. Group them under four "
                "to seven big concepts of the lecture: the ideas a student would name if asked what the lecture was about. "
                "Every card goes under exactly one concept. A concept's name is a short noun phrase in the lecture's own terms, "
                "and it gives away no card's answer. Reply with one line per concept and nothing else: the name, then ` :: `, "
                "then the ids of its cards separated by commas.")
        r = self.model.reply(sys_, [{"role": "user", "content": "\n\n".join("%s\nQ: %s\nA: %s" % (c["id"], c["q"], c["a"]) for c in cards)}])
        m = []
        for line in (r or "").splitlines():
            if "::" in line:
                name, rest = line.split("::", 1)
                m.append({"name": name.strip(" -*`#"), "cards": re.findall(r"[A-Z]+\d+-[A-Za-z]?\d+", rest)})
        m = whole(m) or whole([{"name": "The points of %s" % unit, "cards": ids}])
        keep(m)
        return parted(m)

    def descent_choices(self):
        """The lectures offered when `concepts` is said with none named: the page shows them as buttons."""
        if not getattr(self, "descent_pick", False):
            return []
        return [u for u in self.units if any(c.get("unit") == u and not self.is_held(c["id"]) for c in self.cards)]

    def descent_start(self, text):
        if self.mode != "study" or not self.gate_open:
            return self.say("Big concepts run inside an open Study session.")
        words = text.split()
        arg = words[1] if len(words) > 1 else ""
        if arg.lower() == "stop":
            if not getattr(self, "descent", None):
                return self.say("No concept walk is open.")
            self.descent = None
            return self.say("The concept walk is closed. Cards go on in the usual order.\n\n" + (self.pose(self.pick()) if self.open is None else "Card %s is still open." % self.open["card"]["id"]))
        unit = arg.upper()
        if unit not in self.units:
            self.descent_pick = True
            return self.say("Big concepts of which lecture?")
        try:
            m = self.concept_map(unit)
        except Exception as ex:
            return self.say("The concepts of %s could not be drawn up: %s" % (unit, ex))
        if not m:
            return self.say("%s has no cards to walk." % unit)
        self.open = None            # a card left open goes back to the usual order; nothing is logged for it
        self.unit = unit
        self.descent = {"unit": unit, "map": m, "i": -1, "stage": None, "queue": [], "tally": []}
        self.descent_steps()
        head = "The big concepts of %s, heaviest first:\n%s" % (unit, "\n".join("%d. %s (%d card%s, in %d part%s)" % (
            n + 1, x["name"], len(x["cards"]), "" if len(x["cards"]) == 1 else "s", len(x["parts"]), "" if len(x["parts"]) == 1 else "s") for n, x in enumerate(m)))
        return self.say(head + "\n\n" + self.descent_next())

    def descent_steps(self):
        """The walk's steps: every part of every concept, in the map's order. A walk begun before parts were drawn gets
        them here, and keeps its place by concept."""
        d = self.descent
        path = os.path.join(self.box.path, "concepts", "%s.json" % d["unit"])
        try:
            stamp = os.path.getmtime(path)
        except OSError:
            stamp = None
        if "steps" in d and d.get("stamp") != stamp:      # a walk begun before steps carried a stamp is rebuilt once too
            # the map was drawn again while this walk was open: the steps are rebuilt and the walk keeps its concept
            here = d["steps"][min(max(d["i"], 0), len(d["steps"]) - 1)] if d["steps"] else None
            d["map"] = self.concept_map(d["unit"])
            del d["steps"]
            d["stamp"] = stamp
            self.descent_steps()
            if here is not None and d["i"] >= 0:
                d["i"] = next((k for k, st in enumerate(d["steps"]) if (st["ci"], st["ti"]) >= (here["ci"], here["ti"])), len(d["steps"]))
            return d["steps"]
        if "steps" not in d:
            if not all(x.get("parts") for x in d["map"]):
                d["map"] = self.concept_map(d["unit"])
            d["steps"] = [{"ci": ci, "ti": ti, "tn": len(x["parts"]), "concept": x["name"], "name": pt["name"], "cards": pt["cards"]}
                          for ci, x in enumerate(d["map"]) for ti, pt in enumerate(x["parts"])]
            if d["i"] > 0 and "stamp" not in d:          # an older walk counted concepts
                d["i"] = next((k for k, st in enumerate(d["steps"]) if st["ci"] >= d["i"]), len(d["steps"]))
            try:
                d["stamp"] = os.path.getmtime(path)
            except OSError:
                d["stamp"] = None
        return d["steps"]

    def descent_line(self, single=False):
        d = self.descent
        st = self.descent_steps()[d["i"]]
        x = d["map"][st["ci"]]
        L = []
        if st["ti"] == 0 and st["tn"] > 1:
            L.append("Concept %d of %d in %s \u00b7 %s, in %d parts:\n%s" % (st["ci"] + 1, len(d["map"]), d["unit"], x["name"], st["tn"],
                     "\n".join("%d. %s (%d)" % (k + 1, pt["name"], len(pt["cards"])) for k, pt in enumerate(x["parts"]))))
        L.append("%s \u00b7 concept %d of %d \u00b7 %s%s\nSpeak to: %s.\n%s under it. Say it in your own words; a message that ends in a question "
                 "mark is answered from the lecture's lines." % (d["unit"], st["ci"] + 1, len(d["map"]), x["name"],
                 " \u00b7 part %d of %d" % (st["ti"] + 1, st["tn"]) if st["tn"] > 1 else "", st["name"].rstrip("."),
                 "%d cards sit" % len(st["cards"]) if len(st["cards"]) != 1 else "1 card sits"))
        if single:      # a part of one card: the card is asked; an account of it would be the same answer given twice
            L[-1] = "%s \u00b7 concept %d of %d \u00b7 %s%s \u00b7 one card" % (d["unit"], st["ci"] + 1, len(d["map"]), x["name"],
                    " \u00b7 part %d of %d" % (st["ti"] + 1, st["tn"]) if st["tn"] > 1 else "")
        return "\n\n".join(L)

    def descent_next(self):
        """The next part's opening line; after the last, the walk closes and the usual order goes on."""
        d = self.descent
        steps = self.descent_steps()
        d["i"] += 1
        self.open = None
        if d["i"] >= len(steps):
            got, of = sum(t[1] for t in d["tally"]), sum(t[2] for t in d["tally"])
            self.descent = None
            return "The concepts of %s are walked. Your accounts carried %d of %d cards; the rest were asked.\n\n%s" % (d["unit"], got, of, self.pose(self.pick()))
        self.unit = d["unit"]
        live = [i for i in steps[d["i"]]["cards"] if i in self.by_id and not self.is_held(i)]
        if not live:                # every card of this part has been held since the map was drawn
            return self.descent_next()
        if len(live) == 1:
            d["stage"], d["queue"] = "cards", list(live)
            return self.descent_line(single=True) + "\n\n" + self.pose(self.pick())
        d["stage"], d["queue"] = "account", []
        return self.descent_line()

    def descent_account(self, text):
        """The learner's account of the open concept, read against its cards in one call outside the conversation.
        Carried cards are named with their lines; cards left out, or stated against, are queued and asked as cards."""
        d = self.descent
        st = self.descent_steps()[d["i"]]
        x = {"name": "%s: %s" % (st["concept"], st["name"]), "cards": st["cards"]}
        cards = [self.by_id[i] for i in x["cards"] if i in self.by_id and not self.is_held(i)]
        marks, notes = {}, {}
        if not NO_ANSWER.match(text.strip()):
            sys_ = ("You read a learner's free account of one concept from a lecture against the study cards filed under that "
                    "concept. Each card has an id, a question (Q), its answer (A) and its source line. For each card decide one "
                    "of: `carried`, the account states the card's point, in any words; `against`, the account states the "
                    "opposite of the card's A or Source line; `missing`, neither. Something a card is silent on is not against "
                    "it, and a point stated only in part is `missing`. Reply with exactly one line per card, in the order given, "
                    "and nothing else: the id, a tab, the word; and for `against` only, another tab and, in under twenty words, "
                    "what the account says that the line contradicts. Never remark on the learner.")
            user = "CONCEPT\n%s\n\nCARDS\n%s\nEND CARDS\n\nACCOUNT\n%s\nEND ACCOUNT" % (
                x["name"], "\n\n".join("%s\nQ: %s\nA: %s\nSource: %s" % (c["id"], c["q"], c["a"], c["src"]) for c in cards), text)
            try:
                r = self.model.reply(sys_, [{"role": "user", "content": user}])
            except Exception as ex:
                return self.say("The model did not answer: %s. The concept still waits for your account." % ex)
            for line in (r or "").splitlines():
                mm = re.match(r"^\W*([A-Z]+\d+-[A-Za-z]?\d+)\W+(carried|against|missing)\b[\s:\u2014-]*(.*)$", line.strip(), re.I)
                if mm and mm.group(1) in x["cards"]:
                    marks[mm.group(1)] = mm.group(2).lower()
                    notes[mm.group(1)] = mm.group(3).strip()
        carried = [c for c in cards if marks.get(c["id"]) == "carried"]
        against = [c for c in cards if marks.get(c["id"]) == "against"]
        missing = [c for c in cards if marks.get(c["id"], "missing") == "missing"]
        d["stage"], d["queue"] = "cards", [c["id"] for c in against + missing]
        d["tally"].append((x["name"], len(carried), len(cards)))
        self.log({"type": "signal", "kind": "account", "concept": x["name"], "unit": d["unit"], "account": text[:800],
                  "carried": [c["id"] for c in carried], "against": [c["id"] for c in against], "missing": [c["id"] for c in missing],
                  "note": "%s: %d carried, %d against, %d left out, of %d" % (x["name"], len(carried), len(against), len(missing), len(cards))})
        L = ["Your account, read against the %d card%s of this part." % (len(cards), "" if len(cards) == 1 else "s")]
        if not carried and cards:
            L.append("Carried: none of this part's cards.")
        if carried:
            L.append("Carried, %d:\n%s" % (len(carried), "\n".join("\u00b7 %s: %s \u2192 %s" % (c["id"], c["q"].strip(), c["a"].strip()) for c in carried)))
        if against:
            L.append("Against the lecture's lines, %d:\n%s" % (len(against), "\n".join(
                "\u00b7 %s: %s\n  Source: %s" % (c["id"], notes.get(c["id"]) or "stated against this line", c["src"]) for c in against)))
        if d["queue"]:
            L.append("Asked next, %d: what the account left out%s." % (len(d["queue"]), " or stated against" if against else ""))
        else:
            L.append("Nothing under this part was left out.")
        return self.say("\n\n".join(L) + "\n\n" + self.pose(self.pick()))

    def without_card(self, cid):
        """The conversation with every earlier exchange on one card taken out: the learner's framed message and the reply
        to it. The log and the page keep them; only the grader stops reading them."""
        lead = re.compile(r"^\[the runner [^\n\]]*\bcard %s\b" % re.escape(cid))
        out, skip = [], False
        for m in self.history:
            if m["role"] == "user":
                skip = bool(lead.match(m["content"]))
            if not skip:
                out.append(m)
        return out

    def frame(self, o, c, text):
        """v0.15: the learner's message as the grader reads it, led by the runner's own line naming what it posed. The grader
        never saw the runner's posing in the conversation, only a system line that said a card was posed, and three times in
        one sitting (11-11-26) it graded the message against the card before. Logged, scored and shown is the text alone."""
        st = o.get("stage")
        if st == "probe":
            led = "the runner posed the probe of card %s: %s" % (c["id"], (c["probe"] or "").split("\u2192")[0].strip())
        elif st == "explain":
            led = "the runner asked the learner to explain card %s back in their own words" % c["id"]
        elif st == "again":
            led = "the runner posed card %s again, at once: %s" % (c["id"], c["q"])
        else:
            led = "the runner posed card %s: %s" % (c["id"], c["q"])
        return "[%s]\n%s" % (led, text)

    def after_attempt(self, o, c, text, conf, verdict, errs, grain, shown, wording=None):
        """An attempt is logged and the runner's next move made: the locate question, the explain-back, the probe or the next card."""
        e = {"type": "attempt", "item": c["id"], "concept": c["concept"], "unit": c.get("unit", self.unit), "stage": o["stage"],
             "format": c["format"], "verdict": verdict, "error": errs, "confidence": conf, "answer": text[:300],
             "latency_s": getattr(self, "last_latency", None)}
        if c.get("framework"):
            e["framework"] = c["framework"]
        if self.mode == "learn":
            e["grain"] = grain
        if o["stage"] == "probe":
            e["cue_free"] = c["cue_free"]
        if o["stage"] == "review":
            last = self.box_of(c["id"])[2]
            e["lag_days"] = (self.today - analyze.parse_date(last)).days if last else None
        if o.get("predicted") is not None:
            e["predicted"] = o["predicted"]
        if o.get("presentation"):
            e["presentation"] = o["presentation"]
        elif o.get("teach"):
            e["presentation"] = "question_first"
        if o["stage"] != "probe":
            self.attempted_ids.add(c["id"])
        if len(flat(text)) >= 12:
            self.scored.setdefault(said_key(text), c["id"])
        if wording:
            e["wording"] = wording
            # right in the learner's own words: the judgment stands, and the instructor's wording gets one more turn at the
            # end of the session, since a quiz is worded as the instructor words it
            if verdict == "correct" and wording == "close" and o["stage"] != "probe" and c["id"] not in self.wording_close:
                self.wording_close.append(c["id"])
        self.log(e)
        if o["stage"] != "probe" and verdict != "correct":
            if c["id"] not in self.missed:
                self.missed.append(c["id"])
            self.since_miss[c["id"]] = set()
            self.returned.discard(c["id"])
        missed_now = o["stage"] != "probe" and verdict != "correct"
        if not missed_now:
            self.again_n.pop(c["id"], None)
        slide = self.box.slide_image(self.unit, c["slide"])
        if "extra_unsupported" in errs:
            self.locate_again = missed_now
            self.locate_pending = c["concept"]
            self.locate_card = c
            self.open = None
            return self.say(shown + "\n\nWhere is that added part from: the lecture, a reading, or your own words?", slide)
        if o.get("teach") and not o.get("taught") and missed_now:
            # v0.15: the explain-back follows a teaching, and a teaching follows a miss. Until 11-11-26 a right answer on a
            # card marked for teaching (cold accuracy under 35%) was put into the explain-back stage with nothing asked, and the
            # session stood still at a "correct" (the first sitting of the app, card L11-09).
            # 11-24-26: the crash course waits for the explain-back too. Until then the teaching ended
            # "Explain that back in your own words" and the course dealt the next card. The recall three cards on stays
            # out of a crash course, where a miss returns once.
            o["taught"] = True
            if not self.crash():
                self.recall_due.append((c["id"], self.posed + 3))
            self.open = {"card": c, "stage": "explain", "teach": True, "taught": True}
            return self.say(shown, slide)
        if missed_now and o["stage"] != "explain" and not self.crash():
            # v0.12: corrected, then the same question at once, until right; the card still returns 3 or more cards later.
            # Not after an explain-back (11-11-26): one teaching, one explain-back, then the next card; the card returns later.
            return self.say(self.cut_runner_lines(shown, c, False) + "\n\n" + self.pose_again(c), slide)
        if o["stage"] == "explain":
            self.open = None
            return self.say(self.cut_runner_lines(shown, c, False) + "\n\n" + self.pose(self.pick()), slide)
        if verdict == "correct" and o["stage"] not in ("probe", "again") and c["probe"] and not self.probes_off() and not self.crash():
            return self.say(self.cut_runner_lines(shown, c, True) + "\n\n" + self.pose_probe(c), slide)
        self.open = None
        return self.say(self.cut_runner_lines(shown, c, False) + "\n\n" + self.pose(self.pick()), slide)

    def crash(self):
        """The crash course option. On while the set's manifest carries the line `- crash: yes`, read from the file
        each time so it can be put on or taken off a session that is open. In it: heaviest cards first as study already
        does, one pass, no probe after a right answer, no asking again at once; a missed card is corrected with its source
        and comes back once. A card taught after a miss waits for its explain-back."""
        try:
            with open(os.path.join(self.box.path, "manifest.md"), encoding="utf-8") as f:
                return bool(re.search(r"^\s*-\s*crash:\s*(yes|on|true)\b", f.read(), re.I | re.M))
        except OSError:
            return False

    def probes_off(self):
        return "R10" in ((self.box.overlay or {}).get("rules_off") or [])

    def read_verdict(self, reply):
        lines = [l for l in reply.strip().splitlines() if l.strip()]
        if not lines:
            return None, [], None
        # the verdict opens the reply, or follows the overlay's restate line: it is looked for in the first three lines
        v, at = None, 0
        for i, l in enumerate(lines[:3]):
            f = re.sub(r"^[\s>*#_`\-]+", "", l).strip().lower()
            for w, lv in VERDICTS.items():
                if re.match(r"^%s\b" % w, f):
                    v, at = lv, i
                    break
            if v:
                break
        if v is None:
            return None, [], None
        # the wording mark ("wording: close") is its own line and is not the error tag `wording`
        cand = [l for l in lines[at:at + 4] if not re.match(r"^\W*wording\W*:", l, re.I)][:3]
        head = " ".join(cand).lower()
        # `wording` and `format` are also plain English: they count as tags only in the run of tags that opens the verdict
        # line or the line under it, never from a sentence ("the wording on the slide is longer")
        errs = [x for x in ERRORS if x not in ("wording", "format") and re.search(r"\b%s\b" % x, head)]
        tags = "|".join(ERRORS)
        lead = re.compile(r"^\W*(?:(?:correct|partly|partial|no|wrong)\b\W*)?(?:errors?\W*:?\W*)?((?:%s)(?:\W+(?:and\W+)?(?:%s))*)" % (tags, tags), re.I)
        for l in cand[:2]:
            m = lead.match(l)
            if m:
                errs += [x for x in ("wording", "format") if re.search(r"\b%s\b" % x, m.group(1).lower()) and x not in errs]
        errs = [x for x in ERRORS if x in errs]
        if v == "wrong" and "no_answer" in errs:
            v = "none"
        grain = next((g for g in GRAINS if re.search(r"grain\W{0,3}%s\b|\(%s\)" % (g, g), head)), None)
        if v == "correct":
            errs = []
        return v, errs, grain

    def second_verdict(self, reply, first):
        """A verdict stated again, and differently, further down a reply ("Verdict: partly" under an opening "correct"):
        the last such, or None. Read only from lines that are a verdict and nothing else."""
        out = None
        for l in [x for x in reply.strip().splitlines() if x.strip()][1:10]:
            m = re.match(r"^\W*(?:final\s+)?verdict\W*:\W*(correct|partly|partial|no|wrong)\b", l, re.I) or re.match(r"^\W*(correct|partly|partial|no|wrong)\W*$", l, re.I)
            if m and VERDICTS[m.group(1).lower()] != first and first not in (None, "none"):
                out = VERDICTS[m.group(1).lower()]
        return out

    def read_wording(self, reply):
        """The wording mark of a graded reply: exact, close or off, read from a line `wording: <mark>` among the first six."""
        for l in [x for x in reply.strip().splitlines() if x.strip()][:6]:
            m = re.match(r"^\W*wording\W*:\W*(exact|close|off)\b", l, re.I)
            if m:
                return m.group(1).lower()
        return None

    def plain(self, shown):
        """A graded reply as the learner reads it: the error tags in plain words and the wording mark as a sentence. The
        log and the kept rows hold the tags (11-10-26: "extra_unsupported" was printed to the learner)."""
        tags = "|".join(PLAIN)
        bare = re.compile(r"^(\W*(?:(?:correct|partly|partial|no|wrong)\b\W*)?)(?:error\W*:\W*)?((?:%s)(?:\W+(?:%s))*)(\W*(?:\(grain[^)]*\))?\W*)$" % (tags, tags), re.I)
        # lines that say nothing: an empty "added" line, and a probe announced where the runner poses probes itself
        shown = re.sub(r"(?im)^\W*added, not in (?:what is held|this card)\W*:\W*(none|nothing|n/a)\W*$\n?", "", shown)
        shown = re.sub(r"(?im)^\W*probe to follow\W*$\n?", "", shown).rstrip()
        shown = re.sub(r"\n{3,}", "\n\n", shown)
        lines, seen = shown.split("\n"), 0
        for i, l in enumerate(lines):
            if not l.strip():
                continue
            seen += 1
            if seen > 6:
                break
            m = re.match(r"^(\W*)wording\W*:\W*(exact|close|off)\b(.*)$", l, re.I)
            if m:
                mark, rest = m.group(2).lower(), m.group(3)
                if mark == "off":
                    # 11-19-26: "Wording: a required term is off" named no term. The line names the term or is not shown.
                    term = re.sub(r"^[\s:;,.\u2014\u2013-]+", "", rest).strip().strip("`'\"")
                    lines[i] = ("%sWording: the term off is %s" % (m.group(1), term)) if len(term) >= 3 else None
                else:
                    lines[i] = "%sWording: %s%s" % (m.group(1), WORDING[mark], rest)
                continue
            m = bare.match(l)
            if m:
                said = "; ".join(PLAIN[x.lower()] for x in re.findall(tags, m.group(2), re.I))
                lines[i] = m.group(1) + said + m.group(3)
                continue
            m = re.match(r"^(\W*(?:error\W*:\W*)?)(%s)\b(\s*(?::|\u2014|-|\().*)$" % tags, l, re.I)
            if m:              # a tag that opens a line and is then explained: "omission: missing 2.01"
                lines[i] = m.group(1) + PLAIN[m.group(2).lower()] + m.group(3)
                continue
            lines[i] = re.sub(r"\b(no_answer|extra_unsupported)\b", lambda mm: PLAIN[mm.group(1)], l)
        # the grader sometimes ends by echoing the card's format label on a line of its own ("[short]", "[list]")
        lines = [x for x in lines if x is not None and not re.match(r"^\s*\[(?:%s)\]\s*$" % "|".join(FORMAT_WORDS), x, re.I)]
        return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip("\n")

    def read_signal(self, reply):
        m = BRACKET.findall(reply)
        if not m:
            return None
        kind = m[-1]
        c = self.open["card"]["concept"] if self.open else "all"
        self.log({"type": "signal", "kind": kind, "concept": c, "note": reply.strip().splitlines()[0][:200]})
        return kind

    def strip_new_card(self, reply):
        m = re.search(r"^new card:\s*\n(.*)", reply, re.S | re.M)
        if not m:
            return reply
        block = m.group(1).strip()
        if CARD_HEAD.search(block) and re.search(r"^- Q:", block, re.M) and re.search(r"^- A:", block, re.M):
            n = len(self.new_cards) + 1
            block = CARD_HEAD.sub(lambda mm: "**%s-Q%d**%s" % (self.unit, n, mm.group(2)), block, count=1)
            self.new_cards.append(block)
            p = os.path.join(self.box.mat, "learner cards %s.md" % self.unit)
            with open(p, "a", encoding="utf-8") as f:
                f.write(block + "\n\n")
            tmp = parse_bank(p)[0]
            for c in tmp:
                if c["id"] not in self.by_id:
                    c.update({"unit": self.unit, "weight": 0.0, "why": "filed from a question", "held": False})
                    self.cards.append(c)
                    self.by_id[c["id"]] = c
        return reply[:m.start()].rstrip() + "\n\n(a card was filed from that question)"

    # ---- ponder
    def ponder_turn(self, text):
        srcs = []
        for kind in ("slides", "transcript", "notes"):
            p = self.box.find(self.unit, kind)
            t = read_text(p) if p else None
            if t:
                srcs.append("=== file: %s ===\n%s" % (os.path.basename(p), t.strip()))
        sys_ = self.standing + "\n\nSOURCES OPEN\n" + "\n\n".join(srcs)
        if tokens(sys_) > self.window - 3000:
            keep = max(2000, (self.window - 3000 - tokens(self.standing)) * 4)
            sys_ = self.standing + "\n\nSOURCES OPEN (cut to the window; say where the reading stopped)\n" + "\n\n".join(srcs)[:keep]
        try:
            reply = self.ask_model(sys_, text)
        except Exception as ex:
            return self.say("The model did not answer: %s" % ex)
        for h, concept, body, src in CLAIM.findall(reply):
            self.log({"type": "claim", "holder": h.lower(), "concept": concept.strip(), "text": body.strip()[:400],
                      "source": (src.strip() or None) if src else None, "status": "open"})
        self.read_signal(reply)
        return self.say(reply)

    def reading_pass(self, unit):
        """Cards from an assigned reading (v0.13). The quiz of 11-10-26 drew 9 of 20 questions from readings and the kit
        wrote no card from one. One call: the model writes the bank from the reading's text, page by page; the runner then
        looks for every quoted source line in the reading itself and drops a card whose line is not there, or that poses
        a case, and says how many it dropped. What is filed is `<unit> Bank (reading).md`."""
        b = self.box
        rp = b.reading_of(unit)
        if not rp:
            return self.say("No reading is filed as %s." % unit)
        raw = b.text_of(rp)
        pages = [p for p in raw.split("\f")]
        text = "\n".join("=== page %d ===\n%s" % (i + 1, p.strip()) for i, p in enumerate(pages) if p.strip())
        if len(flat(raw)) < 400:
            self.log({"type": "pass", "unit": unit, "opened": {"reading": os.path.basename(rp)}, "able": {"deck": False, "bank": False},
                      "units": 0, "cards": {}, "dropped": 0, "note": "not able: the reading could not be read as text"})
            return self.say("%s could not be read as text (a scanned PDF has pictures of pages and no words). No card was written." % os.path.basename(rp))
        need = tokens(text) + tokens(section(self.reg, 8)) + 3500
        if need > self.window:
            return self.say("%s does not fit the model's window (%s of %s tokens). No card was written." % (os.path.basename(rp), "{:,}".format(need), "{:,}".format(self.window)))
        sy = b.find(unit, "syllabus")
        syt = read_text(sy) if sy else None
        days = (dt.date.fromisoformat(b.exam) - self.today).days if b.exam else None
        sys_ = ("You are the tutor of the Adaptive Recitation Register v" + register_version(self.reg) + ", writing the card bank for one "
                "assigned reading, unit %s. The runner files what you return after the marker and the learner sees none of it, so the "
                "whole bank goes in your reply after the line `=== bank ===`.\n\n"
                "What a card is. Each card asks for recall of one thing the reading states: a definition, a distinction, a rule, a "
                "requirement, a finding, a named list or the steps of a procedure. A card may pose a case where the reading's own "
                "lines settle it. The question is answerable from the reading alone, names no page, and "
                "does not give its answer away. The answer is short and is the reading's own statement.\n\n"
                "What is covered. The whole reading, in proportion to its sections, 12 to 30 cards for an article or a chapter: what "
                "its headings, its bolded or defined terms, its numbered rules and its summary carry. Nothing from the reference "
                "list, the author details or the acknowledgments. Where the syllabus or the course block below names what this "
                "reading is assigned for, that comes first.\n\n"
                "Tiers. 1: the syllabus or the reading's own summary, objectives or conclusion marks it. 2: a heading, a defined "
                "term or a numbered rule carries it. 3: stated in the body only.\n\n"
                "A is the point the source makes, in the fewest words; an example the source gives to illustrate it comes after the point or is left out, never in its place. "
                "Layout, exactly, because a program reads it. Each card:\n**%s-01** · tier 2 · short · p. 4\n- Q: ...\n- A: ...\n"
                "- Source: p. 4: \"a line copied word for word from that page\"\nThe format word is `short`, `list`, `paired`, `scenario` or "
                "`contrast`. The quoted line is copied character for character from the page text below, one unbroken run of at "
                "least six words; the runner looks for it in the reading and drops any card whose line it does not find.\n\n"
                "COURSE AROUND THE READING\ncourse: %s\nexam: %s\ntoday: %s%s\n%s\n\nREADING MATERIALS\n=== file: %s ===\n%s"
                % (unit, unit, b.course, b.exam or "not known", self.today.isoformat(), ("\ndays to the exam: %d" % days if days is not None else "") + ("\n\n" + self.pass_asks if getattr(self, "pass_asks", None) else ""),
                   ("=== file: %s ===\n%s" % (os.path.basename(sy), syt.strip()[:6000])) if syt else "syllabus: not in the box",
                   os.path.basename(rp), text))
        old_t, old_e = getattr(self.model, "timeout", None), getattr(self.model, "effort", None)
        if old_t:
            self.model.timeout = 2400
        if old_e:
            self.model.effort = None
        try:
            reply = self.ask_model(sys_, "pass %s: the bank for the reading" % unit)
            self.history = []
        except Exception as ex:
            return self.say("The model did not answer: %s" % ex)
        finally:
            if old_t:
                self.model.timeout = old_t
            if old_e:
                self.model.effort = old_e
        open(os.path.join(b.mat, ".pass-%s-bank-reply.md" % unit), "w", encoding="utf-8").write(reply)
        k = re.search(r"=== bank ===\n(.*)", reply, re.S)
        bank = (k.group(1) if k else reply).strip()
        heads = list(CARD_HEAD.finditer(bank))
        whole, kept, dropped = flat(raw), [], []
        fpages = [flat(p) for p in pages]
        for i, m in enumerate(heads):
            block = bank[m.start(): heads[i + 1].start() if i + 1 < len(heads) else len(bank)].strip()
            src = (re.search(r"^(?:- )?Source:\s*(.*)$", block, re.M) or [None, ""])[1]
            qs = [q for q in quoted(src) if len(flat(q).split()) >= 4]
            if not re.search(r"^(?:- )?Q:\s*\S", block, re.M) or not re.search(r"^(?:- )?A:\s*\S", block, re.M):
                dropped.append("%s: no question or no answer" % m.group(1))
            elif not qs:
                dropped.append("%s: it quotes no line of the reading" % m.group(1))
            elif not all(flat(q) in whole for q in qs):
                dropped.append("%s: its quoted line is not in the reading" % m.group(1))
            else:
                at = next((n + 1 for n, fp in enumerate(fpages) if flat(qs[0]) in fp), None)   # the page the line was found on
                if at:
                    block = re.sub(r"^((?:- )?Source:\s*)(?:p\.\s*\d+:\s*)?", lambda mm: "%sp. %d: " % (mm.group(1), at), block, count=1, flags=re.M)
                kept.append(block)
        by_tier = {}
        if kept:
            p = os.path.join(b.mat, "%s Bank (reading).md" % unit)
            with open(p + ".tmp", "w", encoding="utf-8") as f:
                f.write("Cards from the reading \"%s\". The runner found every quoted source line in the reading's text; the page is the page of the file.\n\n%s\n" % (os.path.basename(rp), "\n\n".join(kept)))
            os.replace(p + ".tmp", p)
            for c in parse_bank(p)[0]:
                by_tier[str(c["tier"])] = by_tier.get(str(c["tier"]), 0) + 1
            b.refresh()
            if unit in self.units:
                self.load_bank()
                self.name_from_log()
        self.log({"type": "pass", "unit": unit, "opened": {"reading": os.path.basename(rp)}, "able": {"deck": False, "bank": bool(kept)},
                  "units": 0, "cards": by_tier, "dropped": len(dropped), "problems": dropped,
                  "note": ("filed: %s Bank (reading).md" % unit) if kept else "nothing filed"})
        out = "%s, from \"%s\": %d card%s filed%s." % (unit, os.path.basename(rp), len(kept), "" if len(kept) == 1 else "s",
                                                       (" (" + ", ".join("tier %s: %d" % kv for kv in sorted(by_tier.items())) + ")") if by_tier else "")
        if dropped:
            out += "\nDropped by the runner's check, %d: %s." % (len(dropped), "; ".join(dropped))
        if not heads:
            out += "\nThe reply carried no card in the layout; nothing was filed."
        return self.say(out)

    # ---- following the lecture along the slides (v0.14)
    def follow(self, unit):
        """Which slide the instructor was speaking from at each line of the transcript, where the transcript carries no
        slide headings (a recording with no video). What the instructor says is said in relation to
        the slides, and following along should not be hard. One call: the model walks the transcript with the slides and
        marks each move, quoting the slide's own words it followed. The runner then looks for the quoted words on the slide
        named: found, the move stands; found on one other slide only, the move goes to that slide; found on none, it stands
        unchecked and is counted. What is filed is `<unit> follow (pass).json`; `Box.lecture` reads it."""
        b = self.box
        if re.match(r"R\d+$", unit or ""):
            return self.say("%s is a reading. There are no slides to follow." % unit)
        lec, pages = b.lecture(unit), b.slide_pages(unit)
        if not lec["file"] or not lec["lines"]:
            return self.say("No transcript with times is held for %s, so there is no lecture to follow." % unit)
        if not pages:
            return self.say("No slide text is held for %s, so there are no slides to follow along." % unit)
        if lec["anchored"]:
            return self.say("The transcript of %s carries slide headings already. Each line has its slide." % unit)
        raw = [l.strip() for l in (read_text(b.find(unit, "transcript")) or "").split("\n")]
        raw = [l for l in raw if not RECORDING.match(l) and not ANCHOR.match(l) and STAMP.match(l)]
        if len(raw) != len(lec["lines"]):
            raw = ["%s %s" % (x[1], x[3]) for x in lec["lines"]]
        n, last = len(raw), b.slide_count(unit)
        def page(k):
            t = re.sub(r"\n\s*\n+", "\n", pages.get(k, "")).strip()[:900]
            return "=== page %d ===\n%s" % (k, t if len(flat(t).split()) >= 3 else "(a picture or a title only; little or no text: %s)" % (re.sub(r"\s+", " ", t) or "none"))
        body, rec = [], None
        for i, l in enumerate(raw):
            if lec["lines"][i][0] != rec:
                rec = lec["lines"][i][0]
                if rec:
                    body.append("--- recording %s begins; its times start again ---" % rec)
            body.append("%d %s" % (i + 1, l))
        sys_ = ("You are following a lecture the way a student does who has the slides open. You are given the slides, as numbered "
                "pages of text, and the transcript, as numbered lines with times. What the instructor says is said in relation to the "
                "slides. Walk the transcript in order and mark each point where the instructor moves to another slide: forward, "
                "skipping, or back.\n"
                "Reply with one JSON object per line of your reply and nothing else:\n"
                "{\"line\": <number of the first transcript line said from the slide>, \"slide\": <the slide's page number>, \"on\": "
                "\"<three to ten words copied exactly from that slide's text that this stretch of talk speaks to>\"}\n"
                "Rules. Start at the first line that is said from one of these slides. A slide's own words, names, numbers and terms turning up in the talk are the "
                "evidence; copy the slide's words for \"on\" character for character, never the transcript's. Where the talk leaves "
                "the slides (a story, a question from the room, a break, housekeeping) the slide in front stays the same: write no "
                "object. Where the slide is a picture or has little text and the talk describes what is shown (\"you can see here\", "
                "\"this chart\"), place it and give \"on\": \"\". Do not move on because time has passed; move when the talk does. "
                "The slides given may be a cut of a longer deck, and the transcript cut passages of a longer lecture: where a stretch "
                "is plainly taught from material that is on none of these slides, write {\"line\": <its first line>, \"slide\": 0, "
                "\"on\": \"\"} and it is held to no slide, until the talk reaches one of these slides again.\n\n"
                "FOLLOW MATERIALS\nSLIDES\n" + "\n".join(page(k) for k in range(1, last + 1)) + "\n\nTRANSCRIPT\n" + "\n".join(body))
        need = tokens(sys_) + 6000
        if need > self.window:
            return self.say("The lecture of %s and its slides do not fit the model's window (%s of %s tokens). Nothing was followed." % (unit, "{:,}".format(need), "{:,}".format(self.window)))
        old_t, old_e, h0 = getattr(self.model, "timeout", None), getattr(self.model, "effort", None), list(self.history)
        if old_t:
            self.model.timeout = 2400
        if old_e:
            self.model.effort = None
        t0 = time.time()
        try:
            reply = self.ask_model(sys_, "follow %s" % unit)
        except Exception as ex:
            return self.say("The model did not answer: %s" % ex)
        finally:
            self.history = h0
            if old_t:
                self.model.timeout = old_t
            if old_e:
                self.model.effort = old_e
        open(os.path.join(b.mat, ".follow-%s-reply.md" % unit), "w", encoding="utf-8").write(reply)
        fp = {k: flat(t) for k, t in pages.items()}
        cuts, count, bad = [], {"found": 0, "moved": 0, "unfound": 0, "blank": 0, "off": 0}, 0
        for l in reply.splitlines():
            l = l.strip().rstrip(",")
            if not l.startswith("{"):
                continue
            try:
                o = json.loads(l)
                ln, sl, on = int(o["line"]), int(o["slide"]), str(o.get("on") or "")
            except Exception:
                bad += 1
                continue
            if not (1 <= ln <= n) or not (0 <= sl <= last):
                bad += 1
                continue
            fo = flat(on)
            if sl == 0:
                state, on = "off", ""
            elif len(fo.split()) < 2:
                state = "blank"
            elif fo in fp.get(sl, ""):
                state = "found"
            else:
                others = [k for k in fp if fo in fp[k]]
                if len(others) == 1:
                    sl, state = others[0], "moved"
                else:
                    state = "unfound"
            count[state] += 1
            cuts.append([ln, sl, on[:140], state])
        cuts.sort(key=lambda c: c[0])
        took = round(time.time() - t0)
        if not cuts:
            self.log({"type": "follow", "unit": unit, "transcript": lec["file"], "lines": n, "moves": 0, "dropped": bad, "took": took, "note": "nothing filed"})
            return self.say("The reply carried no move in the layout asked for. Nothing was filed for %s." % unit)
        doc = {"unit": unit, "transcript": lec["file"], "lines": n, "slides": last, "made": self.today.isoformat(), "model": self.model.label,
               "moves": len(cuts), "found": count["found"], "moved": count["moved"], "unfound": count["unfound"], "blank": count["blank"],
               "off": count["off"], "dropped": bad, "cuts": cuts}
        p = b.follow_path(unit)
        with open(p + ".tmp", "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=0)
        os.replace(p + ".tmp", p)
        b.refresh()
        if unit in self.units:
            self.load_bank()
            self.name_from_log()
        on_slides = len(set(c[1] for c in cuts if c[1]))
        self.log({"type": "follow", "unit": unit, "transcript": lec["file"], "lines": n, "moves": len(cuts), "slides_reached": on_slides,
                  "found": count["found"], "moved": count["moved"], "unfound": count["unfound"], "blank": count["blank"], "off": count["off"], "dropped": bad,
                  "took": took, "note": "filed: %s follow (pass).json" % unit})
        out = ["%s: the lecture's %d lines were followed across %d of its %d slides, in %d move%s." % (unit, n, on_slides, last, len(cuts), "" if len(cuts) == 1 else "s"),
               "%d move%s words the runner found on the slide named." % (count["found"], " quotes" if count["found"] == 1 else "s quote")]
        one = lambda k, a, b: "%d %s" % (k, a if k == 1 else b)
        if count["moved"]:
            out.append(one(count["moved"], "quoted words found on one other slide only, and went to that slide.", "quoted words found on one other slide only, and went to those slides."))
        if count["unfound"]:
            out.append(one(count["unfound"], "quotes words found on no slide; it stands unchecked.", "quote words found on no slide; they stand unchecked."))
        if count["blank"]:
            out.append(one(count["blank"], "is a place with no words to check: a picture, or talk about what is shown.", "are places with no words to check: a picture, or talk about what is shown."))
        if count["off"]:
            held = sum(1 for x in b.lecture(unit)["lines"] if x[2] is None)
            out.append("%d of the %d lines are held to no slide: the talk there is from material that is on none of these slides." % (held, n))
        if bad:
            out.append(one(bad, "line of the reply named no line or slide of this lecture and was left out.", "lines of the reply named no line or slide of this lecture and were left out."))
        return self.say("\n".join(out))

    # ---- the lecture pass
    def lecture_pass(self, unit):
        if re.match(r"R\d+$", unit or ""):
            return self.reading_pass(unit)
        b = self.box
        items, able_deck, able_bank = [], True, True
        sl = b.find(unit, "slides")
        imgs = sorted(glob.glob(os.path.join(b.slides, "%s-s*.jpg" % unit)))
        st = read_text(sl) if sl else None
        tr = b.find(unit, "transcript")
        trt = read_text(tr) if tr else None
        no = b.find(unit, "notes")
        nt = read_text(no) if no else None
        rec = b.find(unit, "recording")
        items.append("slides images %s" % ("yes (%d pages)" % len(imgs) if imgs else "no"))
        items.append("slide text %s" % ('yes ("%s")' % first_line(st) if st else "no"))
        items.append("recording %s" % ("no (boxed; the runner cannot play audio)" if rec else "no (not boxed)"))
        last_t = None
        if trt:
            ts = re.findall(r"\[(\d{1,3}:\d{2}(?::\d{2})?)\]", trt)
            last_t = ts[-1] if ts else None
            nrec = len([r for r in b.lecture(unit)["recordings"] if r[1]])
            if nrec > 1:      # a lecture in several recordings: its length is their sum, never the last time read (11-10-26)
                items.append('transcript yes ("%s"; %s)' % (first_line(trt), b.lecture_length(unit)))
            else:
                items.append('transcript yes ("%s"; last time %s)' % (first_line(trt), "[%s]" % last_t if last_t else "none"))
        else:
            items.append("transcript no")
        items.append('notes %s' % ('yes ("%s")' % first_line(nt) if nt else "no"))
        # v1.10: the course around the unit. The syllabus, the dates and today place what is built; they stop nothing.
        sy = b.find(unit, "syllabus")
        syt = read_text(sy) if sy else None
        udates = sorted(set(re.findall(r"\d{4}-\d{2}-\d{2}", " ".join(b.unit_files(unit)))))
        where = syllabus_place(syt, unit, udates) if syt else None
        items.append('syllabus %s' % (('yes ("%s"%s)' % (first_line(syt), ('; %s under "%s"' % (unit, where)) if where else "; %s not found in it by name or by date" % unit)) if syt else "no"))
        days = (dt.date.fromisoformat(b.exam) - self.today).days if b.exam else None
        items.append('dates %s' % ('yes (manifest: "exam: %s")' % b.exam if b.exam else "no (the manifest says exam: %s)" % (b.manifest.get("exam") or "nothing")))
        items.append('today yes (%s, the runner\'s clock%s)' % (self.today.isoformat(), "; %d days to the exam" % days if days is not None else ""))
        items.append("write files yes (the runner files what the model returns)")
        if not (st or imgs):
            able_deck = able_bank = False
        if not (trt or st):
            able_bank = False
        course = "COURSE AROUND THE UNIT\ncourse: %s\nunit: %s\nsyllabus: %s\nexam: %s\ntoday: %s%s\n" % (
            b.course, unit, os.path.basename(sy) if syt else "not opened", b.exam or "not known", self.today.isoformat(),
            "\ndays to the exam: %d" % days if days is not None else "")
        im = b.find(unit, "important")      # lecture processing's section for this lecture (11-15-26): what the lecture treated as important
        imt = read_text(im) if im else None
        if imt:
            items.append('important content yes ("%s")' % os.path.basename(im))
            course += ("important content: the file below of that name was made from this lecture by lecture processing; each point carries "
                       "the words it rests on. Weigh the deck and the cards toward what it marks as important; what it lists under Signals "
                       "as flagged by the instructor is tier 1.\n")
        # v0.17: questions the instructor has asked before, set in front of the pass by whoever holds them (course.past_block).
        # The slide-written cards of 11-18-26 carried 7 of 37 real questions; the pass had never seen one.
        past = getattr(self, "pass_extra", None) or {}
        if past.get("text"):
            items.append("past questions yes (%d of this unit, %d of other units)" % (past.get("unit", 0), past.get("other", 0)))
            course += "past questions: given under PAST QUESTIONS below, with what they are for.\n"
        else:
            items.append("past questions no")
        if getattr(self, "pass_asks", None):      # the forms the exam takes (exam.asks_block, 12-15-26)
            course += "\n" + self.pass_asks
        mats = course + "\n" + (past["text"].strip() + "\n\n" if past.get("text") else "") + "\n\n".join("=== file: %s ===\n%s" % (os.path.basename(p), t.strip()) for p, t in ((sy, syt), (sl, st), (tr, trt), (no, nt), (im, imt)) if t)
        need = tokens(mats) + tokens(section(self.reg, 2)) + 4000
        fit = need <= self.window
        check = "pass check: " + " · ".join(items) + "\nable: deck %s · bank %s%s" % (
            "yes" if able_deck and fit else "no (%s)" % ("needs the slides" if not able_deck else "the materials do not fit the window: %s of %s tokens" % ("{:,}".format(need), "{:,}".format(self.window))),
            "yes" if able_bank and fit else "no (%s)" % ("needs the deck, so the slides" if not able_deck else "needs a transcript or slide text to quote" if not able_bank else "the window"),
            "" if fit or not able_deck else "\n(the pass on a window smaller than the unit is not built)")
        opened = {"slides": ("images+text" if imgs and st else "images" if imgs else "text" if st else False),
                  "recording": False, "transcript": (last_t or (True if trt else False)), "notes": bool(nt),
                  "syllabus": bool(syt), "dates": b.exam or False, "today": self.today.isoformat(), "write": True,
                  "past": ({"unit": past.get("unit", 0), "other": past.get("other", 0), "unchecked": past.get("unchecked", 0), "held": past.get("held", 0)} if past.get("text") else False)}
        if not (able_deck and fit):
            self.log({"type": "pass", "unit": unit, "opened": opened, "able": {"deck": False, "bank": False}, "units": 0, "cards": {}, "dropped": 0,
                      "note": "not able"})
            return self.say(check)
        P = block_paragraphs(self.reg)
        rules = next((v for k, v in P.items() if k.startswith("the lecture pass")), "")
        base = ("You are the tutor of the Adaptive Recitation Register v" + register_version(self.reg) + ", performing the lecture pass for unit %s. The runner "
                "has already printed the pass check below; build only what it allows. The runner files what you return; the "
                "learner sees none of it. The course around the unit (its syllabus, the exam that covers it, today and the days left) "
                "is given under COURSE AROUND THE UNIT and as the syllabus file; place the unit by them as the register says, and "
                "say what is not known. Under the runner your reply is the file: the runner writes what you return after the marker "
                "to `deck <unit>.md` or `bank <unit>.md` in the box, and the learner never sees it. The register's rule that the bank "
                "goes to a file and never into the reply is met by that, so the whole bank goes in your reply after `=== bank ===`; "
                "a reply that says the bank was filed, or that it cannot write a file, or that waits for `print bank`, files "
                "nothing.\n\n%s\n\n%s" % (unit, rules, section(self.reg, 2)))
        old_t = getattr(self.model, "timeout", None)
        if old_t:
            self.model.timeout = 2400
        # At low thinking a slides-only pass read the build table as "no units, so no bank" and filed no card;
        # at the default it filed 39 (11-10-26). The pass runs at the default.
        old_e = getattr(self.model, "effort", None)
        if old_e:
            self.model.effort = None
        deck = bank = ""
        try:
            # Two calls, the deck then the bank with the deck in front of it: one reply would run past an output cap.
            sys_d = base + ("\n\nThis call builds the deck only. Reply with the line `=== deck ===` and then the whole deck: first the "
                            "map under the heading `## Map`, opening with the lines `course position:`, `exam:`, `days left:` and "
                            "`readings:` (each quoted from the file it was read in, or `not known` with why), then the lecture's arc with "
                            "slide ranges and the uncovered slides; then one `## ` heading per unit. Nothing before the marker is filed, "
                            "so the map is the only place the course placing reaches the deck.\n\nPASS MATERIALS\n") + mats
            reply = self.ask_model(sys_d, "pass %s: the deck" % unit)
            self.history = []
            open(os.path.join(b.mat, ".pass-%s-deck-reply.md" % unit), "w", encoding="utf-8").write(reply)
            d = re.search(r"=== deck ===\n(.*)", reply, re.S)
            deck = (d.group(1) if d else reply).strip()
            problems = deck_problems(deck)
            sys_k = (base + "\n\nThis call builds the bank from the deck below, which you built in the previous call. Reply with the "
                     "line `=== bank ===` and then the bank: its first line (`Tiers rest on the lecture alone: ...` where the exam or "
                     "the syllabus is not known, else `Tiers read against: <the exam, quoted>`), then the four lists under the bold headings "
                     "`**Wording — how the instructor said questions will be worded**`, `**Excluded — what the instructor said will not be "
                     "asked**`, `**Notes against the lecture — where the lecture differs from the learner's notes**` and `**Terms**` (a list with "
                     "nothing in it keeps its heading and says `none found`), then every card in exactly the layout of section 8, "
                     "line for line (`**%s-01** · tier 1 · short · slide 4`, then `- Q:`, `- A:`, `- Source:` lines), because a "
                     "program reads it; nothing else. A card's question asks the fact as an exam would: it never names the slide, "
                     "the deck or the lecture as its frame (`per the slides`, `what does the slide list`); where a fact lives is "
                     "the Source line's business. What the instructor said about an exam (that a thing will be asked, when it must "
                     "be known, how many of something to know) sets a card's tier and is never the card's question or any part of "
                     "its answer. A question establishes its point: a learner who knows the material can tell from the Q alone "
                     "which one thing the A line holds. A `why does it matter` or `what is important about` that several true "
                     "answers fit names the respect it asks in (`for treatment`, `for diagnosis`). Nor does a question ask "
                     "`what does the instructor say`: it asks the fact that was taught. A Probe line has one arrow: its stem, which is always "
                     "worded as a question and ends in `?` (a description of a situation is followed by its question in the same "
                     "stem: `... What is this called?`), then the arrow, then the answer.\n\nSECTION 8, THE BANK LAYOUT\n%s\n\nTHE DECK\n%s\n\nPASS MATERIALS\n%s"
                     % (unit, section(self.reg, 8), deck, mats))
            reply = self.ask_model(sys_k, "pass %s: the bank" % unit)
            self.history = []
            open(os.path.join(b.mat, ".pass-%s-bank-reply.md" % unit), "w", encoding="utf-8").write(reply)
            k = re.search(r"=== bank ===\n(.*)", reply, re.S)
            bank = (k.group(1) if k else reply).strip()
            if not CARD_HEAD.search(bank):
                # Seen 11-09-26 on Sonnet: the reply said the bank had been filed and carried no card. One re-ask, the fact named.
                problems.append("bank re-asked once: the first reply carried no card")
                reply = self.ask_model(sys_k + "\n\nYOUR LAST REPLY CARRIED NO CARD. Nothing was filed: the runner files only what "
                                       "follows `=== bank ===` in your reply, and the learner never sees it. Reply now with `=== bank ===` "
                                       "and the whole bank, first line, four lists and every card in the section 8 layout.",
                                       "pass %s: the bank, again" % unit)
                self.history = []
                open(os.path.join(b.mat, ".pass-%s-bank-reply-2.md" % unit), "w", encoding="utf-8").write(reply)
                k = re.search(r"=== bank ===\n(.*)", reply, re.S)
                bank = (k.group(1) if k else reply).strip()
            bank = re.sub(r"^bank follows: save it unread\s*\n(---\s*\n)?", "", bank)   # the print-bank line; the runner files, so it is noise
            if not (b.exam and syt) and not re.match(r"(?i)\s*tiers rest on the lecture alone", bank):
                why = " and ".join(w for w, ok in (("the exam is not known", not b.exam), ("no syllabus was opened", not syt)) if ok)
                bank = "Tiers rest on the lecture alone: %s.\n\n" % why + bank
            bank, unframed = unframe_stems(bank)
            if unframed:
                problems.append("%d question%s named the slide as its frame; the phrase was taken out" % (unframed, "" if unframed == 1 else "s"))
            problems += bank_problems(bank)
            lec = b.lecture(unit)
            if lec["header"]:      # the transcript file's own header is not speech (a pass quoted one as the instructor's wording, 11-10-26)
                hf, body = flat(lec["header"]), flat(" ".join(x[3] for x in lec["lines"]))
                bad = [q for q in quoted(bank) if len(flat(q)) > 20 and flat(q) in hf and flat(q) not in body]
                if bad:
                    problems.append("the bank quotes the transcript file's header as if it were said: \"%s\"" % bad[0][:80])
        except Exception as ex:
            return self.say(check + "\n\nThe model did not answer: %s" % ex)
        finally:
            if old_t:
                self.model.timeout = old_t
            if old_e:
                self.model.effort = old_e
        wrote = []   # problems ride on the pass line (section 4): `problem` is no signal kind of the register's
        if deck:
            p = os.path.join(b.mat, "%s deck (pass).md" % unit)
            open(p, "w", encoding="utf-8").write(deck + "\n")
            wrote.append(os.path.basename(p))
        cards = []
        if bank:
            p = os.path.join(b.mat, "%s Bank (pass).md" % unit)
            open(p, "w", encoding="utf-8").write(bank + "\n")
            wrote.append(os.path.basename(p))
            cards = parse_bank(p)[0]
            if unit in self.units and unit not in self.bank_paths:
                b.refresh()
                self.load_bank()
                self.name_from_log()
        by_tier = {}
        for c in cards:
            by_tier[str(c["tier"])] = by_tier.get(str(c["tier"]), 0) + 1
        self.log({"type": "pass", "unit": unit, "opened": opened, "able": {"deck": bool(deck), "bank": bool(bank)},
                  "units": len([h for h in re.findall(r"^## (.*)", deck, re.M) if not re.match(r"(map|slide map|arc|lecture arc|uncovered)\b", h.strip().lower())]),
                  "cards": by_tier, "dropped": 0, "problems": problems, "note": "filed: " + ", ".join(wrote)})
        out = check + "\n\nfiled: %s\ncards: %s" % (", ".join(wrote) or "nothing", ", ".join("tier %s: %d" % kv for kv in sorted(by_tier.items())) or "none")
        if problems:
            out += "\nfiled with problems: " + "; ".join(problems)
        if unit in self.units and self.gate_open and self.cards and self.open is None and self.practice is None:
            out += "\n\n" + self.pose(self.pick())
        return self.say(out)

    # ---- the practice set (v0.11)
    def practice_cards(self, n):
        """The cards a set is written from: the heaviest by weight and by how each unit is going, at least two from every
        unit in scope that has two, none held back."""
        need = self.unit_need()
        pool = sorted((c for c in self.cards if not c.get("held")), key=lambda c: -(c.get("weight", 0) * need.get(c.get("unit"), 1.0)))
        chosen = []
        for u in self.units:
            chosen += [c for c in pool if c.get("unit") == u][:2]
        for c in pool:
            if len(chosen) >= n:
                break
            if c not in chosen:
                chosen.append(c)
        return chosen

    def practice_start(self, low):
        if self.mode == "ponder" or not self.cards:
            return self.say("A practice set is written from a bank; none is loaded.")
        if not self.gate_open:
            return self.say("The gate is closed. Waive a missing item by name, add it to the box, or say a mode word.")
        m = re.search(r"\d+", low)
        n = max(4, min(30, int(m.group(0)))) if m else 12
        chosen = self.practice_cards(n)
        b = self.box
        form = b.manifest.get("format") or "multiple choice with four options, and true or false"
        P = block_paragraphs(self.reg)
        rules = next((v for k, v in P.items() if k.startswith("the practice set")), "")
        wording = []
        for u in self.units:
            bp = self.bank_paths.get(u)
            head = open(bp, encoding="utf-8").read() if bp else ""
            first = CARD_HEAD.search(head)
            mm = re.search(r"\*\*Wording[^\n]*\n(.*?)(?=\n\*\*|\Z)", head[:first.start()] if first else head, re.S)
            if mm and not re.search(r"none found", mm.group(1), re.I):
                wording.append(mm.group(1).strip()[:600])
        blocks, pools = [], {}
        for c in chosen:
            u = c.get("unit", self.unit)
            st = b.slide_text(u, c["slide"])
            rl = self.reading_lines(c["q"] + " " + c["a"], 600)
            blocks.append("CARD %s\nQ: %s\nA: %s\nSource: %s%s%s" % (
                c["id"], c["q"], c["a"], c["src"], ("\nSlide %s text:\n%s" % (c["slide"], st[:900])) if st else "",
                ("\nReading lines:\n" + rl) if rl else ""))
            if u not in pools:
                pools[u] = " ".join([flat("\n".join(b.slide_pages(u).values())), flat(" ".join(x[3] for x in b.lecture(u)["lines"]))] +
                                    [flat(b.text_of(rp)) for rp in b.reading_files()])
        sys_ = ("You are writing a practice set for the Adaptive Recitation Register v%s. The runner chose the cards below by weight "
                "and by the log. Write one item for each card, in the form this course's quizzes take: %s.\n\n%s\n\n"
                "Reply with the line `=== practice ===` and then one JSON object per line, and nothing else:\n"
                '{"card":"<id>","type":"mc","stem":"...","options":["...","...","...","..."],"key":"B","quote":"<the line the key rests on, '
                'word for word, from the card\'s Source, its slide text or its reading lines>","where":"<slide N, a time, or the reading\'s file name>"}\n'
                '{"card":"<id>","type":"tf","stem":"...","key":"true","quote":"...","where":"..."}\n'
                "The runner checks every quote against the files, drops an item whose quote is in none of them, and shuffles the "
                "options, so no option refers to another (`all of the above`, `both A and B`)." % (register_version(self.reg), form, rules))
        if wording:
            sys_ += "\n\nHOW THE INSTRUCTOR SAID QUESTIONS WILL BE WORDED (from the banks)\n" + "\n".join(wording)
        sys_ += "\n\nCARDS\n" + "\n\n".join(blocks)
        old_e, h0, o0 = getattr(self.model, "effort", None), self.history, self.open
        if old_e:
            self.model.effort = None       # written at the default thinking level, as the pass is
        self.history, self.open = [], None
        try:
            reply = self.ask_model(sys_, "practice: %d items" % len(chosen))
        except Exception as ex:
            return self.say("The model did not answer: %s. No set was written." % ex)
        finally:
            if old_e:
                self.model.effort = old_e
            self.history, self.open = h0, o0
        body = reply.split("=== practice ===", 1)[-1]
        ids, items, dropped = {c["id"] for c in chosen}, [], []
        name = "set-%s-%d" % (self.today.isoformat(), len(glob.glob(os.path.join(b.mat, "practice", "set-*.json"))) + 1)
        rng = random.Random(name)
        for line in body.splitlines():
            line = line.strip().rstrip(",")
            if not line.startswith("{"):
                continue
            try:
                it = json.loads(line)
            except ValueError:
                dropped.append("a line that is not JSON")
                continue
            why = self.practice_check(it, ids, pools)
            if why:
                dropped.append("%s: %s" % (it.get("card") or "?", why))
                continue
            it = {"card": it["card"], "type": it["type"].lower(), "stem": str(it["stem"]).strip(), "key": str(it["key"]).strip(),
                  "options": [re.sub(r"^\s*[A-Da-d][.)]\s+", "", str(x)).strip() for x in (it.get("options") or [])],
                  "quote": str(it["quote"]).strip(), "where": str(it.get("where") or "").strip()}
            if it["type"] == "mc":
                right = it["options"][LETTERS.index(it["key"].upper()[:1])]
                rng.shuffle(it["options"])
                it["key"] = LETTERS[it["options"].index(right)]
            else:
                it["key"] = it["key"].lower()
            items.append(it)
        if not items:
            return self.say("No item of the set passed the runner's check (%s). No set was written." % ("; ".join(dropped[:4]) or "the reply held none"))
        os.makedirs(os.path.join(b.mat, "practice"), exist_ok=True)
        with open(os.path.join(b.mat, "practice", name + ".json"), "w", encoding="utf-8") as f:
            json.dump({"name": name, "form": form, "items": items, "dropped": dropped}, f, ensure_ascii=False, indent=1)
        self.open = self.locate_card = self.locate_pending = None     # an open card not yet attempted is posed again after the set
        self.practice = {"name": name, "items": items, "i": 0, "answers": []}
        lead = "Practice set %s: %d item%s, in the quiz's form (%s). No answer is marked until the end; `stop` ends it early." % (
            name, len(items), "" if len(items) == 1 else "s", form)
        if dropped:
            lead += "\nDropped by the runner's check, %d: %s." % (len(dropped), "; ".join(dropped[:5]))
        return self.say(lead + "\n\n" + self.practice_pose())

    def practice_check(self, it, ids, pools):
        """Why an item of a set is not kept, or None: it names a chosen card, has the form, and its quoted line is in a file held."""
        if not isinstance(it, dict):
            return "not an object"
        c = self.by_id.get(it.get("card"))
        if not c or c["id"] not in ids:
            return "names no chosen card"
        typ = str(it.get("type", "")).lower()
        if len(str(it.get("stem", "")).strip()) < 15:
            return "no stem"
        if typ == "mc":
            opts = it.get("options")
            if not isinstance(opts, list) or len(opts) != 4 or len({flat(str(o)) for o in opts}) != 4 or any(not flat(str(o)) for o in opts):
                return "not four different options"
            if str(it.get("key", "")).strip().upper()[:1] not in LETTERS or not str(it.get("key", "")).strip():
                return "key is not A to D"
            right = str(opts[LETTERS.index(str(it["key"]).strip().upper()[:1])])
            if phrases(right) & phrases(str(it.get("stem", ""))):
                return "its stem carries the key's own words"      # seen 11-11-26: the stem named the group the key names
        elif typ == "tf":
            if str(it.get("key", "")).strip().lower() not in ("true", "false"):
                return "key is not true or false"
        else:
            return "type is not mc or tf"
        q = flat(str(it.get("quote", "")))
        if len(q) < 12:
            return "no quoted line"
        if q not in flat(c["a"] + " " + c["src"]) and q not in pools.get(c.get("unit", self.unit), ""):
            return "its quoted line is in no file held"
        return None

    def practice_pose(self):
        P = self.practice
        it = P["items"][P["i"]]
        head = "Practice %d of %d · " % (P["i"] + 1, len(P["items"]))
        if it["type"] == "mc":
            return head + it["stem"] + "\n" + "\n".join("%s. %s" % (LETTERS[k], o) for k, o in enumerate(it["options"]))
        return head + it["stem"] + "\nTrue or false?"

    def practice_choices(self):
        if getattr(self, "esc_offer", None) and self.practice is None:
            return [ESC_YES, ESC_NO]      # the page draws whatever is here as tap buttons; an escalation's offer rides on it
        return self._practice_choices()

    def _practice_choices(self):
        if self.practice is None:
            return []
        return list(LETTERS) if self.practice["items"][self.practice["i"]]["type"] == "mc" else ["true", "false"]

    def practice_turn(self, text):
        P = self.practice
        it, low = P["items"][P["i"]], text.strip().lower()
        if low in ("stop", "quit"):
            return self.practice_finish()
        if it["type"] == "mc":
            m = re.match(r"^\W*([a-d])\b", low)
            ans = m.group(1).upper() if m else None
            if not ans:
                return self.say("Answer with A, B, C or D; `stop` ends the set.\n\n" + self.practice_pose())
        else:
            ans = "true" if re.match(r"^\W*(t|true)\b", low) else "false" if re.match(r"^\W*(f|false)\b", low) else None
            if not ans:
                return self.say("Answer true or false; `stop` ends the set.\n\n" + self.practice_pose())
        P["answers"].append(ans)
        P["i"] += 1
        if P["i"] < len(P["items"]):
            return self.say(self.practice_pose())
        return self.practice_finish()

    def practice_finish(self):
        """The set marked by its keys, by code. Each item is logged as its own `practice` line, which the analyzer leaves
        out of the boxes: choosing an answer is not recalling it. A missed item's card comes back as a card."""
        P, self.practice = self.practice, None
        right, L = 0, []
        for k, (it, ans) in enumerate(zip(P["items"], P["answers"]), 1):
            c = self.by_id[it["card"]]
            ok = ans == it["key"]
            right += ok
            self.log({"type": "practice", "set": P["name"], "item": c["id"], "unit": c.get("unit"), "format": it["type"],
                      "verdict": "correct" if ok else "wrong", "answer": ans, "key": it["key"]})
            if not ok:
                show = lambda a: ("%s. %s" % (a, it["options"][LETTERS.index(a)])) if it["type"] == "mc" else a
                L.append("%d. %s\n   You: %s\n   Key: %s\n   Source: \"%s\"%s" % (
                    k, it["stem"], show(ans), show(it["key"]), it["quote"], (" (%s)" % it["where"]) if it["where"] else ""))
                if c["id"] not in self.missed:
                    self.missed.append(c["id"])
                self.since_miss[c["id"]] = set()
                self.returned.discard(c["id"])
        done = len(P["answers"])
        if not done:
            out = "Practice set %s stopped before the first answer; nothing is scored." % P["name"]
        else:
            out = "Practice set %s: %d of %d%s." % (P["name"], right, done, "" if done == len(P["items"]) else " answered (stopped at %d of %d)" % (done, len(P["items"])))
            if L:
                out += "\n\nMissed:\n" + "\n".join(L) + "\n\nEach missed item's card comes back as a card."
        nxt = self.pick()
        return self.say(out + ("\n\n" + self.pose(nxt) if nxt else ""))

    # ---- close
    def begin_end(self):
        if self.mode == "ponder" or not self.cards or self.ending:
            return self.finish()
        self.ending = True
        R = self.R()
        q = [cid for cid in self.missed if cid not in self.returned and cid not in self.parked]
        q += [cid for cid in self.parked if cid not in q]
        q += [cid for cid in self.wording_close if cid not in q and cid in self.by_id]
        self.practice = None
        q += [k for k, it in R["items"].items() if it["box"] == 2 and k in self.by_id and k not in q and k in self.attempted_ids]
        self.end_queue = q
        if self.open and self.open["stage"] != "probe":
            self.end_queue.insert(0, self.open["card"]["id"])
        self.open = None
        if not self.end_queue:
            return self.finish()
        return self.say("End-of-session pass: %d card(s).\n\n%s" % (len(self.end_queue), self.pose(self.pick())))

    def print_log(self):
        mine = [e for e in self.events if e.get("session") == self.sid]
        return "\n".join(json.dumps({k: v for k, v in e.items() if not k.startswith("_")}, ensure_ascii=False) for e in mine)

    def finish(self):
        self.closed = True
        out = ["Session %s closed. Log: %d event(s) this session, written as they happened." % (self.sid, len([e for e in self.events if e.get("session") == self.sid]))]
        cmd = [sys.executable, "-I", os.path.join(HERE, "analyze.py"), "analyze", self.box.log, "--today", self.today.isoformat(), "--out", self.box.path]
        if os.path.isfile(os.path.join(self.box.path, "overlay.json")):
            cmd += ["--overlay", os.path.join(self.box.path, "overlay.json")]
        if self.box.exam:
            cmd += ["--exam", self.box.exam]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0:
            first = next((l for l in r.stdout.splitlines() if l.strip()), "")
            out.append("Brief written. " + first)
            lines = [l for l in r.stdout.splitlines() if l.lower().startswith(("- mode", "- gate", "- stall", "- settings", "- next"))]
            out += lines[:6]
        else:
            out.append("The analyzer failed: " + (r.stderr or r.stdout)[-400:])
        if self.mode == "learn":
            nxt = self.next_unit()
            if nxt:
                m = Session(self.box, self.model, self.window, self.today, nxt, "learn").materials_check()
                out.append("Next unit %s: %s" % (nxt, "materials present" if not m["missing"] else "missing " + "; ".join(m["missing"])))
        if self.problem_lines:
            out.append("Problems: " + "; ".join(self.problem_lines))
        return self.say("\n\n".join(out))

    def next_unit(self):
        m = re.match(r"^([A-Za-z]+)(\d+)$", self.unit)
        return "%s%d" % (m.group(1), int(m.group(2)) + 1) if m else None


# ---------------------------------------------------------------- surfaces

def terminal(s):
    print(s.open_session())
    while not s.closed:
        try:
            t = input("\n> ")
        except (EOFError, KeyboardInterrupt):
            print()
            t = "end"
        r = s.on_learner(t)
        print("\n" + r)
        sl = s.shown[-1].get("slide")
        if sl:
            print("[slide: %s]" % os.path.basename(sl))


PAGE = os.path.join(HERE, "runner_page.html")


def serve(s, port, host="127.0.0.1"):
    lock = threading.Lock()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def state(self):
            shown = [{"who": x["who"], "text": x["text"], "slide": ("/slide/" + os.path.basename(x["slide"])) if x.get("slide") else None, "t": x["t"]} for x in s.shown]
            return json.dumps({"shown": shown, "mode": s.mode, "unit": ", ".join(s.units), "closed": s.closed, "course": s.box.course,
                               "choices": s.practice_choices() or (["skip"] if s.open and s.open["stage"] == "again" and s.again_n.get(s.open["card"]["id"], 0) >= 2 else []), "practice": s.practice is not None,
                               "practice_at": ("%d of %d" % (s.practice["i"] + 1, len(s.practice["items"]))) if s.practice else None,
                               "model": getattr(s.model, "label", "?"), "gate": s.gate_open, "posed": s.posed,
                               "open": (s.open["card"]["id"] if s.open else None),
                               "stage": (s.open["stage"] if s.open else None),
                               "locate": s.locate_card is not None}, ensure_ascii=False).encode("utf-8")

        def do_GET(self):
            if self.path == "/":
                self._send(200, open(PAGE, "rb").read(), "text/html; charset=utf-8")
            elif self.path == "/state":
                self._send(200, self.state())
            elif self.path.startswith("/slide/"):
                name = os.path.basename(self.path[len("/slide/"):])
                p = os.path.join(s.box.slides, name)
                if os.path.isfile(p) and name.endswith(".jpg"):
                    self._send(200, open(p, "rb").read(), "image/jpeg")
                else:
                    self._send(404, b"no such slide", "text/plain")
            else:
                self._send(404, b"not here", "text/plain")

        def do_POST(self):
            if self.path != "/say":
                return self._send(404, b"not here", "text/plain")
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
            with lock:
                s.on_learner(body.get("text", ""))
            self._send(200, self.state())

    srv = ThreadingHTTPServer((host, port), H)
    s.open_session()
    print("the page is at http://%s:%d  (one learner; stop with Ctrl-C)" % (host, port))
    if host not in ("127.0.0.1", "localhost", "::1"):
        # a port the tailnet's access policy does not list hangs the page on the other machine with no error (11-10-26)
        print("another machine opens it only if the network lets it reach %s on port %d; on a tailnet the access policy lists "
              "each port, for example \"%s:%d\"" % (host, port, host, port))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if not s.closed:
            print(s.on_learner("end"))


def main(argv=None):
    ap = argparse.ArgumentParser(description="a Kit session run by code around any chat model")
    ap.add_argument("box")
    ap.add_argument("--model", required=True, help="openai:<base url> | claude-cli | stub")
    ap.add_argument("--model-name", help="the model's name at the endpoint, or the claude model (haiku, sonnet)")
    ap.add_argument("--key-env", help="environment variable holding an API key, if the endpoint needs one")
    ap.add_argument("--window", type=int, default=16384, help="the model's context window in tokens")
    ap.add_argument("--surface", choices=("page", "terminal"), default="page")
    ap.add_argument("--port", type=int, default=8921)
    ap.add_argument("--host", default="127.0.0.1", help="the address the page listens on; a Tailscale address lets another machine on the tailnet open it")
    ap.add_argument("--unit"); ap.add_argument("--mode", choices=MODES); ap.add_argument("--today")
    ap.add_argument("--no-rows", action="store_true", help="do not keep the model's calls in tutor_rows.jsonl")
    a = ap.parse_args(argv)
    box = Box(a.box, a.unit, a.mode)
    model = make_model(a.model, a.model_name, a.key_env)
    today = analyze.parse_date(a.today) if a.today else None
    s = Session(box, model, a.window, today, a.unit, a.mode, rows=not a.no_rows)
    if a.surface == "terminal":
        s.surface = "terminal"
        terminal(s)
    else:
        serve(s, a.port, a.host)
    return 0


if __name__ == "__main__":
    sys.exit(main())
