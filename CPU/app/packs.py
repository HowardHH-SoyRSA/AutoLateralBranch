"""Create training pairs from edited, user-approved local batches."""
from pathlib import Path
import argparse
import numpy as np
import cv2
from common import HOME,RUNS,run_id,sha,save_json,read_json
from features import feature_map,FEATURES,PIXELS_PER_RADIUS as R
from batch import oriented,load_config,document
from surface import prepare


def foreground(x,points):
    mask=cv2.morphologyEx((x[:,:,0]>48).astype('uint8'),cv2.MORPH_CLOSE,np.ones((3,3),np.uint8))
    n,L,stats,_=cv2.connectedComponentsWithStats(mask)
    keep=np.zeros(n,np.uint8)
    for x0,y0 in points[:,2:]:
        x1,y1=round(float(x0)),round(float(y0))
        keep[np.unique(L[max(0,y1-8):y1+9,max(0,x1-8):x1+9])]=1
    keep[0]=0
    keep[stats[:,4]<R**2*.09]=0
    keep[stats[:,2]>x.shape[1]*.90]=0
    return keep[L]*255


def build(fit,dev,out,title='Reviewed scans'):
    """fit and dev are lists of result folders, never paths to unreviewed photos."""
    forbidden={d['file'] for d in read_json(HOME/'study'/'freeze.json',{}).get('sources',{}).values()}
    seen=set();rows=[]
    for part,folders in [('fit',fit),('dev',dev)]:
        start=len(rows)
        for folder in map(Path,folders):
            cfg=load_config(folder)
            for spec in cfg['images']:
                d=document(folder,spec)
                if not d or d['state']!='Complete':raise ValueError('Complete the batch first. '+spec['name'])
                h=d['source_sha256']
                if h in forbidden:raise ValueError('An independent test scan cannot be included. '+spec['name'])
                if h in seen:raise ValueError('The same source occurs twice in this training set. '+spec['name'])
                if sha(spec['path'])!=h:raise ValueError('The original source changed. '+spec['name'])
                if any(v['state']=='Check' for v in d['items']):raise ValueError('Resolve every flagged row first. '+spec['name'])
                accepted=[v for v in d['items'] if v['state'] in ('Automatic','Accepted','Adjusted') and v.get('angle') is not None]
                seen.add(h)
                rows.append((part,spec,d,accepted,cfg))
        if len(rows)==start:raise ValueError('Both training and development scans are required.')
        if sum(len(r[3]) for r in rows[start:])<1:raise ValueError('Each partition must include a measured branch.')
    if len(rows)>400:raise ValueError('Use at most 400 images in one training set.')
    out=Path(out).resolve()
    out.mkdir(parents=True,exist_ok=False)
    records=[]
    for k,(part,spec,d,labels,cfg) in enumerate(rows,1):
        radius=d['scale']['px_mm']*5
        im=oriented(spec,d)
        if np.prod(im.shape[:2])*(R/radius)**2>12_000_000:raise ValueError('Crop very large scans before making a training set.')
        im,_=prepare(im,radius,stored=d.get('profile',{}))
        x=feature_map(im,radius);del im
        points=(np.array([[*v['center'],*v['vertex']] for v in labels],np.float32).reshape(-1,4)+.5)*R/radius-.5
        mask=foreground(x,points)
        f=out/f'scan_{k:04d}.npz'
        np.savez_compressed(f,input=x,foreground=mask,points=points)
        records.append(dict(id=f.stem,partition=part,source=d['source_sha256'],file=f.name,sha256=sha(f),
            circles=len(points),junctions=len(points),origin_run=cfg['id'],revision=d['revised']))
    manifest=dict(format='branchangle-pack-v1',title=title,pixels_per_radius=R,features=FEATURES,items=records)
    save_json(out/'pack.json',manifest)
    return out


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--fit',nargs='+',required=True)
    p.add_argument('--dev',nargs='+',required=True)
    p.add_argument('--output',required=True)
    a=p.parse_args()
    print(build(a.fit,a.dev,a.output))
