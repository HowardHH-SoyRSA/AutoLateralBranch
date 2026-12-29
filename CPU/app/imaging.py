"""Original pixel loading, spatial calibration and foreground extraction."""
from __future__ import annotations
from dataclasses import dataclass, asdict
from pathlib import Path
import math
import cv2
import numpy as np
from PIL import Image, ImageOps

cv2.setNumThreads(3)
EXTENSIONS = {'.tif','.tiff','.bmp','.png','.jpg','.jpeg','.webp'}
R_MM = 5.
MAX_PIXELS = 180_000_000
Image.MAX_IMAGE_PIXELS = MAX_PIXELS


@dataclass(frozen=True)
class Scale:
    px_mm: float
    source: str
    note: str = ''

    @property
    def radius(self):
        return R_MM * self.px_mm


def image_info(path):
    with Image.open(path) as im:
        if im.size[0]*im.size[1] > MAX_PIXELS:
            raise ValueError('Image exceeds the 180 MP working limit. Use overlapping calibrated crops.')
        orientation = im.getexif().get(274,1)
        w,h = im.size
        if orientation in (5,6,7,8): w,h=h,w
        resolution = im.info.get('dpi') or (0,0)
        return w,h,tuple(float(v) for v in resolution[:2]),getattr(im,'n_frames',1)


def load_rgb(path):
    with Image.open(path) as im:
        if im.width*im.height > MAX_PIXELS:
            raise ValueError('Image exceeds the 180 MP working limit.')
        if getattr(im,'n_frames',1) != 1:
            # Many scanners put a 160-pixel thumbnail on a second TIFF page.
            long_edge=max(im.size)
            for i in range(1,im.n_frames):
                im.seek(i)
                if max(im.size)>min(512,long_edge/4):
                    raise ValueError('Multi-page file. Save each scan as a separate image first.')
            im.seek(0)
        if im.getexif().get(274,1)!=1:
            im=ImageOps.exif_transpose(im)
        if im.mode in ('RGBA','LA') or 'transparency' in im.info:
            im=im.convert('RGBA')
            bg=Image.new('RGB',im.size,'white')
            bg.paste(im,mask=im.getchannel('A')); im=bg
        if im.mode!='RGB':
            im=im.convert('RGB')
        return np.asarray(im)


def scale_from_file(path,override=0):
    if override:
        if not math.isfinite(override) or not 3<=override<=150:
            raise ValueError('Scale must be between 3 and 150 pixels per mm.')
        return Scale(float(override),'Manual')
    w,h,(x,y),_=image_info(path)
    if not (140<=x<=3800 and 140<=y<=3800) or abs(x-y)>.01*x:
        raise ValueError('Scale needed. Measure a ruler or set pixels per mm before analysis.')
    camera=False
    with Image.open(path) as im:
        ex=im.getexif()
        scanner=('scan' in (str(ex.get(272,''))+' '+str(ex.get(305,''))).lower())
        camera=not scanner and bool(ex.get(272) or ex.get(34853))
    if camera:
        raise ValueError('Camera image. Set the physical scale from a ruler in the specimen plane.')
    return Scale((x+y)/50.8,'Scanner DPI' if scanner else 'Image DPI','Confirm the scanner resolution if this image was resized.')


def background(rgb):
    h,w=rgb.shape[:2]
    img=rgb[::max(1,h//200),::max(1,w//200)]
    return np.median(img.reshape(-1,3),axis=0).astype(np.float32)


def contrast(rgb,bg=None):
    """Map dark, light and chromatic backgrounds to positive tissue contrast."""
    if bg is None: bg=background(rgb)
    r,g,b=cv2.split(rgb)
    if bg.max()<100:
        # Green contrast plus a small chroma emphasis. Keep pale and senescent areas.
        score=cv2.addWeighted(g,1.10,b,-.10,-1.1*float(bg[1])+.1*float(bg[2]))
        if bg.max()-bg.min()>35:
            score=cv2.max(score,cv2.absdiff(r,float(bg[0])))
    elif bg.min()>145 and bg.max()-bg.min()<60:
        score=cv2.addWeighted(b,-1.22,g,.22,1.22*float(bg[2])-.22*float(bg[1]))
    else:
        score=cv2.max(cv2.absdiff(r,float(bg[0])),cv2.absdiff(b,float(bg[2])))
        score=cv2.max(score,cv2.absdiff(g,float(bg[1])))
    return score


def kernel(rad):
    k=max(0,int(round(rad)))*2+1
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(k,k))


def clean(score,r,threshold=54):
    mask=cv2.compare(score,int(threshold),cv2.CMP_GT)
    mask=cv2.morphologyEx(mask,cv2.MORPH_OPEN,kernel(r*.022))
    mask=cv2.morphologyEx(mask,cv2.MORPH_CLOSE,kernel(r*.021))
    return mask
