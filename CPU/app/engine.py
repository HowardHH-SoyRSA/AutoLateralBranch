"""Combine network-localized junctions with metric fits on original scan pixels.

There is deliberately no dependency on the training archive, workbook, sample name
or annotation files. The inputs are pixels, scale and a compatible local model.
"""
from __future__ import annotations
import math
from dataclasses import dataclass
from pathlib import Path
import cv2
import numpy as np
from scipy.spatial.distance import cdist

from common import sha
from features import PIXELS_PER_RADIUS as MR,feature_map
from imaging import background,contrast,clean,kernel
from geometry import candidates,unit,length,tangent_pair
from opening import outer_vertex

VISIBLE='Visible junction'
CLEAR='Clear tangents'
ZERO='Edge contact'
METHODS=(VISIBLE,CLEAR,ZERO)


@dataclass
class Peak:
    point:np.ndarray
    direction:np.ndarray
    span:float
    value:float
    strength:float
    ring:float=0.

    def proposal(self,r):
        return self.point+self.direction*self.span*r


def peaks_of(pred,r,threshold=.18):
    ch=np.ascontiguousarray(pred[:,:,0])
    peak=(ch==cv2.dilate(ch,np.ones((9,9),np.uint8)))&(ch>=threshold)
    ys,xs=np.nonzero(peak)
    ranked=sorted(zip(xs,ys),key=lambda p:-ch[p[1],p[0]])
    if len(ranked)>2500:raise ValueError('Too many junctions. Check the image and scale.')
    output=[]
    for x,y in ranked:
        left=max(0,x-3);top=max(0,y-3)
        m=pred[top:y+4,left:x+4].astype(float)
        w=m[:,:,0]**3
        w/=w.sum()+1.e-12
        pos=np.array([w.sum(0)@np.arange(w.shape[1])+left,w.sum(1)@np.arange(w.shape[0])+top])
        point=(pos+.5)*r/MR-.5
        v=(w[:,:,None]*m[:,:,3:]).sum((0,1))
        strength=float(length(v[:2]))
        span=float(2.7*np.exp(np.clip(v[2],-.97,1.45)))
        p=Peak(point,unit(v[:2]),span,float(ch[y,x]),strength)
        if strength<.25:continue
        if any(length(p.point-t.point)<r*.15 for t in output):continue
        p.ring=near_max(pred,p.proposal(r),r,.4)
        output.append(p)
    return output


def near_max(pred,pt,r,reach=.28,channel=1):
    x,y=np.round((pt+.5)*MR/r-.5).astype(int)
    k=int(round(reach*MR))
    h,w=pred.shape[:2]
    if x+k<0 or y+k<0 or x-k>=w or y-k>=h:return 0.
    patch=pred[max(0,y-k):y+k+1,max(0,x-k):x+k+1,channel]
    return float(patch.max(initial=0.))


def edge_image(rgb,r,work_radius=85.):
    """Foreground at a consistent spatial resolution. Keep pale stems on white."""
    h,w=rgb.shape[:2]
    factor=max(1.,r/work_radius)
    if factor>1.:
        small=cv2.resize(rgb,(round(w/factor),round(h/factor)),interpolation=cv2.INTER_AREA)
        factor=w/small.shape[1]
    else:small=rgb
    bg=background(small)
    score=contrast(small,bg)
    intensity=np.percentile(score[::3,::3],99.5)
    threshold=round(np.clip(intensity*.24,38,54))
    light=bool(bg.min()>145 and bg.max()-bg.min()<60)
    if light:threshold=round(np.clip((intensity-100)*.67+42,42,149))
    return score,r/factor,factor,threshold,light


def gap_fraction(r,light=False):
    # Allow for half a historical outline and the uncertainty of the optical
    # edge. The geometric radius of the tangent circle is always exactly 5 mm.
    return float(np.clip((3.45 if light else 2.55)/r,.014,.024))


def agreement(p,f,r,pred):
    dist=float(length(f.vertex-p.point)/r)
    cosine=float(f.direction@p.direction)
    ratio=abs(math.log(f.span/p.span))
    ring=near_max(pred,f.center,r,.32)
    cost=dist*1.5+2.2*(1-cosine)+ratio*.35-.13*ring-.018*min(f.strength,1.8)
    cost+=min(.50,.045*max(0.,f.features.get('angle_spread',0.)-2.))
    return dict(cost=cost,distance=dist,cosine=cosine,log_ratio=ratio,ring=ring)


def pair_candidates(peaks,forks,r,pred):
    if not peaks or not forks:return {}
    chosen={}
    dist=cdist(np.stack([p.point for p in peaks]),np.stack([f.vertex for f in forks]))/r
    pairs=[]
    for i,j in zip(*np.where(dist<.43)):
        f=forks[j];p=peaks[i]
        a=agreement(p,f,r,pred)
        if a['cosine']<.55 or a['log_ratio']>1.25:continue
        pairs.append((a['cost'],int(i),int(j),a))
    used=set()
    for cost,i,j,a in sorted(pairs):
        if j in used or i in chosen:continue
        chosen[i]=(forks[j],a)
        used.add(j)
    return chosen


def row_order(items,r):
    """Cluster approximately horizontal rows at the junction, then order by x."""
    if not items:return []
    a=sorted(items,key=lambda f:f['observed'][1])
    rows=[]
    for item in a:
        y=item['observed'][1]
        if not rows or y-np.median([t['observed'][1] for t in rows[-1]])>2.78*r:
            rows.append([])
        rows[-1].append(item)
    return [item for row in rows for item in sorted(row,key=lambda t:t['observed'][0])]


def propose(rgb,r,pred):
    peaks=peaks_of(pred,r)
    score,rr,factor,th,light=edge_image(rgb,r)
    guard=gap_fraction(r,light)
    profile=dict(threshold=th,light=light,gap_mm=guard*5,scale=factor)
    shapes={}
    def mask_for(k):
        mask=clean(score,rr,abs(k))
        if k<0:
            mask=cv2.morphologyEx(mask,cv2.MORPH_OPEN,kernel(rr*.058))
            mask=cv2.morphologyEx(mask,cv2.MORPH_CLOSE,kernel(rr*.070))
        return mask
    def get(k):
        if k in shapes:return shapes[k]
        mask=mask_for(k)
        fs=candidates(mask,rr,factor,support_radius=1.+guard,stable=True)
        for f in fs:f.features['threshold']=k
        shapes[k]=fs
        return fs
    initial=get(th)
    picks=pair_candidates(peaks,initial,r,pred)
    # A bilateral fork can have two inner junctions within one heat peak.
    # Only add a second one with distinct tissue geometry and network support
    # for both its junction and circle.
    primary=[f for f,a in picks.values()]
    for f in initial:
        if any(length(f.center-h.center)<r*.55 for h in primary):continue
        if f.strength<.78 or f.direction[1]>-.38:continue
        if not any(length(f.vertex-h.vertex)<.70*r and length(f.center-h.center)>1.65*r
                   and f.direction[0]*h.direction[0]<0 for h in primary):continue
        pmax=near_max(pred,f.vertex,r,.16,0)
        ring=near_max(pred,f.center,r,.38)
        if pmax<.43 or ring<.28:continue
        p=Peak(f.vertex.copy(),f.direction.copy(),f.span,pmax,1.,ring)
        f.features['paired_fork']=True
        picks[len(peaks)]=(f,agreement(p,f,r,pred))
        peaks.append(p)
    # Secondary thresholds are used only when the first fails or contradicts
    # the network. Keep the primary solution on an otherwise good fit.
    needs=[i for i,p in enumerate(peaks) if p.value>=.32 and (
        i not in picks or picks[i][1]['cost']>.19 or picks[i][1]['log_ratio']>.32 or
        picks[i][0].err>.02 or picks[i][0].extra.max()>1.4 or
        picks[i][0].features.get('angle_spread',0.)>2.5)]
    if needs:
        levels=[th*.78,th*1.35,th*1.76] if not light else [th*.8,th*.62,th*1.25]
        for k in levels:
            options=pair_candidates([peaks[i] for i in needs],get(int(np.clip(round(k),26,185))),r,pred)
            for n,(f,info) in options.items():
                i=needs[n]
                old=picks.get(i)
                if not old or info['cost']+.055<old[1]['cost']:
                    picks[i]=(f,info)
        difficult=[i for i in needs if i not in picks and peaks[i].value>.60]
        if difficult:
            options=pair_candidates([peaks[i] for i in difficult],get(-th),r,pred)
            for n,pair in options.items():
                picks[difficult[n]]=pair
    raw={}
    for k in set(f.features['threshold'] for f,a in picks.values()):
        mask=mask_for(k)
        raw[k]=candidates(mask,rr,factor,stable=True)
    for f,a in picks.values():
        base=raw[f.features['threshold']]
        other=[t for t in base if float(t.direction@f.direction)>.96 and length(f.vertex-t.vertex)<.07*r]
        if other:
            alt=min(other,key=lambda t:length(t.center-f.center))
            f.features['contact_center']=alt.center.tolist()
            f.features['contact_angle']=float(alt.angle)
            f.features['contact_guides']=[x.tolist() for x in alt.guides]
            f.features['contact_extra']=alt.extra.tolist()
    return profile,peaks,picks


def quality(p,f,a):
    if f is None:return 0.
    return float(np.clip(.65*p.value+.18*a['ring']+.17*max(0.,1.-a['cost'])-.22*max(0.,a['log_ratio']-.18),0.,1.))


def apply_method(item,method,r):
    """Re-evaluate actual tangent points at the chosen documented convention."""
    if method not in METHODS:raise ValueError('Unknown junction convention.')
    if method==ZERO and not item.get('contact_center'):
        raise ValueError('A contact fit was not available at this junction.')
    p=item['clear_vertex'] if method==CLEAR else item['observed']
    c=item['contact_center'] if method==ZERO else item['fitted_center']
    angle,tangents=tangent_pair(p,c,r)
    item.update(method=method,angle=angle,vertex=p,center=c,tangents=tangents.tolist(),
                extension_mm=item['contact_extension_mm'] if method==ZERO else item['fitted_extension_mm'],
                guides=item['contact_guides'] if method==ZERO else item['fitted_guides'])
    return item


def check_rays(item,mask,factor,r):
    """Sample the complete tangent segments against the independent foreground.

    Allow a single contact pixel at the actual junction. Ignore no other region,
    including neighbouring specimens. Report crossed length on each segment.
    """
    reasons=[s for s in item.get('reasons',[]) if s!='Tangent crosses tissue']
    lengths=[]
    for target in item.get('tangents',[]):
        p=np.asarray(item['vertex']);v=np.asarray(target)-p
        distance=float(length(v));n=max(2,math.ceil(distance*2./factor))
        xy=np.rint((p+.5+np.arange(1,n+1)[:,None]/n*v)/factor-.5).astype(int)
        x,y=xy.T
        valid=(x>=0)&(x<mask.shape[1])&(y>=0)&(y<mask.shape[0])
        valid[:2]=False
        covered=int(np.count_nonzero(mask[y[valid],x[valid]]))
        lengths.append(float(covered*distance*5/(n*r)))
    if any(lengths):
        reasons.append('Tangent crosses tissue')
        if item['state']=='Automatic':item['state']='Check'
    item['crossed_mm']=lengths
    item['reasons']=reasons


def review_rays(rgb,items,r):
    score,rr,factor,th,_=edge_image(rgb,r)
    for k in set(i.get('threshold') or th for i in items):
        mask=clean(score,rr,k)
        for item in items:
            if (item.get('threshold') or th)==k:check_rays(item,mask,factor,r)


def from_fit(p,f,a,profile,method,shape):
    r=f.radius
    vertex,alt_angle,_=outer_vertex(f,smooth=1.,skip=6)
    # A distinct projection uses a comparable clearance for both tangent
    # and circle. Do not move a visible junction on account of a single hair.
    if length(vertex-f.vertex)*5/r>.075:
        vertex,alt_angle,_=outer_vertex(f,slack=max(0,profile['gap_mm']/5.-.003),smooth=1.,skip=6)
    shift=float(length(vertex-f.vertex)/r*5)
    info=f.features
    ext=(f.extra*5.).tolist()
    guides=[t.tolist() for t in f.guides]
    contact=info.get('contact_center')
    reasons=[]
    if p.value<.50 or a['distance']>.18 or a['cosine']<.975 or a['log_ratio']>.33:
        reasons.append('Uncertain localization')
    if f.err>.015:reasons.append('Contact residual')
    if max(ext)>3. or max(f.extra/f.support)>.43:reasons.append('Long extension')
    if min(f.support)<.72:reasons.append('Short support')
    if f.angle<18:reasons.append('Very narrow opening')
    if f.angle>90:reasons.append('Obtuse opening')
    if shift>.09 or alt_angle-f.angle>.65:reasons.append('Curved edge')
    if info.get('tail_solutions',5)<3 or info.get('angle_spread',0)>1.5:
        reasons.append('Unstable extension')
    if info.get('paired_fork'):reasons.append('Paired junctions')
    if info['threshold']<0:reasons.append('Occluded junction')
    elif info['threshold']!=profile['threshold']:reasons.append('Alternate edge')
    if a['ring']<.18 and p.value<.7:reasons.append('Weak circle response')
    if np.any(f.center<r) or np.any(f.center+r>=shape[:2][::-1]):reasons.append('At image edge')
    if not contact:reasons.append('No unbuffered contact')
    item=dict(observed=f.vertex.tolist(),clear_vertex=vertex.tolist(),fitted_center=f.center.tolist(),
            visible_angle=f.angle,clear_angle=alt_angle,contact_angle=info.get('contact_angle'),contact_center=contact,
            fitted_guides=guides,contact_guides=info.get('contact_guides',[]),
            fitted_extension_mm=ext,contact_extension_mm=(np.array(info.get('contact_extra',[]))*5.).tolist(),
            support_mm=(f.support*5.).tolist(),residual_mm=f.err*5,shift_mm=shift,
            confidence=quality(p,f,a),peak=p.value,ring_response=a['ring'],threshold=abs(info['threshold']),
            spread=info.get('angle_spread'),terminal_window_mm=5.*(info.get('tail_window') or .575),
            reasons=reasons,state='Check' if reasons else 'Automatic',note='',origin='Automatic')
    if method==ZERO and not contact:
        item.update(angle=None,vertex=item['observed'],center=item['fitted_center'],method=ZERO,
                    guides=guides,extension_mm=ext,tangents=[])
        return item
    return apply_method(item,method,r)


def unresolved(p,r):
    """Never report an angle if a supporting circle could not be placed."""
    return dict(observed=p.point.tolist(),center=p.proposal(r).tolist(),vertex=p.point.tolist(),
                angle=None,tangents=[],guides=[],extension_mm=[],confidence=0.,peak=p.value,
                ring_response=p.ring,reasons=['No stable contact fit'],state='Check',note='',
                origin='Proposal',method='Unresolved')


def recover(rgb,r,pred,method=VISIBLE,diagnostic=False):
    profile,peaks,picks=propose(rgb,r,pred)
    results=[]
    for i,p in enumerate(peaks):
        f,a=picks.get(i,(None,{}))
        if f:
            if p.value<.37 and (a['ring']<.52 or p.value<.25):continue
            if p.value<.58 and (a['cosine']<.90 or a['log_ratio']>.55):continue
            item=from_fit(p,f,a,profile,method,rgb.shape)
        else:
            if p.value<.62:continue
            item=unresolved(p,r)
        def duplicate(t):
            delta=length(np.subtract(item['observed'],t['observed']))/r
            dcenter=length(np.subtract(item['center'],t['center']))/r
            return delta<.11 or delta<.62 and dcenter<1.25
        match=next((t for t in results if duplicate(t)),None)
        if match is not None:
            if match['angle'] is None and item['angle'] is not None:results.remove(match)
            else:continue
        results.append(item)
    results=row_order(results,r)
    review_rays(rgb,results,r)
    for idx,item in enumerate(results,1):item['id']=idx
    if diagnostic:return results,profile,peaks,picks
    return results,profile


class Detector:
    def __init__(self,path):
        from network import cpu_device,load_model
        import torch
        self.device=cpu_device()
        self.execution=dict(device=self.device.type,threads=torch.get_num_threads(),torch=str(torch.__version__),
                            precision='float32',views=2,tile_size=1024)
        self.path=Path(path)
        self.digest=sha(path)
        self.model,self.metadata=load_model(self.path,self.device)

    def analyze(self,rgb,scale,method=VISIBLE,diagnostic=False):
        from network import maps
        r=scale.radius
        h,w=rgb.shape[:2]
        if min(w,h)<r*2:raise ValueError('Image cannot contain a full 10 mm circle at this scale.')
        if h*w*(MR/r)**2>40_000_000:
            raise ValueError('Scale produces too large a field. Check pixels per mm or crop the image.')
        inp=feature_map(rgb,r)
        pred=maps(self.model,inp,self.device,views=2)
        return recover(rgb,r,pred,method,diagnostic)
