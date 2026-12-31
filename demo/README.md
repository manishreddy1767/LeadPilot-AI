# LeadPilot-AI submission demo

The local export `demo/LeadPilot_AI_Demo.mp4` runs 4 minutes 4 seconds at 1280 × 720, 25 fps, with English narration and burned-in subtitles. The [SRT transcript](LeadPilot_AI_Demo.en.srt) is available separately. The MP4 and raw recordings stay local.

| Start | What to look for |
| --- | --- |
| 0:00 | Streamlit pipeline and Hot filter. One Hot lead has opted out. |
| 0:27 | Architecture drawn from the compiled LangGraph workflow |
| 0:48 | Hot inquiry, linked Instagram reply, placeholder link and replay protection |
| 1:32 | Warm follow-up and Cold parking |
| 2:01 | Conflicting contacts, prompt injection and opt-out |
| 2:38 | Manual handover and review queue |
| 3:03 | Saved Gemini results, four routing discrepancies and LangSmith metadata |

## What the recording shows

[The dashboard](../streamlit_app.py) uses its own seeded demo database. The separate [Streamlit workbench](workbench.py) runs synthetic events through the local graph and SQLite with scripted qualification responses. Compare the lead, event and draft counters before and after replay. All outreach is simulated. No external webhook provider, calendar or messaging service participates.

The metrics come from [original live runs](../evaluation/reports/live.json) and the [revised run](../evaluation/reports/regression.json). The 50 synthetic cases informed development. Revised v2 recovered 15 of 15 Hot labels and matched 46 of 50 routes. The recording makes no fresh Gemini requests. The final table shows [restricted metadata](trace-metadata.json) read from an existing LangSmith trace of a mocked workflow. It omits identifiers and payloads. No cloud console was filmed.

## Rebuild on Windows

Start at the repository root with Chrome installed and the [application environment](../README.md) in `.venv`. The recording tools use a separate Python 3.12 environment. Install the free tools and download the Kokoro weights once.

```powershell
$build = "data/demo-build"
New-Item -ItemType Directory -Force $build
py -3.12 -m venv "$build/env"
$python = "$build/env/Scripts/python.exe"
& $python -m pip install -r demo/requirements.txt
& $python -m playwright install ffmpeg
$release = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
Invoke-WebRequest "$release/kokoro-v1.0.int8.onnx" -OutFile "$build/kokoro-v1.0.int8.onnx"
Invoke-WebRequest "$release/voices-v1.0.bin" -OutFile "$build/voices-v1.0.bin"
Copy-Item demo/trace-metadata.json "$build/trace.json"
& $python demo/voice.py
& $python demo/record.py
& $python demo/render.py
& $python demo/verify.py
```

Kokoro's am_michael male voice reads [the narration](narration.json) locally. Sentence audio lengths set the subtitle times. Playwright captures only browser viewports on loopback. FFmpeg trims interactions, holds results for reading and cuts to closer views. Capture timing varies by machine. Check the filter and handover frames before submitting a new cut.

Verification decodes both streams, checks duration and audio energy for each cue, then plays the entire file in headless Chrome at 4×. The optional [trace reader](trace.py) requires authorized LangSmith access and a known synthetic trace ID. The rebuild uses the saved excerpt and needs no credentials.
