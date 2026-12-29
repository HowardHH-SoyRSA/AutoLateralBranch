"""A local, interruptible batch runner. Each scan commits independently."""
from __future__ import annotations
import argparse
import copy
import json
import os
import re
import signal
import sys
import time
import traceback
from pathlib import Path
from dataclasses import asdict
from common import (APP,HOME,RUNS,DEFAULT_MODEL,VERSION,read_json,save_json,status,timestamp,run_id,
                    run_lock,safe_name,sha)
from imaging import load_rgb,scale_from_file,Scale,EXTENSIONS,image_info
from engine import Detector, VISIBLE,CLEAR,ZERO,METHODS,review_rays
from export import workbook,counts
from surface import prepare,flag
from orientation import rotate,determine

BOOK='Branch angles.xlsx'
BATCH='batch.json'
FORMAT='branchangle-run-v1'
SKIP_DIR={'data','annotated','previews','outputs','results','processing','数据处理','数据统计','测量结果',
          'workspace','runtime','models','training','runs','study','.git','__pycache__','数据分析'}


def sample_hint(path):
    return Path(path).stem.strip()


def natural(s):
    return tuple((0,int(k)) if k.isdigit() else (1,k.casefold()) for k in re.split(r'(\d+)',str(s)))


def folder_files(folder,recursive=False):
    """Protect the common scanner layout from accidentally importing overlays."""
    folder=Path(folder).resolve()
    seen=set()
    def walk(d):
        if (d/BATCH).is_file() or (d/'app'/'batch.py').is_file():return
        # Published study folders also hold plots, QA images and annotated copies
        # beside a Measurements run. Keep the parent's original scans eligible.
        if d.name.casefold().startswith('branchangle ') and (d/'Measurements'/BATCH).is_file():return
        content=sorted(d.iterdir(),key=lambda p:natural(p.name))
        def folded(p):return re.sub(r'\s+','',p.stem.casefold().replace('#','_'))
        stems={folded(p) for p in content if p.suffix.lower() in EXTENSIONS}
        for path in content:
            if path.is_symlink():continue
            if path.is_dir():
                if recursive and path.name.lower() not in SKIP_DIR and not path.name.startswith('.'):
                    if re.fullmatch(r'\d{6,8}[\s_-]*(?:数据分析|数据统计|数据处理|测量结果)',path.name):continue
                    if path.name.casefold() in ('jpg','png','tif','tiff','jpeg','circle','psd') and stems:continue
                    if hasattr(path,'is_junction') and path.is_junction():continue
                    yield from walk(path)
                continue
            if not path.is_file() or path.suffix.lower() not in EXTENSIONS or path.name.startswith('.'):continue
            s=path.stem.casefold().replace('#','_')
            if s.endswith((' annotated','_annotated',' circle','_preview')):continue
            if re.search(r'-[12]$',s) and re.sub(r'-[12]$','',folded(path)) in stems:continue
            if path not in seen:
                seen.add(path)
                yield path
    return list(walk(folder))


def expand_inputs(paths,recursive=False):
    found=[]
    for p in paths:
        p=Path(p)
        items=folder_files(p,recursive) if p.is_dir() else [p.resolve()]
        for f in items:
            if f.suffix.lower() in EXTENSIONS and f not in found:found.append(f)
    return found


def queue_issues(specs,cache=None):
    """Advisory only. A small original and an intentional replicate can be valid."""
    from collections import defaultdict
    if cache is None:cache={}
    issues={}
    areas=defaultdict(list)
    sizes=defaultdict(list)
    for i,s in enumerate(specs):
        p=Path(s['path'])
        key=(str(p),s['bytes'],s['modified'])
        try:
            if ('shape',key) not in cache:
                w,h,dpi,_=image_info(p)
                cache['shape',key]=(w*h,max(dpi))
            area,res=cache['shape',key]
            areas[p.parent].append((i,area,res))
            sizes[s['bytes']].append((i,key))
        except (ValueError,OSError,SyntaxError,TypeError,OverflowError):continue
    for group in areas.values():
        _,large,dpi=max(group,key=lambda q:q[1])
        for i,area,res in group:
            if large>8_000_000 and area<min(4_000_000,large*.19) and 0<res<dpi*.76:
                issues[i]='Possible chart. Much smaller and lower resolution than a neighboring scan.'
    for group in sizes.values():
        if len(group)<2:continue
        # Most uncompressed TIFFs have equal lengths. Compare small samples
        # first to limit full hashing to files that may really be identical.
        candidates=defaultdict(list)
        for i,key in group:
            try:
                if ('quick',key) not in cache:
                    with Path(key[0]).open('rb') as f:
                        buf=[]
                        for offset in (0,max(0,key[1]//2-2048),max(0,key[1]-4096)):
                            f.seek(offset);buf.append(f.read(4096))
                    cache['quick',key]=hash(b''.join(buf))
                candidates[cache['quick',key]].append((i,key))
            except OSError:continue
        for common in candidates.values():
            if len(common)<2:continue
            known={}
            for i,key in common:
                try:
                    if ('sha',key) not in cache:cache['sha',key]=sha(key[0])
                    digest=cache['sha',key]
                    if digest in known:issues[i]='Identical file contents to '+known[digest]
                    else:known[digest]=key[0]
                except OSError:continue
    return issues


def image_spec(path,override=0.,rotation=0,sample=None,scale_note=''):
    path=Path(path).resolve()
    if rotation not in (0,90,180,270):raise ValueError('Rotation must be 0, 90, 180 or 270 degrees.')
    if path.suffix.lower() not in EXTENSIONS or not path.is_file():
        raise ValueError('Image is missing or unsupported. '+path.name)
    fi=path.stat()
    return dict(path=str(path),name=path.name,sample=sample or sample_hint(path),rotation=int(rotation),
                px_mm=float(override),scale_note=scale_note,bytes=fi.st_size,modified=fi.st_mtime_ns)


def init_batch(specs,output,model=DEFAULT_MODEL,method=VISIBLE,folder_name=None,filter_dust=False,auto_orient=False):
    if not specs:raise ValueError('Choose one or more image files.')
    if method not in METHODS:raise ValueError('Unknown measurement method.')
    model=Path(model).resolve()
    if not model.is_file() or model.suffix.lower()!='.safetensors':
        raise ValueError('Choose a local BranchAngle model with the .safetensors extension.')
    paths=[Path(s['path']).resolve() for s in specs]
    if len(set(paths))!=len(paths):raise ValueError('Choose each image only once.')
    name=run_id()
    cfg=dict(format=FORMAT,version=VERSION,device='cpu',id=name,created=timestamp(),diameter_mm=10.,method=method,
             filter_dust=bool(filter_dust),auto_orient=bool(auto_orient),
             model={'name':model.stem,'path':str(model),'sha256':sha(model)},
             images=[dict(s,key=f'{j:04d}') for j,s in enumerate(specs,1)])
    folder=Path(output).resolve()/(safe_name(folder_name) if folder_name else 'BranchAngle '+name)
    folder.mkdir(parents=True,exist_ok=False)
    for d in ('data','annotated','previews','history'):(folder/d).mkdir()
    save_json(folder/BATCH,cfg)
    status(folder,'Queued',done=0,total=len(specs))
    return folder


def load_config(folder):
    cfg=read_json(Path(folder)/BATCH)
    if not cfg or cfg.get('format')!=FORMAT or not cfg.get('images') or cfg.get('method') not in METHODS:
        raise ValueError('Choose a BranchAngle results folder containing batch.json.')
    if any(s['key']!=f'{k:04d}' for k,s in enumerate(cfg['images'],1)):
        raise ValueError('The image index is not valid.')
    return cfg


def document(folder,spec):
    return read_json(Path(folder)/'data'/(spec['key']+'.json'))


def get_docs(folder,config):
    result={}
    for spec in config['images']:
        obj=document(folder,spec)
        if obj:result[spec['key']]=obj
    return result


def summary(docs):
    out={'errors':0,'angles':0,'usable':0,'check':0,'extended':0,'excluded':0}
    for d in docs.values():
        out['errors']+=int(d.get('state')=='Error')
        for k,v in counts(d).items():out[k]+=v
    return out


def oriented(spec,doc=None):
    """Restore exactly the already-chosen orientation during review and retraining."""
    return rotate(load_rgb(spec['path']),(doc or {}).get('rotation',spec['rotation']))


def save_outputs(folder,spec,doc,rgb):
    from overlay import render,png,thumbnail
    key=spec['key']
    rev=doc.get('revised',0)
    suff=f' v{rev+1}' if rev else ''
    name=key+' '+safe_name(Path(spec['name']).stem)[:56].rstrip('. ')+suff
    nm='annotated/'+name+'.png'
    preview='previews/'+key+suff+'.jpg'
    a,stats=render(rgb,doc['items'],5.*doc['scale']['px_mm'],verify=True)
    png(folder/nm,a,25.4*doc['scale']['px_mm'])
    thumbnail(folder/preview,a,2200)
    doc.update(file=nm,preview=preview,overlay=stats)
    if stats['unplaced']:
        for item in doc['items']:
            if item['id'] in stats['unplaced']:
                item['reasons'].append('Label needs space')
                if item['state']=='Automatic':item['state']='Check'
        doc['message']='Some IDs could not be placed without obscuring pixels. See the data table.'


def analyze(folder,spec,net,method,progress,filter_dust=False,auto_orient=False):
    start=time.monotonic()
    path=Path(spec['path'])
    fi=path.stat()
    if fi.st_size!=spec['bytes'] or fi.st_mtime_ns!=spec['modified']:
        raise ValueError('Source changed since selection. Add it to a new run.')
    progress('Reading image')
    scale=scale_from_file(path,spec['px_mm'])
    if spec.get('scale_note') and spec['px_mm']:scale=Scale(scale.px_mm,'Measured ruler',spec['scale_note'])
    digest=sha(path)
    rgb=oriented(spec)
    view,treatment=prepare(rgb,scale.radius,filter_dust)
    decision=None
    turn=spec['rotation']
    if auto_orient and not turn:
        progress('Checking orientation')
        decision=determine(net,view,scale)
        turn=decision['rotation']
        if turn:
            del view
            rgb=rotate(rgb,turn)
            view,treatment=prepare(rgb,scale.radius,filter_dust)
    progress('Fitting circles')
    items,profile=net.analyze(view,scale,method)
    del view
    profile.update(treatment)
    flag(items,treatment)
    message='' if items else 'No junctions found. Check orientation and scale, or add a junction in Review.'
    if decision:
        profile['orientation']=decision
        if decision['uncertain']:
            message='Orientation unclear. Check that stems point up and set a manual rotation if needed.'
            for q in items:
                q['reasons'].append('Orientation unclear')
                if q['state']=='Automatic':q['state']='Check'
    info=dict(key=spec['key'],state='Complete',version=VERSION,created=timestamp(),source_sha256=digest,
              size=list(rgb.shape[:2][::-1]),scale=asdict(scale),profile=profile,model_id=net.digest,
              execution=net.execution,model_info=net.metadata,items=items,automatic=copy.deepcopy(items),revised=0,
              rotation=turn,message=message)
    progress('Writing overlay')
    save_outputs(folder,spec,info,rgb)
    info['seconds']=round(time.monotonic()-start,3)
    fi=path.stat()
    if fi.st_size!=spec['bytes'] or fi.st_mtime_ns!=spec['modified']:
        raise ValueError('Source was edited while processing. Start a new run with that file.')
    return info


def spreadsheet(folder,cfg,docs):
    try:workbook(folder/BOOK,cfg,docs)
    except PermissionError as e:
        raise PermissionError('Close Branch angles.xlsx in Excel, then choose Rebuild Excel. Your measurements are saved.') from e


def run(folder,retry_errors=False):
    folder=Path(folder).resolve()
    cfg=load_config(folder)
    total=len(cfg['images'])
    docs=get_docs(folder,cfg)
    pause=folder/'pause.request'
    net=None
    start=time.monotonic()
    old=read_json(folder/'status.json',{})
    def progress(state,spec=None,**values):
        info=dict(done=len(docs),total=total,counts=summary(docs),
                  seconds=round(time.monotonic()-start+old.get('seconds',0.),2),
                  current=spec['name'] if spec else '',key=spec['key'] if spec else '',**values)
        status(folder,state,**info)
    with run_lock(folder):
        try:
            progress('Starting')
            for spec in cfg['images']:
                key=spec['key']
                if pause.exists():break
                doc=docs.get(key)
                if doc and doc['state']=='Complete' and (folder/doc['file']).is_file():continue
                if doc and doc['state']=='Complete':
                    raise ValueError('An annotated image is missing. Restore the file or start a new run.')
                if doc and doc['state']=='Error' and not retry_errors:continue
                if net is None:
                    progress('Loading model',spec)
                    net=Detector(cfg['model']['path'])
                    if net.digest!=cfg['model']['sha256']:raise ValueError('Model changed. Use the original local model or start a new run.')
                try:
                    info=analyze(folder,spec,net,cfg['method'],lambda s:progress(s,spec),
                                 cfg.get('filter_dust',False),cfg.get('auto_orient',False))
                except Exception as e:
                    code=type(e).__name__
                    if code in ('OutOfMemoryError','MemoryError'):
                        raise RuntimeError('Insufficient RAM. Close other applications and resume the batch.') from e
                    if isinstance(e,OSError) and e.errno==28:raise
                    info=dict(key=key,state='Error',items=[],message=str(e) or code,created=timestamp())
                    (folder/'history'/(key+' error.txt')).write_text(traceback.format_exc(),encoding='utf-8')
                save_json(folder/'data'/(key+'.json'),info)
                docs[key]=info
                if info['state']=='Complete':save_json(folder/'history'/(key+' original.json'),info)
                print(f"{key}  {info['state']}  {len(info['items'])}  {spec['name']}",flush=True)
                progress('Saved',spec)
            del net
            paused=pause.exists() and len(docs)<total
            pause.unlink(missing_ok=True)
            progress('Writing Excel')
            spreadsheet(folder,cfg,docs)
            progress('Paused' if paused else 'Complete',workbook=BOOK)
        except Exception as e:
            (folder/'error.txt').write_text(traceback.format_exc(),encoding='utf-8')
            progress('Error',message=str(e) or type(e).__name__)
            raise


def rebuild(folder):
    folder=Path(folder)
    with run_lock(folder):
        cfg=load_config(folder)
        docs=get_docs(folder,cfg)
        spreadsheet(folder,cfg,docs)
        prev=read_json(folder/'status.json',{})
        status(folder,'Complete' if len(docs)==len(cfg['images']) else 'Paused',workbook=BOOK,
               done=len(docs),total=len(cfg['images']),counts=summary(docs),seconds=prev.get('seconds',0.))


def main():
    pa=argparse.ArgumentParser(description=__doc__)
    pa.add_argument('action',choices=['analyze','resume','pause','status','rebuild','worker'])
    pa.add_argument('files',nargs='*')
    pa.add_argument('--run',type=Path)
    pa.add_argument('--output',type=Path,default=RUNS/'measurements')
    pa.add_argument('--model',type=Path,default=DEFAULT_MODEL)
    pa.add_argument('--rotation',type=int,default=0,choices=(0,90,180,270))
    pa.add_argument('--auto-orient',action='store_true',help='Check four possible rotations unless a nonzero manual rotation is set.')
    pa.add_argument('--px-mm',type=float,default=0.)
    pa.add_argument('--method',choices=('visible','clear','contact'),default='visible')
    pa.add_argument('--recursive',action='store_true')
    pa.add_argument('--skip-duplicates',action='store_true',help='Keep the first copy of each byte-identical image.')
    pa.add_argument('--filter-dust',action='store_true',help='Also suppress small gray spots and thin gray scratches.')
    pa.add_argument('--retry-errors',action='store_true')
    args=pa.parse_args()
    if args.action=='analyze':
        paths=expand_inputs(args.files,args.recursive)
        specs=[image_spec(p,args.px_mm,args.rotation) for p in paths]
        issues=queue_issues(specs)
        for i,reason in sorted(issues.items()):print('Import note',specs[i]['path'],reason,file=sys.stderr)
        if args.skip_duplicates:
            specs=[s for i,s in enumerate(specs) if not issues.get(i,'').startswith('Identical file')]
        folder=init_batch(specs,args.output,args.model,dict(visible=VISIBLE,clear=CLEAR,contact=ZERO)[args.method],
                          filter_dust=args.filter_dust,auto_orient=args.auto_orient)
    elif not args.run:pa.error('Supply --run FOLDER.')
    else:
        folder=args.run.resolve()
        load_config(folder)
    print(folder,flush=True)
    def pause(*a):(folder/'pause.request').touch()
    if args.action=='pause':pause()
    elif args.action=='status':print(json.dumps(read_json(folder/'status.json'),ensure_ascii=False,indent=2))
    elif args.action=='rebuild':rebuild(folder)
    else:
        if args.action=='resume':(folder/'pause.request').unlink(missing_ok=True)
        signal.signal(signal.SIGINT,pause)
        run(folder,args.retry_errors)
if __name__=='__main__':main()
