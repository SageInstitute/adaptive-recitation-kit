#!/usr/bin/env python3
"""pack.py - the Kit as two text files that any model can be given.

The register runs from text alone, but "attach" assumes a model that takes files, and a first message is not
kept by every model for a whole session. A pack removes both assumptions:

    standing.md        what goes in the model's standing instructions (its system prompt, project instructions,
                       or whatever it keeps for the whole conversation): the block of section 1, then sections
                       2 to 11 that the block leans on. With --block, section 1 alone.
    first-message.md   what the learner sends first: every material as text under a line `=== file: <name> ===`,
                       then the overlay, the last brief and the log if given, then the mode word if given.
                       It holds the bank, so it holds every key: it is handed over unread.

    python3 pack.py OUT_DIR FILE_OR_FOLDER [...] [--overlay overlay.json] [--brief brief.md] [--log session_log.jsonl]
                    [--word "study L5"] [--window 16384] [--block]

Text files go in as they are. A PDF goes in as its text, page by page, if `pdftotext` is installed. Anything else
(images, audio, slides or documents that are not PDF) is not packed and is listed by name, so the model's own
materials check will list it as missing. Sizes are printed in characters and in tokens estimated at four characters
a token; with --window the total is set against that many tokens. Nothing is cut to fit: a pack that does not fit
says by how much.

At the end of a session the model prints the log on `log` or `end` (register, section 0, step 4); the learner saves
those lines into session_log.jsonl, and analyze.py writes the next brief. That loop needs no file access by the model.

Python 3.8+, standard library only.
"""
import argparse, os, re, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
TEXT = (".md", ".txt", ".json", ".jsonl", ".csv", ".tsv", ".srt", ".vtt")
PREFACE = ("The text below is a study protocol, the Adaptive Recitation Register. It is your standing instruction for this "
           "whole conversation.\n\n"
           "The learner's materials are not attached as files. They arrive as text in the learner's first message, each part "
           "under a line of the form `=== file: <name> ===`. Where the register says attached, it means present in that text; "
           "a part is opened when you have read it there. A material named in that message under `not packed` is not present. "
           "If you cannot write a file, say so where the register asks, and follow its rules for a model that cannot.\n\n"
           "---\n\n")


def register_parts(path):
    """(block, rest): section 1 with its quote marks taken off, and sections 2 to 11 as written."""
    text = open(path, encoding="utf-8").read()
    m = re.search(r"## 1\. The block to paste\n\n(.*?)\n---\n", text, re.S)
    if not m:
        sys.exit(f"section 1 not found in {path}")
    block = "\n".join(re.sub(r"^> ?", "", l) for l in m.group(1).strip().split("\n"))
    r = re.search(r"^## 2\. ", text, re.M)
    return block, (text[r.start():].strip() if r else "")


def pdf_text(path):
    if not shutil.which("pdftotext"):
        return None
    r = subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True, text=True)
    if r.returncode != 0:
        return None
    pages = [p.strip() for p in r.stdout.split("\f")]
    while pages and not pages[-1]:
        pages.pop()
    return "\n\n".join(f"--- page {i} ---\n{p}" for i, p in enumerate(pages, 1)) if any(pages) else None


def gather(paths):
    files, missing = [], []
    for p in paths:
        if os.path.isdir(p):
            for root, dirs, names in os.walk(p):
                dirs.sort()
                files += [os.path.join(root, n) for n in sorted(names) if not n.startswith(".")]
        elif os.path.isfile(p):
            files.append(p)
        else:
            missing.append(p)
    return files, missing


def tokens(s):
    return (len(s) + 3) // 4


def main(argv=None):
    ap = argparse.ArgumentParser(description="the Kit as two text files for any model")
    ap.add_argument("out")
    ap.add_argument("materials", nargs="*")
    ap.add_argument("--register", default=os.path.join(HERE, "REGISTER.md"))
    ap.add_argument("--overlay"); ap.add_argument("--brief"); ap.add_argument("--log")
    ap.add_argument("--word", help='the mode word that ends the first message, for example "study L5"')
    ap.add_argument("--window", type=int, help="the model's context window in tokens; the total is set against it")
    ap.add_argument("--block", action="store_true", help="standing.md holds section 1 alone")
    a = ap.parse_args(argv)

    block, rest = register_parts(a.register)
    standing = PREFACE + block + ("" if a.block or not rest else
                                  "\n\n---\n\nSections 2 to 11 of the register, which the block above leans on:\n\n" + rest) + "\n"
    files, missing = gather(a.materials)
    parts, skipped = [], [f"{p} (no such file)" for p in missing]
    for f in files:
        name, ext = os.path.basename(f), os.path.splitext(f)[1].lower()
        if ext in TEXT:
            parts.append((name, open(f, encoding="utf-8", errors="replace").read().strip()))
        elif ext == ".pdf":
            t = pdf_text(f)
            if t:
                parts.append((name + " (text of the PDF)", t))
            else:
                skipped.append(f"{name} (a PDF whose text could not be read here)")
        else:
            skipped.append(f"{name} (not text)")
    for label, p in (("overlay.json", a.overlay), ("brief.md", a.brief), ("session_log.jsonl", a.log)):
        if p and os.path.isfile(p):
            parts.append((label, open(p, encoding="utf-8", errors="replace").read().strip()))
        elif p:
            skipped.append(f"{p} (no such file)")
    first = "".join(f"=== file: {n} ===\n{t}\n\n" for n, t in parts)
    if skipped:
        first += "=== not packed ===\n" + "".join(f"- {s}\n" for s in skipped) + "\n"
    if a.word:
        first += a.word.strip() + "\n"

    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "standing.md"), "w", encoding="utf-8") as f:
        f.write(standing)
    with open(os.path.join(a.out, "first-message.md"), "w", encoding="utf-8") as f:
        f.write(first)

    rows = [("standing.md" + (" (section 1 alone)" if a.block else " (the register, sections 1 to 11)"), len(standing))]
    rows += [("  " + n, len(t)) for n, t in parts]
    total = len(standing) + len(first)
    w = max(len(n) for n, _ in rows + [("first-message.md", 0)])
    print(f"{'part':<{w}}  {'characters':>10}  {'tokens (est.)':>13}")
    print(f"{rows[0][0]:<{w}}  {rows[0][1]:>10,}  {tokens('x' * rows[0][1]):>13,}")
    print(f"{'first-message.md':<{w}}  {len(first):>10,}  {tokens(first):>13,}")
    for n, c in rows[1:]:
        print(f"{n:<{w}}  {c:>10,}  {(c + 3) // 4:>13,}")
    print(f"{'total':<{w}}  {total:>10,}  {(total + 3) // 4:>13,}")
    if not parts:
        print("no material was packed: the first message carries no file")
    for s in skipped:
        print("not packed:", s)
    if a.window:
        t = (total + 3) // 4
        print(f"window {a.window:,} tokens: " + (f"fits, {a.window - t:,} left for the session" if t < a.window
                                                 else f"does not fit, over by {t - a.window:,} before the first reply"))
    print("first-message.md holds the bank's keys if a bank was packed: hand it over unread")
    return 0


if __name__ == "__main__":
    sys.exit(main())
