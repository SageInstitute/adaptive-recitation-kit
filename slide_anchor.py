#!/usr/bin/env python3
"""slide-anchor.py — put the instructor's slide headings into a lecture transcript from the Zoom recording.

Lectures 1 to 7 of one course carry `▌ Slide N — title` anchors "from matching video
frames to the instructor's deck"; the script that made them was not kept. This one does the same, 11-07-26, with no
imaging library: a frame every few seconds, trimmed of its black borders, scaled to a small grey grid, compared by
correlation with each page of the slide PDF scaled the same way.

Frames come from ffmpeg (on a machine that has it), small and grey, the participants' strip cropped away:
    ffmpeg -i recording.mp4 -vf "fps=1/5,crop=iw*0.78:ih:0:0,scale=192:120,format=gray" -f rawvideo L10.gray
Nothing but those 192x120 grey frames is read; no face is kept.

    python3 slide-anchor.py --frames L10.gray --step 5 --slides "L10 — … — Slides.pdf" \
        --transcript in.md --out out.md [--min-corr 0.75] [--margin 0.03] [--min-run 2] [--report]

Needs pdftoppm and pdftotext (poppler). Standard library only.
"""
import argparse, os, re, subprocess, sys, tempfile

FW, FH = 192, 120       # the frame size ffmpeg wrote
GW, GH = 32, 18         # the grid both sides are compared on
SW, SH = 160, 90        # the slides are rendered this big, so the part hidden under Zoom's strip can be cut away


def read_frames(path):
    data = open(path, "rb").read()
    n = len(data) // (FW * FH)
    return [data[i * FW * FH:(i + 1) * FW * FH] for i in range(n)]


def trim_black(frame, thresh=28):
    """Rows and columns whose mean is below thresh are borders; return (x0, y0, x1, y1) of what is left."""
    rows = [sum(frame[y * FW:(y + 1) * FW]) / FW for y in range(FH)]
    cols = [sum(frame[y * FW + x] for y in range(FH)) / FH for x in range(FW)]
    ys = [y for y, v in enumerate(rows) if v >= thresh]
    xs = [x for x, v in enumerate(cols) if v >= thresh]
    if len(ys) < GH or len(xs) < GW:
        return None
    return xs[0], ys[0], xs[-1] + 1, ys[-1] + 1


def grid(frame, box):
    """Box-average the region into GW x GH, anisotropic (aspect is ignored on both sides)."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    out = []
    for gy in range(GH):
        ya, yb = y0 + gy * h // GH, y0 + (gy + 1) * h // GH
        for gx in range(GW):
            xa, xb = x0 + gx * w // GW, x0 + (gx + 1) * w // GW
            s = c = 0
            for y in range(ya, max(yb, ya + 1)):
                row = frame[y * FW + xa:y * FW + max(xb, xa + 1)]
                s += sum(row); c += len(row)
            out.append(s / c if c else 0.0)
    return out


def normalize(v):
    m = sum(v) / len(v)
    d = [x - m for x in v]
    n = (sum(x * x for x in d)) ** 0.5 or 1.0
    return [x / n for x in d]


def corr(a, b):
    return sum(x * y for x, y in zip(a, b))


def read_pgm(path):
    data = open(path, "rb").read()
    # P5\n<w> <h>\n<max>\n<bytes>; poppler may put dims and max on separate lines
    m = re.match(rb"P5\s+(\d+)\s+(\d+)\s+(\d+)\s", data)
    w, h = int(m.group(1)), int(m.group(2))
    px = data[m.end():]
    return w, h, px


def slide_grids(pdf):
    """Each page as SW x SH grey bytes, and its title (first non-empty text line)."""
    tmp = tempfile.mkdtemp(prefix="slides-")
    subprocess.run(["pdftoppm", "-gray", "-scale-to-x", str(SW), "-scale-to-y", str(SH), pdf, os.path.join(tmp, "p")], check=True)
    grids, titles = [], []
    files = sorted(os.listdir(tmp), key=lambda f: int(re.search(r"(\d+)\.pgm$", f).group(1)))
    for f in files:
        w, h, px = read_pgm(os.path.join(tmp, f))
        grids.append(px[:SW * SH])
    n = len(files)
    for i in range(1, n + 1):
        r = subprocess.run(["pdftotext", "-f", str(i), "-l", str(i), pdf, "-"], capture_output=True, text=True)
        lines = [l.strip() for l in r.stdout.split("\n") if l.strip()]
        titles.append(re.sub(r"\s+", " ", lines[0])[:90] if lines else "")
    for f in files:
        os.remove(os.path.join(tmp, f))
    os.rmdir(tmp)
    return grids, titles


def slide_grid(px, frac):
    """The left frac of a rendered slide, box-averaged to GW x GH (same routine as a frame, other dimensions)."""
    x1 = max(GW, int(SW * frac))
    out = []
    for gy in range(GH):
        ya, yb = gy * SH // GH, (gy + 1) * SH // GH
        for gx in range(GW):
            xa, xb = gx * x1 // GW, (gx + 1) * x1 // GW
            s = c = 0
            for y in range(ya, yb):
                row = px[y * SW + xa:y * SW + xb]
                s += sum(row); c += len(row)
            out.append(s / c if c else 0.0)
    return normalize(out)


# The second look (12-16-26). Slides of words on one background differ too little on the coarse grid: in L10, 28 minutes of the
# class had no slide for that reason. Here the deck's shared background is taken away and what is left is compared finer. Where
# Zoom's faces lie over an edge, the same is tried on the part they leave. Measured on L10 and L11: on 13,388 frames the coarse
# grid was sure of, this named the same slide every time.
QW, QH = 64, 36
WHOLE = ((0.90, 0.03), (0.75, 0.06), (0.60, 0.15))        # how alike the best slide must be, and its lead over the next: the less alike, the longer the lead
PART = ((0.75, 0.10), (0.65, 0.20))
PARTS = ((0, QW, WHOLE), (QW // 4, QW, PART), (0, QW * 3 // 4, PART))        # the columns compared


def fine(px, w, box, c0, c1):
    x0, y0, x1, y1 = box
    W, H, out = x1 - x0, y1 - y0, []
    for gy in range(QH):
        ya = y0 + gy * H // QH
        yb = max(y0 + (gy + 1) * H // QH, ya + 1)
        for gx in range(c0, c1):
            xa = x0 + gx * W // QW
            xb = max(x0 + (gx + 1) * W // QW, xa + 1)
            s = 0
            for y in range(ya, yb):
                s += sum(px[y * w + xa:y * w + xb])
            out.append(s / ((yb - ya) * (xb - xa)))
    return normalize(out)


def less(v, m):
    d = corr(v, m)
    return normalize([a - d * b for a, b in zip(v, m)])


def slide_edge(frame, box):
    """The slide's left edge read from its top rows alone: faces lying over the black border below would move it."""
    x0, y0, x1, y1 = box
    top = y0 + max(2, (y1 - y0) // 8)
    for x in range(x0, x1):
        if sum(frame[y * FW + x] for y in range(y0, top)) / (top - y0) >= 28:
            return (x, y0, x1, y1)
    return box


def second_look(frame, box, grids, slide_aspect, cache):
    """The slide index, or None where no slide leads clearly."""
    if len(grids) < 2:
        return None
    edge = slide_edge(frame, box)
    for c0, c1, rule in PARTS:
        b = box if (c0, c1) == (0, QW) else edge
        if b[2] - b[0] < GW:
            continue
        aspect = ((b[2] - b[0]) / FW * (1920 * 0.78)) / ((b[3] - b[1]) / FH * 1200)
        frac = round(min(1.0, max(0.5, aspect / slide_aspect)), 2)
        key = (frac, c0, c1)
        if key not in cache:
            g = [fine(px, SW, (0, 0, max(QW, int(SW * frac)), SH), c0, c1) for px in grids]
            mean = normalize([sum(c) / len(g) for c in zip(*g)])
            cache[key] = mean, [less(v, mean) for v in g]
        mean, slides = cache[key]
        v = less(fine(frame, FW, b, c0, c1), mean)
        s = sorted(((corr(v, q), i) for i, q in enumerate(slides)), reverse=True)
        if any(s[0][0] >= alike and s[0][0] - s[1][0] >= lead for alike, lead in rule):
            return s[0][1]
    return None


def match(frames, grids, slide_aspect, min_corr, margin):
    """Per frame: (best slide index or None, best corr, second corr). The frame shows the slide's left part only
    where Zoom's participant strip covered the rest; the fraction shown is read from the trimmed frame's aspect."""
    out, cache, looks, same = [], {}, {}, (None, None)
    for fr in frames:
        if fr == same[0]:               # the picture did not change
            out.append(same[1]); continue
        box = trim_black(fr)
        if not box:
            out.append((None, 0.0, 0.0)); continue
        g = normalize(grid(fr, box))
        # the frame is 0.78 of the recording's width, so a trimmed box's aspect is (visible slide width)/(slide height)
        aspect = ((box[2] - box[0]) / FW * (1920 * 0.78)) / ((box[3] - box[1]) / FH * 1200)
        frac = round(min(1.0, max(0.5, aspect / slide_aspect)), 2)
        if frac not in cache:
            cache[frac] = [slide_grid(px, frac) for px in grids]
        scores = sorted(((corr(g, s), i) for i, s in enumerate(cache[frac])), reverse=True)
        (c1, i1), c2 = scores[0], (scores[1][0] if len(scores) > 1 else 0.0)
        if not (c1 >= min_corr and c1 - c2 >= margin):
            i1 = second_look(fr, box, grids, slide_aspect, looks)
        out.append((i1, c1, c2)); same = (fr, out[-1])
    return out


def runs(matches, step, min_run):
    """Anchors: (seconds, slide index) at each change to a slide held for at least min_run samples."""
    anchors, cur, start = [], None, 0
    seq = [m[0] for m in matches]
    i = 0
    while i < len(seq):
        j = i
        while j < len(seq) and seq[j] == seq[i]:
            j += 1
        if seq[i] is not None and j - i >= min_run and seq[i] != cur:
            anchors.append((i * step, seq[i])); cur = seq[i]
        i = j
    return anchors


def holds(matches, times, end, shortest=1.0, blink=2.0):
    """From frames kept whenever the picture changed: (anchors, passed). Anchors are (seconds, slide index) at each change to a
    slide held for at least `shortest` seconds; passed are the slides gone by faster, with their time. A moment of `blink`
    seconds or less that could not be read, with the same slide on both sides, does not break a slide in two."""
    seq = []
    for k, m in enumerate(matches):
        t1 = times[k + 1] if k + 1 < len(times) else max(end, times[k])
        if seq and seq[-1][0] == m[0]:
            seq[-1][2] = t1
        else:
            seq.append([m[0], times[k], t1])
    i = 1
    while i < len(seq) - 1:
        if seq[i][0] is None and seq[i][2] - seq[i][1] <= blink and seq[i - 1][0] == seq[i + 1][0]:
            seq[i - 1][2] = seq[i + 1][2]; del seq[i:i + 2]
        else:
            i += 1
    anchors, passed, cur = [], [], None
    for s, a, b in seq:
        if s is None or s == cur:
            continue
        if b - a >= shortest:
            anchors.append((a, s)); cur = s
        elif b - a >= 0.2:
            passed.append((a, s))
    return anchors, passed


STAMP = re.compile(r"^\[(\d+):(\d\d)\]")


def anchor_transcript(text, anchors, titles):
    lines = text.split("\n")
    out, k, last = [], 0, None
    for l in lines:
        m = STAMP.match(l)
        if m:
            t = int(m.group(1)) * 60 + int(m.group(2))
            while k < len(anchors) and anchors[k][0] <= t:
                sec, idx = anchors[k]; k += 1
                if idx != last:
                    out.append(""); out.append("▌ Slide %d — %s" % (idx + 1, titles[idx])); out.append("")
                    last = idx
        out.append(l)
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", required=True); ap.add_argument("--step", type=int, default=5)
    ap.add_argument("--slides", required=True); ap.add_argument("--transcript", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--min-corr", type=float, default=0.75); ap.add_argument("--margin", type=float, default=0.03)
    ap.add_argument("--min-run", type=int, default=2); ap.add_argument("--report", action="store_true")
    a = ap.parse_args()
    frames = read_frames(a.frames)
    grids, titles = slide_grids(a.slides)
    r = subprocess.run(["pdfinfo", a.slides], capture_output=True, text=True)
    m = re.search(r"Page size:\s+([\d.]+) x ([\d.]+)", r.stdout)
    slide_aspect = float(m.group(1)) / float(m.group(2)) if m else 4 / 3
    ms = match(frames, grids, slide_aspect, a.min_corr, a.margin)
    if a.report:
        hist = {}
        for _, c1, _ in ms:
            hist[round(c1, 1)] = hist.get(round(c1, 1), 0) + 1
        print("best-corr histogram: " + " ".join("%.1f:%d" % kv for kv in sorted(hist.items())))
    anc = runs(ms, a.step, a.min_run)
    text = open(a.transcript, encoding="utf-8").read()
    head, sep, body = text.partition("\n\n")
    note = ("Slide anchors (`▌ Slide N`) from matching a video frame every %d seconds of the Zoom recording to the "
            "instructor's deck by grey-grid correlation; a heading marks the moment the slide changed on screen. "
            "Frames matched: %d of %d; slides seen: %d of %d." % (a.step, sum(1 for m in ms if m[0] is not None), len(ms),
                                                                   len({i for _, i in anc}), len(grids)))
    out = head + "\n\n" + note + "\n" + anchor_transcript(sep + body if False else body, anc, titles)
    tmp = a.out + ".tmp"
    open(tmp, "w", encoding="utf-8").write(out)
    os.replace(tmp, a.out)
    if a.report:
        print("frames %d · matched %d · anchors %d · slides seen %d/%d" % (len(ms), sum(1 for m in ms if m[0] is not None),
                                                                         len(anc), len({i for _, i in anc}), len(grids)))
        for sec, idx in anc:
            print("  %3d:%02d  slide %3d  %s" % (sec // 60, sec % 60, idx + 1, titles[idx][:60]))
        unseen = sorted(set(range(len(grids))) - {i for _, i in anc})
        print("  not seen on screen: " + (", ".join(str(i + 1) for i in unseen) if unseen else "none"))
    print("wrote", a.out)


if __name__ == "__main__":
    main()
