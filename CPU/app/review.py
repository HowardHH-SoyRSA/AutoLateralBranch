"""Editable review state. Automatic measurements and prior revisions remain intact."""
from __future__ import annotations
from copy import deepcopy
from pathlib import Path
import numpy as np
from common import run_lock,read_json,save_json,timestamp,status,sha
from geometry import tangent_pair
from engine import apply_method,review_rays
from manual import line_fit
from surface import prepare
from batch import document,load_config,get_docs,summary,save_outputs,spreadsheet,oriented,BOOK


class Review:
    def __init__(self,doc):
        if doc.get('state')!='Complete':raise ValueError('Only completed scans can be reviewed.')
        self.doc=deepcopy(doc)
        self.items=self.doc['items']
        self.r=5.*doc['scale']['px_mm']
        self.original={v['id']:v for v in self.doc['automatic']}
        self.initial=deepcopy(self.items)
        self.back=[];self.forward=[]

    @property
    def dirty(self):
        return self.items!=self.initial

    def get(self,k):
        return next((q for q in self.items if q['id']==k),None)

    def set_item(self,k,q):
        prev=self.get(k)
        if prev==q:return
        self.back.append((k,deepcopy(self.items)))
        self.back=self.back[-100:]
        self.forward.clear()
        if prev is None:self.items.append(q)
        elif q is None:self.items.remove(prev)
        else:self.items[self.items.index(prev)]=q

    def _move(self,src,dst):
        if src:
            k,items=src.pop()
            dst.append((k,deepcopy(self.items)))
            self.items[:]=items
            return k

    def undo(self):return self._move(self.back,self.forward)
    def redo(self):return self._move(self.forward,self.back)

    def accept(self,k):
        q=deepcopy(self.get(k))
        if q.get('angle') is None:raise ValueError('Choose a junction and circle first.')
        q['state']='Adjusted' if q['origin'] in ('Adjusted','Added') else 'Accepted'
        self.set_item(k,q)

    def exclude(self,k):
        q=deepcopy(self.get(k));q['state']='Excluded'
        self.set_item(k,q)

    def restore(self,k):
        self.set_item(k,deepcopy(self.original.get(k)))

    def note(self,k,value):
        q=deepcopy(self.get(k));q['note']=value.strip()[:1000]
        self.set_item(k,q)

    def choose(self,k,method):
        q=deepcopy(self.original.get(k))
        if not q or q['origin']=='Proposal':
            raise ValueError('There is no automatic fit for this ID. Set its junction and center manually.')
        q=apply_method(q,method,self.r)
        q.update(state='Adjusted',origin='Adjusted',note=self.get(k).get('note',''))
        self.set_item(k,q)

    def move(self,k,p,c):
        p=np.asarray(p,float);c=np.asarray(c,float)
        if p.shape!=(2,) or c.shape!=(2,) or not np.isfinite([*p,*c]).all():
            raise ValueError('Pick two valid image coordinates.')
        if not (np.all(p>=0) and np.all(p<self.doc['size'])):
            raise ValueError('Place the junction inside the source image.')
        if np.linalg.norm(c-p)>16*self.r:raise ValueError('The center is more than 80 mm from the junction.')
        angle,points=tangent_pair(p,c,self.r)
        if k is None:k=max([t['id'] for t in self.items]+list(self.original)+[0])+1
        prev=self.get(k)
        q=deepcopy(prev) if prev else {'id':k,'note':'','reasons':[]}
        same_circle=bool(prev and prev.get('angle') is not None and np.array_equal(c,prev['center']))
        if not same_circle:
            q.pop('manual_support',None)
            q.pop('manual_contacts',None)
            q.update(guides=[],extension_mm=[])
        q.update(vertex=p.tolist(),center=c.tolist(),angle=angle,method='Manual guides' if q.get('manual_support') else 'Manual fit',
            state='Adjusted',origin='Adjusted' if k in self.original else 'Added',
            tangents=points.tolist(),confidence=None,crossed_mm=[],
            observed=p.tolist(),reasons=['Manual fit'])
        self.set_item(k,q)
        return k

    def extend(self,k,points):
        q=deepcopy(self.get(k))
        if not q:raise ValueError('Choose a junction first.')
        q.update(line_fit(q['vertex'],points,self.r))
        q.update(origin='Adjusted' if k in self.original else 'Added',state='Adjusted')
        self.set_item(k,q)
        return k

    def payload(self):return dict(key=self.doc['key'],revision=self.doc['revised'],items=deepcopy(self.items))


def commit(folder,payload):
    folder=Path(folder)
    with run_lock(folder):
        cfg=load_config(folder)
        spec=next(s for s in cfg['images'] if s['key']==payload['key'])
        key=spec['key'];d=document(folder,spec)
        if d['revised']!=payload['revision']:raise ValueError('The scan was updated by another window. Reopen this batch.')
        if sha(spec['path'])!=d['source_sha256']:
            raise ValueError('The original image is missing or changed. Restore it before saving a revision.')
        proposed=deepcopy(payload['items'])
        ids=[q['id'] for q in proposed]
        if len(ids)!=len(set(ids)) or not all(isinstance(k,int) and k>0 for k in ids):
            raise ValueError('Invalid branch ID in the review.')
        for q in proposed:
            if q['state'] not in ('Automatic','Excluded','Accepted','Check','Adjusted'):
                raise ValueError('Invalid review state.')
            if q.get('angle') is not None:
                a,t=tangent_pair(q['vertex'],q['center'],5*d['scale']['px_mm'])
                if abs(q['angle']-a)>1.e-8 or not np.allclose(t,q['tangents']):raise ValueError('Geometry mismatch.')
        if proposed==d['items']:return d
        rgb=oriented(spec,d)
        r=5.*d['scale']['px_mm']
        view,_=prepare(rgb,r,stored=d.get('profile',{}))
        review_rays(view,proposed,r)
        del view
        edits=[i for i in set(ids)|{q['id'] for q in d['items']}
               if next((q for q in d['items'] if q['id']==i),None)!=next((q for q in proposed if q['id']==i),None)]
        n=d['revised']+1
        d.update(items=proposed,revised=n,reviewed_at=timestamp(),changed_ids=sorted(edits),message='')
        save_outputs(folder,spec,d,rgb)
        del rgb
        docs=get_docs(folder,cfg);docs[key]=d
        # Refuse to replace a locked workbook. Keep the current revision if a
        # user needs to close Excel and retry. A revision always gets a new PNG.
        spreadsheet(folder,cfg,docs)
        save_json(folder/'history'/f'{key} revision {n:03d}.json',d)
        save_json(folder/'data'/(key+'.json'),d)
        prev=read_json(folder/'status.json',{})
        status(folder,'Complete' if len(docs)==len(cfg['images']) else 'Paused',counts=summary(docs),
               total=len(cfg['images']),done=len(docs),workbook=BOOK,seconds=prev.get('seconds',0.))
        return d
