"""Optional scan-wide quarter-turn selection. Never modify the source or scale."""
import numpy as np
import cv2
from features import feature_map,PIXELS_PER_RADIUS as R
from engine import peaks_of

def axial_support(x,peaks):
    """Search near-vertical lines through the tissue immediately beside each fork.

    Require support on both sides of a branch. A sideways or inverted specimen
    may produce high junction responses along its lateral arm alone.
    """
    if not peaks:return np.empty(0)
    offsets,slopes=np.meshgrid(np.arange(-.24,.241,.06),np.arange(-.36,.361,.06))
    offsets=offsets.reshape(-1,1);slopes=slopes.reshape(-1,1)
    y=np.arange(-2.1,.61,.06)
    mask=cv2.GaussianBlur((x[:,:,0]>48).astype('float32'),(3,3),.7)
    xx=(offsets+slopes*y)*R
    out=[]
    for i in range(0,len(peaks),32):
        centers=np.array([a.point for a in peaks[i:i+32]])
        ix=(centers[:,0,None,None]+xx).round().astype('int32')
        iy=(centers[:,1,None,None]+y*R).round().astype('int32')
        m=mask[iy.clip(0,len(mask)-1),ix.clip(0,mask.shape[1]-1)]
        m*=((iy>=0)&(ix>=0)&(iy<len(mask))&(ix<mask.shape[1]))
        out.extend((.60*m[:,:,y<-.15].mean(2)+.40*m[:,:,y>.15].mean(2)).max(1))
    return np.asarray(out)

def rank(model,features,device):
    from network import maps
    scores=[]
    for k in range(4):
        x=np.ascontiguousarray(np.rot90(features,-k))
        pred=maps(model,x,device,views=2)
        p=peaks_of(pred,R,.40)
        keep=[t for t in p if t.direction[1]<-.10]
        support=axial_support(x,keep)
        weights=np.clip((support-.42)/.50,0.,1.)**2
        # Balance the number of junctions and their mean joint evidence.
        evidence=sum(t.value*t.ring*float(w) for t,w in zip(keep,weights))/np.sqrt(max(len(keep),1))
        scores.append(dict(clockwise=k*90,peaks=len(keep),evidence=round(float(evidence),5)))
        del pred
    top,runner=sorted(scores,key=lambda q:-q['evidence'])[:2]
    first=top['evidence'];second=runner['evidence']
    unclear=first<.65 or first<1.8*second or (top['peaks']==1 and (first<.72 or second>.21))
    return dict(rotation=0 if unclear else top['clockwise'],uncertain=unclear,scores=scores)

def determine(net,rgb,scale):
    h,w=rgb.shape[:2]
    if min(w,h)<scale.radius*2 or h*w*(R/scale.radius)**2>40_000_000:
        raise ValueError('Check scale and scan size before automatic orientation.')
    return rank(net.model,feature_map(rgb,scale.radius),net.device)

def rotate(a,degrees):
    if degrees not in (0,90,180,270):raise ValueError('Only quarter turns are supported.')
    return np.ascontiguousarray(np.rot90(a,-(degrees//90))) if degrees else a
