"""The opening is measured between tangents to a 10 mm diameter circle.

XY coordinates everywhere, in displayed image coordinates (y grows down).
The internal fit uses units of one radius. All public results are pixel coordinates.
"""
from __future__ import annotations
from dataclasses import dataclass, field
import math
import numpy as np
import cv2
from scipy.ndimage import gaussian_filter1d, maximum_filter1d
from imaging import contrast, background, clean

STEP=.025
EPS=1e-8


def tangent_pair(vertex, center, radius):
    p,c=np.asarray(vertex,float),np.asarray(center,float)
    v=p-c
    d=float(v@v)
    r=float(radius)
    if not (d>r*r>0 and math.isfinite(d)):
        raise ValueError('The junction must be outside the circle.')
    foot=c+v*(r*r/d)
    perp=np.array([-v[1],v[0]])*(r*math.sqrt(d-r*r)/d)
    return math.degrees(2*math.asin(r/math.sqrt(d))), np.array([foot-perp,foot+perp])


def length(v):
    return np.sqrt((v*v).sum(-1))


def unit(v):
    return v/np.maximum(EPS,np.sqrt(np.sum(v*v,axis=-1,keepdims=True)))


def cross(a,b):
    return a[...,0]*b[...,1]-a[...,1]*b[...,0]


def smooth_arc(contour):
    # Resample at a constant arc increment to avoid diagonal-pixel bias.
    c=np.vstack((contour,contour[:1]))
    t=np.r_[0.,length(np.diff(c,axis=0)).cumsum()]
    n=round(t[-1]/STEP)
    if n<112:return None
    ts=np.arange(n)*(t[-1]/n)
    q=np.stack([np.interp(ts,t,c[:,k]) for k in range(2)],-1)
    return gaussian_filter1d(q,1.10,axis=0,mode='wrap')


def bend(q,offset):
    a=q-np.roll(q,offset,axis=0)
    b=np.roll(q,-offset,axis=0)-q
    return np.arctan2(cross(a,b),(a*b).sum(-1))


@dataclass
class Fork:
    vertex:np.ndarray
    center:np.ndarray
    radius:float
    angle:float
    direction:np.ndarray
    # Units of one circle radius except for absolute pixel coordinates.
    support:np.ndarray
    extra:np.ndarray
    guides:list
    strength:float
    err:float
    features:dict=field(default_factory=dict)
    edges:list=field(default_factory=list)

    @property
    def span(self):
        return float(length((self.center-self.vertex)/self.radius))

    def primitive(self):
        return dict(vertex=self.vertex.tolist(),center=self.center.tolist(),angle=self.angle,
                    direction=self.direction.tolist(),span=self.span,strength=self.strength,
                    support=self.support.tolist(),extra=self.extra.tolist(),residual=self.err,
                    guides=[np.asarray(g).tolist() for g in self.guides],**self.features)


def trace_arm(q,index,step,window=0.):
    """Follow an inner contour up to its first cut edge. Estimate a terminal line."""
    limit=min(len(q)//2, 520)
    p=q[(index+step*np.arange(limit))%len(q)]-q[index]
    if len(p)<24:return None
    d=unit(p[6:]-p[:-6])
    # A rounded cut makes two ~90 deg turns. Detect cumulative convex bending.
    a=np.arctan2(cross(d[:-9],d[9:]),(d[:-9]*d[9:]).sum(1))*step
    cand=np.flatnonzero((a < -1.18) & (np.arange(len(a))>3))
    if cand.size:
        k=int(cand[0])
        idx=k+int(np.argmin(a[k:k+9]))+7
        stop=idx-4
    else:
        candidate=np.flatnonzero((d[8:]@d[4])<-.04)
        stop=(int(candidate[0])+7) if len(candidate) else len(p)-7
    if stop<15:return None
    edge=p[:stop+1]
    # Smooth the contact region without flattening the branch's curvature.
    curve=gaussian_filter1d(edge,2.2,axis=0,mode='nearest')
    tail=edge[-min(23, max(8, int(stop*.55))):]
    if window>0.:
        # End grain and hairs at the cut can skew the terminal slope.
        trim=min(4,stop//10)
        last=len(edge)-trim
        tail=edge[max(int(stop*.24),last-int(window/STEP)):last]
    t=np.arange(len(tail),dtype=float)
    t-=t.mean()
    tangent=unit(t@tail)
    if window>0.:
        for _ in range(3):
            dev=np.abs(cross(tangent,tail-tail.mean(0)))
            scale=max(.009,float(np.median(dev)*1.65))
            weights=1./(1.+(dev/(scale*1.7))**2)
            anchor=weights@tail/weights.sum()
            tangent=unit((weights*t)@(tail-anchor))
    if float(length(tangent))<.5:return None
    origin=tail.mean(0)+tangent*((edge[-1]-tail.mean(0))@tangent)
    if window>0.:
        origin=anchor+tangent*((edge[-1]-anchor)@tangent)
    curve[-1]=origin
    # Preserve a local direction estimate for each support point.
    i=np.arange(len(curve))
    deriv=unit(curve[np.minimum(i+6,len(i)-1)]-curve[np.maximum(i-6,0)])
    deriv[-3:]=tangent
    return curve,deriv,origin,tangent


def contact(curve,deriv,origin,tail,center,sign):
    dr=center-curve
    j=int(np.argmin(np.sum(dr*dr,axis=1)))
    gap=max(0.,float((center-origin)@tail))
    endpoint=origin+gap*tail
    if gap>0. and float((center-endpoint)@(center-endpoint))<float(dr[j]@dr[j])+1e-7:
        anchor=endpoint; t=tail
    else:
        gap=0.
        t=deriv[j]
        anchor=curve[j]+t*np.clip(float(dr[j]@t),-STEP,STEP)
    n=np.array([-t[1]*sign,t[0]*sign])
    return anchor,n,gap


def solve(q,index,strength,support_radius=1.,window=0.):
    arms=[trace_arm(q,index,s,window) for s in [1,-1]]
    if any(a is None for a in arms):return None
    arm_len=np.array([len(a[0])*STEP for a in arms])
    if arm_len.min()<.46:return None
    v=np.stack([unit(a[0][min(38,len(a[0])-1)]) for a in arms])
    opening=unit(v.sum(0))
    if cross(v[0],v[1])<.07 or float(opening[1])>.85:return None
    init=np.clip(2/float(length(v[1]-v[0])),1.04,6.0)
    center=opening*init*support_radius
    for i in range(30 if window else 18):
        a,n1,g1=contact(*arms[0],center,1)
        b,n2,g2=contact(*arms[1],center,-1)
        det=float(cross(n1,n2))
        if window and det>-.04 and float(n1@n2)<-.5:
            if g1>0 and g2>0 and det>=-.012:return None
            # Slope is nearly singular. Advance along the middle of the
            # corridor until a support changes or both tips are passed.
            d1=float(n1@(center-a));d2=float(n2@(center-b))
            delta=support_radius-(d1+d2)*.5
            normal=unit(n1-n2)
            axial=np.array([normal[1],-normal[0]])
            if abs(delta)<.0004 and abs(d1-d2)<.0008:break
            advance=delta*2/max(.02,-det)
            center+=normal*(d2-d1)*.5+axial*np.clip(advance,-.6,.6)
            if length(center)>12:return None
            continue
        if abs(det)<(.012 if window else .055):return None
        dx,dy=support_radius+float(a@n1),support_radius+float(b@n2)
        z=np.array([dx*n2[1]-dy*n1[1],dy*n1[0]-dx*n2[0]])/det
        distance=float(length(z-center))
        if not np.isfinite(distance) or (distance>23 and not window):return None
        if distance<.002:break
        center+=min(.85,1.4/distance)*(z-center)
    span=float(length(center))
    if not 1.006<span<12.0 or center@opening<span*.50:return None
    residual=max(abs(float(length(center-pt))-support_radius) for pt in (a,b))
    if residual>(.02 if window else .16):return None
    if center[1]/span>.45:return None
    p=q[index]
    guides=[np.stack([arm[2],point])+p if gap>.001 else np.empty((0,2)) for arm,point,gap in zip(arms,[a,b],[g1,g2])]
    angle=math.degrees(2.*math.asin(1/span))
    f=Fork(p.copy(),p+center,1.,angle,unit(center),arm_len,np.array([g1,g2]),guides,
           float(strength),residual)
    f.features={'outward':v.tolist(),'tails':[arm[-1].tolist() for arm in arms],
                'contacts':[(a+p).tolist(),(b+p).tolist()]}
    f.edges=[arm[0]+p for arm in arms]
    return f


def stable_fit(q,index,strength,support_radius):
    """Re-fit long extrapolations over several terminal support lengths.

    The chosen circle is one of the constructed solutions, not an average of
    coordinates. All windows are measured in radii. Large disagreement is
    carried to the review queue.
    """
    f=solve(q,index,strength,support_radius)
    if f is not None and max(f.extra)<.60 and f.err<.012:return f
    default=f if f is not None and f.err<=.02 else None
    options=[] if default is None else [(0.,default)]
    for w in (.78,1.25,1.70,2.05):
        t=solve(q,index,strength,support_radius,w)
        if t is not None:options.append((w,t))
    if not options:return None
    options.sort(key=lambda pair:pair[1].angle)
    w,f=options[len(options)//2]
    if default is not None and (default.span<4.3 or max(default.extra)<1.35):
        # With a moderately curved limb the direction nearest the actual cut
        # defines the continuation. Long windows would flatten the curvature.
        w,f=0.,default
    f.features['tail_window']=w
    f.features['angle_spread']=float(options[-1][1].angle-options[0][1].angle)
    f.features['tail_solutions']=len(options)
    return f


def candidates(mask,radius,scale=1.,offset=(0.,0.),min_turn=.49,support_radius=1.,window=0.,stable=False):
    """Produce possible concave junctions from a binary foreground image.

    radius is in mask pixels. Map to original coordinates via scale and offset.
    """
    output=[]
    contours,_=cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_NONE)
    for con in contours:
        if len(con)<4*radius or cv2.contourArea(con)<.15*radius**2:continue
        x,y,w,h=cv2.boundingRect(con)
        if max(w,h)<1.7*radius or min(w,h)<.34*radius:continue
        if min(w,h)>25*radius and max(w,h)>35*radius:continue
        q=smooth_arc(con[:,0,:].astype(float)/radius)
        if q is None:continue
        near=bend(q,8); mid=bend(q,20); far=bend(q,37)
        turns=near*.52+mid*.32+far*.16
        peaks=np.flatnonzero((turns==maximum_filter1d(turns,21,mode='wrap'))&
                             (turns>min_turn)&(mid>.21)&(near>.16))
        for idx in peaks:
            if stable:
                f=stable_fit(q,idx,turns[idx],support_radius)
            else:
                f=solve(q,idx,turns[idx],support_radius,window)
            if f is None:continue
            factor=radius*scale
            shift=np.asarray(offset)+(scale-1)/2
            f.vertex=f.vertex*factor+shift
            f.center=f.center*factor+shift
            f.radius=factor
            f.guides=[a*factor+shift for a in f.guides]
            f.edges=[a*factor+shift for a in f.edges]
            f.features['contacts']=(np.array(f.features['contacts'])*factor+shift).tolist()
            output.append(f)
    return output


def detect_shape(rgb,radius,threshold=54,work_radius=76.,support_radius=1.):
    # Reserve full-size pixels for final local refinement.
    factor=max(1.,radius/work_radius)
    h,w=rgb.shape[:2]
    if factor>1:
        small=cv2.resize(rgb,(round(w/factor),round(h/factor)),interpolation=cv2.INTER_AREA)
        factor=w/small.shape[1]
    else:
        small=rgb
    r=radius/factor
    score=contrast(small)
    mask=clean(score,r,threshold)
    return candidates(mask,r,factor,support_radius=support_radius),mask,score
