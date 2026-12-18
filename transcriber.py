#!/usr/bin/env python3
"""transcriber.py: where recordings are turned into words, and the trip there and back. Standard library only.

The work itself is `speech/` (Whisper with word times, who is speaking, the pictures of a Zoom video). It needs an NVIDIA
card to be quick. Where it runs is the `speech` part of instance.json:

    {"where": "here"}                                     on this machine (the default)
    {"where": "wsl", "host": "user@address"}              on a Windows PC's WSL, reached by ssh

and, for either: "python" (the Python that has faster-whisper), "speakers_python" (the one that has pyannote; may be the same,
and without it speakers are not told apart), "model" (large-v3), "device" (cuda or cpu), "min_free_mb" (6000).
The scripts travel with each job, so the far machine holds only the installed programs.
"""
import json, os, shutil, subprocess, tempfile, time
import settings

HERE = os.path.dirname(os.path.abspath(__file__))
SPEECH = os.path.join(HERE, "speech")
PARTS = ("process.py", "diarize.py", "process.sh")


def conf():
    d = dict(settings.read().get("speech") or {})
    d.setdefault("where", "here"); d.setdefault("device", "cuda"); d.setdefault("model", "large-v3"); d.setdefault("min_free_mb", 6000)
    d["name"] = d.get("name") or ("the PC" if d["where"] == "wsl" else "this machine")
    return d


def q(s):
    return "'" + str(s).replace("'", "'\\''") + "'"


def env_lines(d):
    """The settings as lines of a shell script. A `~` is left bare, so it is the far machine's home."""
    out = []
    for key, var in (("python", "KIT_SPEECH_PYTHON"), ("speakers_python", "LP_SPK_PY"), ("model", "KIT_SPEECH_MODEL"), ("device", "KIT_SPEECH_DEVICE")):
        v = d.get(key)
        if v:
            v = str(v)
            out.append("export %s=%s" % (var, '"$HOME"' + q(v[1:]) if v.startswith("~/") else q(v)))
    return out


def ssh(d, cmd, timeout=60, stdin=None):
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", d["host"], cmd], input=stdin, capture_output=True, text=True, timeout=timeout)


def shell(d, script, timeout=60):
    """A short script run where the transcribing is done, sent by its input so nothing passes through another shell's quoting."""
    if d["where"] == "wsl":
        return ssh(d, "wsl.exe -e bash -s", timeout, script)
    return subprocess.run(["bash", "-s"], input=script, capture_output=True, text=True, timeout=timeout)


def ready():
    """(True, '') when the machine answers, has what it needs and its card has room; else (False, why)."""
    d = conf()
    if d["where"] == "wsl" and not d.get("host"):
        return False, "instance.json names no host for the transcribing"
    if d["where"] not in ("here", "wsl"):
        return False, "instance.json's speech.where is \"%s\"; it can be here or wsl" % d["where"]
    try:
        r = shell(d, "\n".join(env_lines(d)) + '\n"${KIT_SPEECH_PYTHON:-python3}" -c "import faster_whisper, av, numpy" 2>/dev/null && echo has\n'
                     "nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader,nounits 2>/dev/null | head -1\nexit 0\n", 60)
    except (subprocess.TimeoutExpired, OSError):
        return False, "%s did not answer" % d["name"]
    if r.returncode != 0:
        return False, "%s did not answer" % d["name"]
    lines = r.stdout.split("\n")
    if "has" not in [l.strip() for l in lines]:
        # how to install them, said whole (12-17-26: a newcomer was told only the file's name)
        how = ("python3 -m venv ~/.kit-speech && ~/.kit-speech/bin/pip install -r speech/requirements.txt" + (" (leave out the nvidia lines for device cpu)" if d.get("device") == "cpu" else "")
               + ', then in instance.json set "speech": {"python": "~/.kit-speech/bin/python"}')
        return False, "the speech programs are not installed on %s. On that machine, in this folder: %s" % (d["name"], how)
    if d["device"] == "cpu":
        return True, ""
    card = next((l for l in lines if l.count(",") == 1 and l.replace(",", "").replace(" ", "").strip().isdigit()), None)
    if not card:
        return False, "%s has no NVIDIA card that could be read; set speech.device to cpu to do without (slow)" % d["name"]
    used, total = [int(x) for x in card.split(",")]
    if total - used < d["min_free_mb"]:
        return False, "the card of %s has %d MB free; %d MB are needed" % (d["name"], total - used, d["min_free_mb"])
    return True, ""


def watch(p, say, name, poll, limit):
    t0, last, end = time.time(), 0, ""
    for line in p.stdout:
        end = line.strip() or end
        if time.time() - last > poll and line.strip():
            say("%s: %s" % (name, line.strip()[:160])); last = time.time()
        if time.time() - t0 > limit:
            p.kill(); raise RuntimeError("%s did not finish within %d minutes" % (name, limit // 60))
    p.wait()
    return end[:200]


def run(recordings, outdir, voice=None, say=print, poll=20, limit=3 * 3600):
    """The recordings transcribed, and result.json with its pictures left in outdir. The order is the order given."""
    d = conf()
    voice = voice if voice and os.path.isfile(voice) else None
    os.makedirs(outdir, exist_ok=True)
    (far if d["where"] == "wsl" else near)(d, recordings, outdir, voice, say, poll, limit)
    return json.load(open(os.path.join(outdir, "result.json"), encoding="utf-8"))


def near(d, recordings, outdir, voice, say, poll, limit):
    old = os.path.join(outdir, "result.json")
    if os.path.exists(old):
        os.remove(old)
    with tempfile.TemporaryDirectory(dir=settings.cache()) as tmp:      # plain names, as the far machine gets
        names = []
        for i, p in enumerate(recordings):
            n = os.path.join(tmp, "%s%s" % ("abcdefgh"[i], os.path.splitext(p)[1].lower()))
            os.symlink(os.path.abspath(p), n); names.append(n)
        script = "\n".join(env_lines(d) + ["exec bash %s %s %s %s" % (q(os.path.join(SPEECH, "process.sh")), q(os.path.abspath(outdir)),
                                                                      "--voice " + q(os.path.abspath(voice)) if voice else "", " ".join(map(q, names)))])
        p = subprocess.Popen(["bash", "-c", script], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        end = watch(p, say, d["name"], poll, limit)
    if not os.path.isfile(old):
        raise RuntimeError("the transcribing ended without a result (exit %s): %s" % (p.returncode, end or "it said nothing"))


def far(d, recordings, outdir, voice, say, poll, limit):
    r = ssh(d, "echo %USERPROFILE%")
    home = r.stdout.strip().replace("\\", "/")
    if r.returncode != 0 or ":" not in home or " " in home:
        raise RuntimeError("the PC's home folder could not be read")
    win = home + "/kit-speech-job"
    wsl = "/mnt/%s%s" % (win[0].lower(), win[2:])
    ssh(d, 'if exist "{0}" rmdir /s /q "{0}"'.format(win.replace("/", "\\")), 120)
    ssh(d, 'mkdir "%s"' % win.replace("/", "\\"))
    send = lambda p, n, t: subprocess.run(["scp", "-q", p, "%s:%s/%s" % (d["host"], win, n)], check=True, timeout=t)
    try:
        for n in PARTS:
            send(os.path.join(SPEECH, n), n, 120)
        names = []
        for i, p in enumerate(recordings):
            n = "%s%s" % ("abcdefgh"[i], os.path.splitext(p)[1].lower())
            say("sending %s to %s" % (os.path.basename(p), d["name"]))
            send(p, n, 1800); names.append(n)
        v = ""
        if voice:
            v = "voice" + os.path.splitext(voice)[1].lower(); send(voice, v, 300)
        with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False, newline="\n") as f:
            f.write("#!/bin/bash\n" + "\n".join(env_lines(d)) + "\nexec bash %s/process.sh %s/out %s %s\n" % (
                wsl, wsl, "--voice %s/%s" % (wsl, v) if v else "", " ".join("%s/%s" % (wsl, n) for n in names)))
        send(f.name, "job.sh", 120); os.remove(f.name)
        # The run holds its ssh call open: a process started in WSL with nohup dies when ssh closes (11-15-26).
        p = subprocess.Popen(["ssh", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=30", d["host"], "wsl.exe -e bash %s/job.sh" % wsl],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        end = watch(p, say, d["name"], poll, limit)
        if shell(d, "test -f %s/out/result.json && echo done" % wsl).stdout.strip() != "done":
            raise RuntimeError("the transcribing ended without a result (exit %s): %s" % (p.returncode, end or "it said nothing"))
        subprocess.run(["scp", "-q", "-r", "%s:%s/out/*" % (d["host"], win), outdir], check=True, timeout=1800)
    finally:
        try:
            ssh(d, 'rmdir /s /q "%s"' % win.replace("/", "\\"), 120)
        except subprocess.TimeoutExpired:
            pass
