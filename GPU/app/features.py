"""Normalization used by the model, common to training and offline inference."""
from __future__ import annotations
import cv2
import numpy as np
from imaging import background,contrast

PIXELS_PER_RADIUS=28
FEATURES='foreground-v1'


def feature_map(rgb,radius):
    scale=PIXELS_PER_RADIUS/float(radius)
    h,w=rgb.shape[:2]
    small=cv2.resize(rgb, (round(w*scale),round(h*scale)),
                     interpolation=cv2.INTER_AREA if scale<1 else cv2.INTER_LINEAR)
    bg=background(small)
    signal=contrast(small,bg)
    q=small.astype(np.int16)
    # Photometric cues without a fixed absolute background colour.
    sat=q.max(2)-q.min(2)
    green=(q[:,:,1]-q[:,:,2])
    green=np.clip(green-(int(bg[1])-int(bg[2]))+96,0,255)
    return np.stack([signal,green,sat],axis=2).astype('uint8')


def network_channels(feats):
    return (feats.float()-feats.new_tensor([0.,96.,0.],dtype=__import__('torch').float32)[None,:,None,None])/160.
