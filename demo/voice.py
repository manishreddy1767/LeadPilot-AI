"""Generate local narration, timed captions and a shot list from the same lines."""
import json
import os
from pathlib import Path

import numpy as np
import soundfile as sf
from kokoro_onnx import Kokoro

BASE = Path("data/demo-build")
RATE = 24000


def render():
    os.environ["OMP_NUM_THREADS"] = "4"
    model = Kokoro(str(BASE / "kokoro-v1.0.int8.onnx"), str(BASE / "voices-v1.0.bin"))
    scenes = json.loads(Path("demo/narration.json").read_text(encoding="utf-8"))
    sound, shots = [], []
    position = 0
    for name, *lines in scenes:
        start = position
        subtitles = []
        silence = np.zeros(12000, dtype=np.float32)
        sound.append(silence)
        position += len(silence)
        for index, line in enumerate(lines):
            # Give questions and measured results a little more room.
            speed = 0.96 if line.endswith("?") or name == "evaluation" else (1.01 if index else 0.99)
            samples, rate = model.create(line, voice="am_michael", speed=speed, lang="en-us")
            assert rate == RATE
            samples = samples * min(2.0, 0.84 / max(0.01, np.max(np.abs(samples))))
            text = line.replace("Pilot A I", "Pilot AI").replace("Fast A P I", "FastAPI")
            subtitles.append([position / RATE, (position+len(samples))/RATE + 0.18, text])
            sound.append(samples)
            position += len(samples)
            pause = 10800 if line.endswith("?") else (6000 if index == 0 else 7800)
            sound.append(np.zeros(pause, dtype=np.float32))
            position += pause
        shots.append(dict(name=name, start=start/RATE, end=position/RATE, subs=subtitles))
        print(name, round((position-start)/RATE, 2), flush=True)
    print("Seconds", position/RATE)
    sf.write(BASE / "voice.wav", np.concatenate(sound), RATE)
    (BASE / "shots.json").write_text(json.dumps(shots, indent=2), encoding="utf-8")


if __name__ == "__main__":
    render()
