"""Multitask junction and opening localization network. No remote model loading."""
import os
os.environ.setdefault('CUBLAS_WORKSPACE_CONFIG',':4096:8')
from pathlib import Path
import numpy as np
import torch
from torch import nn
from torch.nn import functional as F
from safetensors import safe_open
from safetensors.torch import load_file, save_file
from common import writing
from features import FEATURES, PIXELS_PER_RADIUS

FORMAT='BranchAngle-UNet-1'
ORDER='junction,circle,tissue,dx,dy,log_span'


def cuda_device():
    if not torch.cuda.is_available():
        raise RuntimeError('CUDA is unavailable. An NVIDIA GPU with a compatible Windows driver is required.')
    dev=torch.device('cuda:0')
    torch.set_num_threads(3)
    torch.backends.cudnn.benchmark=False
    torch.backends.cudnn.deterministic=True
    torch.backends.cuda.matmul.allow_tf32=False
    return dev


def block(n,k):
    return nn.Sequential(
        nn.Conv2d(n,k,3,1,1,bias=False),nn.BatchNorm2d(k),nn.SiLU(inplace=True),
        nn.Conv2d(k,k,3,1,1,bias=False),nn.BatchNorm2d(k),nn.SiLU(inplace=True))


class ForkNet(nn.Module):
    def __init__(self,base=24):
        super().__init__()
        self.base=base
        widths=[base*k for k in (1,2,4,6,8)]
        self.enc=nn.ModuleList(block(n,k) for n,k in zip([3]+widths[:-1],widths))
        self.bridge=nn.Sequential(nn.Conv2d(widths[-1],widths[-1],3,1,2,dilation=2,bias=False),
                                  nn.BatchNorm2d(widths[-1]),nn.SiLU())
        self.dec=nn.ModuleList(block(widths[i]+widths[i+1],widths[i]) for i in reversed(range(4)))
        self.output=nn.Conv2d(base,6,1)
        self.output.bias.data[:3]=torch.tensor([-2.7,-2.7,-1.4])

    def forward(self,x):
        xs=[]
        for j,stage in enumerate(self.enc):
            if j:x=F.max_pool2d(x,2)
            x=stage(x)
            if j!=4:xs.append(x)
        x=x+self.bridge(x)
        for skip,stage in zip(reversed(xs),self.dec):
            x=stage(torch.cat([F.interpolate(x,scale_factor=2.,mode='nearest'),skip],1))
        return self.output(x)


def export_model(model,path,info):
    md={'format':FORMAT,'width':str(model.base),'features':FEATURES,'order':ORDER,
        'pixels_per_radius':str(PIXELS_PER_RADIUS),**{k:str(v) for k,v in info.items()}}
    tensors={name:v.detach().cpu().contiguous() for name,v in model.state_dict().items()}
    with writing(path) as temp:
        save_file(tensors,str(temp),metadata=md)


def load_model(path,device):
    path=Path(path)
    if path.suffix.lower()!='.safetensors' or path.stat().st_size>180*1024*1024:
        raise ValueError('Choose a BranchAngle .safetensors model under 180 MB.')
    with safe_open(str(path),framework='pt',device='cpu') as f:
        md=f.metadata() or {}
    if (md.get('format')!=FORMAT or md.get('order')!=ORDER or md.get('features')!=FEATURES
            or md.get('pixels_per_radius')!=str(PIXELS_PER_RADIUS) or md.get('width') not in ('16','24','32')):
        raise ValueError('Model layout is incompatible with this version of BranchAngle.')
    model=ForkNet(int(md['width']))
    model.load_state_dict(load_file(str(path),device='cpu'),strict=True)
    if not all(torch.isfinite(t).all() for t in model.parameters()):
        raise ValueError('Model contains nonfinite weights.')
    return model.to(device,memory_format=torch.channels_last).eval(),md


@torch.inference_mode()
def maps(model,features,device,views=1,tile_size=1024):
    """Overlapping halo protects receptive fields at tile boundaries."""
    h,w=features.shape[:2]
    if h*w>40_000_000:
        raise ValueError('Scale produces too large a field. Check pixels per mm or crop the image.')
    x=torch.as_tensor(np.ascontiguousarray(features),device=device).permute(2,0,1).float()
    x=(x-x.new_tensor([0.,96.,0.])[:,None,None])/160.
    halo=128
    def pad(n):return (-n)%16
    x=F.pad(x,(halo,halo+pad(w),halo,halo+pad(h)))
    out=np.zeros((h,w,6),np.float32)
    for by in range(0,h,tile_size):
        for bx in range(0,w,tile_size):
            t=x[:,by:by+tile_size+2*halo,bx:bx+tile_size+2*halo]
            o=None
            for k in range(views):
                a=t if k%2==0 else torch.flip(t,[2])
                if k//2:a=a*.83
                a=a[None].contiguous(memory_format=torch.channels_last)
                m=model(a).float()[0]
                if k%2:
                    m=m.flip(2)
                    m[3].neg_()
                m[:3]=m[:3].sigmoid()
                o=m if o is None else o+m
            hh,ww=min(h-by,tile_size),min(w-bx,tile_size)
            out[by:by+hh,bx:bx+ww]=(o[:,halo:halo+hh,halo:halo+ww]/views).permute(1,2,0).cpu().numpy()
    if not np.isfinite(out).all():raise ValueError('Inference produced nonfinite values.')
    return out
