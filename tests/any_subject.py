"""any_subject.py: intake, card forms, worked problems and the mock exam, on three FAKE sets that share no subject: a course with
calculations (dosing), a course of description (a harbour's history) and a set that is no course (a job interview). 12-15-26.
A stand-in answers every model call. Needs pdftotext, pdfunite and chromium (which makes the test's PDFs).

    python3 tests/any_subject.py
"""
import json, os, re, sys, subprocess, tempfile, shutil, zipfile, datetime as dt
KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, KIT)
import runner, course, exam, intake, app as A
WORK = tempfile.mkdtemp(prefix="any-subject-", dir=(os.makedirs(os.path.expanduser("~/.cache"), exist_ok=True), os.path.expanduser("~/.cache"))[1])
ok = []
def chk(name, cond, detail=""): ok.append(bool(cond)); print(("PASS " if cond else "FAIL ") + name + ((" | " + str(detail)[:500]) if not cond else ""))
def pdf(path, pages):
    h = path[:-4] + ".html"
    open(h, "w", encoding="utf-8").write('<html><meta charset="utf-8"><body>' + "".join('<div%s>%s</div>' % (' style="page-break-before:always"' if i else "", "".join("<p>%s</p>" % l for l in p.split("\n"))) for i, p in enumerate(pages)) + "</body></html>")
    subprocess.run(["chromium", "--headless", "--no-sandbox", "--disable-gpu", "--user-data-dir=" + WORK + "/prof", "--no-pdf-header-footer", "--print-to-pdf=" + path, "file://" + h], capture_output=True, timeout=300)
    os.remove(h); return open(path, "rb").read()
DOSE = ["Dosing by weight\ndose = weight × rate\nThe rate is given in mg per kg of body weight.", "Dilution\nC_2 = C_1 × V_1 / V_2\nThe amount of drug is the same before and after water is added.", "Routes\nAn oral drug passes the liver before it reaches the blood. An injected drug does not."]
HARBOUR = ["The harbour opened in spring\nThe town council paid for the first pier.", "Two guilds ran the docks\nThe Ropewalk guild loaded ships. The Lantern guild lit the channel at night."]
JOB = ["The role\nThe supervisor plans the weekly rota and trains new staff.", "The organisation\nIt publishes poems and runs a public reading room."]
class Fake(runner.ClaudeCLI):
    def __init__(self): super().__init__("fake"); self.calls, self.say = [], []
    def reply(self, system, messages):
        self.calls.append((system, messages[-1]["content"])); return self.say.pop(0) if self.say else ""
try:
    lib = os.path.join(WORK, "lib"); os.makedirs(lib)
    m = Fake(); app = A.App(lib, lambda: m, 200000)
    ids = {n: app.new_set(c, n, (dt.date.today() + dt.timedelta(days=20)).isoformat())[0] for c, n in (("FAKE Dosing", "dose"), ("FAKE History", "harbour"), ("FAKE Interview", "job"))}
    for n, pages in (("dose", DOSE), ("harbour", HARBOUR), ("job", JOB)):
        r = app.take(ids[n], "first.pdf", "slides", "L1", pdf(os.path.join(WORK, n + ".pdf"), pages)); chk("%s: a deck is filed" % n, "Filed as the slides" in r, r)
    B = lambda n: app.box(ids[n])
    # ---- intake
    b = B("dose"); n1 = len(b.slide_pages("L1"))
    r = app.take(ids["dose"], "again.pdf", "slides", "L1", open(os.path.join(WORK, "dose.pdf"), "rb").read())
    chk("the same deck under another name is not added twice", "already holds this deck" in r and len(B("dose").slide_pages("L1")) == n1, r)
    r = app.take(ids["dose"], "second.pdf", "slides", "L1", pdf(os.path.join(WORK, "second.pdf"), ["Half-life\nAfter one half-life, half of the drug is left in the blood.", "x"]))
    b = B("dose"); P = b.slide_pages("L1")
    chk("a second deck's pages follow the first's, and the first keep their numbers", "Dosing by weight" in P[1] and "Half-life" in P[n1 + 1] and "slides %d to" % (n1 + 1) in r, r)
    chk("every page of both has its picture", all(b.slide_image("L1", k) for k in range(1, n1 + 3)))
    d = [u for u in app.describe(ids["dose"])["units"] if u["unit"] == "L1"][0]
    chk("a page of almost no words is named as waiting to be read", d["look"] >= 1, d["look"])
    sl = b.find("L1", "slides"); look = intake.waiting(sl); seen = []
    def see(paths, how):
        seen.append([os.path.basename(p) for p in paths]); chk("the picture handed over is there to be opened", all(os.path.getsize(p) > 500 for p in paths))
        return json.dumps([{"file": os.path.basename(p), "adds": "t½ = 0.693 / k"} for p in paths])
    r = intake.read_pictures(sl, see, course.json_in)
    chk("what a picture says is on its page, marked as read from it", "Read from the picture:\nt½ = 0.693 / k" in B("dose").slide_text("L1", look[-1]), r)
    chk("a page read is not asked for again", intake.waiting(sl) == [])
    chk("the runner can find a line read off a picture", B("dose").read_in("L1", ["t½ = 0.693 / k"])[1] == 0)
    d0 = intake.load(sl); d0["look"] = [1]; intake.save(sl, d0)
    r = intake.read_pictures(sl, lambda p, h: "no json here", course.json_in); chk("a reading that did not come back leaves its page waiting", intake.waiting(sl) == [1] and "Not read" in r, r)
    r = intake.read_pictures(sl, lambda p, h: None, course.json_in); chk("a model that opens no picture says so", "cannot open a picture" in r, r)
    d0["look"] = []; intake.save(sl, d0)
    # a deck's notes: two slides in an order the file names do not give, and one hidden
    px = os.path.join(WORK, "d.pptx"); body = lambda t: '<p:sp><p:nvPr><p:ph type="body"/></p:nvPr><a:p><a:r><a:t>%s</a:t></a:r></a:p></p:sp><p:sp><p:ph type="sldNum"/><a:p><a:t>9</a:t></a:p></p:sp>' % t
    with zipfile.ZipFile(px, "w") as z:
        z.writestr("ppt/presentation.xml", '<p:sldId id="1" r:id="r2"/><p:sldId id="2" r:id="r3"/><p:sldId id="3" r:id="r1"/>')
        z.writestr("ppt/_rels/presentation.xml.rels", '<Relationship Target="slides/slide1.xml" Id="r1"/><Relationship Id="r2" Target="slides/slide2.xml"/><Relationship Id="r3" Target="slides/slide3.xml"/>')
        for k in (1, 2, 3):
            z.writestr("ppt/slides/slide%d.xml" % k, '<p:sld %s>%s</p:sld>' % ('show="0"' if k == 3 else "", "<m:oMath/>" if k == 1 else ""))
            z.writestr("ppt/slides/_rels/slide%d.xml.rels" % k, '<Relationship Id="a" Target="../notesSlides/notesSlide%d.xml"/>' % k); z.writestr("ppt/notesSlides/notesSlide%d.xml" % k, body("note of file %d" % k))
    chk("speaker notes follow the order shown, hidden slides and slide numbers left out, equations named", intake.deck_parts(px) == ({"1": "note of file 2", "2": "note of file 1"}, [2], 2), intake.deck_parts(px))
    chk("a file taken in before this has its waiting pages counted", isinstance(intake.waiting(B("harbour").find("L1", "slides")), list))
    # ---- how the exam asks
    t = exam.asks_block(B("job")); chk("with nothing pressed the material decides", "has not been said" in t and "scenario" in t)
    exam.set_asks(B("job"), ["recall", "nonsense"]); t = exam.asks_block(B("job")); chk("recall alone asks for no situations", "No `scenario` card" in t and exam.asks(B("job")) == ["recall"], t)
    exam.set_asks(B("job"), []); chk("unpressing all goes back to the material", exam.asks(B("job")) == [])
    words = re.compile(r"statistic|t-test|anova|neuro|brain|lecture \d|psycholog", re.I)
    chk("no subject is named in what a model is told", not any(words.search(x) for x in (exam.asks_block(B("job")), exam.PROB_SYS, exam.SOLVE_SYS, exam.KEY_SYS, exam.WRITTEN_SYS, intake.LOOK_SYS, course.PAST_HEAD)))
    S = runner.Session(B("job"), m, 200000, unit="L1", mode="study", rows=False); S.pass_asks = exam.asks_block(B("job")); m.say = ["=== deck ===\n## Map", "=== bank ===\n**L1-01** · tier 3 · short · slide 1\n- Q: q?\n- A: a\n- Source: slide 1: \"x\""]; S.lecture_pass("L1")
    chk("the forms reach both calls of the pass", sum("HOW THE EXAM ASKS" in c[0] for c in m.calls) == 2, len(m.calls))
    # ---- worked problems
    chk("a set with sums offers problems; the two without do not", [exam.any_problem(B(n)) for n in ("dose", "harbour", "job")] == [True, False, False])
    for l, want in (("df = n − 1", 1), ("rate = 3 / 4", 1), ("x = √n", 1), ("F = MS1 / MS2", 1), ("dose = rate × weight", 1), ("total = price + tax + 5", 1), ("CNS = brain + spinal cord", 0), ("- **Brainstem = midbrain + pons + medulla**", 0),
                    ("OR = 1.13 (0.77 – 1.64)", 0), ("low-level = poor", 0), ("mood and/or affect = state", 0), ("A => B", 0), ("5 = very well-known", 0), ("The pier - built in 1961 - stands", 0)): chk("%r %s a calculation" % (l, "is" if want else "is not"), bool(exam.sum_line(l)) == bool(want))
    n0 = len(m.calls); r = exam.write_problems(B("harbour"), "L1", m); chk("a description is asked for no problem, and no model is called", "no calculation" in r and len(m.calls) == n0, r)
    good = {"title": "dose", "q": "A patient weighs {w} kg. The rate is {r} mg per kg. What is the dose?", "given": {"w": {"min": 40, "max": 90, "step": 1}, "r": {"min": 2, "max": 9, "step": 1}}, "answers": [{"ask": "dose in mg", "sum": "w*r", "places": 0}], "steps": ["dose = {w} × {r}"], "quote": "dose = weight × rate", "unit": "L1"}
    bad = [dict(good, title="no line", quote="dose = weight / rate"), dict(good, title="zero", answers=[{"ask": "x", "sum": "w/(r-r)", "places": 1}]), dict(good, title="code", answers=[{"ask": "x", "sum": "__import__('os').system('true')", "places": 0}]),
           dict(good, title="open", q="No number here?"), dict(good, title="wrong sum", answers=[{"ask": "dose in mg", "sum": "w+r", "places": 0}]), "not a problem"]
    def solve(system, user):
        out = []
        for p in re.split(r"\n\n(?=p\d+\n)", user):
            w, r_ = re.search(r"weighs (\d+)", p), re.search(r"rate is (\d+)", p); out.append({"id": p.split("\n")[0], "answers": [int(w.group(1)) * int(r_.group(1))]})
        return json.dumps(out)
    class Two(Fake):
        def reply(self, system, messages): return json.dumps([good] + bad) if system == exam.PROB_SYS else solve(system, messages[-1]["content"])
    r = exam.write_problems(B("dose"), "L1", Two()); L = exam.problems(B("dose"))["items"]
    chk("only the sound problem is kept, each other with its reason", len(L) == 1 and all(x in r for x in ("no line", "zero", "code", "open", "wrong sum", "6 left out")), r)
    p1, p2 = exam.pose_problem(B("dose")), exam.pose_problem(B("dose")); chk("what is posed holds no sum and no answer", "sum" not in json.dumps(p1) and "{" not in p1["q"], p1)
    w, r_ = map(int, re.findall(r"\d+", p1["q"])[:2]); x, e = exam.mark_problem(B("dose"), p1["id"], p1["seed"], ["%d mg" % (w * r_)]); chk("the right number is right, its unit beside it", x and x["right"], (x, e))
    x, e = exam.mark_problem(B("dose"), p1["id"], p1["seed"], [str(w * r_ + 1)]); chk("a number one off is not", x and not x["right"] and x["rows"][0]["answer"] == str(w * r_))
    x, e = exam.mark_problem(B("dose"), p1["id"], p1["seed"], ["between 4 and 5"]); chk("an answer of two numbers is asked for again, not marked", x is None and "single number" in e, e)
    x, e = exam.mark_problem(B("dose"), p1["id"], p1["seed"], []); chk("the working can be shown with nothing written", x and not x["right"] and x["steps"] == ["dose = %d × %d" % (w, r_)], x)
    for s, v in (("-.5", -.5), ("1,200", 1200), ("3/4", .75), ("x = −2.10", -2.1), ("12%", 12), ("", None), ("two", None)): chk("%r is read as %s" % (s, v), exam.number(s) == v, exam.number(s))
    chk("a share raised to a large power is a sum; a runaway one is not", abs(exam.work_out("100 * 0.5 ** (t / 4)", {"t": 72}) - 100 * .5 ** 18) < 1e-9 and not any(True for _ in [0] if exam.check_template({"q": "{a}", "given": {"a": {"min": 5, "max": 50}}, "answers": [{"ask": "x", "sum": "a ** 60"}], "quote": "dose = weight", "unit": "L1"}, {"L1": "dose = weight"}) is None))
    chk("a rounding step is forgiven, a count is not", exam.near(2.49, 2.5, 2) and not exam.near(2.4, 2.5, 2) and not exam.near(17, 18, 0) and exam.near(18, 18, 0))
    # ---- the mock exam, on the harbour
    b = B("harbour"); Q = [{"id": "q%d" % i, "file": "f.txt", "n": i, "form": "mc", "question": "FAKE question %d: who lit the channel at night?" % i, "choices": ["A. The Ropewalk guild", "B. The Lantern guild"], "marked": None, "correct": "B", "ok": None} for i in range(1, 9)]
    Q += [{"id": "q9", "file": "f.txt", "n": 9, "form": "short", "question": "Who paid for the first pier?", "choices": [], "marked": None, "correct": None, "ok": None}, {"id": "q10", "file": "f.txt", "n": 10, "form": "label", "question": "Name the pier", "choices": [], "marked": None, "correct": "x", "ok": None}]
    course._write(os.path.join(course.assess_dir(b, "Old test"), "items.json"), {"items": Q, "read_files": ["f.txt"]})
    held = exam.hold_back(b); block = course.past_block(b, "L1", held); chk("half of the questions are held, and the writer sees none of them", len(held) == 4 and not any(("question %s:" % k.split("q")[-1]) in block["text"] for k in held), held)
    exam.shown_to_pass(b, block["keys"]); chk("a question once shown is never held later", not set(exam.hold_back(b)) & set(block["keys"]))
    v = exam.mock_view(b); chk("the questions that can be marked are counted", (v["questions"], v["markable"], v["keyed"], v["unkeyed"]) == (10, 9, 8, 1), v)
    m.say = ["```json\n" + json.dumps({"id": "QUESTION 1", "answer": "The town council", "quote": "The town council paid for the first pier.", "unit": "L1"}) + "\n```"]; r = exam.find_keys(b, m); chk("an answer found in the material is kept with its line", exam.ready(b)["keyed"] == 9, r)
    M = exam._mock(b); M["keys"] = {}; course._write(exam.mock_path(b), M); m.say = [json.dumps([{"id": "1", "answer": "The king", "quote": "The king paid for it."}])]; exam.find_keys(b, m); chk("an answer whose line is not there is not", exam.ready(b)["keyed"] == 8)
    pap, e = exam.start_mock(b, 20); chk("a clean mock is the held questions, with no key in it", pap and len(pap["items"]) == 4 and "correct" not in json.dumps(pap) and pap["clean"], (pap, e))
    chk("a second cannot be opened over it", exam.start_mock(b, 5)[1] is not None); chk("a closed page finds it again", exam.mock_view(b)["open"]["id"] == pap["id"])
    s, e = exam.hand_in(b, pap["id"], {str(i["n"]): (1 if i["n"] else 0) for i in pap["items"]}, m, .5); chk("choices are marked by code", s and (s["score"], s["of"]) == (3, 4), (s and s["score"], e))
    s, e = exam.strike(b, s["id"], s["rows"][0]["key"]); chk("a question copied wrong leaves the score", (s["score"], s["of"]) == (3, 3), (s["score"], s["of"])); chk("the questions sat are spent", exam.start_mock(b, 5)[0] is None)
    M = exam._mock(b); M["keys"] = {"Old test::q9": {"answer": "The town council", "quote": "x", "unit": "L1"}}; M["held"] = ["Old test::q9"]; course._write(exam.mock_path(b), M)
    pap, _ = exam.start_mock(b, 5); m.say = ["garbage"]; s, e = exam.hand_in(b, pap["id"], {"0": "it was the councillors"}, m); chk("a marking that did not come back scores nothing and keeps the paper open", s is None and exam.mock_view(b)["open"], e)
    m.say = [json.dumps([{"n": 0, "mark": "right"}])]; s, e = exam.hand_in(b, pap["id"], {"0": "it was the councillors"}, m); chk("then it is marked", s and s["score"] == 1, e)
    chk("an empty set says it has none", exam.mock_view(B("job"))["questions"] == 0 and exam.start_mock(B("job"), 5)[0] is None)
    chk("entries sent one to a line are all read", len(exam.rows_in('{"n": 1, "mark": "right"}\n{"n": 2, "mark": "wrong"}') or []) == 2 and exam.rows_in("no") is None)
    for a, want in (("B", 1), ("b.", 1), ("The Lantern guild", 1), ("B. The Lantern guild", 1), ("The Rope guild", None)): chk("the key %r names its choice" % a, exam.as_choice(a, Q[0]["choices"]) == want, exam.as_choice(a, Q[0]["choices"]))
    # a set whose cards were written before the list of shown questions was kept
    b = B("job"); course._write(os.path.join(course.assess_dir(b, "Old"), "items.json"), {"items": Q, "read_files": []}); open(b.log, "a").write(json.dumps({"type": "pass", "unit": "L1", "opened": {"past": {"unit": 3}}}) + "\n")
    chk("questions an earlier writer may have seen are never called unseen", exam.mock_view(b)["fresh"] == 0 and exam.hold_back(b) == []); exam.shown_to_pass(b, ["Old::q1"]); chk("nor after the cards are written again", exam.hold_back(b) == [] and exam.mock_view(b)["fresh"] == 0 and exam.start_mock(b, 5)[0] is None)
    course._write(os.path.join(course.assess_dir(b, "New"), "items.json"), {"items": Q, "read_files": []}); chk("a test added later can be held", len(exam.hold_back(b)) == 4 and all(k.startswith("New::") for k in exam.hold_back(b)))
    b = B("harbour"); runner.analyze.load(b.log); chk("the new log lines move no card", app.progress(ids["harbour"])["answers"]["first"] == 0)
finally:
    shutil.rmtree(WORK, ignore_errors=True)
print("%d of %d" % (sum(ok), len(ok))); sys.exit(0 if all(ok) else 1)
