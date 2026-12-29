"""Local CPU trainer. Pausing saves the step and releases the worker's RAM."""
from __future__ import annotations
import argparse
import os
from pathlib import Path
import sys
import io
import json
import math
import time
import random
import traceback
import zipfile
import shutil
import signal
import errno
import hashlib

from common import (MODELS,HOME,RUNS,run_id,read_json,save_json,status,
                    timestamp,writing,run_lock,sha,VERSION)


def check_pack(folder):
    manifest=folder/'pack.json'
    spec=read_json(manifest)
    from features import FEATURES, PIXELS_PER_RADIUS
    if (not spec or spec.get('format')!='branchangle-pack-v1' or
        spec.get('features')!=FEATURES or spec.get('pixels_per_radius')!=PIXELS_PER_RADIUS):
        raise ValueError('Choose a BranchAngle training folder containing a valid pack.json.')
    seen=set()
    reserved={d['file'] for d in read_json(HOME/'study'/'freeze.json',{}).get('sources',{}).values()}
    if not (2<=len(spec['items'])<=400):
        raise ValueError('Pack must contain both fit and development images, up to 400 in total.')
    for item in spec['items']:
        if item['partition'] not in ('fit','dev'):raise ValueError('Only fit and dev are training partitions.')
        if item['source'] in seen:raise ValueError('A scan appears twice in the training pack.')
        if item['source'] in reserved:raise ValueError('A held-out study image was supplied for training.')
        seen.add(item['source'])
        f=(folder/item['file']).resolve()
        if f.parent!=folder.resolve() or f.suffix!='.npz' or not f.is_file():
            raise ValueError('Invalid or missing training image array.')
        if sha(f)!=item['sha256']:raise ValueError('Training pack changed at '+f.name)
        with zipfile.ZipFile(f) as z:
            if sum(m.file_size for m in z.infolist())>110_000_000:
                raise ValueError('Array too large in '+f.name)
    for part in ['fit','dev']:
        if not any(r['partition']==part for r in spec['items']):
            raise ValueError('Include both fit and separate dev scans.')
    return spec


def draw_heat(img,coords,sigma,vectors=None):
    size=math.ceil(3*sigma); h,w=img.shape[:2]
    for idx,(x,y) in enumerate(coords):
        if not np.isfinite(x+y):continue
        xl=max(0,int(x)-size); xr=min(w,int(x)+size+1)
        yt=max(0,int(y)-size); yb=min(h,int(y)+size+1)
        if xr<=xl or yb<=yt:continue
        a,b=np.ogrid[yt:yb,xl:xr]
        gauss=np.exp(-((a-y)**2+(b-x)**2)*(.5/(sigma*sigma)))
        region=img[yt:yb,xl:xr]
        high=gauss>region
        if vectors is not None:
            arr,vals=vectors
            arr[yt:yb,xl:xr][high]=vals[idx]
        region[high]=gauss[high]


def targets(feats,mask,points):
    h,w=feats.shape[:2]
    out=np.zeros((h,w,10),np.float32)
    out[:,:,:3]=(feats.astype(np.float32)-[0,96.,0])/160.
    out[:,:,5]=mask/255.
    out[:,:,9]=1.
    a=points[:,2:]
    d=points[:,:2]-a
    vlen=np.maximum(np.linalg.norm(d,axis=1,keepdims=True),1.)
    vec=np.concatenate((d/vlen,np.log(vlen/(2.7*R))),axis=1)
    draw_heat(out[:,:,3],a,2.35,(out[:,:,6:9],vec))
    draw_heat(out[:,:,4],points[:,:2],5.)
    return out


def available_ram():
    """Windows physical RAM available to this process, in bytes."""
    import ctypes
    class MemoryStatus(ctypes.Structure):
        _fields_=[('length',ctypes.c_uint32),('load',ctypes.c_uint32),
                  ('total',ctypes.c_uint64),('free',ctypes.c_uint64),
                  ('remaining',ctypes.c_uint64*5)]
    info=MemoryStatus()
    info.length=ctypes.sizeof(info)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(info)):
        raise ctypes.WinError()
    return info.free


class Cache:
    def __init__(self,folder,spec,device):
        self.device=device
        self.validation=[]
        items=[x for x in spec['items'] if x['partition']=='fit']
        dims=[]
        for e in items:
            with np.load(folder/e['file'],allow_pickle=False) as a:
                dims.append(a['input'].shape[:2])
        n=len(dims)
        h,w=np.max(dims,axis=0)
        needed=n*int(h)*int(w)*40
        free=available_ram()
        if needed>free*.62:
            raise MemoryError(f'The training cache needs {needed/2**30:.1f} GiB. '
                              f'{free/2**30:.1f} GiB is free. Close other apps or use a smaller training set.')
        self.cache_mib=round(needed/2**20)
        self.data=torch.zeros((1,10,n,int(h),int(w)),device=device)
        self.n=n;self.h=int(h);self.w=int(w)
        self.dims=np.array(dims)
        self.points=[]
        i=0
        for e in spec['items']:
            with np.load(folder/e['file'],allow_pickle=False) as a:
                raw=a['input'];coords=a['points'];mask=a['foreground']
            if raw.dtype!=np.uint8 or raw.ndim!=3 or raw.shape[2]!=3 or mask.shape!=raw.shape[:2]:
                raise ValueError('Invalid image shape in '+e['file'])
            if coords.ndim!=2 or coords.shape[1]!=4 or not np.isfinite(coords).all():
                raise ValueError('Invalid target coordinates in '+e['file'])
            if e['partition']=='dev':
                self.validation.append((raw,coords))
            else:
                hh,ww=raw.shape[:2]
                self.points.append(coords)
                t=targets(raw,mask,coords)
                self.data[0,:,i,:hh,:ww]=torch.from_numpy(t).permute(2,0,1)
                i+=1
        self.axis=None

    def batch(self,number,config):
        # Augmentations are addressed directly by step. Pausing cannot change
        # which scans, crops or transforms are drawn at the next optimizer step.
        seed=config['seed']
        rng=np.random.default_rng([seed,number])
        B=config['batch'];size=config['size']
        ids=rng.integers(0,self.n,B)
        ctr=[]
        for j,id_ in enumerate(ids):
            h,w=self.dims[id_]
            pts=self.points[id_]
            if len(pts) and rng.random()<.76:
                c=pts[rng.integers(len(pts))]
                middle=c[:2]*.4+c[2:]*.6
                xy=middle+rng.uniform(-.37,.37,2)*size
            else:
                xy=rng.uniform(0,1,2)*[w,h]
            ctr.append(xy)
        ctr=np.array(ctr)
        angle=rng.uniform(-.34,.34,B)
        flip=rng.choice([-1.,1.],B)
        scale=rng.uniform(.92,1.085,B)
        c=np.cos(angle);s=np.sin(angle)
        m=np.stack([flip*c,-s,flip*s,c],axis=1).reshape(B,2,2)
        affine=np.zeros((B,3,3),np.float32)
        affine[:,:2,:2]=m*scale[:,None,None]
        affine[:,:2,2]=ctr
        affine[:,2,2]=ids
        affine=(affine*2./np.array([self.w-1,self.h-1,max(1,self.n-1)])[None,:,None])
        affine[:,:,2]-=1.
        if self.n==1:affine[:,2,2]=0.
        p=self.device
        if self.axis is None:
            axis=torch.arange(size,device=p).float()-(size-1)/2
            self.axis=axis
        aff=torch.as_tensor(affine,dtype=torch.float32,device=p)[:,None,None,:,:]
        grid=(self.axis[None,None,:,None]*aff[...,0]+self.axis[None,:,None,None]*aff[...,1]+aff[...,2])
        data=F.grid_sample(self.data,grid[None],align_corners=True,mode='bilinear')[0].permute(1,0,2,3)
        x=data[:,:3]
        y=data[:,3:]
        # Transform the target vector to the rotated and reflected crop.
        t=torch.as_tensor(m.transpose(0,2,1).copy(),device=p,dtype=torch.float32)
        y[:,3:5]=torch.bmm(t,y[:,3:5].flatten(2)).view(B,2,size,size)
        y[:,5]-=torch.as_tensor(np.log(scale),dtype=torch.float32,device=p)[:,None,None]
        gain=rng.uniform(.68,1.26,(B,1))*rng.uniform(.85,1.15,(B,3))
        gain[rng.random(B)<.085,1:]=0.
        x*=torch.as_tensor(gain,device=p,dtype=torch.float32)[:,:,None,None]
        g=torch.Generator(device=p).manual_seed(seed*1_000_003+number)
        x+=torch.randn(x.shape,device=p,generator=g)*float(rng.uniform(.001,.035))
        # Sparse dust and scratches on the background.
        if rng.random()<.55:
            dust=torch.rand((B,1,size,size),device=p,generator=g)
            x+=(dust>.9988).float()*float(rng.uniform(.2,.8))
        return x.contiguous(memory_format=torch.channels_last),y


def loss_values(logits,t):
    pred=logits.float()
    heat=pred[:,:2].sigmoid()
    target=t[:,:2]
    mask=t[:,6:7]
    dims=(0,2,3)
    hit=((heat-target).square()*target).sum(dims)/(target.sum(dims)+1.)
    bg=(heat.square()*(1.-target).pow(4)*mask).mean(dims)
    l_heat=hit+bg*torch.tensor([65.,23.],device=pred.device)
    diff=F.smooth_l1_loss(pred[:,3:6],t[:,3:6],beta=.18,reduction='none')
    weight=t[:,:1].square()
    vec=(diff*weight).sum()/(weight.sum()*3.+1.)
    fg=F.binary_cross_entropy_with_logits(pred[:,2],t[:,2],reduction='none')
    fg=(fg*(1.+4.*t[:,2])*mask[:,0]).mean()
    total=l_heat[0]+.75*l_heat[1]+.65*vec+.24*fg
    return total,torch.stack((total,l_heat[0],l_heat[1],vec,fg)).detach()


def eval_peaks(ch,coords,tol):
    from scipy.optimize import linear_sum_assignment
    from scipy.spatial.distance import cdist
    peaks=(cv2.dilate(ch,np.ones((11,11),np.uint8))==ch)&(ch>.42)
    ys,xs=np.where(peaks)
    if len(ys)>400:
        ids=np.argsort(ch[ys,xs])[-400:]
        ys=ys[ids];xs=xs[ids]
    d=cdist(coords,np.stack([xs,ys],1))
    a,b=linear_sum_assignment(np.minimum(d,tol))
    dist=d[a,b]
    hits=dist[dist<tol]
    return np.array([len(coords),peaks.sum(),len(hits),np.sum(hits)])


def validate(model,cache):
    model.eval()
    counts=np.zeros((2,4))
    for feats,points in cache.validation:
        pred=maps(model,feats,cache.device,tile_size=1600)
        counts[0]+=eval_peaks(pred[:,:,0],points[:,2:],.43*R)
        counts[1]+=eval_peaks(pred[:,:,1],points[:,:2],.52*R)
    out={}
    for tag,(ref,n,hit,err) in zip(['junction','center'],counts):
        out[tag+'_f1']=float(2*hit/max(1,ref+n))
        out[tag+'_error_r']=float(err/max(1,hit)/R) if hit else 1.
        out[tag+'_counts']=[int(hit),int(n),int(ref)]
    out['score']=out['junction_f1']+.42*out['center_f1']-.42*out['junction_error_r']-.17*out['center_error_r']
    return out


def lr_at(step,total,peak):
    warm=min(100,max(1,total//12))
    if step<warm:return peak*(.1+.9*step/warm)
    return peak*(.05+.95*.5*(1+math.cos(math.pi*(step-warm)/max(1,total-warm))))


def save_checkpoint(path,snapshot,serializer):
    """Retry a transient Windows handle error without sacrificing the last step."""
    # Keep the serialization independent of file descriptor lifetime. The
    # largest supported model uses a little over 50 MB for its CPU snapshot.
    with io.BytesIO() as payload:
        serializer(snapshot,payload)
        with payload.getbuffer() as raw:
            expected=hashlib.sha256(raw).hexdigest()
            for attempt in range(4):
                try:
                    with writing(path) as temp:
                        with temp.open('wb') as f:
                            if f.write(raw)!=len(raw):
                                raise OSError(errno.EIO,'Incomplete checkpoint write')
                            f.flush()
                            os.fsync(f.fileno())
                        if sha(temp)!=expected:
                            raise OSError(errno.EIO,'Checkpoint verification failed')
                    return
                except OSError as exc:
                    if attempt==3 or exc.errno not in (errno.EBADF,errno.EIO,errno.EACCES,errno.EBUSY):
                        raise
                    time.sleep(.12*(attempt+1))


def run_train(folder,config,stop_after=None):
    global torch, F, np, cv2, R, maps
    from network import ForkNet, cpu_device, export_model, load_model, PIXELS_PER_RADIUS, maps
    import torch, cv2, numpy as np
    from torch.nn import functional as F
    R=PIXELS_PER_RADIUS
    start=time.monotonic()
    checkpoint=folder/'last.pt'
    bestpath=folder/'best.safetensors'
    pack=Path(config['pack'])
    initial=Path(config['initial']) if config.get('initial') else None
    cfg_id=sha(folder/'config.json')
    if sha(pack/'pack.json')!=config['pack_id']:
        raise ValueError('Training data manifest changed. Resume requires the original training pack.')
    device=cpu_device()
    seed=config['seed']
    torch.manual_seed(seed)
    np.random.seed(seed)
    random.seed(seed)
    torch.use_deterministic_algorithms(True)
    model=ForkNet(config['base']).to(device,memory_format=torch.channels_last)
    total=config['epochs']*config['steps']
    if initial and not checkpoint.exists():
        if sha(initial)!=config['initial_id']:raise ValueError('Initial model file changed.')
        source,_=load_model(initial,device)
        model.load_state_dict(source.state_dict())
        del source
    opt=torch.optim.AdamW(model.parameters(),lr=config['lr'],weight_decay=.0002,foreach=False)
    history=[]
    step=0; best=-1.e9; best_epoch=0
    running=torch.zeros(5,device=device)
    elapsed=0.
    if checkpoint.exists():
        # Checkpoints contain only tensors and primitive containers. Importable
        # inference models have a separate, safetensors-only reader.
        state=torch.load(checkpoint,weights_only=True,map_location='cpu')
        if state['id']!=cfg_id:raise ValueError('Run configuration no longer matches the checkpoint.')
        model.load_state_dict(state['model'])
        opt.load_state_dict(state['optimizer'])
        history=state['history'];step=state['step']
        best=state['best'];best_epoch=state['best_epoch']
        running=state['running'].to(device)
        elapsed=state['elapsed']
        torch.set_rng_state(state['rng'])
        cpu_device(state['cpu_threads'])
        del state
    threads=torch.get_num_threads()
    prev_step=step
    last_save=last_ui=time.monotonic()
    loss_log=None
    def progress(state,**kwargs):
        runtime=time.monotonic()-start+elapsed
        status(folder,state,step=step,total=total,epochs=config['epochs'],steps=config['steps'],
               epoch=step//config['steps'],loss=loss_log,best_epoch=best_epoch,elapsed=round(runtime,1),
               initial_step=prev_step,device=f'CPU · {threads} threads · FP32',
               latest=history[-1] if history else None,**kwargs)

    def save():
        nonlocal last_save
        snapshot=dict(id=cfg_id,model=model.state_dict(),optimizer=opt.state_dict(),
             step=step,best=best,best_epoch=best_epoch,history=history,
             rng=torch.get_rng_state(),cpu_threads=threads,running=running,
             elapsed=time.monotonic()-start+elapsed)
        save_checkpoint(checkpoint,snapshot,torch.save)
        last_save=time.monotonic()
    progress('Loading data')
    if checkpoint.exists():
        save_json(folder/'history.json',history)
    spec=check_pack(pack)
    cache=Cache(pack,spec,device)
    pause=folder/'pause.request'
    progress('Training')
    while step<total:
        if pause.exists() or (stop_after is not None and step>=stop_after):
            save()
            pause.unlink(missing_ok=True)
            progress('Paused',checkpoint='last.pt')
            print('Paused at step',step,flush=True)
            return
        model.train()
        rate=lr_at(step,total,config['lr'])
        opt.param_groups[0]['lr']=rate
        with torch.no_grad():
            x,y=cache.batch(step,config)
        opt.zero_grad(set_to_none=True)
        pred=model(x)
        loss,parts=loss_values(pred,y)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(),2.,error_if_nonfinite=True)
        opt.step()
        step+=1
        running+=parts
        last=time.monotonic()
        if step==1 or last-last_ui>=1:
            loss_log=round(float(loss.detach()),6)
            progress('Training',learning_rate=rate)
            last_ui=last
        if step%config['steps']==0:
            epoch=step//config['steps']
            epoch_loss=(running/config['steps']).tolist()
            running.zero_()
            progress('Evaluating')
            metrics=validate(model,cache)
            record=dict(epoch=epoch,step=step,lr=rate,losses=epoch_loss,
                    cache_mib=cache.cache_mib,**metrics)
            history.append(record)
            md={'epoch':epoch,'step':step,'seed':config['seed'],'pack':config['pack_id'],
                'version':VERSION, 'training_run':folder.name, 'model_name':config['name'],'device':'cpu'}
            if metrics['score']>best:
                best=metrics['score'];best_epoch=epoch
                export_model(model,bestpath,md)
            save()
            save_json(folder/'history.json',history)
            print(f"Epoch {epoch}/{config['epochs']} · loss {epoch_loss[0]:.4f} · "
                  f"junction {metrics['junction_counts']} · center {metrics['center_counts']} · "
                  f"best epoch {best_epoch} · {time.monotonic()-start:.1f} s",flush=True)
            progress('Training')
        elif last-last_save>=config['checkpoint_seconds']:
            save()
    pause.unlink(missing_ok=True)
    export_model(model,folder/'final.safetensors',md if prev_step!=step else {
        'epoch':config['epochs'],'step':step,'pack':config['pack_id'],'version':VERSION})
    progress('Complete',checkpoint='last.pt',model='best.safetensors')


def create_config(pack,epochs=45,steps=70,batch=4,size=320,base=24,seed=867,
                  lr=.0018,initial=None,name='BranchAngle',checkpoint_seconds=300):
    pack=Path(pack).resolve()
    if not (1<=epochs<=500 and 1<=steps<=2000 and 1<=batch<=64 and
           128<=size<=640 and size%16==0 and base in (16,24,32) and
           0<lr<=.1 and 0<=seed<2**32 and checkpoint_seconds>0):
        raise ValueError('Invalid training parameters.')
    return dict(version=VERSION,name=name,created=timestamp(),pack=str(pack),pack_id=sha(pack/'pack.json'),
             initial=str(Path(initial).resolve()) if initial else '',initial_id=sha(initial) if initial else '',
             epochs=int(epochs),steps=int(steps),batch=int(batch),size=int(size),base=int(base),
             lr=float(lr),seed=int(seed),device='cpu',precision='float32',checkpoint_seconds=checkpoint_seconds)


def cpu_config(folder):
    cfg=read_json(folder/'config.json',{})
    if cfg.get('device')!='cpu':
        raise ValueError('Choose a CPU training run. To use GPU weights, start a new run from a .safetensors model.')
    return cfg


def init_run(folder,config):
    folder.mkdir(parents=True,exist_ok=False)
    save_json(folder/'config.json',config)
    status(folder,'Queued',step=0,total=config['steps']*config['epochs'])


def start(folder,stop_after=None):
    config=cpu_config(folder)
    with run_lock(folder):
        try:
            info=read_json(folder/'status.json',{})
            if info.get('state')=='Complete':
                print('Run is complete. Start a new run to continue training.')
                return
            status(folder,'Starting',step=info.get('step',0),total=info.get('total',0))
            def pause_signal(*args):
                (folder/'pause.request').touch()
            signal.signal(signal.SIGINT,pause_signal)
            run_train(folder,config,stop_after)
        except Exception as e:
            (folder/'error.txt').write_text(traceback.format_exc(),encoding='utf-8')
            status(folder,'Error',message=str(e))
            raise


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['start','pause','resume','status','worker'])
    p.add_argument('--run',type=Path)
    p.add_argument('--pack',type=Path,help='Training set created from reviewed batches')
    p.add_argument('--initial',type=Path)
    p.add_argument('--epochs',type=int,default=45)
    p.add_argument('--steps',type=int,default=70)
    p.add_argument('--batch',type=int,default=4)
    p.add_argument('--size',type=int,default=320)
    p.add_argument('--base',type=int,default=24)
    p.add_argument('--seed',type=int,default=867)
    p.add_argument('--lr',type=float,default=.0018)
    p.add_argument('--name',default='BranchAngle')
    p.add_argument('--stop-after',type=int)
    args=p.parse_args()
    if args.action!='start' and not args.run:p.error('Supply --run FOLDER.')
    folder=(args.run or RUNS/'training'/run_id()).resolve()
    if args.action=='start':
        if not args.pack:p.error('Supply --pack FOLDER for a new run.')
        config=create_config(args.pack,args.epochs,args.steps,args.batch,args.size,args.base,args.seed,
                             args.lr,args.initial,args.name)
        init_run(folder,config)
    elif not (folder/'config.json').exists():
        raise FileNotFoundError('Training folder not found.')
    elif args.action!='status':
        cpu_config(folder)
    if args.action=='pause':
        (folder/'pause.request').touch()
        print('Pause requested. Wait for Paused status before shutting down.')
    elif args.action=='status':print(read_json(folder/'status.json'))
    else:
        if args.action=='resume':
            (folder/'pause.request').unlink(missing_ok=True)
        print(folder,flush=True)
        start(folder,args.stop_after)


if __name__=='__main__':main()
