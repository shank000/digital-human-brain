"""Visible paragraph geometry on a verified Android frame.

The accessibility tree supplies the text regions. Ink bands localize wrapped
rows without a second OCR model. No pixels or screen text are persisted.
"""
import io
import math
import re
import time

import numpy as np
from PIL import Image, UnidentifiedImageError

BOUNDS=re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")
PAGES={"public","discussion","preview"}
SKIP=re.compile("打开APP|下载APP|点击展开|查看全文|阅读全文|去看看|^公开网页|展开更多|切换账号|弹幕|写[下点].{0,3}评论|发一条|点赞|收藏|分享|关注|评论区|下载客户端",re.I)


class Text(list):
    """The list interface is unchanged. Geometry is deliberately not serialized."""
    def __init__(self,lines,tree,package):
        super().__init__(lines)
        self.regions=[]
        for node in tree.iter("node"):
            if node.get("package")!=package or node.get("class","").endswith(
                    ("EditText","WebView","Button","ImageView","Image","CheckBox","Switch")):
                continue
            box=BOUNDS.fullmatch(node.get("bounds",""))
            if not box:continue
            text=(node.get("text") or node.get("content-desc") or "").strip()
            if len(text)<7 or SKIP.search(text) or not re.search(r"[\u3400-\u9fffA-Za-z]{3}",text):
                continue
            self.regions.append((*map(int,box.groups()),len(text)))
            if len(self.regions)>=100:break


class Frame(bytes):
    def __new__(cls,data,rows,fingerprint):
        instance=super().__new__(cls,data)
        instance.rows=rows
        instance.fingerprint=fingerprint
        return instance


def bands(luma,regions):
    """Only pixels inside text boxes, apart from fixed header and footer controls."""
    h,w=luma.shape
    found=[]
    for x,y,right,bottom,length in regions:
        left=max(0,x);top=max(round(h*.164),y)
        right=min(w,right);bottom=min(int(h*.82),bottom)
        if right-left<w*.18 or bottom-top<h*.009 or bottom-top>h*.78:
            continue
        cut=luma[top:bottom,left:right].astype(np.int16)
        edges=np.abs(np.diff(cut,axis=1))>47
        ink=edges.sum(axis=1)>=max(5,(right-left)//46)
        # Join two strokes of a glyph separated by a single faint scan line.
        ink[1:-1]|=ink[:-2]&ink[2:]
        starts,ends=np.where(np.diff(np.r_[False,ink,False]))[0].reshape(-1,2).T
        for a,b in zip(starts,ends):
            if not .007*h<=b-a<=.041*h:
                continue
            marks=np.flatnonzero(edges[a:b].any(axis=0))
            if len(marks)<9 or marks[-1]-marks[0]<.085*w:continue
            cy=(top+(int(a)+int(b))/2)/h
            if not .178<=cy<=.81:continue
            span=((left+int(marks[0]))/w,(left+int(marks[-1]))/w)
            n=max(3,min(length,round((marks[-1]-marks[0])/max(1,(b-a)*1.15))))
            found.append((round(cy,4),round(span[0],4),round(span[1],4),int(n)))
    lines=[]
    for row in sorted(found):
        if lines and row[0]-lines[-1][0]<.016:
            if row[2]-row[1]>lines[-1][2]-lines[-1][1]:lines[-1]=row
        else:lines.append(row)
    return tuple(lines[:24])


def checked(data,lines):
    if not data or not getattr(lines,"regions",None):return data
    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.width*img.height>2_500_000 or img.width>=img.height:return data
            img=img.convert("L")
            rows=bands(np.asarray(img),lines.regions)
            if not rows:return data
            small=img.resize((90,560),Image.Resampling.BILINEAR)
            # Horizontal edges, not image brightness (which can stay white on scroll).
            finger=np.abs(np.diff(np.asarray(small,dtype=np.int16)[:,3:-3],axis=1)).clip(0,82).astype(np.float32)
            return Frame(data,rows,finger)
    except (OSError,UnidentifiedImageError,ValueError):
        return data


def displacement(before,after,direction):
    """Measure a real translation; a tap, animation or changed title isn't a scroll."""
    if direction not in ("up","down") or not isinstance(before,Frame) or not isinstance(after,Frame):
        return 0.
    a=before.fingerprint
    b=after.fingerprint
    if direction=="down":a,b=b,a
    height=len(a)
    top,bottom=int(height*.17),int(height*.862)
    best=[]
    for shift in range(0,int(.56*height)):
        x=a[top+shift:bottom]
        y=b[top:bottom-shift]
        if x.size!=y.size or len(x)<48:continue
        norm=float(np.sum(x*x)*np.sum(y*y))
        if norm<1.e9:continue
        score=float(np.sum(x*y))/math.sqrt(norm)
        best.append((score,shift))
    score,shift=max(best,default=(0,0))
    if shift<height*.027 or score<.72 or any(c>score-.048 for c,n in best if abs(n-shift)>4):
        return 0.
    return round(shift/height*(1 if direction=="up" else -1),5)


def same_rows(a,b):
    return bool(a and len(a)==len(b) and all(
        abs(l[0]-r[0])<.005 and abs(l[1]-r[1])<.03 and abs(l[2]-r[2])<.055 for l,r in zip(a,b)))


class Attention:
    def __init__(self):
        self.page=0
        self.clear()

    def clear(self):
        self.rows=()
        self.arrived=0
        self.change=None
        self.app=""
        self.last=-1e9
        self.skipped=0
        self.token=None

    def seen(self,app,data,frame_id,*,shift=0.):
        rows=getattr(data,"rows",())
        if not rows:
            self.clear()
            return
        previous=self.page if self.app==app and self.rows else 0
        self.last=time.monotonic()
        if previous and not shift and same_rows(self.rows,rows):
            return
        self.rows,self.app=rows,app
        self.page+=1
        self.change=None
        self.arrived=0
        self.skipped=0
        if previous and shift:
            # The same line often survives the swipe. Resume with unseen rows.
            if shift>0:self.skipped=sum(1 for y,*_ in rows if y<.79-shift-.016)
            self.change=dict(previous=previous,delta=shift,frame=frame_id)

    def bind(self,token,now,tired=0.):
        if self.token is not token or not self.arrived:
            self.token=token
            self.arrived=now
            self.pace=1.+.39*tired
            self.pause=None

    def advance(self,token,now,attentive,tired):
        if not self.rows or time.monotonic()-self.last>7:return
        self.bind(token,now,tired)
        if not attentive and self.pause is None:
            self.pause=now
        elif attentive and self.pause is not None:
            self.arrived+=max(0,now-self.pause)
            self.pause=None

    def public(self,token,now):
        if (not self.rows or self.token is not token or not self.arrived or self.pause is not None
                or time.monotonic()-self.last>7):
            return None
        start=min(self.skipped,len(self.rows)-1)
        reading=self.rows[start:]
        rows=[[y,left,right,round((.29+n*.125)*self.pace,2)] for y,left,right,n in reading]
        return dict(page=self.page,start=self.arrived,rows=rows,offset=start,
                    end=round(self.arrived+sum(r[3] for r in rows),3),change=self.change)
