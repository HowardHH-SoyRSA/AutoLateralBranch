"""Optional imaging aids, separate from the frozen detector and original pixels.

Scanner backgrounds in the archive are neutral and dark or white. Other flat
backgrounds get a local colour key before feature extraction and fitting. A
manual switch additionally suppresses small grey, weakly chromatic marks.
"""
from __future__ import annotations
import cv2
import numpy as np
from imaging import background,kernel,contrast

def needs_key(bg):
    return not (bg.max()<100 and np.ptp(bg)<36 or bg.min()>145 and np.ptp(bg)<45)

def keyed(rgb,bg):
    # Edge ramp avoids the false dark contour created by binary replacement.
    # Keep tissue intensities in their original colour space.
    out=np.empty_like(rgb)
    b=tuple(float(x) for x in bg)
    base=np.array([14.,16.,12.],np.float32)
    for y in range(0,len(out),384):
        im=rgb[y:y+384]
        a,g,c=cv2.split(cv2.absdiff(im,b))
        d=cv2.max(cv2.max(a,g),c)
        w=np.clip((d.astype(np.float32)-12)/38,0.,1.)[:,:,None]
        out[y:y+384]=np.rint((im.astype(np.float32)-base)*w+base).astype('uint8')
    return out

def dust_filter(rgb,r,bg):
    # Candidates are narrow achromatic marks that contrast with the background.
    # Do not treat the broad neutral interior of a stem as a scratch.
    out=rgb.copy()
    swatch=tuple(float(v) for v in bg)
    # On paper, the soft gray shadow of a green stem is part of the apparent
    # edge. Only high-contrast achromatic inclusions are candidates there.
    paper=bg.min()>145
    threshold=105 if paper else 36
    radius=np.clip(r*.060,1,22)
    k=kernel(radius)
    pad=int(2*radius+8)
    for y in range(0,len(out),768):
        a,b=max(0,y-pad),min(len(out),y+768+pad)
        x=rgb[a:b]
        red,green,blue=cv2.split(x)
        sat=cv2.subtract(cv2.max(cv2.max(red,green),blue),cv2.min(cv2.min(red,green),blue))
        neutral=cv2.inRange(sat,0,9 if paper else 16)
        score=contrast(x,bg)
        fg=cv2.compare(score,threshold,cv2.CMP_GT)
        grey=cv2.bitwise_and(neutral,fg)
        thick=cv2.morphologyEx(grey,cv2.MORPH_OPEN,k)
        mask=cv2.subtract(grey,thick)
        # Protect highlights enclosed inside a coloured object. Only remove a
        # candidate bordering recognisable background or another such pixel.
        outside=cv2.compare(score,30,cv2.CMP_LE)
        margin=cv2.dilate(outside,kernel(radius*1.5))
        mask=cv2.bitwise_and(mask,margin)
        block=out[y:y+768]
        block[mask[y-a:y-a+len(block)]>0]=swatch
    return out

def prepare(rgb,r,filter_dust=False,stored=None):
    """Return an analysis view. Older projects always replay their own treatment."""
    if stored is not None and not stored.get('surface'):
        return rgb,{}
    bg=background(rgb)
    if stored is not None:
        key=stored['surface']['color_key']
        filter_dust=stored['surface']['debris_filter']
    else:key=needs_key(bg)
    if not key and not filter_dust:return rgb,{}
    out=keyed(rgb,bg) if key else rgb
    if filter_dust:out=dust_filter(out,r,background(out))
    detail=dict(color_key=bool(key),debris_filter=bool(filter_dust),background=bg.tolist())
    return out,dict(surface=detail)

def flag(items,info):
    if info.get('surface',{}).get('color_key'):
        for q in items:
            q['reasons'].append('Color background')
            if q['state']=='Automatic':q['state']='Check'
