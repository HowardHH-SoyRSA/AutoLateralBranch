"""Measure the inscribed circle at the visible crotch and at the clear tangents."""
from __future__ import annotations
from geometry import tangent_pair,length,unit,cross
import math
import numpy as np


def outer_vertex(f,slack=0.,smooth=0.,skip=4):
    """Closest unconcealed supporting lines to a circle from either tissue edge.

    Start with both exact tangents at the observed inner junction. A convex
    shoulder can project through one line. Rotate just that tangent around the
    fitted circle until the near edge lies outside the opening. For curved
    branches only the interval from junction to contact constrains this fit.
    """
    r=f.radius
    c=f.center
    u=unit(f.vertex-c)
    half=math.acos(1./f.span)
    beta=[]
    for i,(edge,sign) in enumerate(zip(f.edges,[1,-1])):
        e=(edge-c)/r
        k=int(np.argmin(length(e)))
        e=e[skip:k+1]
        if len(e)<1:
            beta.append(half);continue
        phi=np.arctan2(cross(u,e)*sign, e@u)
        dist=length(e)
        boundary=np.arccos(np.clip((1.+slack)/np.maximum(.001,dist),-1,1))
        limit=phi+boundary
        if smooth>0 and len(limit)>4:
            limit=np.convolve(np.pad(limit,(2,2),mode='edge'),[1,2,3,2,1],mode='valid')/9.
        beta.append(float(np.clip(np.min(limit),.06,half)))
    b0,b1=beta
    mid=(b0-b1)/2.
    d=u*math.cos(mid)+np.array([-u[1],u[0]])*math.sin(mid)
    vertex=c+r*d/math.cos((b0+b1)/2.)
    angle,tangents=tangent_pair(vertex,f.center,r)
    return vertex,angle,tangents
