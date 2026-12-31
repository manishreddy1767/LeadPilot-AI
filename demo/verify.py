"""Decode both streams and check A/V sync, audible captions and local media playback."""
import json
import re
import subprocess
from pathlib import Path

import numpy as np
from imageio_ffmpeg import get_ffmpeg_exe
from playwright.sync_api import sync_playwright

BASE = Path("data/demo-build")
FILE = Path("demo/LeadPilot_AI_Demo.mp4").resolve()
FF = get_ffmpeg_exe()


def verify():
    shots = json.loads((BASE / "shots.json").read_text())
    seconds = shots[-1]["end"]
    assert 180 <= seconds <= 300
    proc = subprocess.run([FF, "-hide_banner", "-nostats", "-xerror", "-i", str(FILE),
                           "-map","0:v:0", "-map","0:a:0", "-f","null","-"],
                          capture_output=True, text=True, check=True)
    info = proc.stderr
    assert "Video: h264" in info and "Audio: aac" in info
    frames = int(re.findall(r"frame=\s*(\d+)", info)[-1])
    print("Decoded frames", frames, "seconds", frames/25)
    assert abs(frames/25-seconds) < 0.09
    stream = subprocess.check_output([FF, "-v","error","-i",str(FILE),"-vn","-ar","24000",
                                      "-ac","1","-f","f32le","pipe:1"])
    samples = np.frombuffer(stream, dtype="<f4")
    print("Audio seconds", len(samples)/24000, "peak", round(float(max(abs(samples))), 3))
    assert abs(len(samples)/24000-seconds) < 0.08
    assert np.isfinite(samples).all() and np.max(abs(samples)) < 1
    intervals = [sub for shot in shots for sub in shot["subs"]]
    for start, end, _ in intervals:
        assert np.mean(samples[int(start*24000):int(end*24000)]**2) > 1e-5
    print("Audible subtitle intervals", len(intervals))
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True,
                                    args=["--autoplay-policy=no-user-gesture-required"])
        page = browser.new_page()
        page.goto(FILE.as_uri())
        page.wait_for_function("document.querySelector('video')?.readyState >= 2")
        page.evaluate("""async () => {
            const v=document.querySelector('video');
            v.currentTime=0; v.playbackRate=4; v.volume=0.01; await v.play()
        }""")
        page.wait_for_function("document.querySelector('video').ended",timeout=120000)
        stats = page.evaluate("""() => {
            const v=document.querySelector('video');
            return [v.currentTime,v.videoWidth,v.videoHeight,v.webkitAudioDecodedByteCount,
                    v.webkitVideoDecodedByteCount,v.error?.code]
        }""")
        print("Chrome playback",stats)
        assert abs(stats[0]-seconds)<0.1 and stats[1:3]==[1280,720]
        assert stats[3] and stats[4] and not stats[5]
        browser.close()


if __name__ == "__main__":
    verify()
