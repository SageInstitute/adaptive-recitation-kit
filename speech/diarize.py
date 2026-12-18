#!/usr/bin/env python3
"""diarize.py REQ.json RES.json  (run in venv-spk). Never prints the token."""
import sys, json, time, os, wave
import numpy as np

req = json.load(open(sys.argv[1])); outp = sys.argv[2]
res = {"pipeline": None, "results": None, "errors": [], "timing": {}, "voice_embedding": None}


def finish():
    tmp = outp + ".tmp"; json.dump(res, open(tmp, "w")); os.replace(tmp, outp)


def read_wav(p):
    with wave.open(p, "rb") as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768.0


def cos(a, b):
    a = np.asarray(a, float).reshape(-1); b = np.asarray(b, float).reshape(-1)
    return float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-12))


try:
    from huggingface_hub import get_token
    if not get_token():
        res["errors"].append("speakers were not told apart: no Hugging Face token where the recordings are transcribed")
        finish(); sys.exit(0)
    import torch
    from pyannote.audio import Pipeline
    t0 = time.time()
    name = "pyannote/speaker-diarization-community-1"
    pipe = Pipeline.from_pretrained(name)
    pipe.to(torch.device("cuda"))
    res["pipeline"] = name
    res["timing"]["load"] = round(time.time() - t0, 1)
except SystemExit:
    raise
except Exception as e:
    res["errors"].append(f"diarization pipeline load failed: {type(e).__name__}: {str(e)[:200]}")
    finish(); sys.exit(0)

voice_emb = None
if req.get("voice"):
    try:
        import av
        c = av.open(req["voice"]); st = c.streams.audio[0]
        rs = av.AudioResampler(format="flt", layout="mono", rate=16000); ch = []
        for fr in c.decode(st):
            for o in rs.resample(fr): ch.append(o.to_ndarray().reshape(-1))
        c.close()
        vs = torch.from_numpy(np.concatenate(ch)).float().unsqueeze(0).unsqueeze(0)  # (1,1,T)
        voice_emb = np.asarray(pipe._embedding(vs.to(pipe.device))).reshape(-1)
        res["voice_embedding"] = f"pipeline embedding model {json.dumps(pipe.embedding) if isinstance(pipe.embedding, dict) else pipe.embedding}"
    except Exception as e:
        res["errors"].append(f"voice sample embedding failed: {type(e).__name__}: {str(e)[:200]}")

results = []
for wp in req["wavs"]:
    t0 = time.time()
    try:
        wf = torch.from_numpy(read_wav(wp)).unsqueeze(0)
        out = pipe({"waveform": wf, "sample_rate": 16000})
        ann = getattr(out, "speaker_diarization", out)
        turns, talk = [], {}
        for seg, _, spk in ann.itertracks(yield_label=True):
            turns.append([round(seg.start, 2), round(seg.end, 2), spk])
            talk[spk] = talk.get(spk, 0.0) + (seg.end - seg.start)
        talk = {k: round(v, 1) for k, v in sorted(talk.items())}
        vm = None
        embs = getattr(out, "speaker_embeddings", None)
        if voice_emb is not None and embs is not None:
            labels = list(ann.labels())
            vm = {l: round(cos(voice_emb, embs[k]), 4) for k, l in enumerate(labels) if k < len(embs) and np.isfinite(embs[k]).all()}
        results.append({"speakers": turns, "speaker_talk": talk, "voice_match": vm})
    except Exception as e:
        res["errors"].append(f"{os.path.basename(wp)}: diarization failed: {type(e).__name__}: {str(e)[:200]}")
        results.append(None)
    res["timing"][os.path.basename(wp)] = round(time.time() - t0, 1)

res["results"] = results
finish()
