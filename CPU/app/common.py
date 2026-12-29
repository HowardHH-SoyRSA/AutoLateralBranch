"""Filesystem helpers shared by the UI and disposable worker processes."""
from __future__ import annotations
import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import time
import uuid
from pathlib import Path

APP=Path(__file__).resolve().parent
HOME=APP.parent
VERSION='1.1.0'
TITLE='BranchAngle CPU'
MODELS=HOME/'models'
DEFAULT_MODEL=MODELS/'Arabidopsis.safetensors'
RUNS=HOME/'runs'


def timestamp():
    return dt.datetime.now().astimezone().isoformat(timespec='seconds')


def run_id():
    return dt.datetime.now().strftime('%Y%m%d_%H%M%S_')+uuid.uuid4().hex[:6]


def sha(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def read_json(path,default=None):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        return default


def replace(src,dst):
    for attempt in range(8):
        try:
            os.replace(src,dst)
            return
        except PermissionError:
            if attempt==7: raise
            time.sleep(.05*(attempt+1))


@contextlib.contextmanager
def writing(path):
    """Files in progress are never mistaken for complete results."""
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name('.'+uuid.uuid4().hex[:10]+'.partial'+path.suffix)
    try:
        yield temp
        replace(temp,path)
    finally:
        temp.unlink(missing_ok=True)


def save_json(path,data):
    with writing(path) as temp:
        temp.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')


def status(folder,state,**info):
    save_json(Path(folder)/'status.json',dict(state=state,pid=os.getpid(),updated=timestamp(),**info))


def safe_name(name):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_',name).strip('. ')[:90] or 'image'


@contextlib.contextmanager
def run_lock(folder):
    """Windows auto-releases the byte lock if a worker crashes."""
    import msvcrt
    folder=Path(folder)
    folder.mkdir(parents=True,exist_ok=True)
    with (folder/'worker.lock').open('a+b') as f:
        if f.tell()==0:
            f.write(b'0')
            f.flush()
        f.seek(0)
        try:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        except OSError as exc:raise RuntimeError('Another worker is using this run.') from exc
        try:yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
