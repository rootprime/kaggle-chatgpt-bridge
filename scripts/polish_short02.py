#!/usr/bin/env python3
import os, subprocess
src=os.environ.get("SOURCE_DIR","source")
out="polished"
os.makedirs(out,exist_ok=True)
shots=os.path.join(src,"shots")
concat=os.path.join(out,"concat.txt")
with open(concat,"w") as f:
    for i in range(1,7):
        p=os.path.abspath(os.path.join(shots,f"shot_{i}.mp4"))
        if not os.path.isfile(p): raise FileNotFoundError(p)
        f.write("file " + repr(p) + chr(10))
silent=os.path.join(out,"picture.mp4")
subprocess.run(["ffmpeg","-y","-loglevel","error","-f","concat","-safe","0","-i",concat,"-an","-vf",
"scale=720:1280:force_original_aspect_ratio=decrease,pad=720:1280:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=24,format=yuv420p",
"-c:v","libx264","-preset","veryfast","-crf","19",silent],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
ass=os.path.join(out,"captions.ass")
body="""[Script Info]
ScriptType: v4.00+
PlayResX: 720
PlayResY: 1280
WrapStyle: 2
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,DejaVu Sans,32,&H00FFFFFF,&H0000FFFF,&H00101828,&HAA07111F,1,0,0,0,100,100,0,0,3,2.5,0.8,2,54,54,230,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
captions=[
("0:00:00.00","0:00:03.60","Automation follows\\Nfixed rules,"),
("0:00:03.60","0:00:07.10","while AI agents adapt\\Nand make decisions"),
("0:00:07.10","0:00:10.40","within permissions —\\Nwith human oversight"),
("0:00:10.40","0:00:13.80","for critical actions.\\NBuild useful workflows,"),
("0:00:13.80","0:00:16.20","connect tools and\\Nverify every result,"),
("0:00:16.20","0:00:20.00","charge for measurable\\Nbusiness outcomes —"),
("0:00:20.00","0:00:24.10","not hype.")]
for a,b,t in captions: body+=f"Dialogue: 0,{a},{b},Default,,0,0,0,,{t.replace('|', chr(92)+'N')}" + chr(10)
open(ass,"w").write(body)
result="short02_polished.mp4"
subprocess.run(["ffmpeg","-y","-loglevel","error","-i",silent,"-i",os.path.join(src,"voice.mp3"),"-i",os.path.join(src,"original_score.wav"),
"-vf",f"subtitles={ass}:fontsdir=/usr/share/fonts/truetype/dejavu",
"-filter_complex","[1:a]volume=1.0[voice];[2:a]volume=0.22[score];[voice][score]amix=inputs=2:duration=longest:dropout_transition=1,loudnorm=I=-16:TP=-1.5:LRA=11[a]",
"-map","0:v:0","-map","[a]","-t","24.12","-r","24","-c:v","libx264","-preset","medium","-crf","19","-c:a","aac","-b:a","160k","-movflags","+faststart",os.path.join(out,result)],
check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
subprocess.run(["ffprobe","-v","error","-show_entries","format=duration:stream=codec_name,width,height","-of","json",os.path.join(out,result)],check=True)
print("POLISH_OK",os.path.getsize(os.path.join(out,result)))
