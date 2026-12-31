"""Edit real WebM browser recordings, add narration and render English captions."""
import json
import math
import subprocess
from pathlib import Path

from imageio_ffmpeg import get_ffmpeg_exe

BASE = Path("data/demo-build").resolve()
OUT = Path("demo").resolve()
FF = get_ffmpeg_exe()
FPS = 25
SHOTS = json.loads((BASE / "shots.json").read_text())
REC = json.loads((BASE / "recording.json").read_text())
LABELS = ["LeadPilot AI", "Pipeline", "Architecture", "Hot lead", "Same contact", "Replay",
          "Warm lead", "Cold lead", "Identity check", "Safety check", "Opt-out", "Handover",
          "Review queue", "Live results", "Error analysis", "LangSmith"]


def ff(*args):
    subprocess.run([FF, "-hide_banner", "-loglevel", "error", "-y", *map(str, args)], cwd=BASE, check=True)


def stamp(seconds, srt=False):
    factor = 1000 if srt else 100
    whole, sub = divmod(round(seconds*factor), factor)
    minutes, sec = divmod(whole, 60)
    return (f"00:{minutes:02}:{sec:02},{sub:03}" if srt else
            f"0:{minutes:02}:{sec:02}.{sub:02}")


def wrap(text):
    if len(text) <= 66:
        return text
    candidates = [i for i,c in enumerate(text) if c==" "]
    split = min(candidates, key=lambda i: abs(len(text)/2-i))
    return text[:split] + "\n" + text[split+1:]


def captions():
    ass = ["""[Script Info]
ScriptType: v4.00+
PlayResX: 1280
PlayResY: 720
WrapStyle: 2
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Copy,Segoe UI,25,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1
Style: Title,Segoe UI,22,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,4,0,0,0,1
Style: Tag,Segoe UI,13,&H00D8EB65,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0.5,0,1,0,0,4,0,0,0,1
[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text"""]
    srt = []

    def line(a,b,style,xy,value):
        ass.append(f"Dialogue: 0,{stamp(a)},{stamp(b)},{style},,0,0,0,,"
                   + r"{\pos(" + xy + ")}" + value.replace("\n",r"\N"))

    for idx, shot in enumerate(SHOTS):
        a,b = shot["start"], shot["end"]
        line(a,b,"Title","20,667",f"{idx+1:02}   {LABELS[idx]}")
        line(a,b,"Tag","20,695","SYNTHETIC DATA   /   SIMULATED ACTIONS")
        for start, end, text in shot["subs"]:
            subtitle = wrap(text)
            line(start,end,"Copy","777,680",subtitle)
            srt.append(f"{len(srt)+1}\n{stamp(start,True)} --> {stamp(end,True)}\n{subtitle}\n")
    (BASE / "captions.ass").write_text("\n".join(ass), encoding="utf-8")
    (OUT / "LeadPilot_AI_Demo.en.srt").write_text("\n".join(srt), encoding="utf-8")


def cut(i, chapter, shot):
    assert chapter["name"] == shot["name"]
    title = chapter["name"]
    frames = round(shot["end"]*FPS) - round(shot["start"]*FPS)
    src = REC["videos"][chapter["page"]]
    pos = chapter["start"] + 0.12
    length = chapter["end"] - pos - (1.15 if title == "filter" else 0.32)
    # Keep form interaction and result on screen; extend reading time with the last frame.
    rate = min(1.6, (frames/FPS-0.7)/length)
    vf = (f"trim=duration={length},setpts=(PTS-STARTPTS)*{rate},fps={FPS},"
          f"tpad=stop_mode=clone:stop_duration=30,trim=end_frame={frames}")
    # Cut in to the result panel for a closer look once it has rendered.
    if title in ("architecture","hot","reply","warm","cold","attack","evaluation","trace"):
        zoom = max(math.ceil(length*rate*FPS), round((shot["subs"][1][0]-shot["start"])*FPS))
        if zoom < frames-45:
            vf += (f",split=2[wide][detail];[wide]trim=end_frame={zoom}[a];"
                   f"[detail]trim=start_frame={zoom},setpts=PTS-STARTPTS,"
                   "crop=1000:500:272:0,scale=1280:640:flags=lanczos[b];"
                   "[a][b]concat=n=2:v=1:a=0,fps=25")
    ff("-ss", pos, "-i", src, "-vf", vf, "-frames:v",frames,"-an",
       "-c:v","libx264","-preset","veryfast","-crf","12","-pix_fmt","yuv420p",f"clip{i}.mp4")
    print(title, frames, flush=True)


def render():
    captions()
    for i, (chapter, shot) in enumerate(zip(REC["chapters"], SHOTS, strict=True)):
        cut(i, chapter, shot)
    (BASE / "concat.txt").write_text("".join(f"file 'clip{i}.mp4'\n" for i in range(len(SHOTS))))
    vf = ("pad=1280:720:0:0:0x0C1C34,drawbox=x=265:y=652:w=1:h=56:c=0x42607C:t=fill,"
          "drawbox=x=0:y=640:w=1280:h=3:c=0x28CABB:t=fill,ass=captions.ass")
    ff("-f","concat","-safe","0","-i","concat.txt","-i","voice.wav","-vf",vf,
       "-af","loudnorm=I=-16:TP=-1.5:LRA=9","-ar",48000,"-c:a","aac","-b:a","160k",
       "-c:v","libx264","-crf",16,"-pix_fmt","yuv420p","-preset","veryfast",
       "-metadata","title=LeadPilot AI | Synthetic workflow demonstration",
       "-movflags","+faststart",OUT / "LeadPilot_AI_Demo.mp4")


if __name__ == "__main__":
    render()
