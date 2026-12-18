# Adaptive Recitation Kit v1.18

**As it stands (12-16-26).** Register v1.18, runner v0.18, analyzer v1.8. The kit is run by a program, `runner.py`, around a chat model, and used through a page, `app.py`. The runner holds the cards, the order, the gate and the log; the model grades, corrects, teaches and converses. The register can still be run from text alone, as the quick start below shows.

**On another machine.** `python3 kit.py carry <folder>` makes a copy to take: the program, with no settings, courses or records of use. There, copy `instance.example.json` to `instance.json`, change what is yours, then `python3 kit.py check` (it names anything missing and what it is for) and `python3 kit.py start`. It needs Python 3.9, the poppler PDF tools, and a model; speech programs and LibreOffice only for recordings and PowerPoints. Linux, macOS or WSL. Everything personal is in `instance.json` and in no other program file.

```
python3 app.py <library folder> --model claude-cli --model-name sonnet --window 200000 --host <address>
python3 runner.py <set folder> --model claude-cli --model-name sonnet --window 200000
```


A plug-in study register for any chat model with three modes: **study** (strict, sourced, deadline-aware; the model owns plan, order, grouping, pace and presentation and adapts them to the log; gated on dates, syllabus and the unit's materials, or a named waiver), **learn** (paced to a live course; errors tagged by grain; never runs a unit whose materials are missing), **ponder** (Socratic dialogue with sources open; three ledgers kept apart: learner, literature, model; anti-sycophancy clauses, of which only the model-assumption bar is waivable by the learner). Inside them the model uses four operations: recite, teach, analyze, plan. A fifth, the **lecture pass**, is performed by the same model before them when a unit has no bank: from the unit's slides, its recording or transcript and the learner's notes it builds the deck and the card bank, after printing a check of what it could open and what it is therefore able to build. Model-agnostic, course-agnostic, no dependencies.

```
adaptive-recitation-kit/
  REGISTER.md            the protocol: paste block, the three modes with their gates, the lecture pass and its check, loop, log schema, by-hand analysis, rules, anti-sycophancy clauses, porting, reader-output rule, guardrails, evidence
  runner.py              the program: the cards, the order, the gate, the log, grading calls, passes, practice sets, the crash course, Big concepts, Escalate
  app.py, app.html       the page over the runner: sets, files in, Study, Learn and Ponder, progress
  course.py              the course's side of a set: the syllabus by week, past questions, picture labeling, essays
  intake.py              a file read whole: pages that are pictures, speaker notes, a second deck
  exam.py                the forms an exam takes, worked problems, the mock exam; no subject is named in it
  check.py               the knowledge check on one lecture or reading, and the deck for reading
  lecture.py             lecture processing: the one way in for a lecture's files (`receive`), then recordings to a corrected transcript, the practical and the important content
  sorter.py              what a dropped file is and which lecture it belongs to, for any course: its place, its name, its first pages, then the Kit's own model
  binder.py              the sorter of a class's Binder folder; by a timer, or by the app (`"watch": true`)
  slide_anchor.py        which slide was on screen, from the Zoom picture
  transcriber.py, speech/  recordings into words: here, or on a Windows PC's WSL; the scripts travel with each job
  settings.py, instance.json   whose Kit this is, all of it in one file
  kit.py                 check, start, carry
  sitting.py             the joint with a clock and a ledger, read from instance.json
  match_lines.py         proposes Match lines for a deck; none are in use
  analyze.py             optional analyzer (Python 3.8+, stdlib only): log -> profile.json + brief.md (gates, grain rule, ledger included)
  pack.py                optional packer: the register and a unit's materials as two text files (standing.md, first-message.md) for a model with no file access; sizes in estimated tokens, set against a window
  overlay.example.json   learner preferences and thresholds (copy to overlay.json and edit)
  tests/                 the program's own tests, each on made-up material (any_subject, binder_states, carried, check_states, course_states, lecture_states and others), and the scripted learner and tutor prompts for adherence testing
  example/               a constructed two-session example on public-domain material (Euclid, Elements I, definitions)
```

## Quick start (any model, no code)
1. Attach `REGISTER.md` and paste its section 1 as the first message.
2. Attach the unit's materials (with no card bank yet, attach the raw materials and say `pass` and the unit, for example `pass U1`: the model builds the deck and the bank itself, if it is able, and says what it is not able to build): the dates, the syllabus, the slide text, the transcript or recording, your notes, any assigned reading, and the card bank (REGISTER section 2 says what each mode needs). Attach `overlay.json` if you have one. From the second session on, also attach `session_log.jsonl` and the last `brief.md`.
3. Type `study`, `learn` or `ponder`, plus the unit (for example `study U1`).
4. At the end type `log` (the model also prints it on `end`); save what it prints. The log is the only state.

## With code
```
python3 analyze.py selftest
python3 transcribe.py TRANSCRIPT.jsonl session_log.jsonl --manifest manifest.md   # the log from the session's transcript; each event once
python3 analyze.py analyze example/session_log.jsonl --overlay overlay.example.json --out /tmp/out --today 2026-10-09
python3 analyze.py add session_log.jsonl item=U1-01 concept=point verdict=partly error=omission
```

## What the example shows
Two sessions a week apart on eight cards. Cold accuracy 56%, short-lag retries 88%, probes 100%, review at seven days 83%, four cards answered sure and wrong. The brief sets interleaving and longer retry lags (R2, R3), a change of representation for the two concepts missed twice (R5), contrast-format re-asks for the sure-and-wrong cards (R15), and persists the learner's one standing instruction (R8). The example is constructed to show the schema and the analyzer; it records no learner.

## Adherence testing
`tests/learner.py` is a scripted learner that answers the tutor from a fixed table, waives missing items by name, and never sees the answer key; `tests/PROMPT_study.txt` and `tests/PROMPT_learn.txt` drive a tutor against it inside a folder holding the kit and the example unit. Run a model against them and grade the transcript against REGISTER sections 1, 3 and 7. `tests/audit_bank.py` checks a bank for probes without locators and stems or source lines that leak another card's answer.

## Guardrails (short form)
Course material only. The lecture pass builds only from what it opened. Corrections are sourced or silent. No adaptation tied to a lapse. The log is the state. Small samples are called small. The gates are real. Study support only; not for graded work.

## License
MIT, Sage Institute. See `LICENSE`.
