"""Inspect original tissue, edit geometry, and save versioned reviews."""
from __future__ import annotations
import math
import re
from pathlib import Path
import numpy as np
from PySide6.QtCore import Qt,QTimer,QSize,QEvent
from PySide6.QtWidgets import (QWidget,QStackedWidget,QTableWidget,QTableWidgetItem,QHeaderView,
    QAbstractItemView,QCheckBox,QMessageBox,QLineEdit,QSizePolicy,QSplitter,QMenu,QDialog,
    QDoubleSpinBox,QGridLayout,QFormLayout,QDialogButtonBox,QFrame,QInputDialog)
from PySide6.QtGui import QCursor,QColor
from theme import label,button,box,panel,rule,row,combo,role,command,warning,icon,C
from common import read_json,sha
from engine import edge_image,check_rays
from imaging import clean
from surface import prepare
from batch import load_config,document,oriented,get_docs,summary,BOOK,rebuild,VISIBLE,CLEAR,ZERO
from canvas import Canvas,Specimen
from comparison_ui import CompareDialog,available,wide
from review import Review,commit
from desktop import launch_path
from export import counts


class NoteField(QLineEdit):
    def event(self,event):
        if event.type()==QEvent.ShortcutOverride and event.modifiers() in (Qt.NoModifier,Qt.ShiftModifier) and event.key()!=Qt.Key_Escape:
            event.accept()
            return True
        return super().event(event)


class ReviewPage(QWidget):
    filters={
        'Wide or shifted':wide,
        'Extended arms':lambda q:max(q.get('extension_mm') or [0.])>0 and q['state']!='Excluded',
        'Tangent crossings':lambda q:any(q.get('crossed_mm',[])) and q['state']!='Excluded',
        'No angle':lambda q:q['angle'] is None and q['state']!='Excluded',
        'Adjusted':lambda q:q['state']=='Adjusted',
        'Excluded':lambda q:q['state']=='Excluded',
    }
    def __init__(self,host):
        super().__init__()
        self.host=host;self.folder=None;self.cfg=None;self.index=-1
        self.session=None;self.current=None;self.saving=False;self.readonly=False
        self.generation=0;self.pending='';self.first=None;self.loaded=False
        self.screening='';self.reveal=None;self.docs={}
        self.root=box(True,self,(23,21,23,18),12)
        self.stack=QStackedWidget();self.root.addWidget(self.stack)
        self.welcome=QWidget();blank=box(True,self.welcome)
        blank.addStretch();blank.addWidget(Specimen(),0,Qt.AlignHCenter)
        blank.addWidget(label('Review a measurement','title'),0,Qt.AlignHCenter)
        blank.addWidget(label('Choose a results folder created by BranchAngle.','sub'),0,Qt.AlignHCenter)
        blank.addSpacing(8)
        blank.addLayout(row(None,button('Open results…',host.browse_results,'primary','folder'),None))
        blank.addStretch();self.stack.addWidget(self.welcome)
        self.work=QWidget()
        grid=box(True,self.work,0,10);self.stack.addWidget(self.work)
        self.scan=combo('Select scan',135);self.scan.currentIndexChanged.connect(self.change)
        self.prev=button('',lambda:self.go(-1),'ghost','back','Previous scan (Alt+Left)')
        self.nxt=button('',lambda:self.go(1),'ghost','next','Next scan (Alt+Right)')
        self.save_btn=button('Save review',self.save,'primary','save','Write a new PNG and update Excel (Ctrl+S)')
        self.actions=button('',self.more,'','menu','Batch actions')
        self._header=label('Review','title')
        grid.addLayout(row(self._header,6,self.prev,self.scan,self.nxt,button('Excel',self.excel,'','sheet','Open the workbook'),self.actions,self.save_btn,gap=6))
        self.sub=label('','note',True)
        self.sub.setMaximumHeight(43)
        self.outstanding=button('Next check',self.next_check,'subtle','next','Next unresolved check across the batch (F8)',True)
        grid.addLayout(row(self.sub,None,self.outstanding))
        self.split=QSplitter(Qt.Horizontal);self.split.setHandleWidth(13);self.split.setChildrenCollapsible(False)
        grid.addWidget(self.split,1)
        left=QWidget();image=box(True,left,0,8)
        self.canvas=Canvas();self.canvas.picked.connect(self.pick);self.canvas.cancelled.connect(self.cancel)
        self.canvas.selected.connect(self.select_id)
        self.percent=label('100%','note')
        self.percent.setMinimumWidth(44)
        self.canvas.scaleChanged.connect(lambda z:self.percent.setText(f'{z*100:.0f}%'))
        self.fits=QCheckBox('Overlay');self.fits.setChecked(True);self.fits.toggled.connect(self.show_overlay)
        self.zoom_actions=[button('Fit',self.canvas.fit,'ghost','fit','Show whole scan (0)',True),
            button('Branch',self.canvas.branch,'ghost','cross','Zoom to selected branch (F)',True),
            button('',lambda:self.canvas.zoom_by(1/1.32),'ghost','minus','Zoom out',True),
            button('',lambda:self.canvas.zoom_by(1.32),'ghost','add','Zoom in',True)]
        self.viewbar=row(*self.zoom_actions[:2],None,self.zoom_actions[2],self.percent,self.zoom_actions[3],4,self.fits,gap=4)
        image.addLayout(self.viewbar)
        image.addWidget(self.canvas,1)
        self.hint=label('','note',True);self.hint.setMinimumHeight(34)
        self.stop_pick=button('Cancel',self.cancel,'','close','Stop picking (Esc)',True)
        self.stop_pick.hide()
        image.addLayout(row(self.hint,self.stop_pick))
        self.split.addWidget(left)
        self.inspect,side=panel('inspector',12,8)
        self.inspect.setMinimumWidth(278);self.inspect.setMaximumWidth(445)
        self.all_btn=button('All',lambda:self.filter(False),'',mini=True)
        self.check_btn=button('To check',lambda:self.filter(True),'',mini=True)
        for b in (self.all_btn,self.check_btn):b.setCheckable(True)
        self.all_btn.setChecked(True)
        self.add=button('',lambda:self.begin('add'),'','add','Add a missing branch (N)',True)
        self.filter_btn=button('',self.filter_menu,'','filter','Filter branches or go to a key (Ctrl+G)',True)
        self.filter_btn.setCheckable(True)
        side.addLayout(row(self.all_btn,self.check_btn,None,self.filter_btn,self.add,gap=4))
        self.table=QTableWidget(0,3);self.table.setAccessibleName('Branches in this scan')
        self.table.setHorizontalHeaderLabels(['ID','Angle','Status'])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection);self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setShowGrid(False);self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(32)
        self.table.setMinimumHeight(104);self.table.setMinimumWidth(190)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignVCenter|Qt.AlignLeft)
        self.table.horizontalHeader().setSectionResizeMode(2,QHeaderView.Stretch)
        self.table.setColumnWidth(0,46);self.table.setColumnWidth(1,77)
        self.table.itemSelectionChanged.connect(self.changed)
        self.table.cellDoubleClicked.connect(lambda *unused:self.canvas.branch())
        side.addWidget(self.table,1)
        self.identity=label('','navhead');self.identity.setMinimumWidth(54)
        self.value=label('—','metric')
        self.info_btn=button('',self.details,'ghost','menu','Geometry and comparison measurements',True)
        self.compare_btn=button('Compare',self.compare,'subtle',tip='Compare the two original junctions side by side (V)',mini=True)
        side.addLayout(row(self.identity,self.compare_btn,None,self.value,self.info_btn,gap=4))
        self.reason=label('','note',True);self.reason.setMinimumHeight(34);self.reason.setMaximumHeight(78)
        self.extension=label('','note',True)
        self.extension.setMaximumHeight(42)
        side.addWidget(self.reason);side.addWidget(self.extension)
        self.note=NoteField();self.note.setPlaceholderText('Review note');self.note.setAccessibleName('Review note')
        self.note.setMaxLength(1000);self.note.editingFinished.connect(self.store_note)
        self.note.textEdited.connect(lambda text:self.save_btn.setEnabled(self.editable()))
        side.addWidget(self.note)
        self.junction=button('Junction',lambda:self.begin('p'),'','cross','Move branching point (J)',True)
        self.center=button('Center',lambda:self.begin('c'),'','edit','Move circle center (C)',True)
        self.more_edit=button('',self.edits,'','menu','More editing options',True)
        side.addLayout(row(self.junction,self.center,self.more_edit,gap=5))
        self.undo_btn=button('',self.undo,'ghost','undo','Undo (Ctrl+Z)',True)
        self.redo_btn=button('',self.redo,'ghost','redo','Redo (Ctrl+Y)',True)
        self.restore_btn=button('Restore',self.restore,'ghost',None,'Restore the automatic result',True)
        self.extend_btn=button('Extend arms',lambda:self.begin('guide'),'subtle',None,'Fit a circle using two points per inner edge (E)',True)
        side.addLayout(row(self.undo_btn,self.redo_btn,None,self.extend_btn,self.restore_btn,gap=3))
        self.exclude_btn=button('Exclude',self.exclude,'danger',tip='Exclude from the angle column (X)')
        self.accept_btn=button('Accept',self.accept,'primary','accept','Accept and advance (A)')
        side.addLayout(row(self.exclude_btn,self.accept_btn,gap=5))
        self.split.addWidget(self.inspect);self.split.setStretchFactor(0,1);self.split.setStretchFactor(1,0)
        self.split.setSizes([700,295])
        self.cancel();self.update_buttons()
        command(self,'F8',self.next_check)
        command(self,'Shift+F8',lambda:self.next_check(-1))
        for seq,fn in [('Ctrl+S',self.save),('Ctrl+G',self.goto),('Alt+Right',lambda:self.go(1)),('Alt+Left',lambda:self.go(-1)),
                       ('Ctrl+Z',self.undo),('Ctrl+Y',self.redo),('Esc',self.cancel),('F',self.canvas.branch),
                       ('J',lambda:self.begin('p')),('C',lambda:self.begin('c')),('E',lambda:self.begin('guide')),('A',self.accept),
                       ('X',self.exclude),('N',lambda:self.begin('add')),('Space',self.fits.toggle),
                       ('V',self.compare),('0',self.canvas.fit),('Down',lambda:self.jump(1)),('Up',lambda:self.jump(-1))]:
            command(self,seq,lambda fn=fn,seq=seq:self.key(seq,fn))

    def key(self,seq,fn):
        if self.note.hasFocus() and seq not in ('Ctrl+S','Esc','Ctrl+G'):return
        if self.session and self.loaded and not self.saving:fn()

    def dirty(self):
        if self.session:self.store_note()
        return bool(self.session and self.session.dirty)

    def leave(self):
        if self.saving:
            warning(self,'Please wait for the review file to finish saving.');return False
        if not self.dirty():return True
        reply=QMessageBox.question(self,'Unsaved changes','Save your review before leaving this scan?',
                  QMessageBox.Save|QMessageBox.Discard|QMessageBox.Cancel,QMessageBox.Save)
        if reply==QMessageBox.Save:
            self.save();return False
        if reply==QMessageBox.Discard:
            self.session=Review(document(self.folder,self.cfg['images'][self.index]))
            self.canvas.items=self.session.items
            self.refresh(self.current,focus=False)
            return True
        return False

    def load(self,folder):
        cfg=load_config(folder)
        if not self.leave():return False
        self.folder=Path(folder);self.cfg=cfg;self.reveal=None
        self.stack.setCurrentIndex(1)
        self.scan.blockSignals(True);self.scan.clear();self.index=-1
        docs=get_docs(self.folder,self.cfg)
        self.docs=docs
        for i,s in enumerate(cfg['images']):
            self.scan.addItem('')
            self.describe_scan(i)
        self.scan.blockSignals(False)
        self.filter(False,update=False)
        self.change(0,True)
        return True

    def describe_scan(self,i):
        s=self.cfg['images'][i]
        d=self.docs.get(s['key'],{})
        state=d.get('state','Pending')
        if state=='Complete':
            n=counts(d)
            state=(f"{n['check']} to check" if n['check'] else 'No flags') if d.get('items') else 'No branches'
        title=f"{i+1}/{len(self.cfg['images'])}   {s['name']}   ·   {state}"
        self.scan.setItemText(i,title)
        self.scan.setItemData(i,s['path']+'\n'+state,Qt.ToolTipRole)

    def checks(self):
        if not self.cfg:return []
        result=[]
        for i,s in enumerate(self.cfg['images']):
            doc=self.session.doc if self.session and i==self.index else self.docs.get(s['key'],{})
            for q in doc.get('items',[]):
                if q['state']=='Check':result.append((i,q['id']))
        return result

    def next_check(self,direction=1):
        if not self.outstanding.isEnabled():return
        self.store_note()
        checks=sorted(self.checks(),reverse=direction<0)
        if not checks:return
        last=(self.index,self.current if self.current is not None else (0 if direction>0 else 1.e12))
        target=next((p for p in checks if p>last),checks[0]) if direction>0 else next((p for p in checks if p<last),checks[0])
        i,k=target
        self.cancel()
        if i==self.index:
            if self.session:
                self.filter(True,False);self.refresh(k,focus=True)
        elif self.leave():
            self.reveal=target
            self.filter(True,False)
            self.scan.setCurrentIndex(i)

    def change(self,i,force=False):
        if self.cfg is None or i<0 or i>=len(self.cfg['images']) or self.index==i:return
        if not force and not self.leave():
            self.scan.blockSignals(True);self.scan.setCurrentIndex(self.index);self.scan.blockSignals(False);return
        self.generation+=1;g=self.generation;self.index=i
        self.prev.setEnabled(i>0);self.nxt.setEnabled(i+1<len(self.cfg['images']))
        spec=self.cfg['images'][i]
        doc=document(self.folder,spec)
        if doc:
            self.docs[spec['key']]=doc
            self.describe_scan(i)
        self.session=None;self.current=None;self.loaded=False;self.readonly=False
        self.ray_cache=None
        self.cancel();self.clear_details();self.table.setRowCount(0);self.inspect.setEnabled(False)
        self.canvas.caption='Reading source…';self.canvas.set_image(None)
        self.sub.setText(spec['name']);self.scan.setToolTip(spec['path'])
        self.update_buttons()
        if not doc or doc['state']!='Complete':
            self.canvas.caption='File could not be measured' if doc else 'Pending'
            self.hint.setText(doc.get('message','') if doc else 'Resume this batch to finish the pending scans.')
            self.hint.setToolTip(self.hint.text());self.canvas.update();return
        self.session=Review(doc)
        def read():
            if Path(spec['path']).is_file() and sha(spec['path'])==doc['source_sha256']:
                return oriented(spec,doc),False
            from imaging import load_rgb
            rgb=load_rgb(self.folder/doc['file'])
            x,y=doc['overlay']['origin_xy'];w,h=doc['size']
            return np.ascontiguousarray(rgb[y:y+h,x:x+w]),True
        def ready(data):
            if g!=self.generation:return
            rgb,self.readonly=data
            self.loaded=True;self.inspect.setEnabled(True)
            self.canvas.set_image(rgb,self.session.r,self.session.items)
            self.fits.setChecked(not self.readonly);self.fits.setEnabled(not self.readonly)
            self.show_overlay(self.fits.isChecked())
            self.cancel()
            target=self.reveal[1] if self.reveal and self.reveal[0]==i else None
            self.reveal=None
            self.refresh(target,focus=True)
        def bad(msg):
            if g!=self.generation:return
            self.canvas.caption='Unable to read this scan';self.hint.setText(msg)
            self.canvas.update();self.session=None;self.loaded=False;self.update_buttons()
        self.host.tasks.start(read,ready,bad)

    def go(self,k):
        if self.cfg and 0<=self.index+k<len(self.cfg['images']):self.scan.setCurrentIndex(self.index+k)

    def jump(self,k):
        j=self.table.currentRow()+k
        if 0<=j<self.table.rowCount():self.table.selectRow(j)

    def filtered(self):
        if self.screening:return [q for q in self.session.items if self.filters[self.screening](q)]
        return [q for q in self.session.items if not self.check_btn.isChecked() or q['state']=='Check']

    def filter_menu(self):
        self.filter_btn.setChecked(bool(self.screening))
        if not self.session:return
        menu=QMenu(self)
        go=menu.addAction('Go to branch…    Ctrl+G')
        menu.addSeparator()
        choices={}
        for title,fn in self.filters.items():
            n=sum(bool(fn(q)) for q in self.session.items)
            action=menu.addAction(f'{title}    {n}')
            action.setCheckable(True);action.setChecked(self.screening==title)
            choices[action]=title
        act=menu.exec(self.filter_btn.mapToGlobal(self.filter_btn.rect().bottomLeft()))
        if act==go:self.goto()
        elif act in choices:self.filter(False,screen=choices[act])

    def goto(self):
        if not self.session or self.saving:return
        val,ok=QInputDialog.getText(self,'Go to branch','Enter the Excel branch key (e.g. 0001-007) or an ID on this scan.')
        if not ok:return
        try:self.find_key(val)
        except ValueError as e:warning(self,e)

    def find_key(self,value):
        match=re.fullmatch(r'(?:(\d{1,7})\s*-\s*)?(\d{1,7})',value.strip())
        if not match:raise ValueError('Use a branch key such as 0001-007 or a numeric ID.')
        i=int(match[1])-1 if match[1] else self.index
        k=int(match[2])
        if not 0<=i<len(self.cfg['images']):raise ValueError('That scan is outside this batch.')
        if i==self.index:items=self.session.items
        else:items=(document(self.folder,self.cfg['images'][i]) or {}).get('items',[])
        if not any(q['id']==k for q in items):raise ValueError('That branch ID is missing from the selected scan.')
        self.store_note()
        if i==self.index:
            self.cancel();self.filter(False,False);self.refresh(k);return
        if not self.leave():return
        self.reveal=(i,k);self.filter(False,False)
        self.scan.setCurrentIndex(i)

    def filter(self,value,update=True,screen=''):
        if update:self.store_note();self.cancel()
        self.screening=screen;self.filter_btn.setChecked(bool(screen))
        self.all_btn.setChecked(not (value or screen));self.check_btn.setChecked(value)
        if self.session and update:self.refresh(self.current)

    def select_id(self,k):
        if not self.session:return
        self.store_note();self.cancel()
        if not any(q['id']==k for q in self.filtered()):self.filter(False,False)
        self.refresh(k,focus=True)

    def clear_details(self):
        self.note.blockSignals(True);self.note.clear();self.note.blockSignals(False)
        self.identity.setText('');self.value.setText('—');self.reason.setText('');self.extension.setText('')

    def refresh(self,target=None,focus=True):
        if not self.session:return
        items=self.session.items
        info=counts(self.session.doc)
        self.all_btn.setText(f'All {len(items)}');self.check_btn.setText(f"To check {info['check']}")
        self.sub.setText(f"{self.cfg['images'][self.index]['sample']}   ·   {info['angles']} angles   ·   "
                         f"{info['extended']} extended   ·   {self.session.r/5.:.3f} px/mm   ·   {self.cfg['method']}")
        visible=self.filtered()
        doc=self.session.doc
        rotation=doc.get('rotation',self.cfg['images'][self.index]['rotation'])
        if doc.get('profile',{}).get('orientation',{}).get('uncertain'):
            self.sub.setText('Check orientation   ·   '+self.sub.text())
        elif rotation:
            self.sub.setText(f'Rotated {rotation}°   ·   '+self.sub.text())
        if self.screening:self.sub.setText(f'{self.screening} ({len(visible)})   ·   '+self.sub.text())
        self.sub.setToolTip(self.sub.text())
        self.table.blockSignals(True);self.table.clearContents();self.table.setRowCount(len(visible))
        chosen=0
        for i,q in enumerate(visible):
            if target==q['id']:chosen=i
            ang=q.get('angle')
            for j,text in enumerate((str(q['id']),f'{ang:.2f}°' if ang is not None else '—',q['state'])):
                item=QTableWidgetItem(text);item.setData(Qt.UserRole,q['id'])
                if j==2 and q['state']=='Check':item.setForeground(QColor(C['signal']))
                if j==2 and q['state'] in ('Adjusted','Accepted'):item.setForeground(QColor(C['action']))
                if q['state']=='Excluded':item.setForeground(QColor(C['detail']))
                item.setToolTip('\n'.join(q['reasons']) or 'No automatic warnings')
                self.table.setItem(i,j,item)
        self.canvas.items=items
        if visible:
            self.table.selectRow(chosen)
            self.table.scrollToItem(self.table.item(chosen,0),QAbstractItemView.PositionAtCenter)
            self.current=visible[chosen]['id']
            self.detail(focus)
        else:
            self.current=None;self.clear_details()
            self.reason.setText('No matches on this scan.' if self.screening else
                'No outstanding checks.' if self.check_btn.isChecked() else doc.get('message') or 'No branches detected. Use + to add one.')
            self.canvas.current=0;self.canvas.fit()
        self.table.blockSignals(False);self.update_buttons()
        if visible:QTimer.singleShot(0,self.reveal_selection)

    def reveal_selection(self):
        # Loading the detail pane can resize the branch list after the first
        # selection. Keep the active ID in sight even on a compact display.
        t=self.table
        i=t.currentRow()
        if i<0:return
        if t.rowViewportPosition(i)<0 or t.rowViewportPosition(i)+t.rowHeight(i)>t.viewport().height():
            t.scrollToItem(t.item(i,0),QAbstractItemView.PositionAtCenter)

    def changed(self):
        i=self.table.currentRow()
        if not self.session or i<0 or not self.table.item(i,0):return
        self.store_note();self.cancel()
        self.current=int(self.table.item(i,0).data(Qt.UserRole));self.detail();self.update_buttons()

    def detail(self,focus=True):
        q=self.session.get(self.current)
        self.canvas.choose(self.current,focus)
        self.clear_details();self.note.setText(q.get('note',''))
        self.identity.setText(f"ID {q['id']}")
        self.identity.setToolTip(f"Excel key   {self.index+1:04d}-{q['id']:03d}")
        self.value.setText(f"{q['angle']:.2f}°" if q.get('angle') is not None else '—')
        reason=' · '.join(q['reasons']) or ('Excluded from results' if q['state']=='Excluded' else 'No automatic warnings')
        role(self.reason,'warn' if q['state']=='Check' or any(q.get('crossed_mm',[])) else 'note')
        self.reason.setText(reason);self.reason.setToolTip(reason)
        ext=max(q.get('extension_mm') or [0.])
        x,y=q['vertex']
        self.extension.setText((f'Extension {ext:.2f} mm   ·   ' if ext else '')+f'Junction {x:.0f}, {y:.0f} px')
        self.extension.setToolTip('Source pixel coordinates. Open the angle details for full precision.')

    def update_buttons(self):
        q=self.session.get(self.current) if self.session else None
        active=self.editable()
        pending=len(self.checks())
        self.outstanding.setText(f'Next check  ·  {pending}' if pending else 'No checks left')
        self.outstanding.setToolTip(f'{pending} flagged rows in the batch. F8 goes forward, Shift+F8 goes back.')
        self.outstanding.setEnabled(bool(pending and not self.saving and (self.loaded or not self.session)))
        self.save_btn.setEnabled(bool(active and self.session.dirty))
        self.save_btn.setText('Save review' if not (self.session and self.session.dirty) else 'Save edits')
        self.undo_btn.setEnabled(bool(active and self.session.back))
        self.redo_btn.setEnabled(bool(active and self.session.forward))
        self.add.setEnabled(active)
        for b in [self.junction,self.center,self.more_edit,self.exclude_btn,self.restore_btn,self.note,self.extend_btn]:
            b.setEnabled(bool(active and q))
        self.info_btn.setEnabled(q is not None)
        self.compare_btn.setEnabled(bool(self.loaded and q and not self.readonly and not self.saving and
                                         available(self.session.original.get(self.current))))
        self.compare_btn.setToolTip('Restore the original scan to compare junctions.' if self.readonly else
            'Compare the two original junctions side by side (V)')
        self.accept_btn.setEnabled(bool(active and q and q.get('angle') is not None))

    def editable(self):
        return bool(self.session is not None and not self.saving and self.loaded and not self.readonly
                    and not (self.host.jobs.busy() and self.host.jobs.folder==self.folder))

    def show_overlay(self,v):
        self.canvas.overlay=bool(v and not self.readonly);self.canvas.update()

    def store_note(self):
        if self.editable() and self.session.get(self.current):
            v=self.note.text().strip()
            if v!=self.session.get(self.current).get('note',''):
                self.session.note(self.current,v)
                self.update_buttons()

    def cancel(self):
        self.pending='';self.first=None;self.canvas.set_pick(False);self.canvas.ruler=[];self.stop_pick.hide()
        if self.readonly:self.hint.setText('Read-only preview. The original scan is missing or has changed.')
        else:self.hint.setText('Rose pointer · junction      Blue dashes · extension      Amber · check')
        role(self.hint,'warn' if self.readonly else 'note')

    def begin(self,mode):
        if not self.editable() or (mode!='add' and self.current is None):return
        self.store_note();self.cancel()
        self.pending=mode;self.stop_pick.show();self.canvas.set_pick(True);self.canvas.setFocus()
        self.fits.setChecked(True)
        if mode=='add':self.canvas.fit()
        self.hint.setText('Select the visible inner junction.' if mode!='c' else 'Select the center of the 10 mm circle.')
        if mode=='guide':
            self.hint.setText('1 of 4   ·   Select a point on the first inner edge, a little before its cut end.')
            self.canvas.ruler=[]
        role(self.hint,'tag')

    def pick(self,x,y):
        if not self.pending or not self.editable():return
        if self.pending=='guide':
            if not (0<=x<self.session.doc['size'][0] and 0<=y<self.session.doc['size'][1]):return
            self.canvas.ruler.append([x,y])
            k=len(self.canvas.ruler)
            self.canvas.update()
            if k<4:
                self.hint.setText(['','2 of 4   ·   Pick the same edge at its cut end.',
                    '3 of 4   ·   Select a point on the other inner edge before its cut end.',
                    '4 of 4   ·   Pick the second edge at its cut end.'][k])
                return
            try:self.session.extend(self.current,self.canvas.ruler)
            except ValueError as e:
                self.canvas.ruler=[];self.hint.setText(str(e)+' Start again.');role(self.hint,'warn');return
            self.check_edit(self.current)
            self.cancel();self.filter(False,False);self.refresh(self.current);return
        if self.pending=='add':
            if not (0<=x<self.session.doc['size'][0] and 0<=y<self.session.doc['size'][1]):return
            self.first=[x,y];self.canvas.ruler=[self.first];self.pending='addc'
            self.hint.setText('Now choose the circle center. The radius stays at 5 mm.')
            self.canvas.update();return
        q=self.session.get(self.current)
        try:
            if self.pending=='addc':
                k=self.session.move(None,self.first,[x,y])
            else:
                k=self.session.move(self.current,[x,y] if self.pending=='p' else q['vertex'],
                                    [x,y] if self.pending=='c' else q['center'])
        except ValueError as e:
            self.hint.setText(str(e));role(self.hint,'warn');return
        self.check_edit(k)
        self.cancel();self.filter(False,False);self.refresh(k,focus=False)
        self.canvas.update()

    def check_edit(self,k):
        """Display the same crossing check the saved review will use."""
        q=self.session.get(k)
        if self.ray_cache is None:
            view,_=prepare(self.canvas.rgb,self.session.r,stored=self.session.doc.get('profile',{}))
            self.ray_cache=edge_image(view,self.session.r)
        score,rr,factor,th,_=self.ray_cache
        mask=clean(score,rr,q.get('threshold') or th)
        check_rays(q,mask,factor,self.session.r)
        if any(q['crossed_mm']):q['state']='Check'

    def advance(self,action):
        if not self.editable() or self.current is None:return
        self.store_note();self.cancel()
        i=self.table.currentRow()
        try:action(self.current)
        except ValueError as e:warning(self,e);return
        records=self.filtered()
        if any(q['id']==self.current for q in records):i+=1
        self.refresh(records[min(i,len(records)-1)]['id'] if records else None)

    def accept(self):
        if self.session and self.accept_btn.isEnabled():self.advance(self.session.accept)

    def exclude(self):
        if self.session:self.advance(self.session.exclude)

    def restore(self):
        if self.editable() and self.current:
            self.cancel();self.session.restore(self.current);self.refresh(self.current)

    def history(self,redo=False):
        if not self.editable():return
        self.cancel()
        k=self.session.redo() if redo else self.session.undo()
        if k is not None:
            if not any(q['id']==k for q in self.filtered()):self.filter(False,False)
            self.refresh(k)
    def undo(self):self.history()
    def redo(self):self.history(True)

    def compare(self):
        if not self.compare_btn.isEnabled() or not self.session or not self.current:return
        self.cancel()
        dialog=CompareDialog(self)
        try:dialog.exec()
        finally:dialog.deleteLater()

    def details(self):
        if not self.session or self.current is None:return
        q=self.session.get(self.current);o=self.session.original.get(self.current,{})
        def val(v,s='°'):return f'{v:.3f}{s}' if v is not None else '—'
        def xy(v):return ' / '.join(f'{x:.2f}' for x in v)+' px'
        fields=[('Current result',val(q.get('angle'))),('Method',q['method']),
               ('Junction X / Y',xy(q['vertex'])),('Center X / Y',xy(q['center'])),
               ('Radius',val(self.session.r,' px')+'   ·   5 mm'),
               ('Initial result',val(o.get('angle'))),('Visible junction',val(o.get('visible_angle'))),
               ('Clear tangents',val(o.get('clear_angle'))),('Edge contact',val(o.get('contact_angle'))),
               ('Extension lengths',' / '.join(val(v,' mm') for v in q['extension_mm']) or '—'),
               ('Crossed tissue',' / '.join(val(v,' mm') for v in q.get('crossed_mm',[])) or '—'),
               ('Extension spread',val(o.get('spread')))]
        dialog=QDialog(self);dialog.setWindowTitle(f"Branch {q['id']}");dialog.setMinimumWidth(405)
        layout=box(True,dialog,20,10);layout.addWidget(label(f"Branch {q['id']}",'section'))
        for k,v in fields:layout.addLayout(row(label(k,'sub'),None,label(v)))
        if q.get('reasons'):layout.addWidget(label(' · '.join(q['reasons']),'warn',True))
        layout.addLayout(row(None,button('Done',dialog.accept,'primary')));dialog.exec()

    def edits(self):
        if not self.editable() or not self.current:return
        menu=QMenu(self);acts={}
        for v in (VISIBLE,CLEAR,ZERO):acts[menu.addAction('Use '+v.lower())]=v
        menu.addSeparator();manual=menu.addAction('Enter pixel coordinates…')
        action=menu.exec(self.more_edit.mapToGlobal(self.more_edit.rect().bottomLeft()))
        if not action:return
        try:
            if action==manual:
                q=self.session.get(self.current)
                dlg=QDialog(self);dlg.setWindowTitle('Edit coordinates')
                l=box(True,dlg,16)
                l.addWidget(label('Source image pixels','section'))
                widgets=[]
                for k,v in zip(['Junction X','Junction Y','Center X','Center Y'],[*q['vertex'],*q['center']]):
                    w=QDoubleSpinBox();w.setRange(-99999,999999);w.setDecimals(3);w.setValue(v);w.setAccessibleName(k)
                    widgets.append(w);l.addLayout(row(label(k),None,w))
                l.addLayout(row(button('Cancel',dlg.reject),button('Apply',dlg.accept,'primary')))
                if not dlg.exec():return
                v=[w.value() for w in widgets];self.session.move(self.current,v[:2],v[2:])
            else:self.session.choose(self.current,acts[action])
            self.check_edit(self.current)
            self.filter(False,False);self.refresh(self.current)
        except ValueError as e:warning(self,e)

    def save(self):
        if not self.editable() or not self.dirty():return
        self.cancel()
        work=self.session.payload();folder=self.folder;k=self.current
        self.saving=True;self.update_buttons();self.work.setEnabled(False)
        self.hint.setText('Saving a new image and updating the workbook…')
        def done(d):
            self.saving=False;self.work.setEnabled(True)
            self.session=Review(d);self.docs[d['key']]=d
            self.describe_scan(self.index)
            self.refresh(k,focus=False);self.cancel()
            self.hint.setText(f"Saved revision {d['revised']}. The automatic result is preserved.")
            self.host.update_recent()
        def fail(msg):
            self.saving=False;self.work.setEnabled(True);self.update_buttons();self.cancel()
            warning(self,msg,'Review was not saved')
        self.host.tasks.start(lambda:commit(folder,work),done,fail)

    def excel(self):
        if not self.folder:return
        if not (self.folder/BOOK).exists():warning(self,'No workbook yet. Use Rebuild Excel in the menu.');return
        if not launch_path(self.folder/BOOK):warning(self,'Choose an application for .xlsx files in Windows.')

    def more(self):
        if not self.folder:return
        menu=QMenu(self)
        folder=menu.addAction('Show results folder')
        go=menu.addAction('Go to branch…    Ctrl+G')
        go.setEnabled(bool(self.session and self.loaded))
        image=menu.addAction('Open full-resolution PNG')
        source=menu.addAction('Open original scan')
        menu.addSeparator()
        rebuild_btn=menu.addAction('Rebuild Excel')
        resume=menu.addAction('Resume batch or retry failed scans')
        image.setEnabled(self.session is not None)
        state=read_json(self.folder/'status.json',{})
        resume.setEnabled(not self.host.jobs.busy() and (state.get('state')!='Complete' or state.get('counts',{}).get('errors',0)>0))
        rebuild_btn.setEnabled(not self.host.jobs.busy() and not self.saving)
        act=menu.exec(self.actions.mapToGlobal(self.actions.rect().bottomLeft()))
        if act==folder:launch_path(self.folder)
        elif act==go:self.goto()
        elif act==image:launch_path(self.folder/self.session.doc['file'])
        elif act==source:launch_path(self.cfg['images'][self.index]['path'])
        elif act==rebuild_btn:
            if not self.leave():return
            try:rebuild(self.folder);self.hint.setText('Workbook rebuilt from saved measurements.')
            except Exception as e:warning(self,e)
        elif act==resume and self.leave():self.host.resume_batch(self.folder)
