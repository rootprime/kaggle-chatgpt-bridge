#!/usr/bin/env python3
import os,subprocess,json,textwrap
from PIL import Image,ImageDraw,ImageFont,ImageEnhance
root="package"
os.makedirs(root,exist_ok=True)
items=[
 {"key":"short01","file":"short01/short01_polished.mp4","thumb_source":"short01_source/visual_assembly.mp4","title":"Earn Using AI Agents in 2027","thumb":"EARN WITH\nAI AGENTS","tag":"2027 PLAYBOOK","description":"Businesses pay for outcomes, not AI hype. Learn how to identify one expensive repetitive workflow, connect trusted tools, verify results and build a reliable AI agent workflow.","hashtags":["#AIAgents","#Automation","#Business","#AI2027","#Entrepreneurship"]},
 {"key":"short02","file":"short02/short02_polished.mp4","thumb_source":"short02_source/shots/shot_1.mp4","title":"AI Agents vs AI Automation: What's the Difference?","thumb":"AI AGENTS vs\nAUTOMATION","tag":"WHAT'S THE DIFFERENCE?","description":"Traditional automation follows fixed rules. AI agents adapt within permissions and need human oversight for critical actions. Learn the difference and how to build measurable workflows.","hashtags":["#AIAgents","#Automation","#ArtificialIntelligence","#BusinessEfficiency","#AI"]}]
for item in items:
 video=item["thumb_source"]
 if not os.path.isfile(video): raise FileNotFoundError(video)
 frame=f"package/{item['key']}_frame.jpg"
 subprocess.run(["ffmpeg","-y","-loglevel","error","-ss","2","-i",video,"-frames:v","1",frame],check=True)
 im=Image.open(frame).convert("RGB").resize((1080,1920),Image.Resampling.LANCZOS)
 # Add a restrained lower gradient and typography, preserving the actual video frame.
 overlay=Image.new("RGBA",im.size,(0,0,0,0)); od=ImageDraw.Draw(overlay)
 for y in range(1050,1920):
  alpha=int(215*((y-1050)/(1920-1050))**0.8)
  od.line((0,y,1079,y),fill=(2,10,24,alpha))
 im=Image.alpha_composite(im.convert("RGBA"),overlay)
 d=ImageDraw.Draw(im)
 bold="/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
 ftag=ImageFont.truetype(bold,34); ftitle=ImageFont.truetype(bold,78); fsub=ImageFont.truetype(bold,34)
 d.rounded_rectangle((72,92,500,158),radius=20,fill=(0,35,65,220),outline=(65,190,255,255),width=3)
 d.text((100,106),"FOUNDER SYSTEMS",font=ftag,fill=(130,220,255,255))
 y=1400
 for line in item["thumb"].splitlines():
  d.text((72,y),line,font=ftitle,fill=(255,255,255,255),stroke_width=3,stroke_fill=(0,0,0,220)); y+=100
 d.rounded_rectangle((72,y+20,820,y+88),radius=18,fill=(0,125,190,235))
 d.text((100,y+35),item["tag"],font=fsub,fill=(255,255,255,255))
 im.convert("RGB").save(f"package/{item['key']}_thumbnail.jpg",quality=94,optimize=True)
 metadata={"title":item["title"],"description":item["description"]+"\n\n"+" ".join(item["hashtags"]),"hashtags":item["hashtags"],"visibility":"DRAFT_NOT_PUBLISHED"}
 with open(f"package/{item['key']}_youtube_metadata.json","w") as f: json.dump(metadata,f,indent=2)
 print("PACKAGED",item["key"],os.path.getsize(f"package/{item['key']}_thumbnail.jpg"))
