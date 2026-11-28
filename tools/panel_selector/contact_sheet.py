import json, random
from pathlib import Path
from PIL import Image,ImageDraw
from panel_review import open_strip
r=Path("data/experiments/panel_selector/shadow-01")
rows=json.loads((r/"diagnosis_geometry.json").read_text())["rows"]
rng=random.Random(42)
sheet=Image.new("RGB",(1050,3*420+35),"white")
draw=ImageDraw.Draw(sheet)
draw.text((5,5),"Native pixels: best pool candidate (red) | saved (yellow). Detail centered on largest edge offset.",fill="black")
for band,label in enumerate(("<=12 px","12-50 px",">50 px")):
    eligible=[x for x in rows if x["group"]=="B" and (lambda d: (d>12)+(d>50))(max(map(abs,x["best"][2])))==band]
    y=35+band*420
    draw.text((5,y),f"{label}: {len(eligible)} eligible",fill="black")
    for i,x in enumerate(rng.sample(eligible,min(6,len(eligible)))):
        p,s=x["best"][1],x["saved"]
        side=max(range(4),key=lambda j:abs(p[j]-s[j]))
        cx=(p[0]+p[2])//2 if side%2 else (p[side]+s[side])//2
        cy=(p[1]+p[3])//2 if not side%2 else (p[side]+s[side])//2
        left=max(0,min(550,cx-85))
        with open_strip(Path(x["chapter"]),exact=True) as (strip,_):
            top=max(0,min(strip.height-165,cy-82))
            im=strip.image(top,top+165,left,left+170)
        xx=(i%3)*350; yy=y+22+(i//3)*195
        for j,(box,color) in enumerate(((p,"red"),(s,"yellow"))):
            tile=im.copy()
            ImageDraw.Draw(tile).rectangle((box[0]-left,box[1]-top,box[2]-left,box[3]-top),outline=color,width=2)
            sheet.paste(tile,(xx+j*171,yy))
        draw.text((xx,yy+166),f"{Path(x['chapter']).name[:21]} / saved {x['index']+1}",fill="black")
sheet.save(r/"offset-contact-sheet.jpg",quality=88)
