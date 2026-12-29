"""Numbered, full-resolution, lossless overlays. Protected source pixels win."""
from __future__ import annotations
import os
from pathlib import Path
from functools import lru_cache
import math
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from imaging import background,kernel,MAX_PIXELS
from common import writing

DARK=((85,222,208),(252,251,238),(255,189,85),(133,191,255))
LIGHT=((7,91,112),(16,39,60),(164,66,1),(22,81,177))


def protected(rgb,bg=None):
    # Deliberately more inclusive than the recognition threshold. Includes
    # hairs, pale tissue, dust and neighbours, plus one anti-aliasing pixel.
    if bg is None:bg=background(rgb)
    # Neutral light shadows often run the entire length of an edge on white
    # scans. Retain dark and chromatic tissue while allowing the neutral shadow.
    white=bool(bg.min()>=225 and bg.max()-bg.min()<26)
    high=np.minimum(255,np.rint(bg)+18)
    low=np.maximum(0,np.rint(bg)-(52 if white else 18))
    fg=cv2.bitwise_not(cv2.inRange(rgb,tuple(low.astype(float)),tuple(high.astype(float))))
    if white:
        # Work in strips to bound transient memory on high-resolution TIFFs.
        for y in range(0,rgb.shape[0],512):
            a,b,c=cv2.split(rgb[y:y+512])
            chroma=cv2.subtract(cv2.max(cv2.max(a,b),c),cv2.min(cv2.min(a,b),c))
            fg[y:y+512][chroma>20]=255
    return cv2.dilate(fg,kernel(1))


def drawline(pic,a,b,color,width):
    x=tuple(np.rint(np.asarray(a)*16).astype(int))
    y=tuple(np.rint(np.asarray(b)*16).astype(int))
    cv2.line(pic,x,y,color,width,cv2.LINE_AA,4)


def dash(pic,start,end,r,color,width):
    a,b=np.array(start),np.array(end)
    d=np.linalg.norm(b-a)
    n=int(np.ceil(d/max(6,r*.14)))
    for j in range(n):
        p=a+(b-a)*j/n
        q=a+(b-a)*(j+.60)/n
        drawline(pic,p,q,color,width)


def point_at(out,occupied,p,c,r,color,width):
    """A hollow V inside the opening points back to the measured junction."""
    u=(c-p)/max(1.e-8,float(np.linalg.norm(c-p)))
    v=np.array([-u[1],u[0]])
    # Keep the central pixel and the edges of the fork visible. Step the
    # pointer along the bisector when a shoulder covers the immediate vertex.
    tip=p+u*max(2.,r*.025)
    for distance in np.linspace(.025,.46,22):
        a=p+u*max(2.,distance*r)
        x,y=np.rint(a).astype(int)
        if 1<=x<out.shape[1]-1 and 1<=y<out.shape[0]-1 and not occupied[y,x]:
            tip=a
            break
    reach=max(6.,min(r*.147,np.linalg.norm(c-p)*.12))
    half=reach*min(.55,.65*r/max(r,np.linalg.norm(c-p)))
    for sign in (-1,1):
        b=tip+reach*u+sign*half*v
        drawline(out,tip,b,color,width)
        drawline(occupied,tip,b,255,width+1)
    return [float(tip[0]),float(tip[1])]


@lru_cache(maxsize=120)
def font(sz,bold=False):
    base=Path(os.environ.get('WINDIR',r'C:\Windows'))/'Fonts'
    for f in (['seguisb.ttf','segoeuib.ttf','arialbd.ttf'] if bold else ['segoeui.ttf','arial.ttf']):
        if (base/f).is_file():return ImageFont.truetype(str(base/f),sz)
    return ImageFont.load_default(size=sz)


def label_stamp(q,r,color,text,small=False):
    # Render in a small local patch. No font processing of a full-size scan.
    top=str(q['id'])+(' ?' if q.get('angle') is None else '')
    bottom=(f"{q['angle']:.1f}°" if q.get('angle') is not None and r>=50 and not small else '')
    f1=font(max(11,round(r*(.26 if not small else .21))),True)
    f2=font(max(9,round(r*.166)))
    b=f1.getbbox(top);d=f2.getbbox(bottom)
    w=max(b[2]-b[0],d[2]-d[0])+6
    gap=max(2,round(r*.053))
    h=b[3]-b[1]+6+(d[3]-d[1]+gap if bottom else 0)
    ink=Image.new('RGBA',(w,h))
    draw=ImageDraw.Draw(ink)
    draw.text(((w-b[2]+b[0])//2-b[0],3-b[1]),top,font=f1,fill=(*color,255))
    if bottom:
        draw.text(((w-d[2]+d[0])//2-d[0],h-3-d[3]),bottom,font=f2,fill=(*text,255))
    return np.asarray(ink)


def place_label(out,occupied,q,c,r,color,text):
    for small in (False,True):
        stamp=label_stamp(q,r,color,text,small)
        h,w=stamp.shape[:2]
        alpha=stamp[:,:,3:4].astype(np.float32)/255.
        fg=stamp[:,:,3]>0
        # Prefer the open circle interior, then nearby free background.
        offsets=[[0.,0.]]
        for dist in [.23,.42,.59,1.45,1.85,2.25,2.8]:
            for i in range(12):
                offsets.append([math.sin(i*math.pi/6)*dist,math.cos(i*math.pi/6)*dist])
        for dx,dy in offsets:
            x,y=int(c[0]+dx*r-w/2),int(c[1]+dy*r-h/2)
            if x<1 or y<1 or x+w>=out.shape[1] or y+h>=out.shape[0]:continue
            area=occupied[y:y+h,x:x+w]
            if np.any(area[fg]):continue
            dst=out[y:y+h,x:x+w]
            dst[:]=np.rint(dst*(1.-alpha)+stamp[:,:,:3]*alpha).astype(np.uint8)
            occupied[y-1:y+h+1,x-1:x+w+1]=255
            return [x+w//2,y+h//2]
    return None


def canvas_bounds(items,r,w,h):
    low=np.array([0,0]);high=np.array([w,h])
    for q in items:
        if q.get('angle') is None or q['state']=='Excluded':continue
        c=np.array(q['center'])
        low=np.minimum(low,np.floor(c-1.08*r).astype(int))
        high=np.maximum(high,np.ceil(c+1.08*r).astype(int))
    if np.prod((high-low).astype(float))>MAX_PIXELS:
        return (0,0,0,0)
    return (-int(low[1]),int(high[1]-h),-int(low[0]),int(high[0]-w))


def render(rgb,items,r,allow_border=True,verify=False):
    h,w=rgb.shape[:2];bg=background(rgb)
    top,bottom,left,right=canvas_bounds(items,r,w,h) if allow_border else (0,0,0,0)
    shift=np.array([left,top])
    out=cv2.copyMakeBorder(rgb,top,bottom,left,right,cv2.BORDER_CONSTANT,value=tuple(bg.astype(float)))
    keep=protected(rgb,bg)
    colors=LIGHT if float(bg@[.23,.64,.13])>127 else DARK
    ok,text,warn,guide=colors
    stroke=max(1,round(r*.012))
    narrow=max(1,round(r*.008))
    occupied=cv2.copyMakeBorder(keep,top,bottom,left,right,cv2.BORDER_CONSTANT,value=0)
    labels=[];markers={}
    marker=(161,20,75) if colors==LIGHT else (255,128,170)
    for q in items:
        if q['state']=='Excluded':continue
        p=np.array(q['vertex'])+shift
        tint=warn if q['state']=='Check' else ok
        if q.get('angle') is not None:
            c=np.asarray(q['center'])+shift
            for pair in q.get('guides',[]):
                if len(pair)==2:dash(out,np.array(pair[0])+shift,np.array(pair[1])+shift,r,guide,stroke)
            for point in q['tangents']:
                v=np.asarray(point)+shift
                drawline(out,p,v,text,narrow)
                drawline(occupied,p,v,255,narrow+2)
            for dst,col,lw in [(out,tint,stroke),(occupied,255,stroke+2)]:
                cv2.circle(dst,tuple(np.rint(c*16).astype(int)),round(16*r),col,lw,cv2.LINE_AA,4)
            markers[str(q['id'])]=point_at(out,occupied,p,c,r,marker,max(2,stroke+1))
            labels.append((q,c,tint))
        else:
            # Small corner markers indicate a review location, never a fake circle.
            for s in (-1,1):
                for t in (-1,1):
                    a=p+np.array([s,t])*.35*r
                    drawline(out,a,a-[s*.11*r,0],warn,stroke)
                    drawline(out,a,a-[0,t*.11*r],warn,stroke)
            labels.append((q,p+np.array([0.,-.58*r]),warn))
    rects={}
    for q,c,tint in labels:
        ref=place_label(out,occupied,q,c,r,tint,text)
        rects[str(q['id'])]=ref
    # Final hard constraint. Dimensions of the original field are unchanged
    # even when the exported canvas needs extra space for an extended arm.
    field=out[top:top+h,left:left+w]
    cv2.copyTo(rgb,keep,field)
    if verify:
        check=cv2.absdiff(field,rgb)
        if cv2.norm(check,cv2.NORM_INF,mask=keep)>0:
            raise AssertionError('A protected original pixel changed.')
    stats={'origin_xy':[left,top],'size':[out.shape[1],out.shape[0]],'labels':rects,'pointers':markers,
           'unplaced':[int(i) for i,v in rects.items() if v is None],
           'protected_pixels':int(cv2.countNonZero(keep)), 'verified':bool(verify),
           'stroke_px':stroke,'tangent_px':narrow}
    return out,stats


def png(path,arr,dpi):
    with writing(path) as temp:
        Image.fromarray(arr).save(temp,format='PNG',compress_level=2,dpi=(dpi,dpi))


def thumbnail(path,arr,edge=1600):
    h,w=arr.shape[:2]
    f=min(1.,edge/max(w,h))
    thumb=cv2.resize(arr,(max(1,round(w*f)),max(1,round(h*f))),interpolation=cv2.INTER_AREA)
    with writing(path) as temp:
        Image.fromarray(thumb).save(temp,format='JPEG',quality=90,subsampling=0)
