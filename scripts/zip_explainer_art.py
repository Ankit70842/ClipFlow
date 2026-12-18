"""Authored artwork and cut-out puppet for one Curiosity Rendered short. No model or asset downloads."""
import math
from functools import lru_cache
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont,ImageFilter
import numpy as np
W,H,S=540,960,2
NAVY='#16243B';INK='#152C3E';CREAM='#FFF3DB';ORANGE='#E99A47';TEAL='#248F98';CORAL='#F27664'

@lru_cache(maxsize=30)
def font(size,bold=True):return ImageFont.truetype('C:/Windows/Fonts/segoeuib.ttf' if bold else 'C:/Windows/Fonts/segoeui.ttf',round(size*S))
class Art:
    def __init__(self,im):self.im=im;self.d=ImageDraw.Draw(im)
    def box(self,xy,fill,r=0,outline=None,width=1):self.d.rounded_rectangle(tuple(round(v*S) for v in xy),round(r*S),fill,outline,round(width*S))
    def oval(self,xy,fill,outline=None,width=1):self.d.ellipse(tuple(round(v*S) for v in xy),fill,outline,round(width*S))
    def line(self,pts,fill,width=2):self.d.line([(round(x*S),round(y*S)) for x,y in pts],fill,round(width*S),joint='curve')
    def poly(self,pts,fill,outline=None):self.d.polygon([(round(x*S),round(y*S)) for x,y in pts],fill,outline)
    def text(self,xy,text,size=20,fill=CREAM,bold=True,anchor=None):self.d.text(tuple(round(v*S) for v in xy),text,font=font(size,bold),fill=fill,anchor=anchor,stroke_width=0)

def smooth(v):v=max(0,min(1,v));return v*v*(3-2*v)
def bezier(points):
    a,b,c,d=points
    return [tuple((1-t)**3*a[j]+3*(1-t)**2*t*b[j]+3*(1-t)*t*t*c[j]+t**3*d[j] for j in (0,1)) for t in np.linspace(0,1,25)]
def limb(a,start,end,color,width):
    x,y=start;u,v=end;dx,dy=u-x,v-y;length=max(1,math.hypot(dx,dy));mx,my=(x+u)/2,(y+v)/2
    elbow=(mx-dy/length*15,my+dx/length*15)
    a.line([start,elbow,end],INK,width+6);a.line([start,elbow,end],color,width)
    a.oval((u-12,v-12,u+12,v+12),'#F5C789',INK,2)

def mascot(pose='talk',t=0,mouth=0,face='neutral',size=.9):
    im=Image.new('RGBA',(420*S,470*S));a=Art(im);bob=math.sin(t*3)*3
    # Distinctive authored silhouette: unequal fennec ears, swept tail, cropped jacket and square brass patch.
    tail=bezier([(235,338),(390,405+10*math.sin(t*2)),(385,235),(312,276)])
    a.line(tail,INK,57);a.line(tail,ORANGE,49);a.line(tail[-8:],'#FFE2A9',45)
    step=math.sin(t*9)*13 if pose=='walk' else 0
    for x,offset in [(174,step),(231,-step)]:
        a.line([(x,321),(x+offset,390),(x+offset+12,418)],INK,30);a.line([(x,321),(x+offset,390)],'#C67938',23)
        a.box((x+offset-18,405,x+offset+34,431),NAVY,11)
        a.line([(x+offset-12,425),(x+offset+27,425)],'#A2D0CA',4)
    a.oval((131,201+bob,271,339+bob),INK);a.box((139,220+bob,263,338+bob),TEAL,35)
    a.poly([(201,218+bob),(222,239+bob),(207,258+bob),(181,237+bob)],'#85C9C3')
    a.box((224,264+bob,248,289+bob),'#E8BC69',5);a.text((236,276+bob),'Z',15,INK,anchor='mm')
    a.line([(202,254+bob),(202,333+bob)],'#126770',3);a.box((154,287,186,318),'#197B85',5)
    talk=math.sin(t*2.6)
    left=(117,284+talk*9);right=(292,265-talk*12)
    if pose=='game':left=(149,272);right=(255,270+math.sin(t*15)*3)
    elif pose=='brake':left=(105,238);right=(315,231+math.sin(t*2)*4)
    elif pose=='fan':left=(105,293);right=(302+math.sin(t*20)*10,205)
    elif pose=='unplug':left=(122,295);right=(290-45*smooth((t%4)/2),288)
    elif pose=='victory':left=(102,208);right=(304,192)
    elif pose=='point':right=(326,223)
    limb(a,(151,243+bob),left,TEAL,22);limb(a,(251,242+bob),right,TEAL,22)
    # Head painted separately so tilt reads as acting rather than a floating icon.
    head=Image.new('RGBA',im.size);h=Art(head)
    h.poly(bezier([(111,145),(65,65),(91,6),(159,117)])+[(188,155)],INK)
    h.poly(bezier([(116,139),(82,69),(96,26),(154,126)])+[(172,150)],ORANGE)
    h.poly([(111,114),(101,48),(139,116)],'#F3C2AE')
    h.poly(bezier([(240,128),(294,5),(323,72),(287,156)])+[(235,170)],INK)
    h.poly(bezier([(244,133),(288,24),(308,75),(281,151)])+[(240,160)],ORANGE)
    h.poly([(261,127),(289,50),(286,138)],'#EDB8A1')
    h.oval((104,107,299,246),INK);h.oval((109,111,294,241),ORANGE)
    h.oval((113,142,291,244),'#F9CE91')
    h.poly([(115,171),(131,223),(171,242),(198,226),(224,243),(269,222),(288,171),(254,181),(238,203),(200,215),(161,198),(143,176)],CREAM)
    h.poly([(177,114),(191,96),(206,112),(218,103),(232,122)],ORANGE)
    blink=(t%3.4)>3.27
    for x in (164,243):
        if blink:h.line([(x-18,165),(x+13,165)],INK,5)
        else:
            height=17 if face=='shock' else 13
            h.oval((x-17,151-height/2,x+16,181+height/2),'#FFF9EF')
            h.oval((x-7,153,x+10,183),INK);h.oval((x+2,157,x+7,165),'#FFFFFF')
        h.line([(x-18,139+(3 if face=='tired' else -3)),(x+13,137)],INK,5)
    h.poly([(186,190),(214,190),(201,202)],INK)
    if mouth>.08:h.oval((185,208,216,214+mouth*21),'#633A39');h.oval((193,217,208,221+mouth*10),'#EF8A81')
    elif face=='shock':h.oval((194,208,209,227),INK)
    elif face=='tired':h.line([(185,221),(213,217)],INK,3)
    else:h.line([(184,212),(193,220),(204,221),(218,212)],INK,3)
    for x,y in [(123,175),(133,171),(126,183)]:h.oval((x,y,x+4,y+4),'#D8873E')
    tilt=-6*math.sin(t*1.7) if face=='shock' else math.sin(t*1.1)*2.5
    im.alpha_composite(head.rotate(tilt,Image.Resampling.BICUBIC,center=(201*S,195*S)))
    if face=='shock' or pose=='fan':
        h2=Art(im);h2.poly([(306,136),(318,153),(314,164),(305,163),(301,156)],'#B4E6EB')
    if pose=='fan':
        x,y=right;a.poly([(x-4,y),(x-48,y-51),(x+47,y-54),(x+6,y)],'#FFF2C8',INK)
        for z in (-35,-17,0,17,35):a.line([(x,y-2),(x+z,y-49)],'#CA9D62',2)
        a.line([(x,y),(x,y+20)],INK,6)
    return im.resize((round(im.width*size),round(im.height*size)),Image.Resampling.LANCZOS)

def phone(a,x,y,w=110,h=198,mode='game',hot=False,t=0):
    a.box((x+5,y+8,x+w+8,y+h+9),'#0C1728',18)
    a.box((x,y,x+w,y+h),INK,17,outline='#748B9C',width=2)
    a.box((x+7,y+9,x+w-7,y+h-10),'#4B3448' if hot else '#CAE6DF',12)
    a.box((x+w*.35,y+12,x+w*.65,y+19),INK,4)
    if mode=='game':
        for k in range(4):a.poly([(x+7,y+h-21-k*18),(x+7+w*.35,y+h-68-k*8),(x+w*.65,y+h-28-k*12),(x+w-7,y+h-36-k*8)],['#203D50','#2B5260','#3B6E70','#78AB9B'][k])
        px=x+w*.5+math.sin(t*4)*w*.17;a.poly([(px,y+h*.53),(px-9,y+h*.66),(px+9,y+h*.66)],'#FFE9A3')
        a.oval((x+w*.66,y+36,x+w*.85,y+36+w*.19),'#F2C76F')
    elif mode=='pause':
        for k in (.32,.57):a.box((x+w*k,y+h*.38,x+w*k+w*.12,y+h*.66),TEAL,3)
    elif mode=='dignity':
        a.text((x+w/2,y+h*.40),'DIGNITY',10,INK,anchor='mm');a.box((x+13,y+h*.52,x+w-13,y+h*.59),'#A3B8B4',3);a.box((x+13,y+h*.52,x+w-16,y+h*.59),TEAL,3);a.text((x+w/2,y+h*.72),'99%',22,INK,anchor='mm')
    if hot:
        for k in range(3):
            xx=x+17+k*(w-25)/3;pts=[(xx+math.sin(t*3+j)*5,y-12-j*9) for j in range(5)];a.line(pts,'#F7AD77',3)

@lru_cache(maxsize=8)
def background(scene):
    top,bottom=('#1A2B43','#314E61') if scene<5 else ('#4F8E92','#B4D5BE')
    def rgb(c):return tuple(bytes.fromhex(c[1:]))
    u=np.linspace(0,1,H*S)[:,None,None];arr=(np.array(rgb(top))[None,None,:]*(1-u)+np.array(rgb(bottom))[None,None,:]*u).astype('uint8');im=Image.fromarray(np.repeat(arr,W*S,axis=1));a=Art(im)
    if scene<5:
        # Illustrated workshop: wood, conduit, hanging tools, window, lamps and desk.
        for x in range(-40,570,56):a.line([(x,210),(x+100,680)],'#385363',1)
        a.box((24,168,181,409),'#112238',14,outline='#60828B',width=3)
        for x in (34,108):
            a.poly([(x,354),(x+40,284),(x+67,354)],'#56798B');a.box((x+9,351,x+53,391),'#426574',4)
        a.line([(103,175),(103,399)],'#8CA6AC',4);a.line([(30,285),(174,285)],'#8CA6AC',4)
        a.box((355,190,506,400),'#263C50',12,outline='#577586',width=2)
        for x in (375,410,448,483):
            for y in (212,248,284,320,356):a.oval((x,y,x+3,y+3),'#8AA0A3')
        for x in (384,423,468):a.line([(x,236),(x,287)],'#E5BE76',7);a.oval((x-8,222,x+8,240),'#A9C3BF',INK,2)
        a.line([(310,125),(310,172)],INK,4);a.poly([(282,171),(339,171),(354,199),(268,199)],'#F5C67E');a.oval((278,195,343,211),'#FFE3A1')
        a.box((0,661,540,697),'#C08B62',4);a.box((0,662,540,668),'#F4CF9A');a.box((0,697,540,960),'#6A514B')
        for x in (40,140,255,394,505):a.line([(x,712),(x+17,950)],'#8B6250',2)
        a.box((30,579,95,663),'#D8BE8A',9);a.text((62,622),'TOOLS',11,INK,anchor='mm')
        for k in range(5):a.line([(43+k*9,580),(47+k*9,543-k*3)],'#A4BDB4',5)
    else:
        a.oval((-160,180,270,590),'#93BAB1');a.oval((250,250,680,630),'#80B2A4');a.poly([(0,590),(160,531),(358,570),(540,519),(540,960),(0,960)],'#396D68')
        a.line([(478,122),(450,740)],'#2E4A50',34)
        for x,y in [(470,145),(400,171),(500,227),(370,264),(465,315),(329,192)]:a.oval((x-73,y-36,x+58,y+61),'#255E5D');a.line([(x-28,y+11),(x+22,y+19)],'#42827A',2)
        a.box((0,692,540,960),'#8C9D88')
        for y in range(701,960,34):a.line([(0,y),(540,y)],'#A7B39C',2)
        for y in (593,624,655):a.box((20,y,524,y+22),'#C4A776',4)
        a.line([(69,675),(69,768)],INK,14);a.line([(474,675),(474,768)],INK,14)
    a.box((20,89,194,114),'#203D50',10);a.text((31,101),'CURIOSITY RENDERED',10,'#E4ECE4',anchor='lm')
    return im

def frame(scene,t,local,duration,mouth=0):
    im=background(scene).copy().convert('RGBA');a=Art(im);q=local/max(duration,.1)
    headings=[('YOUR PHONE','JUST BETRAYED YOU'),('GRAPHICS: MAX','GOOD IDEAS: ZERO'),('INSIDE THE PHONE','THE HEAT HAS TO GO'),('THERMAL PROTECTION','LESS HEAT. LESS HUSTLE.'),('THE EMERGENCY','COOLING DEPARTMENT'),('PAUSE. UNPLUG.','FIND A COOLER SPOT.'),('GIVE IT A MOMENT','THEN GET BACK TO PLAY'),('PHONE: RECOVERED','ZIP: STILL BUFFERING')]
    color='#FFCB8B' if scene<5 else '#F3F4DE'
    for j,line in enumerate(headings[scene]):a.text((270,145+j*35),line,27 if j==0 else 22,color,anchor='mm')
    # Every beat has a physical action or visual state change, not just a caption swap.
    pose=['game','game','brake','point','fan','unplug','talk','victory'][scene];face='shock' if scene in (0,1,4) else 'tired' if scene==7 else 'neutral'
    x,y,size=(17,326,.97)
    if scene==0:
        x,y,size=(-30,309,1.11);a.box((282,312,509,566),'#F4C27D',18);phone(a,323,325,131,219,'game',True,t)
        if q>.12:a.box((310,429,470,466),CORAL,8);a.text((390,448),'FRAME RATE: OOF',12,INK,anchor='mm')
    elif scene==1:
        x=11+math.sin(t)*3;phone(a,323,391,117,219,'game',q>.2,t)
        a.line([(384,610),(384,641),(486,641),(486,595)],'#EAC889',5);a.box((471,575,502,597),CREAM,6)
        a.box((327,281,479,318),'#F1C369',9);a.text((403,300),'CHARGING + GAMING',11,INK,anchor='mm')
    elif scene==2:
        # A large chip and a braking lever make the thermal metaphor tangible.
        a.box((295,356,485,593),'#23394A',18,outline='#72B8B5',width=4)
        for yy in range(375,584,27):a.line([(280,yy),(299,yy)],'#E0BC76',5);a.line([(483,yy),(501,yy)],'#E0BC76',5)
        a.box((325,398,455,548),'#ED9861',12);a.text((389,463),'CPU',35,INK,anchor='mm')
        angle=(-.8+1.5*smooth(q))*1;end=(315+math.sin(angle)*46,583-math.cos(angle)*63)
        a.line([(315,583),end],CREAM,10);a.oval((end[0]-13,end[1]-13,end[0]+13,end[1]+13),CORAL,INK,2)
        for k in range(3):a.line([(348+k*27,375),(344+k*27+math.sin(t*3+k)*7,329)],'#F4B57D',4)
    elif scene==3:
        for k,(label,icon) in enumerate([('PROCESSING','CPU'),('SCREEN','DIM'),('CHARGING','SLOW')]):
            yy=305+k*111;active=min(2,int(q*3))==k;a.box((306,yy,509,yy+90),'#EFC387' if active else '#466879',12)
            a.oval((317,yy+17,372,yy+72),INK);a.text((345,yy+45),icon,12,CREAM,anchor='mm');a.text((439,yy+31),label,11,INK if active else CREAM,anchor='mm')
            a.line([(394,yy+58),(478,yy+58)],'#183C4F',9);a.line([(395,yy+58),(419 if active else 467,yy+58)],'#E47F65' if active else '#8ED5C7',7)
    elif scene==4:
        phone(a,341,403,121,219,'pause',True,t);a.text((399,361),'"IMPRESSIVE."',14,CREAM,anchor='mm')
        for k in range(4):a.line([(291,437+k*16),(318+math.sin(t*14+k)*5,428+k*16)],'#B2DAD5',2)
    elif scene==5:
        pose='walk' if q<.22 else 'unplug';x=-40+60*smooth(q/.24);phone(a,346,421,116,210,'pause',False,t)
        unplug=smooth((q-.3)*2);a.line([(405,633),(405+unplug*27,656+unplug*12),(488,685)],CREAM,5)
        a.box((397+unplug*27,630+unplug*12,414+unplug*27,651+unplug*12),CREAM,4)
        a.text((409,356),'BREAK TIME',18,CREAM,anchor='mm')
    elif scene==6:
        phone(a,348,418,114,209,'pause' if q<.6 else 'game',False,t);a.text((403,353),'COOL FIRST. PLAY LATER.',12,CREAM,anchor='mm')
    elif scene==7:
        pose='victory' if q<.35 else 'talk';phone(a,329,390,150,252,'dignity',False,t)
        a.box((62,289,218,325),'#EAC185',10);a.text((140,307),'MEET ZIP',17,INK,anchor='mm')
    puppet=mascot(pose,t,mouth,face,size);im.alpha_composite(puppet,(round(x*S),round(y*S)))
    a=Art(im);a.text((29,744),'ZIP / CURIOUS BY DESIGN',11,'#FFF3DB')
    # A subtle push-in, with all essential action safely above the subtitle zone.
    zoom=1+.015*math.sin(q*math.pi/2);cropw=im.width/zoom;croph=im.height/zoom
    im=im.crop(((im.width-cropw)/2,(im.height-croph)/2,(im.width+cropw)/2,(im.height+croph)/2)).resize((W*S,H*S),Image.Resampling.LANCZOS)
    return im.convert('RGB')

if __name__=='__main__':
    import sys
    out=Path(sys.argv[1]);out.parent.mkdir(parents=True,exist_ok=True);frame(4,2,2,5,.3).save(out)
