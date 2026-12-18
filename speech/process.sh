#!/bin/bash
# Usage: process.sh OUTDIR [--voice SAMPLE] FILE [FILE ...]
# KIT_SPEECH_PYTHON: the Python that has faster-whisper. LP_SPK_PY: the one that has pyannote (optional).
D="$(cd "$(dirname "$0")" && pwd)"
PY="${KIT_SPEECH_PYTHON:-python3}"
# The CUDA libraries pip installs are not on the loader's path by themselves.
for SP in $("$PY" -c 'import site; print("\n".join(site.getsitepackages()))' 2>/dev/null); do
  for L in cublas cudnn cuda_nvrtc; do [ -d "$SP/nvidia/$L/lib" ] && LD_LIBRARY_PATH="$SP/nvidia/$L/lib:$LD_LIBRARY_PATH"; done
done
export LD_LIBRARY_PATH
exec "$PY" "$D/process.py" "$@"
