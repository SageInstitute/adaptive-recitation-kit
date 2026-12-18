"""match_lines.py: write Match lines for a deck that was made before the register had them (v1.18, 11-23-26).

    python3 match_lines.py <set folder> [--out <file>] [--model sonnet]

It reads every card of the set's banks, asks the model, forty cards a call, which cards have an answer that is wholly
naming things, and writes `match.json` (card id -> the Match line) into the set folder, or to --out. The bank files are
not touched. The runner reads match.json when a session loads its bank. Deleting the file takes every line out again.
"""
import json, os, re, sys, argparse, concurrent.futures as cf
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import runner

RULES = ("You are given study cards, each with an id, a question (Q) and its answer (A). For each card decide whether its whole "
         "answer is naming things: a term, a name, a number, a structure, a lobe, a drug, or a short list of them. Such a card "
         "gets a Match line; every other card gets `none`. A card whose answer states a relation, a direction (more, less, "
         "before, after, left, right as a contrast), a cause, a mechanism, a comparison between two things, a definition or an "
         "explanation gets `none`, and so does a card where naming the right words in the wrong arrangement would be a wrong "
         "answer. When it is not plain, `none`.\n"
         "A Match line lists what must be named: groups parted by ` ; `, and inside a group the words that will each do, "
         "parted by ` | `. Every item the answer requires is its own group. Inside a group put the term as the answer has it, "
         "then any abbreviation or common synonym a student would write. Keep each term short, one to three words, with no "
         "articles. Example: Q `Loss of which cells, in which structure, marks Parkinson's disease?` A `Dopamine cells in "
         "the substantia nigra.` gives `dopamine | DA ; substantia nigra | SN`.\n"
         "Reply with one line per card and nothing else, in the order given: the card's id, a tab, then the Match line or "
         "`none`.")

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("box"); ap.add_argument("--out"); ap.add_argument("--model", default="sonnet")
    a = ap.parse_args()
    box = runner.Box(a.box, mode="study")
    cards = []
    for u in box.units():
        bp = box.find(u, "bank")
        if bp:
            cards += runner.parse_bank(bp)[0]
    cards = [c for c in cards if c.get("a") and not c.get("match")]
    batches = [cards[i:i + 40] for i in range(0, len(cards), 40)]
    def ask(b):
        m = runner.ClaudeCLI(a.model); m.timeout = 300; m.tag = "match lines"
        r = m.reply(RULES, [{"role": "user", "content": "\n\n".join("%s\nQ: %s\nA: %s" % (c["id"], c["q"], c["a"]) for c in b)}])
        out, ids = {}, {c["id"] for c in b}
        for line in r.splitlines():
            mm = re.match(r"^\W*([A-Z]+\d+-[A-Za-z]?\d+)\W*\t\s*(.+?)\s*$", line) or re.match(r"^\W*([A-Z]+\d+-[A-Za-z]?\d+)\W{1,4}(.+?)\s*$", line)
            if mm and mm.group(1) in ids and runner.match_groups(mm.group(2).strip("`")):
                out[mm.group(1)] = mm.group(2).strip("` ")
        return out
    got = {}
    with cf.ThreadPoolExecutor(3) as ex:
        for o in ex.map(ask, batches):
            got.update(o)
    path = a.out or os.path.join(a.box, "match.json")
    json.dump(got, open(path + ".new", "w", encoding="utf-8"), indent=1, ensure_ascii=False); os.replace(path + ".new", path)
    u = runner.usage_since(0, "match lines")
    print("%d cards read, %d given a Match line, written to %s · %d calls, $%.2f at API prices" % (len(cards), len(got), path, u["calls"], u["usd"]))

if __name__ == "__main__":
    main()
