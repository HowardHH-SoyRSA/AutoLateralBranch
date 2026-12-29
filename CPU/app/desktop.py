"""Nonblocking services and local desktop integration."""
from __future__ import annotations
import sys,os,traceback,time
from pathlib import Path
from functools import partial
from PySide6.QtCore import QObject,Signal,QThreadPool,QRunnable,QTimer,QProcess,QProcessEnvironment,QUrl,Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication
from common import HOME,APP,RUNS,read_json,save_json,DEFAULT_MODEL

def launch_path(path):
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).resolve())))


class Tasks(QObject):
    result=Signal(int,object,object)
    def __init__(self,parent=None):
        super().__init__(parent)
        self.pool=QThreadPool(self);self.pool.setMaxThreadCount(2)
        self.entries={};self.serial=0
        self.result.connect(self.finish)

    def start(self,fn,done,error):
        self.serial+=1;k=self.serial
        self.entries[k]=(done,error)
        class Worker(QRunnable):
            def run(sub):
                try:
                    v=fn()
                except BaseException as e:
                    self.result.emit(k,None,(str(e) or type(e).__name__,traceback.format_exc()))
                else:self.result.emit(k,v,None)
        self.pool.start(Worker())
        return k

    @Slot(int,object,object)
    def finish(self,k,v,exc):
        done,error=self.entries.pop(k)
        if exc:
            log('background',exc[1])
            error(exc[0])
        else:done(v)


def log(tag,message):
    try:
        RUNS.mkdir(exist_ok=True)
        with (RUNS/'desktop.log').open('a',encoding='utf-8') as f:
            f.write(time.strftime('%Y-%m-%d %H:%M:%S')+'  '+tag+'\n'+str(message)+'\n')
    except OSError:pass


class Jobs(QObject):
    changed=Signal(str,object)
    finished=Signal(str,object,object)
    def __init__(self,parent):
        super().__init__(parent)
        self.proc=None;self.folder=None;self.kind='';self.pause_pending=False
        self.timer=QTimer(self);self.timer.setInterval(350);self.timer.timeout.connect(self.tick)
        self.latest={}

    def busy(self):return self.proc is not None

    def start(self,kind,folder,mode='worker',retry=False):
        folder=Path(folder).resolve()
        if self.busy():raise RuntimeError('Pause or finish the current job first.')
        if kind not in ('train','batch'):raise ValueError('Unknown worker.')
        self.kind=kind;self.folder=folder
        script=APP/(kind+'.py')
        exe=HOME/'runtime'/'pythonw.exe'
        if not exe.exists():exe=Path(sys.executable)
        (folder/'pause.request').unlink(missing_ok=True)
        args=['-s','-B','-X','utf8',str(script),mode,'--run',str(folder)]
        if retry:args.append('--retry-errors')
        p=QProcess(self)
        p.setProcessChannelMode(QProcess.MergedChannels)
        from PySide6.QtCore import QIODevice
        p.setStandardOutputFile(str(folder/'worker.log'),QIODevice.Append)
        env=QProcessEnvironment.systemEnvironment()
        for key in ['PYTHONHOME','PYTHONPATH','QT_PLUGIN_PATH','QT_QPA_PLATFORM_PLUGIN_PATH']:env.remove(key)
        env.insert('PYTHONUTF8','1');env.insert('PYTHONIOENCODING','utf-8');env.insert('PYTHONNOUSERSITE','1')
        p.setProcessEnvironment(env)
        p.setWorkingDirectory(str(HOME))
        p.finished.connect(self._ended)
        p.errorOccurred.connect(self._error)
        self.latest={'state':'Starting','pid':0}
        self.pause_pending=False
        self.proc=p;self.timer.start()
        self.changed.emit(kind,self.latest)
        p.start(str(exe),args)

    def tick(self):
        if not self.busy():return
        try:data=read_json(self.folder/'status.json',{})
        except (OSError,ValueError):return
        if data and data!=self.latest:
            self.latest=data
            self.changed.emit(self.kind,data)

    def pause(self):
        if self.proc is not None:
            (self.folder/'pause.request').touch()
            self.pause_pending=True
            self.changed.emit(self.kind,self.latest)

    def _error(self,code):
        if self.proc and code==QProcess.FailedToStart:self._ended(-1,None)

    def _ended(self,code,state):
        if not self.proc:return
        p=self.proc;self.timer.stop();self.tick()
        d=self.latest.copy()
        if code!=0 or d.get('state') not in ('Error','Complete','Paused'):
            msg=d.get('message','') or ('Worker stopped. Check '+str(self.folder/'worker.log')+' and resume from the last save.')
            d.update(state='Error',message=msg)
        self.latest=d
        self.proc=None;self.pause_pending=False
        p.deleteLater()
        self.finished.emit(self.kind,self.folder,d)
