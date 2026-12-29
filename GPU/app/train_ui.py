"""Local model training and checkpoint management."""
from __future__ import annotations
from pathlib import Path
import numpy as np
import math
from PySide6.QtCore import Qt,QPointF,QRectF,QTimer
from PySide6.QtGui import QPainter,QPen,QColor,QPainterPath
from PySide6.QtWidgets import (QWidget,QStackedWidget,QSpinBox,QDoubleSpinBox,QLineEdit,QFormLayout,
    QProgressBar,QFileDialog,QDialog,QGridLayout,QMessageBox,QSizePolicy)
from common import HOME,DEFAULT_MODEL,RUNS,run_id,sha,read_json
from train import create_config,init_run,gpu_config
from desktop import launch_path
from theme import C,button,label,row,panel,box,combo,rule,warning,role
from measure_ui import MODEL_FILTER
from canvas import pen
from packs import build


def duration(t):
    m,s=divmod(round(t),60)
    return f'{m//60} h {m%60} min' if m>=60 else (f'{m} min {s} s' if m else f'{s} s')


class LossCurve(QWidget):
    def __init__(self):
        super().__init__()
        self.rows=[];self.best=0
        self.setMinimumHeight(100);self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
        self.setAccessibleName('Mean training loss by epoch')

    def paintEvent(self,e):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
        w,h=self.width(),self.height()
        if not self.rows:
            p.setPen(QColor(C['detail']));p.drawText(self.rect(),Qt.AlignCenter,'The curve appears after epoch 1.');p.end();return
        loss=np.array([v['losses'][0] for v in self.rows])
        top=max(loss.max()*1.12,.001);base=h-24
        def y(v):return base-(base-10)*v/top
        for j in range(4):
            t=top*j/3
            p.setPen(pen(C['line']));p.drawLine(QPointF(58,y(t)),QPointF(w-9,y(t)))
            p.setPen(QColor(C['detail']))
            p.drawText(QRectF(0,y(t)-11,50,22),Qt.AlignRight|Qt.AlignVCenter,f'{t:.3f}')
        xp=np.linspace(58,w-9,max(len(loss),2))[:len(loss)]
        path=QPainterPath(QPointF(xp[0],y(loss[0])))
        for i,z in enumerate(loss):path.lineTo(QPointF(xp[i],y(z)))
        p.setPen(pen(C['action'],2.2));p.drawPath(path)
        if 0<self.best<=len(loss):
            j=self.best-1;p.setPen(pen(C['signal'],2.))
            p.setBrush(QColor(C['surface']));p.drawEllipse(QPointF(xp[j],y(loss[j])),4.,4.)
        p.setPen(QColor(C['detail']));p.drawText(QRectF(56,h-19,80,18),Qt.AlignLeft,'Epoch 1')
        if len(loss)>1:p.drawText(QRectF(w-110,h-19,104,18),Qt.AlignRight,f'Epoch {len(loss)}')
        p.end()


class PackDialog(QDialog):
    def __init__(self,parent):
        super().__init__(parent)
        self.setWindowTitle('New training set');self.resize(565,330)
        l=box(True,self,21,13)
        l.addWidget(label('Learn from reviewed results','section'))
        l.addWidget(label('Use separate acquisition dates for training and model selection. Verify the labels and resolve every Check row in both batches first.','sub',True))
        self.fit=QLineEdit();self.dev=QLineEdit()
        for title,field in [('Training batch',self.fit),('Development batch',self.dev)]:
            field.setReadOnly(True);field.setAccessibleName(title);field.setPlaceholderText('Results folder')
            l.addWidget(label(title,'navhead'))
            l.addLayout(row(field,button('Choose…',lambda target=field:self.choose(target),'','folder')))
        l.addWidget(label('Unflagged, accepted and adjusted measurements become training labels. Excluded branches are treated as background.','note',True))
        l.addLayout(row(None,button('Cancel',self.reject),button('Create set',self.confirm,'primary')))

    def choose(self,field):
        p=QFileDialog.getExistingDirectory(self,'Choose reviewed batch',str(RUNS/'measurements'))
        if p:field.setText(p)

    def confirm(self):
        if not self.fit.text() or not self.dev.text() or self.fit.text()==self.dev.text():
            warning(self,'Choose two distinct reviewed result folders.');return
        self.accept()


def spin(name,start,lo,hi):
    w=QSpinBox();w.setRange(lo,hi);w.setValue(start);w.setAccessibleName(name)
    w.setMinimumWidth(80)
    return w


class Advanced(QDialog):
    def __init__(self,parent,params):
        super().__init__(parent)
        self.setWindowTitle('Training settings')
        l=box(True,self,20,12)
        l.addWidget(label('Training settings','section'))
        self.steps=spin('Steps per epoch',params['steps'],1,2000)
        self.batch=spin('Batch size',params['batch'],1,64)
        self.seed=spin('Seed',params['seed'],0,2147483647)
        self.size=combo('Crop size');self.size.addItems(['192','256','320','384','448','512'])
        self.size.setCurrentText(str(params['size']))
        self.base=combo('Network width');self.base.addItems(['16','24','32']);self.base.setCurrentText(str(params['base']))
        self.lr=QDoubleSpinBox();self.lr.setDecimals(6);self.lr.setRange(.000001,.1);self.lr.setSingleStep(.0001);self.lr.setValue(params['lr'])
        form=QFormLayout()
        for title,ctrl in [('Steps per epoch',self.steps),('Batch size',self.batch),('Crop size (px)',self.size),('Network width',self.base),
                           ('Peak learning rate',self.lr),('Random seed',self.seed)]:
            form.addRow(title,ctrl)
        l.addLayout(form)
        info=label('Reduce the batch or crop size if the GPU runs low on memory. A starting model sets the network width.','note',True);info.setMinimumWidth(335)
        l.addWidget(info)
        l.addLayout(row(None,button('Cancel',self.reject),button('Use settings',self.accept,'primary')))

    def values(self):
        return dict(steps=self.steps.value(),batch=self.batch.value(),size=int(self.size.currentText()),
                base=int(self.base.currentText()),lr=self.lr.value(),seed=self.seed.value())


class TrainPage(QWidget):
    def __init__(self,host):
        super().__init__()
        self.host=host
        self.folder=None;self.params=dict(steps=70,batch=14,size=320,base=24,lr=.0018,seed=867)
        self.config={};self.d={};self.creating=False
        self.pack=None;self.initial=None
        self.root=box(True,self,(29,23,29,21),14)
        self.open_btn=button('Open training run…',self.browse,'','folder')
        self.new_btn=button('New run',self.new,'','add')
        self.root.addLayout(row(label('Train a model','title'),None,self.open_btn,self.new_btn))
        self.stack=QStackedWidget();self.root.addWidget(self.stack,1)
        self.setup=QWidget();s=box(True,self.setup,0,13);self.stack.addWidget(self.setup)
        card,l=panel('bar',17,11)
        self.pack_title=label('Training set','section')
        self.pack_detail=label('','sub',True)
        self.new_pack=button('From reviews…',self.make_pack,'','add')
        l.addLayout(row(self.pack_title,None,button('Choose set…',self.browse_pack,'','folder'),self.new_pack))
        l.addWidget(self.pack_detail)
        self.pack_location=label('','note',True);self.pack_location.setMaximumHeight(38)
        l.addWidget(self.pack_location)
        s.addWidget(card)
        fields,l=panel('panel',18,11)
        l.addWidget(label('Run settings','section'))
        self.name=QLineEdit('Arabidopsis');self.name.setMaxLength(76);self.name.setAccessibleName('Model name')
        self.epochs=spin('Epochs',45,1,500)
        self.init=combo('Starting model',140)
        self.init.addItem('Train from scratch','')
        self.init.addItem('Fine-tune Arabidopsis',str(DEFAULT_MODEL))
        grid=QGridLayout();grid.setVerticalSpacing(6);grid.setHorizontalSpacing(12)
        grid.addWidget(label('Model name','navhead'),0,0);grid.addWidget(label('Epochs','navhead'),0,2)
        grid.addWidget(self.name,1,0,1,2);grid.addWidget(self.epochs,1,2)
        grid.addWidget(label('Starting point','navhead'),2,0)
        grid.addWidget(self.init,3,0,1,2)
        grid.addWidget(button('Load model…',self.browse_model,'','folder'),3,2)
        grid.setColumnStretch(0,1);l.addLayout(grid)
        self.desc=label('','note',True)
        l.addLayout(row(self.desc,None,button('Advanced…',self.advanced,'subtle',mini=True)))
        self.details();s.addWidget(fields)
        self.explain=label('Training runs on your NVIDIA GPU. Pause saves the optimizer and exact step, then releases the GPU. Resume from the same run after closing the app.','sub',True)
        s.addWidget(self.explain);s.addStretch()
        self.start_btn=button('Start training',self.start,'primary','train')
        s.addLayout(row(label('Models and checkpoints stay in this installation’s runs folder.','note',True),None,self.start_btn))
        self.monitor=QWidget();m=box(True,self.monitor,0,13);self.stack.addWidget(self.monitor)
        progress,p=panel('bar',17,11)
        self.run_name=label('','section')
        self.phase=label('','tag')
        self.bar=QProgressBar();self.bar.setTextVisible(False)
        self.epoch=label('','sub');self.eta=label('','note')
        p.addLayout(row(self.run_name,None,self.phase));p.addWidget(self.bar);p.addLayout(row(self.epoch,None,self.eta))
        m.addWidget(progress)
        plot,q=panel('panel',15,10)
        self.loss=label('','tag')
        self.graph=LossCurve()
        self.best=label('','sub',True)
        self.device=label('','note',True)
        q.addLayout(row(label('Training loss','section'),None,self.loss));q.addWidget(self.graph,1)
        q.addWidget(self.best);q.addWidget(self.device);m.addWidget(plot,1)
        self.desc2=label('','note',True);m.addWidget(self.desc2)
        self.open_location=button('Run folder',lambda:launch_path(self.folder),'','folder')
        self.apply=button('Use best model',self.apply_model,'','accept')
        self.control=button('Pause training',self.control_job,'primary')
        m.addLayout(row(self.open_location,None,self.apply,self.control))
        self.pack_detail.setText('Choose a local training set or create one from two reviewed batches. Measurement works with the supplied models.')
        self.new()

    def details(self):
        d=self.params
        self.desc.setText(f"Batch {d['batch']}    ·    {d['size']} px crops    ·    {d['steps']} steps per epoch    ·    Seed {d['seed']}")

    def use_pack(self,path):
        try:
            a=read_json(Path(path)/'pack.json')
            if not a or a.get('format')!='branchangle-pack-v1':raise ValueError('Choose a training set containing pack.json.')
            fit=[q for q in a['items'] if q['partition']=='fit'];dev=[q for q in a['items'] if q['partition']=='dev']
            self.pack_title.setText(str(a.get('title','Training set'))[:42])
            self.pack_detail.setText(f"{len(fit)} training scans with {sum(q['junctions'] for q in fit):,} junctions. "
                        f"{len(dev)} separate scans with {sum(q['junctions'] for q in dev):,} junctions for model selection.")
            self.pack=Path(path);self.pack_location.setText(str(path));self.pack_location.setToolTip(str(path))
            self.start_btn.setEnabled(not self.host.jobs.busy() and self.pack is not None)
        except Exception as e:warning(self,e)

    def make_pack(self):
        dlg=PackDialog(self)
        if not dlg.exec():return
        fit=dlg.fit.text();dev=dlg.dev.text()
        self.creating=True;self.setup.setEnabled(False);self.open_btn.setEnabled(False)
        self.new_pack.setText('Preparing…')
        def end():
            self.creating=False;self.setup.setEnabled(True);self.open_btn.setEnabled(True);self.new_pack.setText('From reviews…')
        def ok(path):end();self.use_pack(path)
        def fail(msg):end();warning(self,msg)
        self.host.tasks.start(lambda:build([fit],[dev],HOME/'training'/run_id()),ok,fail)

    def browse_pack(self):
        path=QFileDialog.getExistingDirectory(self,'Choose local training set',str(HOME/'training'))
        if path:self.use_pack(path)

    def browse_model(self):
        p,_=QFileDialog.getOpenFileName(self,'Choose initial weights',str(DEFAULT_MODEL.parent),MODEL_FILTER)
        if p:
            self.init.addItem('Fine-tune '+Path(p).stem,p);self.init.setCurrentIndex(self.init.count()-1)

    def advanced(self):
        dlg=Advanced(self,self.params)
        if dlg.exec():self.params=dlg.values();self.details()

    def new(self):
        if self.host.jobs.busy() and self.host.jobs.kind=='train':return
        self.folder=None;self.stack.setCurrentIndex(0);self.new_btn.hide()
        self.start_btn.setEnabled(not self.host.jobs.busy() and self.pack is not None)

    def browse(self):
        f=QFileDialog.getExistingDirectory(self,'Choose a training run',str(RUNS/'training'))
        if f:self.open(Path(f))

    def open(self,folder):
        if self.host.jobs.busy() and self.host.jobs.kind=='train' and self.host.jobs.folder!=Path(folder):
            warning(self,'Pause the current training run before switching.');return
        try:
            cfg=gpu_config(Path(folder))
            if not cfg or not all(k in cfg for k in ('steps','epochs','pack','pack_id','name','seed','base')):
                raise ValueError('Choose a training run containing config.json.')
            self.folder=Path(folder);self.config=cfg;self.new_btn.show()
            self.stack.setCurrentIndex(1)
            self.graph.rows=[];self.graph.best=0;self.graph.update()
            self.update_job(read_json(self.folder/'status.json',{'state':'Interrupted'}))
        except Exception as e:warning(self,e)

    def start(self):
        if self.host.jobs.busy() or self.pack is None:return
        try:
            init=self.init.currentData() or None
            opts=self.params.copy()
            if init:
                from safetensors import safe_open
                with safe_open(init,framework='np') as z:meta=z.metadata() or {}
                opts.update(base=int(meta['width']))
            cfg=create_config(pack=self.pack,epochs=self.epochs.value(),initial=init,
                              name=self.name.text().strip() or 'Arabidopsis',**opts)
            path=RUNS/'training'/run_id();init_run(path,cfg)
            self.open(path);self.host.remember(path,'train')
            self.host.jobs.start('train',path)
        except Exception as e:warning(self,e)

    def control_job(self):
        if self.host.jobs.busy():
            if self.host.jobs.kind=='train' and self.host.jobs.folder==self.folder:self.host.jobs.pause()
        else:
            try:
                self.host.remember(self.folder,'train')
                self.host.jobs.start('train',self.folder)
            except Exception as e:warning(self,e)

    def apply_model(self):
        f=self.folder/'best.safetensors'
        if not f.is_file():return
        self.host.measure.models(f);self.host.pref('model',str(f))
        self.host.navigate(0)
        self.host.measure.status.setText('Selected the best local model from '+self.folder.name+'.')

    def update_job(self,d):
        if not self.folder:return
        self.d=d
        active=self.host.jobs.busy() and self.host.jobs.folder==self.folder
        self.new_btn.setEnabled(not active);self.open_btn.setEnabled(not active)
        state=d['state']
        progress=d.get('step',0);total=self.config['epochs']*self.config['steps']
        if not active and state not in ('Error','Complete','Paused','Queued'):
            state='Interrupted'
        self.run_name.setText(self.config['name'][:40])
        pending=active and self.host.jobs.pause_pending
        self.phase.setText('Saving pause…' if pending else state)
        self.epoch.setText(f"Epoch {progress//self.config['steps']} / {self.config['epochs']}   ·   Step {progress:,} / {total:,}")
        eta=d.get('elapsed',0)
        self.eta.setText(duration(eta)+' elapsed')
        self.bar.setRange(0,total);self.bar.setValue(progress)
        current=d.get('loss')
        self.loss.setText(f'Latest step   {current:.5f}' if current is not None else '')
        try:
            hist=read_json(self.folder/'history.json',[])
        except OSError:hist=[]
        self.graph.rows=hist;self.graph.best=d.get('best_epoch',0);self.graph.update()
        v=next((q for q in hist if q['epoch']==self.graph.best),None)
        if v:
            hit,det,ref=v['junction_counts']
            self.best.setText(f"Best epoch {v['epoch']}   ·   {hit}/{ref} development junctions matched   ·   {det-hit} extra peaks")
        else:self.best.setText('The best epoch is selected on the separate development images.')
        self.device.setText(d.get('device','Local NVIDIA GPU')+
            (f"   ·   Peak allocation {hist[-1]['vram_mib']/1024:.1f} GiB" if hist else ''))
        self.control.setVisible(state!='Complete')
        self.control.setText('Pausing…' if pending else ('Pause training' if active else 'Resume training'))
        self.control.setEnabled(not pending and (active or not self.host.jobs.busy()))
        self.apply.setEnabled(not self.host.jobs.busy() and (self.folder/'best.safetensors').is_file())
        if state=='Complete':msg='Training finished. Select the best model to measure new scans.'
        elif state=='Paused':msg=f'Saved at step {progress:,}. The training worker has exited. You can close the app or resume this run later.'
        elif state=='Error':msg=d.get('message','See the error log in this run folder.')
        elif state=='Interrupted':msg='Resume loads the most recent complete checkpoint. An interruption before the first save restarts from step zero.'
        else:msg='Pause after the current step. The app saves at every epoch and at least every five minutes during training.'
        self.desc2.setText(msg);self.desc2.setToolTip(msg)
        role(self.desc2,'warn' if state=='Error' else 'note')
