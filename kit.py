#!/usr/bin/env python3
"""kit.py: the Kit on a machine, from one command. Standard library only.

    python3 kit.py check              what this machine has and lacks, each line with what it is for; nothing is changed
    python3 kit.py check --ask        the same, and the model is asked one question and shown one picture
    python3 kit.py start              the page, with the library and the model instance.json names
    python3 kit.py carry <folder>     a copy to take elsewhere: the program, with no settings, no courses and no records of use
"""
import json, os, re, shutil, struct, subprocess, sys, tempfile, urllib.request, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import settings

NEED = ("runner.py", "app.py", "app.html", "runner_page.html", "analyze.py", "course.py", "exam.py", "intake.py", "check.py", "lecture.py",
        "binder.py", "sorter.py", "slide_anchor.py", "transcriber.py", "settings.py", "sitting.py", "pack.py", "kit.py", "REGISTER.md", "instance.example.json",
        "overlay.example.json", "speech/process.py", "speech/diarize.py", "speech/process.sh", "speech/requirements.txt", "speech/requirements-speakers.txt",
        "icons/manifest.webmanifest", "icons/icon.svg", "icons/icon-512.png", "icons/icon-192.png", "icons/icon-180.png", "icons/icon-32.png")
ALSO = ("README.md", "match_lines.py", "transcribe.py")


def hint(pkg):
    if sys.platform == "darwin":
        return "brew install " + {"poppler-utils": "poppler", "libreoffice": "--cask libreoffice"}.get(pkg, pkg)
    return "sudo apt install " + pkg


def red_square():
    """A small all-red PNG, made here so no picture has to be carried."""
    row = b"\0" + b"\xe0\x10\x10" * 64
    chunk = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(row * 64)) + chunk(b"IEND", b"")


def check(ask=False):
    rows = []          # (held, needed, what, said)
    add = lambda ok, need, what, said="": rows.append((bool(ok), need, what, said))
    add(sys.version_info >= (3, 9), True, "Python 3.9 or newer", "this is %d.%d" % sys.version_info[:2])
    add(os.name == "posix", True, "Linux, macOS or WSL", "Windows runs it inside WSL")
    lost = [f for f in NEED if not os.path.isfile(os.path.join(HERE, f))]
    add(not lost, True, "Every file of the Kit", "missing: " + ", ".join(lost) if lost else "")
    for tool in ("pdftotext", "pdftoppm", "pdfinfo", "pdfunite"):
        if not shutil.which(tool):
            add(False, True, "PDF tools", "%s is missing: %s" % (tool, hint("poppler-utils"))); break
    else:
        add(True, True, "PDF tools")
    add(shutil.which("soffice") or shutil.which("libreoffice"), False, "PowerPoint files and Word files with pictures", "without it, give PDFs: " + hint("libreoffice"))
    d = settings.read()
    add(d, True, "instance.json", "copy instance.example.json to instance.json and change what is yours")
    if d:
        lib = settings.folder(d, "library")
        add(lib and os.path.isdir(lib), True, "The library folder", "%s is not a folder" % lib if lib else "instance.json names none")
        m = d.get("model") or {}
        use = m.get("use") or ""
        if use == "claude-cli":
            add(shutil.which("claude"), True, "The model", "instance.json names claude-cli and the claude command is not here")
        elif use.startswith("openai:"):
            try:
                r = urllib.request.Request(use[7:].rstrip("/") + "/models", headers={"Authorization": "Bearer " + os.environ.get(m.get("key_env") or "", "")} if m.get("key_env") else {})
                urllib.request.urlopen(r, timeout=8).read(); add(True, True, "The model", "its server answers")
            except Exception as ex:
                add(False, True, "The model", "nothing usable at %s (%s)" % (use[7:], str(ex)[:80]))
        else:
            add(use == "stub", True, "The model", "instance.json names none")
        if ask and rows[-1][0] and use != "stub":
            import runner, course
            model = runner.make_model(use, m.get("name"), m.get("key_env"))
            try:
                got = model.reply("Answer in one word.", [{"role": "user", "content": "Which word completes this: rapid eye ..."}])
                add("movement" in got.lower(), True, "The model answers", "it said: %s" % got.strip()[:80])
            except Exception as ex:
                add(False, True, "The model answers", str(ex)[:140])
            with tempfile.TemporaryDirectory(dir=settings.cache()) as tmp:
                p = os.path.join(tmp, "square.png"); open(p, "wb").write(red_square())
                try:
                    got = course.see(model, [p], 'What colour is the picture? Reply as {"colour": "..."}')
                    add(got and "red" in got.lower(), False, "The model can see", "it cannot open a picture, so handwritten notes and scans are not read" if got is None else "it said: %s" % got.strip()[:80])
                except Exception as ex:
                    add(False, False, "The model can see", str(ex)[:140])
        import transcriber
        s = transcriber.conf()
        fit, why = transcriber.ready()
        add(fit, False, "Transcribing recordings, on %s" % s["name"], why)
        add(s.get("speakers_python"), False, "Telling speakers apart", "optional: speech/requirements-speakers.txt")
        v = settings.folder(d, "voice")
        if v:
            add(os.path.isfile(v), False, "The voice sample", "%s is not there" % v)
    for ok, need, what, said in rows:
        print("%-9s%s%s" % ("ok" if ok else "MISSING" if need else "without", what, (": " + said) if said and (not ok or what in ("The model answers", "The model can see")) else ""))
    bad = [r for r in rows if r[1] and not r[0]]
    print("\n" + ("The Kit can start: python3 kit.py start" if not bad else "%d thing%s needed before the Kit can start." % (len(bad), " is" if len(bad) == 1 else "s are")))
    return 1 if bad else 0


def carry(to):
    to = os.path.abspath(os.path.expanduser(to))
    if os.path.exists(to) and os.listdir(to):
        sys.exit("%s is not empty; nothing was copied" % to)
    if (to + os.sep).startswith(HERE + os.sep):
        sys.exit("the copy cannot go inside the Kit itself")
    files = [f for f in NEED + ALSO if os.path.isfile(os.path.join(HERE, f))]
    files += ["tests/" + f for f in sorted(os.listdir(os.path.join(HERE, "tests"))) if f.endswith(".py")] if os.path.isdir(os.path.join(HERE, "tests")) else []
    for f in files:
        os.makedirs(os.path.dirname(os.path.join(to, f)), exist_ok=True)
        shutil.copy2(os.path.join(HERE, f), os.path.join(to, f))
    size = sum(os.path.getsize(os.path.join(to, f)) for f in files)
    print("%d files, %.1f MB, in %s\nThere: copy instance.example.json to instance.json, change what is yours, then python3 kit.py check" % (len(files), size / 1e6, to))
    return 0


def main(argv):
    if argv[:1] == ["check"]:
        return check("--ask" in argv)
    if argv[:1] == ["start"]:
        import app
        return app.main(argv[1:])
    if argv[:1] == ["carry"] and len(argv) == 2:
        return carry(argv[1])
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
