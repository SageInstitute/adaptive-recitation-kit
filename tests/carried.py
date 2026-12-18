#!/usr/bin/env python3
"""carried.py: the Kit taken somewhere else. A copy is made by `kit.py carry`, given settings of its own, and used there:
the setup check, any server's model answering and seeing, transcribing on the machine itself, the Binder's passes made by the
app. Stand-in servers and a stand-in Whisper; no model is called and nothing leaves the machine.

    python3 tests/carried.py
"""
import http.server, json, os, re, shutil, stat, subprocess, sys, tempfile, threading, time, urllib.request
KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
C = os.path.join(os.path.expanduser("~/.cache")); os.makedirs(C, exist_ok=True)
W = tempfile.mkdtemp(prefix="carried ", dir=C)          # a space in the path, on purpose
ok = []
def chk(name, cond, detail=""):
    ok.append(bool(cond)); print(("PASS " if cond else "FAIL ") + name + (" | " + str(detail)[:500] if detail and not cond else ""))

SENT = []
def server(mode):
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def out(self, code, d):
            b = json.dumps(d).encode(); self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        def do_GET(self): self.out(200, {"data": [{"id": "fake"}]})
        def do_POST(self):
            d = json.loads(self.rfile.read(int(self.headers["Content-Length"]))); SENT.append(d)
            last = d["messages"][-1]["content"]
            if isinstance(last, list) and mode == "blind":
                return self.out(500, {"error": {"message": "image input is not supported - hint: if this is unexpected, you may need to provide the mmproj"}})
            if mode == "lost": return self.out(200, {"choices": [{"message": {"content": "<think>on and on"}, "finish_reason": "length"}]})
            t = '{"colour": "red"}' if isinstance(last, list) else "<think>eye...</think>\n\nMovement"
            self.out(200, {"choices": [{"message": {"content": t, "reasoning_content": "thoughts"}, "finish_reason": "stop"}]})
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=s.serve_forever, daemon=True).start()
    return "openai:http://127.0.0.1:%d/v1" % s.server_address[1]

to = os.path.join(W, "The Kit")
env = {k: v for k, v in os.environ.items() if not k.startswith("KIT_")}
run = lambda *a, **k: subprocess.run([sys.executable] + list(a), cwd=to if os.path.isdir(to) else W, env=env, capture_output=True, text=True, timeout=120, **k)
r = run(os.path.join(KIT, "kit.py"), "carry", to)
chk("a copy is made", r.returncode == 0 and os.path.isfile(os.path.join(to, "app.py")), r.stderr)
have = [os.path.relpath(os.path.join(d, f), to) for d, _, fs in os.walk(to) for f in fs]
chk("it carries no settings, no log of use and no record", not [f for f in have if re.search(r"instance\.json|\.jsonl|CHANGELOG|/runs/|GRADE|SITTING", f)], have)
own = re.compile(r"/home/[a-z]+/|[A-Za-z]:[/\\]Users[/\\]\w|\b100\.\d+\.\d+\.\d+|SageStorage|[\w.]+@\w+\.\w+|[\w-]+\.ts\.net\b")      # a tailnet name too (12-17-26: Radio's address sat in app.html)
left = [(f, l.strip()[:90]) for f in have if f.endswith((".py", ".sh", ".html", ".json", ".txt")) and not f.startswith("tests/")
        for l in open(os.path.join(to, f), encoding="utf-8") if own.search(l)]
chk("no file of it names a person's folder, machine or address", not left, left)
r2 = run(os.path.join(KIT, "kit.py"), "carry", to)
chk("a folder that holds something is not written over", r2.returncode != 0 and "nothing was copied" in r2.stderr, r2)
r = run("kit.py", "check")
chk("with no settings the check says what to do, and stops no one's shell with a trace", r.returncode == 1 and "copy instance.example.json" in r.stdout and "Traceback" not in r.stderr, r)
r = run("kit.py", "start")
chk("with no settings a start says what is missing", r.returncode and "no model is named" in r.stderr, r.stderr)

lib = os.path.join(W, "My Courses"); course = os.path.join(lib, "FAKE Course"); os.makedirs(os.path.join(course, "Lectures"))
def settle(**d):
    base = {"library": "../My Courses", "host": "127.0.0.1", "speech": {"where": "here", "device": "cpu", "python": os.path.join(W, "fake python")}}
    base.update(d); json.dump(base, open(os.path.join(to, "instance.json"), "w"))
# a stand-in for the Python that has Whisper: it has the programs, and it writes a result
fake = os.path.join(W, "fake python")
open(fake, "w").write('''#!/bin/bash
case "$1" in -c) exit 0;; esac
shift; out="$1"; shift; [ "$1" = "--voice" ] && { v="$2"; shift 2; }
mkdir -p "$out"; echo "whisper $KIT_SPEECH_MODEL $KIT_SPEECH_DEVICE"
printf '{"whisper":"%s","recordings":[{"file":"%s","n":%d}],"errors":[]}' "$KIT_SPEECH_MODEL" "$(basename "$1")" $# > "$out/result.json"
'''); os.chmod(fake, 0o755)
seeing = server("sees")
settle(model={"use": seeing, "name": "fake"})
r = run("kit.py", "check", "--ask")
chk("another model: the check asks it, shows it a picture, and the Kit can start", r.returncode == 0 and re.search(r"^ok +The model can see", r.stdout, re.M) and re.search(r"^ok +Transcribing recordings, on this machine", r.stdout, re.M), r.stdout + r.stderr)
pic = [d for d in SENT if isinstance(d["messages"][-1]["content"], list)]
chk("the picture went inside the message, after its file's name", pic and pic[0]["messages"][-1]["content"][1]["text"] == "File: square.png" and pic[0]["messages"][-1]["content"][2]["image_url"]["url"].startswith("data:image/png;base64,iVBOR"), pic)

sys.path.insert(0, to)
os.environ["KIT_INSTANCE"] = os.path.join(to, "instance.json")
import runner, course as co, transcriber, binder, lecture
chk("what is imported is the copy", runner.__file__.startswith(to))
m = runner.OpenAIChat(seeing[7:], "fake")
chk("a model's thinking is not taken for its reply", m.reply("s", [{"role": "user", "content": "x"}]) == "Movement")
try: runner.OpenAIChat(server("lost")[7:]).reply("s", [{"role": "user", "content": "x"}]); said = ""
except RuntimeError as ex: said = str(ex)
chk("a reply that was all thinking is said to be none", "ran out of room" in said, said)
tries = []
class Flaky(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"])); tries.append(1)
        if len(tries) < 3: self.connection.close(); return
        b = json.dumps({"choices": [{"message": {"content": "back"}, "finish_reason": "stop"}]}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
fs = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Flaky); threading.Thread(target=fs.serve_forever, daemon=True).start()
fl = runner.OpenAIChat("http://127.0.0.1:%d/v1" % fs.server_address[1]); fl.WAITS = (.1, .1, .1); fl.effort = None
chk("a model that stops in the middle of a long call is asked again", fl.reply("s", [{"role": "user", "content": "x"}]) == "back" and len(tries) == 3, tries)
fl.base = "http://127.0.0.1:9"; fl.effort = "low"; t0 = time.time()
try: fl.reply("s", [{"role": "user", "content": "x"}]); said = ""
except OSError as ex: said = str(ex)
chk("one that is not there at all is said to be so after one more try", "refused" in said and time.time() - t0 < 3, said)
blind = runner.OpenAIChat(server("blind")[7:], "fake")
import kit
png = os.path.join(W, "a b.png"); open(png, "wb").write(kit.red_square())
chk("a model that cannot see gives none, and the page says so", co.see(blind, [png], "?") is None)
import intake
make = __import__("importlib.util", fromlist=["x"]).spec_from_file_location("ls", os.path.join(to, "tests", "lecture_states.py"))
src = open(os.path.join(to, "tests", "lecture_states.py"), encoding="utf-8").read()
ns = {}; exec(src[src.index("def make_pdf"):src.index("class Scripted")], ns)
pdf = os.path.join(W, "two.pdf"); ns["make_pdf"](pdf, [["one"], ["two"]]); SENT.clear()
got = co.see(m, [pdf], "?")
chk("a PDF of notes is sent page by page", got and len([p for p in SENT[-1]["messages"][-1]["content"] if p["type"] == "image_url"]) == 2, got)
try: co.see(m, [os.path.join(W, "x.heic")], "?"); said = ""
except RuntimeError as ex: said = str(ex)
chk("a kind of picture it cannot send is named", ".heic" in said, said)

rec = os.path.join(W, "L1 Recording 1.m4a"); open(rec, "wb").write(b"FAKE")
out = os.path.join(W, "out it's")
res = transcriber.run([rec, rec], out, voice=rec, say=lambda l: None)
chk("recordings are transcribed on the machine itself, through names with spaces and a quote", res["whisper"] == "large-v3" and res["recordings"][0] == {"file": "a.m4a", "n": 2}, res)
open(fake, "w").write("#!/bin/bash\ncase \"$1\" in -c) exit 0;; esac\nexit 3\n")
try: transcriber.run([rec], out, say=lambda l: None); said = ""
except RuntimeError as ex: said = str(ex)
chk("a transcribing that fails says so and leaves no older result in its place", "without a result" in said and not os.path.exists(os.path.join(out, "result.json")), said)
settle(model={"use": seeing}, speech={"where": "here", "python": os.path.join(W, "no such python")})
chk("a machine without the speech programs is told of the list", transcriber.ready()[0] is False and "requirements.txt" in transcriber.ready()[1], transcriber.ready())
settle(model={"use": seeing}, speech={"where": "wsl"})
chk("a far machine with no address is said", "names no host" in transcriber.ready()[1], transcriber.ready())
settle(model={"use": seeing}, speech={"where": "wsl", "host": "nobody@127.0.0.1", "name": "the PC"})
chk("a far machine that is away is said", transcriber.ready() == (False, "the PC did not answer"), transcriber.ready())
open(os.path.join(to, "instance.json"), "w").write("{oops")
r = run("kit.py", "check"); chk("settings that cannot be read are said to be so", "could not be read" in r.stderr and "Traceback" not in r.stderr, r.stderr)

# the app alone: it opens, takes the library from its settings, and sorts the Binder itself
import socket
so = socket.socket(); so.bind(("127.0.0.1", 0)); port = so.getsockname()[1]; so.close()
settle(model={"use": seeing, "name": "fake"}, port=port, watch=True, speech={"where": "here", "python": os.path.join(W, "no such python")})
b = os.path.join(course, "Binder"); os.makedirs(b)
f = os.path.join(b, "L1 Notes.md"); open(f, "w").write("FAKE"); os.utime(f, (time.time() - 600,) * 2); st = os.stat(f)
json.dump({"L1 Notes.md": [st.st_size, int(st.st_mtime)]}, open(os.path.join(b, ".binder-state.json"), "w"))
p = subprocess.Popen([sys.executable, "kit.py", "start"], cwd=to, env=env, stdout=open(os.path.join(W, "log"), "w"), stderr=subprocess.STDOUT)
try:
    home = None
    for _ in range(60):
        try: home = json.load(urllib.request.urlopen("http://127.0.0.1:%d/api/home" % port, timeout=3)); break
        except OSError: time.sleep(.25)
    chk("the page opens there with its own library and model", home and home["library"] == lib and "fake" in home["model"], (home, open(os.path.join(W, "log")).read()))
    for _ in range(20):
        if os.path.isfile(os.path.join(course, "Lectures", "L1 Notes.md")): break
        time.sleep(.25)
    chk("the app sorts the Binder where no timer does", os.path.isfile(os.path.join(course, "Lectures", "L1 Notes.md")), open(os.path.join(W, "log")).read())
finally:
    p.terminate(); p.wait()
shutil.rmtree(W)
print("%d of %d held" % (sum(ok), len(ok)))
sys.exit(0 if all(ok) else 1)
