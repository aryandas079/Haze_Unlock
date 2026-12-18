import math, sys
from PIL import Image, ImageDraw, ImageFont, ImageFilter
A=sys.argv[1]; OUT=sys.argv[2]
W,H=720,405
F=lambda n,s: ImageFont.truetype(f"/usr/share/fonts/truetype/liberation/LiberationSans-{n}.ttf",s)
spr={k:Image.open(f"{A}/hello_{k}.png").convert("RGBA").resize((256,256),Image.LANCZOS) for k in("normal","scan","wink")}
def bg():
    b=Image.new("RGB",(W,H));d=ImageDraw.Draw(b)
    for y in range(H):
        t=y/H; d.line([(0,y),(W,y)],fill=(int(20+25*t),int(52+40*t),int(46+30*t)))
    return b
BG=bg()
def tint(im,a):
    im=im.copy(); al=im.getchannel("A").point(lambda v:int(v*a)); im.putalpha(al); return im
def text(d,xy,s,f,fill,anchor="mm"): d.text(xy,s,font=f,fill=fill,anchor=anchor)
def frame(t):
    im=BG.copy().convert("RGBA"); d=ImageDraw.Draw(im)
    # clock
    text(d,(W/2,70),"14:46",F("Bold",64),(255,255,255,235)); text(d,(W/2,112),"Friday, 18 December",F("Regular",18),(255,255,255,200))
    # phases (seconds)
    if t<0.8: k="normal";a=min(1,t/0.4);lab="";
    elif t<2.6: k="scan";a=1;lab="Scanning face"
    elif t<4.0: k="scan";a=1;lab="Checking liveness"
    elif t<5.6: k="wink";a=1;lab="Face verified"
    else: k="wink";a=max(0,1-(t-5.6)/0.5);lab="Face verified"
    scale=1+0.03*math.sin(t*6) if k=="scan" else 1
    s=spr[k]
    if scale!=1:
        n=int(256*scale);s=s.resize((n,n),Image.LANCZOS)
    ey=205
    if k=="scan" or k=="normal":
        # soft glow ring while scanning
        g=Image.new("RGBA",(W,H),(0,0,0,0));gd=ImageDraw.Draw(g)
        r=95+8*math.sin(t*5);gd.ellipse([W/2-r,ey-r,W/2+r,ey+r],outline=(255,255,255,70 if k=="scan" else 0),width=3)
        im=Image.alpha_composite(im,g.filter(ImageFilter.GaussianBlur(2)));d=ImageDraw.Draw(im)
    im.alpha_composite(tint(s,a),(int(W/2-s.width/2),int(ey-s.height/2)-10))
    d=ImageDraw.Draw(im)
    if lab and a>0:
        text(d,(W/2,ey+112),lab,F("Bold",24),(255,255,255,int(255*a)))
    if t>=5.6:
        u=min(1,(t-5.6)/0.5)
        text(d,(W/2,ey+142),"Signing in…",F("Regular",18),(255,255,255,int(210*u)))
    # PIN dots
    if 4.0<=t:
        n=min(6,int((t-4.0)/0.15)+1) if t<5.6 else 6
        for i in range(6):
            x=W/2-62+i*25
            d.ellipse([x-6,H-40-6,x+6,H-40+6],fill=(255,255,255,235 if i<n else 60))
    else:
        for i in range(6):
            x=W/2-62+i*25; d.ellipse([x-6,H-40-6,x+6,H-40+6],fill=(255,255,255,60))
    text(d,(W/2,H-14),"Haze Unlock · illustration drawn from the real overlay artwork",F("Regular",12),(255,255,255,150))
    return im.convert("RGB")
fps=20; T=6.6
fr=[frame(i/fps) for i in range(int(T*fps))]
fr[0].save(OUT,save_all=True,append_images=fr[1:],duration=int(1000/fps),loop=0,optimize=True,disposal=2)
fr[int(4.6*fps)].save(OUT.replace(".gif","_preview.png"))
