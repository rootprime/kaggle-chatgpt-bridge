#!/usr/bin/env python3
import os,re,subprocess
src=os.environ.get("SOURCE_DIR","source"); out="polished01"; os.makedirs(out,exist_ok=True)
def ass_time(s):
    h,m,rest=s.split(":"); sec,ms=rest.split(","); return f"{int(h)}:{int(m):02d}:{int(sec):02d}.{int(ms)//10:02d}"
raw=open(os.path.join(src,"subtitles.srt"),encoding="utf-8").read().strip()
body="""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,DejaVu Sans,48,&H00FFFFFF,&H0000FFFF,&H00101828,&HAA07111F,1,0,0,0,100,100,0,0,3,3,1,2,80,80,345,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
for block in raw.split("\n\n"):
    lines=block.splitlines()
    if len(lines)<3: continue
    times=lines[1].split(" --> ")
    words=" ".join(lines[2:]).split()
    rows=[]; row=""
    for word in words:
        candidate=(row+" "+word).strip()
        if len(candidate)>30 and row:
            rows.append(row); row=word
        else: row=candidate
    if row: rows.append(row)
    txt=(chr(92)+"N").join(rows[:2]).replace("{","\\{").replace("}","\\}")
    body+=f"Dialogue: 0,{ass_time(times[0])},{ass_time(times[1])},Default,,0,0,0,,{txt}"+chr(10)
ass=os.path.join(out,"captions.ass"); open(ass,"w",encoding="utf-8").write(body)
outmp4=os.path.join(out,"short01_polished.mp4")
subprocess.run(["ffmpeg","-y","-loglevel","error","-i",os.path.join(src,"visual_assembly.mp4"),"-i",os.path.join(src,"voice.mp3"),"-i",os.path.join(src,"original_score.wav"),
"-vf",f"subtitles={ass}:fontsdir=/usr/share/fonts/truetype/dejavu",
"-filter_complex","[1:a]volume=1.0[v];[2:a]volume=0.22[m];[v][m]amix=inputs=2:duration=longest:dropout_transition=1,loudnorm=I=-16:TP=-1.5:LRA=11[a]",
"-map","0:v:0","-map","[a]","-t","23.2667","-r","30","-c:v","libx264","-preset","medium","-crf","19","-c:a","aac","-b:a","160k","-movflags","+faststart",outmp4],
check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
subprocess.run(["ffprobe","-v","error","-show_entries","format=duration:stream=codec_name,width,height","-of","json",outmp4],check=True)
print("POLISH01_OK",os.path.getsize(outmp4))
