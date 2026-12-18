#!/usr/bin/env python3
"""process.py OUTDIR [--voice SAMPLE] FILE [FILE ...]
Stage 1 here (decode, frames, whisper); stage 2 (diarize, voice match) runs in venv-spk
via diarize.py, where LP_SPK_PY names a Python that has pyannote. Writes OUTDIR/result.json atomically."""
import os, sys, json, time, subprocess, wave
import numpy as np
import av

STEP = 5
LOOK = 0.1        # the picture is looked at ten times a second, and kept when it changed (12-16-26)
CHANGED = 8       # grey levels the most-changed of 160 blocks must move by; measured on L10 and L11: no slide lost against keeping all
MOST = 12000      # kept pictures, about 280 MB; a recording of faces alone changes without end
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".m4v", ".webm", ".avi"}


def tprint(*a):
    print(*a, flush=True)


def decode_audio(path, wav_path):
    """Decode to 16 kHz mono s16 wav. Returns duration (s)."""
    c = av.open(path)
    st = c.streams.audio[0]
    rs = av.AudioResampler(format="s16", layout="mono", rate=16000)
    chunks = []
    for fr in c.decode(st):
        for o in rs.resample(fr):
            chunks.append(o.to_ndarray().reshape(-1))
    for o in rs.resample(None):
        chunks.append(o.to_ndarray().reshape(-1))
    c.close()
    a = np.concatenate(chunks) if chunks else np.zeros(0, np.int16)
    with wave.open(wav_path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
        w.writeframes(a.tobytes())
    return len(a) / 16000.0


def has_video(path):
    c = av.open(path)
    ok = len(c.streams.video) > 0 and not (c.streams.video[0].disposition & av.stream.Disposition.attached_pic if hasattr(av.stream, "Disposition") else False)
    c.close()
    return ok


def make_frames(path, out_path, duration):
    """One frame per 5 s, nearest to each tick; crop left 78%; 192x120 grey. Beside them, every change of the picture
    (and one frame each 5 s where nothing changed), with its time. Returns (count, the changes' times, whether cut short)."""
    c = av.open(path)
    st = c.streams.video[0]
    st.thread_type = "AUTO"
    best = {}  # tick -> (dist, bytes)
    chg, times, kept, looked, full = open(out_path[:-5] + ".chg.gray.tmp", "wb"), [], None, -9.0, False
    for fr in c.decode(st):
        if fr.pts is None:
            continue
        t = float(fr.pts * st.time_base)
        i = int(round(t / STEP))
        d = abs(t - i * STEP)
        tick = i >= 0 and not (i in best and best[i][0] <= d)
        look = t >= 0 and t - looked >= LOOK - 1e-3 and not full
        if not tick and not look:
            continue
        g = fr.to_ndarray(format="gray")
        h, w = g.shape
        cw = int(w * 0.78)
        g = np.ascontiguousarray(g[:, :cw])
        small = av.VideoFrame.from_ndarray(g, format="gray").reformat(width=192, height=120, format="gray", interpolation="BICUBIC")
        px = small.to_ndarray()
        if tick:
            best[i] = (d, px.tobytes())
        if look:
            looked = t
            now = px.astype(np.int16)
            if kept is None or t - times[-1] >= STEP or np.abs(now - kept).reshape(10, 12, 16, 12).mean((1, 3)).max() > CHANGED:
                chg.write(px.tobytes()); times.append(round(t, 2)); kept = now
                full = len(times) >= MOST
    c.close(); chg.close()
    os.replace(out_path[:-5] + ".chg.gray.tmp", out_path[:-5] + ".chg.gray")
    if not best:
        return 0, [], False
    n = int(duration // STEP) + 1 if duration else max(best) + 1
    n = max(n, 1)
    last = None
    tmp = out_path + ".tmp"
    cnt = 0
    with open(tmp, "wb") as f:
        for i in range(n):
            if i in best:
                last = best[i][1]
            if last is None:
                continue
            f.write(last); cnt += 1
    os.replace(tmp, out_path)
    return cnt, times, full


def main():
    a = sys.argv[1:]
    if len(a) < 2:
        sys.exit(__doc__)
    out = a.pop(0)
    voice = None
    if a and a[0] == "--voice":
        a.pop(0); voice = a.pop(0)
    files = a
    os.makedirs(out, exist_ok=True)
    work = os.path.join(out, "work"); os.makedirs(work, exist_ok=True)
    errors, recs, wavs = [], [], []
    stage = {}

    t0 = time.time()
    for i, p in enumerate(files):
        name = os.path.basename(p)
        stem = os.path.splitext(name)[0]
        wav = os.path.join(work, f"{i}.wav")
        try:
            dur = decode_audio(p, wav)
        except Exception as e:
            errors.append(f"{name}: decode failed: {e}"); wavs.append(None); recs.append(None); continue
        vid = os.path.splitext(name)[1].lower() in VIDEO_EXT
        if vid:
            try:
                vid = has_video(p)
            except Exception:
                vid = False
        rec = {"file": name, "duration": round(dur, 3), "video": bool(vid), "words": [], "segments": [],
               "speakers": None, "speaker_talk": None, "voice_match": None, "frames": None, "frame_step": STEP}
        recs.append(rec); wavs.append(wav)
    stage["decode"] = time.time() - t0
    tprint(f"decode {stage['decode']:.0f}s")

    t0 = time.time()
    for i, p in enumerate(files):
        rec = recs[i]
        if rec is None or not rec["video"]:
            continue
        stem = os.path.splitext(rec["file"])[0]
        try:
            n, times, full = make_frames(p, os.path.join(out, stem + ".gray"), rec["duration"])
            rec["frames"] = stem + ".gray"; rec["frame_count"] = n
            if times and not full:
                rec["changes"] = stem + ".chg.gray"; rec["change_times"] = times
            elif full:
                errors.append(f"{rec['file']}: the picture never held still; slides are read every {STEP} s only")
            tprint(f"frames {rec['file']}: {n}, changes {len(times)}")
        except Exception as e:
            errors.append(f"{rec['file']}: frames failed: {e}")
    stage["frames"] = time.time() - t0

    t0 = time.time()
    from faster_whisper import WhisperModel
    model = None
    dev = os.environ.get("KIT_SPEECH_DEVICE", "cuda")
    for name, ct in [(os.environ.get("KIT_SPEECH_MODEL", "large-v3"), "float16" if dev == "cuda" else "int8")]:
        try:
            model = WhisperModel(name, device=dev, compute_type=ct)
        except Exception as e:
            errors.append(f"whisper load failed: {e}")
    if model is not None:
        kw = dict(language="en", beam_size=5, vad_filter=True, condition_on_previous_text=False, word_timestamps=True)
        for i, rec in enumerate(recs):
            if rec is None:
                continue
            segs, info = model.transcribe(wavs[i], **kw)
            said = time.time()
            for s in segs:
                if time.time() - said > 50:     # how far it has heard, for the page's progress (12-17-26)
                    tprint(f"heard {s.end / 60:.0f} of {info.duration / 60:.0f} minutes of {rec['file']}"); said = time.time()
                t = s.text.strip()
                if not t:
                    continue
                rec["segments"].append([round(s.start, 2), round(s.end, 2), t])
                for w in (s.words or []):
                    rec["words"].append([round(w.start, 2), round(w.end, 2), w.word.strip(), round(w.probability, 3)])
            tprint(f"whisper {rec['file']}: {len(rec['words'])} words")
        del model
    stage["whisper"] = time.time() - t0
    tprint(f"whisper {stage['whisper']:.0f}s")

    # diarization in the separate venv
    t0 = time.time()
    dia_name = None
    valid = [(i, w) for i, w in enumerate(wavs) if w]
    spk_py = os.environ.get("LP_SPK_PY")
    req = os.path.join(work, "dia_in.json"); res = os.path.join(work, "dia_out.json")
    json.dump({"wavs": [w for _, w in valid], "voice": voice}, open(req, "w"))
    if os.path.exists(res):
        os.remove(res)
    r = None if not spk_py else subprocess.run([spk_py, os.path.join(os.path.dirname(os.path.abspath(__file__)), "diarize.py"), req, res],
                       capture_output=True, text=True,
                       env={k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"})
    sys.stderr.write(r.stderr[-1500:]) if r is not None and r.returncode else None
    if os.path.exists(res):
        d = json.load(open(res))
        dia_name = d.get("pipeline")
        errors += d.get("errors", [])
        for k, (i, _) in enumerate(valid):
            e = d["results"][k] if d.get("results") else None
            if e:
                recs[i]["speakers"] = e["speakers"]; recs[i]["speaker_talk"] = e["speaker_talk"]
                recs[i]["voice_match"] = e.get("voice_match")
        stage["diar_inner"] = d.get("timing", {})
    elif r is not None:
        errors.append("diarization failed: " + (r.stderr.strip().splitlines() or ["no output"])[-1])
    stage["diarize"] = time.time() - t0
    tprint(f"diarize {stage['diarize']:.0f}s")

    result = {"whisper": os.environ.get("KIT_SPEECH_MODEL", "large-v3"), "diarization": dia_name, "recordings": [r for r in recs if r], "errors": errors,
              "stage_seconds": {k: v if isinstance(v, dict) else round(v, 1) for k, v in stage.items()}}
    tmp = os.path.join(out, "result.json.tmp")
    json.dump(result, open(tmp, "w"))
    os.replace(tmp, os.path.join(out, "result.json"))
    for w in wavs:
        if w and os.path.exists(w): os.remove(w)
    tprint("wrote", os.path.join(out, "result.json"), "errors:", len(errors))


main()
