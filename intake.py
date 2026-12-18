#!/usr/bin/env python3
"""intake.py: a file read whole, or what could not be read said (12-15-26). Standard library only.

A file's text is what `pdftotext` gives. Three things are not in it: what a page shows only as a picture (a scan, a formula,
a diagram), the notes under a slide, and a second deck for the same unit. Each is kept beside the file, never inside it:

  materials/.pages/<file name>.json    {"look": [pages whose pictures are not read yet], "pages": {"4": what the model read
                                        off the picture of page 4}, "notes": {"4": the speaker notes of page 4}}

`runner.read_text` adds both to the page they belong to, each under its own label, so a card that quotes one cites the page
and shows its picture. Nothing here knows what a file is about.
"""
import json, os, re, shutil, subprocess, tempfile, zipfile

NOTES, PICTURE = "Speaker notes:\n", "Read from the picture:\n"      # on a line of their own, so no quoted line carries them
FEW = 12            # a page with fewer words than this is taken to say something its text does not


def side(path):
    return os.path.join(os.path.dirname(path), ".pages", os.path.basename(path) + ".json")


def load(path):
    try:
        with open(side(path), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    return {"look": list(d.get("look") or []), "pages": dict(d.get("pages") or {}), "notes": dict(d.get("notes") or {}), "known": bool(d)}


def save(path, d):
    p = side(path)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump({k: d.get(k) or ([] if k == "look" else {}) for k in ("look", "pages", "notes")}, f, ensure_ascii=False, indent=1)
    os.replace(p + ".tmp", p)


def stamp(path):
    try:
        return os.stat(side(path)).st_mtime_ns
    except OSError:
        return 0


def with_side(path, text):
    """A PDF's text, its pages parted by form feeds, with each page's notes and picture reading put on that page."""
    d = load(path)
    if not d["pages"] and not d["notes"]:
        return text
    pages = text.split("\f")
    for kind, label in (("pages", PICTURE), ("notes", NOTES)):
        for n, t in d[kind].items():
            i = int(n) - 1
            while len(pages) <= i:
                pages.append("")
            if t.strip():
                pages[i] = pages[i].rstrip() + "\n" + label + t.strip() + "\n"
    return "\f".join(pages)


def plain_pages(pdf):
    r = subprocess.run(["pdftotext", "-layout", pdf, "-"], capture_output=True, text=True)
    if r.returncode != 0:
        return []
    ps = r.stdout.split("\f")
    return ps[:-1] if ps and not ps[-1].strip() else ps


def page_count(pdf):
    r = subprocess.run(["pdfinfo", pdf], capture_output=True, text=True)
    m = re.search(r"^Pages:\s+(\d+)", r.stdout, re.M)
    return int(m.group(1)) if m else 0


def picture_pages(pdf):
    """Pages that may say something their text does not: few words, or a picture that is not the template's (one that
    sits on more than a quarter of the pages) and is not an ornament."""
    n, ps = page_count(pdf), plain_pages(pdf)
    out = {i for i in range(1, n + 1) if len((ps[i - 1] if i <= len(ps) else "").split()) < FEW}
    r = subprocess.run(["pdfimages", "-list", pdf], capture_output=True, text=True) if shutil.which("pdfimages") else None
    on, big = {}, {}
    for l in (r.stdout.splitlines()[2:] if r and r.returncode == 0 else []):
        c = l.split()
        if len(c) < 12 or c[2] not in ("image", "stencil"):
            continue
        pg, w, h, obj = int(c[0]), int(c[3]), int(c[4]), c[10]
        on.setdefault(obj, set()).add(pg)
        if w >= 100 and h >= 30:
            big.setdefault(pg, set()).add(obj)
    usual = {o for o, pgs in on.items() if len(pgs) > max(2, n / 4.0)}
    return sorted(out | {pg for pg, obs in big.items() if obs - usual})


# ---------------------------------------------------------------- office files

def _order(z):
    """A deck's slides in the order shown, the hidden ones left out, as names inside the file."""
    rel = dict(re.findall(r'<Relationship[^>]*\bId="([^"]+)"[^>]*\bTarget="([^"]+)"', _turn(z.read("ppt/_rels/presentation.xml.rels").decode("utf-8", "replace"))))
    ids = re.findall(r'<p:sldId\b[^>]*r:id="([^"]+)"', z.read("ppt/presentation.xml").decode("utf-8", "replace"))
    out = []
    for i in ids:
        name = "ppt/" + rel.get(i, "").lstrip("/").replace("ppt/", "")
        if name in z.namelist() and not re.search(r'<p:sld\b[^>]*\bshow="0"', z.read(name).decode("utf-8", "replace")[:3000]):
            out.append(name)
    return out


def _turn(x):
    """Relationship lines with Id before Target, whatever order the file wrote them in."""
    return re.sub(r"<Relationship\b([^>]*)>", lambda m: '<Relationship Id="%s" Target="%s">' % (
        (re.search(r'\bId="([^"]+)"', m.group(1)) or [0, ""])[1], (re.search(r'\bTarget="([^"]+)"', m.group(1)) or [0, ""])[1]), x)


def deck_parts(path):
    """What a .pptx holds that its PDF loses, by the page it will be: the speaker notes, and the pages that carry an equation."""
    import html
    notes, maths = {}, []
    with zipfile.ZipFile(path) as z:
        names = _order(z)
        for n, s in enumerate(names, 1):
            x = z.read(s).decode("utf-8", "replace")
            if "<m:oMath" in x:
                maths.append(n)
            rp = "ppt/slides/_rels/%s.rels" % os.path.basename(s)
            m = re.search(r'Target="([^"]*notesSlide\d+\.xml)"', z.read(rp).decode("utf-8", "replace")) if rp in z.namelist() else None
            np = "ppt/notesSlides/" + os.path.basename(m.group(1)) if m else None
            if np and np in z.namelist():
                # the notes page also carries the slide's number and date in shapes of their own; the body shape is the notes
                body = [sh for sh in re.findall(r"<p:sp>.*?</p:sp>", z.read(np).decode("utf-8", "replace"), re.S) if re.search(r'<p:ph\b[^>]*type="body"', sh)]
                t = "\n".join(" ".join(re.findall(r"<a:t>([^<]*)</a:t>", p)) for sh in body for p in re.findall(r"<a:p\b.*?</a:p>", sh, re.S))
                t = re.sub(r"[ \t]+", " ", html.unescape(t)).strip()
                if t:
                    notes[str(n)] = t
    return notes, maths, len(names)


def doc_pictures(path):
    """Whether a .docx carries a picture or an equation, which its words alone lose."""
    try:
        with zipfile.ZipFile(path) as z:
            return any(n.startswith("word/media/") for n in z.namelist()) or "<m:oMath" in z.read("word/document.xml").decode("utf-8", "replace")
    except Exception:
        return False


def to_pdf(path, keep=None):
    """An office file as a PDF beside it, or None. The file itself goes to `keep`, or stays."""
    if not shutil.which("soffice"):
        return None
    with tempfile.TemporaryDirectory() as prof:       # a profile of its own: two conversions at once refuse each other otherwise
        subprocess.run(["soffice", "-env:UserInstallation=file://" + prof, "--headless", "--convert-to", "pdf", "--outdir", os.path.dirname(path), path], capture_output=True, timeout=600)
    pdf = os.path.splitext(path)[0] + ".pdf"
    if not os.path.isfile(pdf):
        return None
    if keep:
        os.makedirs(keep, exist_ok=True)
        os.replace(path, os.path.join(keep, os.path.basename(path)))
    return pdf


def settle(path, keep=None):
    """A file just taken in, made ready: an office file that loses something as words becomes pages, its notes are kept, and
    the pages whose pictures are still to be read are named. Returns (path, what was done in words)."""
    ext, said = os.path.splitext(path)[1].lower(), []
    notes, maths, shown = {}, [], 0
    if ext == ".pptx":
        try:
            notes, maths, shown = deck_parts(path)
        except Exception as ex:
            said.append("Its speaker notes could not be read (%s)." % type(ex).__name__)
    if ext in (".pptx", ".ppt", ".key", ".odp") or (ext in (".docx", ".doc", ".odt") and (ext != ".docx" or doc_pictures(path))):
        pdf = to_pdf(path, keep)
        if not pdf:
            return path, ["It could not be turned into pages. Export it as a PDF and add that."]
        path, ext = pdf, ".pdf"
    if ext != ".pdf" or not shutil.which("pdfinfo"):
        return path, said
    n = page_count(path)
    look = set(picture_pages(path))
    if shown and shown == n:
        look |= set(maths)
    elif notes:          # the pages and the slides do not line up, so a note cannot be put on its page
        said.append("It has %d slides and %d pages, so its speaker notes were put on the last page together." % (shown, n))
        notes = {str(max(1, n)): "\n".join(notes[k] for k in sorted(notes, key=int))}
    save(path, {"look": sorted(look), "pages": {}, "notes": notes})
    if notes:
        w = sum(len(t.split()) for t in notes.values())
        said.append("Its speaker notes were kept with their slides (%d words)." % w)
    if look:
        said.append("%d of its %d pages show%s something their text may not hold. Press Read the pictures." % (len(look), n, "s" if len(look) == 1 else ""))
    return path, said


def same_deck(a, b):
    """Whether two decks are one: eight in ten of the second's pages are pages of the first, their words compared."""
    f = lambda t: re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()
    A, B = {f(t) for t in plain_pages(a)}, [f(t) for t in plain_pages(b)]
    B = [t for t in B if len(t.split()) >= 4]
    return bool(B) and sum(1 for t in B if t in A) >= 0.8 * len(B)


def join(first, second, keep):
    """The second deck's pages put after the first's, in the first's file, so a slide's number stays what it was. Returns
    (the first new page, the last)."""
    n = page_count(first)
    tmp = first + ".joined"
    r = subprocess.run(["pdfunite", first, second, tmp], capture_output=True, text=True)
    if r.returncode != 0 or not os.path.isfile(tmp):
        raise RuntimeError("the two decks could not be joined: " + (r.stderr or "")[-200:])
    A, B = load(first), load(second)
    if not A["known"]:
        A["look"] = picture_pages(first)
    off = lambda d: {str(int(k) + n): v for k, v in d.items()}
    os.makedirs(keep, exist_ok=True)
    shutil.copy2(first, os.path.join(keep, "before joining " + os.path.basename(first)))
    os.replace(tmp, first)
    save(first, {"look": A["look"] + [k + n for k in B["look"]], "pages": dict(A["pages"], **off(B["pages"])), "notes": dict(A["notes"], **off(B["notes"]))})
    for p in (second, side(second)):
        if os.path.isfile(p):
            os.remove(p)
    return n + 1, page_count(first)


# ---------------------------------------------------------------- the pictures

LOOK_SYS = """You read pages of study material for a learner. Each picture is one page. The page's own text, as a program already
has it, is given with it. Copy out what the page shows that this text lacks or has garbled: every formula (on one line, in plain
characters: x², √, Σ, μ, ≤, a/b, subscripts as M_1), every label, number, table and axis, and, for a scan, the whole page's words.
For a diagram or a photograph, say in one or two sentences what it shows, after the words in it. Copy; do not explain, correct or
add. An ornament, a logo or a stock photograph gives nothing.
Reply with JSON only, one entry per picture: [{"file": "the picture's file name", "adds": "what the text lacks, or an empty string"}]"""


_WAIT = {}      # path -> (modification time, pages): a PDF taken in before this is looked at once per run of the app, not at every look at its set


def waiting(path):
    """The pages of a PDF whose pictures are still to be read. A file taken in before 12-15-26 is looked at now."""
    if not path or not path.lower().endswith(".pdf") or not os.path.isfile(path):
        return []
    d = load(path)
    if d["known"]:
        return d["look"]
    m = os.stat(path).st_mtime_ns
    if _WAIT.get(path, (0,))[0] != m:
        _WAIT[path] = (m, picture_pages(path))
    return list(_WAIT[path][1])


def read_pictures(path, see, json_in, note=None, batch=4):
    """Every waiting page read off its picture, a few to a call. A page is taken off the list only once its reading came
    back. Returns a line for the page."""
    d = load(path)
    look = waiting(path)
    if not look:
        return "Every page here has been read."
    ps, added, failed = plain_pages(path), 0, []
    d["look"] = list(look)
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(0, len(look), batch):
            group = look[i:i + batch]
            if note:
                note("Reading the pictures of pages %s, %d of %d done." % (", ".join(map(str, group)), i, len(look)))
            files = {}
            for n in group:
                stem = os.path.join(tmp, "page-%03d" % n)
                subprocess.run(["pdftoppm", "-r", "110", "-f", str(n), "-l", str(n), "-singlefile", "-png", path, stem], capture_output=True, timeout=120)
                if os.path.isfile(stem + ".png"):
                    files["page-%03d.png" % n] = n
            try:
                reply = see([os.path.join(tmp, f) for f in files], LOOK_SYS + "\n\n" + "\n\n".join(
                    "THE TEXT ALREADY HELD OF %s\n%s" % (f, (ps[n - 1].strip()[:2500] if n <= len(ps) else "") or "(none)") for f, n in files.items()))
            except Exception as ex:
                failed += group
                err = str(ex)[:140]
                continue
            if reply is None:
                return "This model cannot open a picture. It needs a model that can see."
            rows = {os.path.basename(str(r.get("file"))): str(r.get("adds") or "").strip() for r in (json_in(reply) or []) if isinstance(r, dict)}
            for f, n in files.items():
                if f not in rows:
                    failed.append(n); continue
                if rows[f]:
                    d["pages"][str(n)] = rows[f].replace("\f", " "); added += 1
                d["look"].remove(n)
            save(path, d)
    line = "%d page%s read: %d held something the text lacked." % (len(look) - len(failed), "" if len(look) - len(failed) == 1 else "s", added)
    if failed:
        line += " Not read: page%s %s. Press it again." % ("" if len(failed) == 1 else "s", ", ".join(map(str, sorted(failed))))
    return line


def as_pictures(path, folder):
    """A PDF's pages as pictures in a folder, for a file read by eye as a whole (a scanned quiz). Returns their names."""
    stem = re.sub(r"\s+", " ", os.path.splitext(os.path.basename(path))[0])[:60]
    subprocess.run(["pdftoppm", "-r", "110", "-png", path, os.path.join(folder, stem + " page")], capture_output=True, timeout=900)
    return sorted(f for f in os.listdir(folder) if f.startswith(stem + " page") and f.endswith(".png"))
