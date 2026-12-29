"""Construct a fixed-radius fit from two user-selected support directions."""
import math
import numpy as np
from geometry import tangent_pair,length,cross

def line_fit(vertex,points,r):
    p=np.asarray(vertex,float)
    q=np.asarray(points,float).reshape(2,2,2)
    if p.shape!=(2,) or not np.all(np.isfinite(q)) or not np.isfinite(p).all() or not (r>0.):
        raise ValueError('Select two valid points on each inner edge.')
    edges=q.copy()
    for j in range(2):
        if length(edges[j,1]-p)<length(edges[j,0]-p):edges[j]=edges[j,::-1].copy()
    direction=edges[:,1]-edges[:,0]
    widths=length(direction)
    if min(widths)<max(3.,r*.12):raise ValueError('Choose points at least 0.6 mm apart on each arm.')
    direction/=widths[:,None]
    det=float(cross(direction[0],direction[1]))
    if abs(det)<.035:
        raise ValueError('The two directions are nearly parallel. Adjust the support points or set the circle center directly.')
    normal=np.column_stack((-direction[:,1],direction[:,0]))
    normal*=np.array([1.,-1.])[:,None]*math.copysign(1.,det)
    c=np.linalg.solve(normal,(normal*edges[:,0]).sum(1)+r)
    if not 1.<length(c-p)/r<16. or min(direction@(c-p))<-.2*r:
        raise ValueError('No stable internal circle was found. Pick points along the two inner edges, moving away from the junction.')
    contacts=c-normal*r
    extra=np.maximum(0.,((contacts-edges[:,1])*direction).sum(1))
    guides=[[edges[j,1].tolist(),contacts[j].tolist()] if gap>1.e-6 else [] for j,gap in enumerate(extra)]
    angle,tangents=tangent_pair(p,c,r)
    return dict(vertex=p.tolist(),center=c.tolist(),angle=angle,tangents=tangents.tolist(),
            guides=guides,extension_mm=(5.*extra/r).tolist(),manual_support=edges.tolist(),
            manual_contacts=contacts.tolist(),method='Manual guides',observed=p.tolist(),confidence=None,
            reasons=['Guide directions reviewed'],crossed_mm=[])
