"""Import, physical calibration and batch controls."""
from __future__ import annotations
import math
from pathlib import Path
import numpy as np
from PySide6.QtCore import Qt,QTimer,Signal,QItemSelectionModel
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QWidget,QDialog,QFileDialog,QTableWidget,QTableWidgetItem,
    QHeaderView,QAbstractItemView,QProgressBar,QStackedWidget,QCheckBox,QDoubleSpinBox,
    QInputDialog,QMenu,QLineEdit,QFrame,QSizePolicy,QGridLayout,QMessageBox)
from theme import C,label,button,box,row,panel,rule,combo,command,warning,role
from canvas import Canvas,Specimen
from batch import (HOME,APP,RUNS,VERSION,DEFAULT_MODEL,VISIBLE,CLEAR,ZERO,METHODS,
    expand_inputs,image_spec,scale_from_file,init_batch,oriented,load_config,queue_issues)
from common import MODELS,read_json
from desktop import launch_path
from imaging import image_info

IMAGE_FILTER='Image files (*.tif *.tiff *.jpg *.jpeg *.png *.bmp *.webp)'
MODEL_FILTER='BranchAngle models (*.safetensors)'


class ScaleDialog(QDialog):
    def __init__(self,parent,spec,count=1):
        super().__init__(parent)
        self.spec=spec
        self.setWindowTitle('Calibrate scale')
        self.setMinimumSize(650,465);self.resize(920,700)
        root=box(True,self,18,11)
        root.addWidget(label('Calibrate scale','section'))
        self.info=label('Click two ruler marks in the specimen plane. Zoom with the wheel and drag to pan.','sub',True)
        root.addWidget(self.info)
        self.canvas=Canvas();root.addWidget(self.canvas,1)
        self.canvas.picked.connect(self.pick)
        self.canvas.cancelled.connect(self.reset)
        self.canvas.set_pick(True)
        self.canvas.set_image(oriented(spec))
        self.canvas.set_pick(True)
        self.distance=QDoubleSpinBox();self.distance.setDecimals(3);self.distance.setRange(.01,5000.)
        self.distance.setValue(10);self.distance.setSuffix(' mm');self.distance.setAccessibleName('Distance between ruler marks')
        self.distance.valueChanged.connect(self.compute)
        self.pixel=QDoubleSpinBox();self.pixel.setDecimals(6);self.pixel.setRange(0.,150.);self.pixel.setValue(spec['px_mm'])
        self.pixel.setSpecialValueText('Image DPI');self.pixel.setMinimumWidth(138);self.pixel.setSingleStep(.1)
        self.pixel.setAccessibleName('Scale in pixels per millimeter')
        self.pixel.valueChanged.connect(self.manual)
        self.by_ruler=False;self.pdist=0.
        try:
            s=scale_from_file(spec['path'])
            self.note=label(f'{s.source}   {s.px_mm*25.4:.0f} dpi  ·  {s.px_mm:.4f} px/mm  ·  Ø {s.px_mm*10:.1f} px','note',True)
        except ValueError as e:self.note=label(str(e),'warn',True)
        root.addLayout(row(button('Fit',self.canvas.fit,'ghost','fit',mini=True),button('Start over',self.reset,'ghost','rotate',mini=True),None,self.note))
        root.addWidget(rule())
        root.addLayout(row(label('Known distance'),self.distance,None,label('Pixels/mm'),self.pixel))
        root.addLayout(row(button('Use image DPI',self.metadata,'subtle'),None,button('Cancel',self.reject),
                           button('Apply' if count==1 else f'Apply to {count} scans',self.confirm,'primary')))
        self.canvas.fit()
        QTimer.singleShot(0,self.canvas.fit)

    def metadata(self):
        self.reset();self.pixel.setValue(0)

    def reset(self):
        self.canvas.ruler=[];self.canvas.update();self.by_ruler=False
        self.info.setText('Click two marks on a ruler. You can also enter the scale in pixels/mm below.')

    def manual(self,*_):
        self.by_ruler=False

    def pick(self,x,y):
        if not (0<=x<self.canvas.rgb.shape[1] and 0<=y<self.canvas.rgb.shape[0]):return
        if len(self.canvas.ruler)>=2:self.reset()
        self.canvas.ruler.append([x,y])
        if len(self.canvas.ruler)==2:self.compute()
        else:self.info.setText('Click the second mark, then set the known distance below.')
        self.canvas.update()

    def compute(self,*_):
        if len(self.canvas.ruler)!=2:return
        a,b=self.canvas.ruler
        self.pdist=float(np.linalg.norm(np.subtract(a,b)))
        val=self.pdist/self.distance.value()
        self.pixel.setValue(val if 3<=val<=150 else 0.)
        self.by_ruler=True
        self.info.setText(f'{self.pdist:.2f} pixels over {self.distance.value():g} mm   ·   {val:.4f} px/mm   ·   {10*val:.2f} px circle diameter')

    def confirm(self):
        px=self.pixel.value()
        if (self.by_ruler and not px) or (px and not 3<=px<=150):
            warning(self,'Use a scale between 3 and 150 pixels per mm. Check the two marks and the distance.');return
        self.result_px=px
        self.result_note=f'{self.pdist:.4f} px over {self.distance.value():.4f} mm' if self.by_ruler else ''
        self.accept()


class MeasurePage(QWidget):
    def __init__(self,host):
        super().__init__()
        self.host=host;self.specs=[];self.scales=[];self.batch_folder=None
        self._files={};self.issues={}
        self.setAcceptDrops(True)
        self.root=box(True,self,(28,23,28,21),15)
        self.heading=label('Measure angles','title')
        self.include=QCheckBox('Include subfolders')
        self.include.setToolTip('For folder imports. Common processing folders and generated runs are skipped.')
        self.dust=QCheckBox('Filter gray debris')
        self.dust.setToolTip('Optional extra cleanup for small gray specks and scratches. Inspect pale tissue after use.')
        self.auto_orient=QCheckBox('Auto orient')
        self.auto_orient.setToolTip('Check quarter turns for scans with no manual rotation. All stems on a scan should point the same way.')
        self.root.addLayout(row(self.heading,None,self.auto_orient,4,self.dust,4,self.include))
        self.stack=QStackedWidget();self.root.addWidget(self.stack,1)
        self.empty,self.blank=panel('bar',12,7)
        self.empty.setAcceptDrops(False)
        self.blank.addStretch()
        self.symbol=Specimen()
        self.blank.addWidget(self.symbol,0,Qt.AlignHCenter)
        self.blank.addWidget(label('Drop scans here','section'),0,Qt.AlignHCenter)
        self.blank.addWidget(label('Use upright stems on a plain background.','sub'),0,Qt.AlignHCenter)
        self.blank.addSpacing(7)
        self.blank.addLayout(row(None,button('Choose files…',self.files,'primary','photo'),
                                  button('Add folder…',self.folder,'','folder'),None,gap=11))
        self.blank.addStretch()
        self.stack.addWidget(self.empty)
        listpage=QWidget();queue=box(True,listpage,0,9)
        self.nfiles=label('','section')
        self.files_btn=button('Files…',self.files,'','add',tip='Add files (Ctrl+O)',mini=True)
        self.folder_btn=button('Folder…',self.folder,'','folder',tip='Add folder (Ctrl+Shift+O)',mini=True)
        self.clear_btn=button('Clear',self.clear,'ghost',tip='Remove all scans from this queue only',mini=True)
        self.inspect_btn=button('Select to check',self.select_suspects,'','alert','Highlight possible charts and exact duplicate files',True)
        self.inspect_btn.hide()
        queue.addLayout(row(self.nfiles,self.inspect_btn,None,self.clear_btn,self.files_btn,self.folder_btn))
        self.table=QTableWidget(0,4);self.table.setAccessibleName('Scans to measure')
        self.table.setHorizontalHeaderLabels(['Image','Sample','Scale','Rotate'])
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setShowGrid(False);self.table.verticalHeader().hide();self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setAlternatingRowColors(True)
        hh=self.table.horizontalHeader();hh.setDefaultAlignment(Qt.AlignLeft|Qt.AlignVCenter)
        hh.setSectionResizeMode(0,QHeaderView.Stretch);hh.setSectionResizeMode(1,QHeaderView.Stretch)
        self.table.setColumnWidth(2,149);self.table.setColumnWidth(3,76)
        self.table.itemSelectionChanged.connect(self.selection)
        self.table.cellDoubleClicked.connect(self.double_click)
        queue.addWidget(self.table,1)
        self.scale_btn=button('Scale…',self.scale,'ghost','ruler',tip='Enter pixels per mm or calibrate from a ruler',mini=True)
        self.rotate_btn=button('Rotate 90°',self.rotate,'ghost','rotate','Rotate clockwise so the shoot points up',mini=True)
        self.sample_btn=button('Sample…',self.sample,'ghost','edit','Change sample name',mini=True)
        self.remove_btn=button('Remove',self.remove,'ghost','close','Remove selected scans from the queue (Delete)',mini=True)
        self.queue_controls=[self.scale_btn,self.rotate_btn,self.sample_btn,self.remove_btn]
        queue.addLayout(row(self.scale_btn,self.rotate_btn,self.sample_btn,None,self.remove_btn,gap=5))
        self.stack.addWidget(listpage)
        self.settings,sl=panel('panel',15,9)
        self.model=combo('Recognition model',110)
        self.method=combo('Measurement convention',165)
        self.method.addItems(list(METHODS))
        self.method.setToolTip('Visible junction is the primary measurement. All available alternatives are retained in Excel.')
        self.models()
        labels=QGridLayout();labels.setHorizontalSpacing(10);labels.setVerticalSpacing(5)
        self.model_title=label('Recognition model','navhead')
        self.method_title=label('10 mm circle · measure from','navhead')
        labels.addWidget(self.model_title,0,0);labels.addWidget(self.method_title,0,2)
        labels.addWidget(self.model,1,0)
        self.browse=button('',self.add_model,'','folder','Load a local model…')
        labels.addWidget(self.browse,1,1);labels.addWidget(self.method,1,2)
        labels.setColumnStretch(0,5);labels.setColumnStretch(2,4)
        sl.addLayout(labels)
        self.output=QLineEdit(host.prefs.get('output',str(RUNS/'measurements')))
        self.output.setReadOnly(True);self.output.setAccessibleName('Output folder')
        self.output.setToolTip(self.output.text());self.output.setCursorPosition(len(self.output.text()))
        sl.addWidget(label('Results folder','navhead'))
        sl.addLayout(row(self.output,button('Choose…',self.choose_output,'','folder')))
        self.root.addWidget(self.settings)
        self.progress=QProgressBar();self.progress.setRange(0,100);self.progress.setTextVisible(False)
        self.progress.hide();self.root.addWidget(self.progress)
        self.status=label('Each run saves a new folder with Excel, images and review data.','note',True)
        self.start_btn=button('Measure',self.start,'primary','go')
        self.start_btn.setMinimumHeight(38);self.start_btn.setMinimumWidth(130);self.start_btn.setEnabled(False)
        self.pause_btn=button('Pause',self.pause,'','pause');self.pause_btn.hide()
        self.review_btn=button('Review',self.review,'primary','review');self.review_btn.hide()
        self.root.addLayout(row(self.status,None,self.review_btn,self.pause_btn,self.start_btn))
        command(self.table,'Delete',self.remove)
        self.selection()

    def models(self,chose=None):
        pick=Path(chose) if chose else Path(self.host.prefs.get('model',str(DEFAULT_MODEL)))
        options=sorted(MODELS.glob('*.safetensors'),key=lambda p:(p!=DEFAULT_MODEL,p.name.lower()))
        if pick.is_file() and pick not in options:options.append(pick)
        self.model.clear()
        for p in options:self.model.addItem(p.stem,str(p.resolve()))
        index=self.model.findData(str(pick.resolve()))
        self.model.setCurrentIndex(max(index,0))

    def add_model(self):
        path,_=QFileDialog.getOpenFileName(self,'Load recognition model',str(MODELS),MODEL_FILTER)
        if path:self.models(path)

    def choose_output(self):
        f=QFileDialog.getExistingDirectory(self,'Choose results folder',self.output.text())
        if f:
            self.output.setText(f);self.output.setToolTip(f);self.output.setCursorPosition(len(f))
            self.host.pref('output',f)

    def dragEnterEvent(self,e):
        if e.mimeData().hasUrls() and not self.host.jobs.busy():e.acceptProposedAction()

    def dropEvent(self,e):
        self.add([url.toLocalFile() for url in e.mimeData().urls() if url.isLocalFile()])
        e.acceptProposedAction()

    def files(self):
        if self.host.jobs.busy():return
        names,_=QFileDialog.getOpenFileNames(self,'Choose original scans',self.host.prefs.get('input',str(HOME.parent)),IMAGE_FILTER)
        if names:self.add(names)

    def folder(self):
        if self.host.jobs.busy():return
        name=QFileDialog.getExistingDirectory(self,'Choose original scans folder',self.host.prefs.get('input',str(HOME.parent)))
        if name:self.add([name])

    def add(self,paths):
        if self.host.jobs.busy():return
        issues=[]
        try:expanded=expand_inputs(paths,self.include.isChecked())
        except Exception as e:warning(self,e);return
        if not expanded:
            warning(self,'No compatible images found. Choose original scans or enable Include subfolders.');return
        self.host.pref('input',str(expanded[0].parent))
        old={Path(v['path']) for v in self.specs}
        for path in expanded:
            if path in old:continue
            try:self.specs.append(image_spec(path))
            except Exception as e:issues.append(str(e))
        if issues:warning(self,'\n'.join(issues[:6]))
        self.refresh()

    def selected(self):
        return sorted(k.row() for k in self.table.selectionModel().selectedRows())

    def selection(self):
        ids=self.selected()
        for b in self.queue_controls:b.setEnabled(bool(ids))

    def select_suspects(self):
        if not self.issues:return
        self.table.clearSelection()
        selection=self.table.selectionModel()
        for i in sorted(self.issues):
            selection.select(self.table.model().index(i,0),QItemSelectionModel.Rows|QItemSelectionModel.Select)
        self.table.scrollToItem(self.table.item(min(self.issues),0))
        self.status.setText('Check the highlighted files. Remove only unwanted images from this queue.')

    def refresh(self):
        keep=self.selected()
        self.issues=queue_issues(self.specs,self._files)
        self.inspect_btn.setVisible(bool(self.issues))
        self.inspect_btn.setText(f'Select {len(self.issues)} to check')
        self.table.blockSignals(True);n=len(self.specs)
        self.table.setRowCount(n);self.scales=[]
        for i,s in enumerate(self.specs):
            error=''
            try:
                scale=scale_from_file(s['path'],s['px_mm'])
                msg=(f"{scale.px_mm:.3f} px/mm" if s['px_mm'] else f"{scale.px_mm*25.4:.0f} dpi")
                tip=f'{scale.source}  ·  10 mm circle = {scale.px_mm*10:.2f} px'
                if scale.source=='Image DPI':tip+='\nConfirm the scale with a ruler for photos and resized images.'
                elif scale.note:tip+='\n'+scale.note
            except Exception as e:
                error=str(e);msg='Set scale';tip=error
            self.scales.append(error)
            for j,v in enumerate((s['name'],s['sample'],msg,str(s['rotation'])+'°')):
                t=QTableWidgetItem(v)
                t.setToolTip([s['path'],s['sample'],tip,'Clockwise rotation before analysis'][j])
                if error and j==2:t.setForeground(QColor(C['signal']))
                if j==0 and i in self.issues:
                    t.setText(('Duplicate  ·  ' if self.issues[i].startswith('Identical') else 'Check  ·  ')+v)
                    t.setForeground(QColor(C['signal']))
                    t.setToolTip(self.issues[i]+'\n'+s['path'])
                self.table.setItem(i,j,t)
        self.table.blockSignals(False)
        if n and not self.selected():self.table.selectRow(min(n-1,keep[0] if keep else 0))
        self.stack.setCurrentIndex(1 if n else 0)
        self.nfiles.setText(f"{n} scan"+('s' if n!=1 else ''))
        self.start_btn.setText(f'Measure {n}' if n else 'Measure')
        missing=sum(bool(s) for s in self.scales)
        self.start_btn.setEnabled(n>0 and not missing and not self.host.jobs.busy())
        self.review_btn.hide();self.progress.hide();self.pause_btn.hide()
        role(self.status,'warn' if missing else 'note')
        self.status.setText((f'{missing} scan(s) need a scale. Select them and choose Scale…' if missing else
                ('Check the scale and orient the attached stems upward.' if n else
                 'Each run saves a new folder with Excel, images and review data.')))
        if self.issues and not missing:
            role(self.status,'warn')
            self.status.setText('Possible charts or repeated scans. Check highlighted filenames before measuring.')
        self.selection()

    def clear(self):
        self.specs=[];self._files.clear();self.refresh()

    def remove(self):
        for i in reversed(self.selected()):self.specs.pop(i)
        self.refresh()

    def rotate(self):
        for i in self.selected():self.specs[i]['rotation']=(self.specs[i]['rotation']+90)%360
        self.refresh()

    def sample(self):
        ids=self.selected()
        if not ids:return
        name,ok=QInputDialog.getText(self,'Sample name',f'Sample for {len(ids)} selected scan(s)',text=self.specs[ids[0]]['sample'])
        if ok and name.strip():
            for i in ids:self.specs[i]['sample']=name.strip()
            self.refresh()

    def scale(self):
        ids=self.selected()
        if not ids:return
        try:
            dialog=ScaleDialog(self,self.specs[ids[0]],len(ids))
            if dialog.exec():
                for i in ids:
                    self.specs[i].update(px_mm=dialog.result_px,scale_note=dialog.result_note)
                self.refresh()
            dialog.deleteLater()
        except Exception as e:warning(self,e)

    def double_click(self,i,j):
        if j==1:self.sample()
        elif j==3:self.rotate()
        else:self.scale()

    def start(self):
        if self.host.jobs.busy() or not self.specs or not self.start_btn.isEnabled():return
        try:
            self.host.pref('model',self.model.currentData())
            out=init_batch(self.specs,self.output.text(),self.model.currentData(),self.method.currentText(),
                           filter_dust=self.dust.isChecked(),auto_orient=self.auto_orient.isChecked())
            self.begin(out)
        except Exception as e:warning(self,e)

    def begin(self,folder,retry=False):
        self.batch_folder=Path(folder)
        self.host.remember(folder,'batch')
        self.review_btn.hide()
        self.host.jobs.start('batch',folder,retry=retry)

    def pause(self):
        if self.host.jobs.busy():self.host.jobs.pause()
        elif self.batch_folder:self.begin(self.batch_folder,True)

    def review(self):
        if self.batch_folder:self.host.open_batch(self.batch_folder)

    def running(self,active):
        self.stack.setEnabled(not active);self.settings.setEnabled(not active);self.include.setEnabled(not active)
        self.dust.setEnabled(not active)
        self.auto_orient.setEnabled(not active)
        self.start_btn.setVisible(not active)
        self.start_btn.setEnabled(not active and bool(self.specs) and not any(self.scales) and not self.host.jobs.busy())
        self.pause_btn.setVisible(active)

    def update_job(self,d):
        self.running(True)
        wait=self.host.jobs.pause_pending
        self.pause_btn.setText('Pausing…' if wait else 'Pause')
        self.pause_btn.setEnabled(not wait)
        self.progress.show();self.progress.setMaximum(max(1,d.get('total',0)))
        self.progress.setValue(d.get('done',0))
        current=d.get('current','')
        self.status.setText(f"{d.get('done',0)} / {d.get('total',len(self.specs))}   ·   {d['state']}"+('   ·   '+current if current else ''))
        if d.get('key') and int(d['key'])<=self.table.rowCount():self.table.selectRow(int(d['key'])-1)

    def finished(self,folder,d):
        self.running(False);self.start_btn.show();self.pause_btn.hide();self.progress.hide()
        self.batch_folder=folder
        n=d.get('counts',{})
        self.review_btn.setVisible(d.get('done',0)>0)
        self.pause_btn.setEnabled(True)
        if d['state']=='Complete':
            self.status.setText(f"{d.get('done',0)} scans   ·   {n.get('angles',0)} angles   ·   {n.get('check',0)} to check"+
                                (f"   ·   {n['errors']} file errors" if n.get('errors') else ''))
            self.start_btn.setText('New run')
            if n.get('errors'):self.pause_btn.setText('Retry errors');self.pause_btn.show()
        else:
            self.pause_btn.setText('Resume');self.pause_btn.show()
            self.status.setText(d.get('message',f"Paused   ·   {d.get('done',0)} / {d.get('total',0)} saved"))
