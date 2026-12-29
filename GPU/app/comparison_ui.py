"""Linked, read-only views of the two original junction conventions."""
from copy import deepcopy
import numpy as np
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QWidget,QDialog,QCheckBox
from canvas import Canvas
from theme import box,row,button,label,rule,command
from engine import apply_method,VISIBLE,CLEAR

def available(q):
    return bool(q and q.get('visible_angle') is not None and q.get('clear_angle') is not None
                and q.get('clear_vertex') and q.get('fitted_center'))

def wide(q):
    return (q['state']!='Excluded' and (max(q.get('visible_angle') or 0.,q.get('clear_angle') or 0.,
                   q.get('angle') or 0.)>=85. or
            (available(q) and abs(q['clear_angle']-q['visible_angle'])>=3.)))

class Pane(Canvas):
    """Share pixels and transform only. Never send a selection to the editor."""
    def __init__(self,source,owner):
        super().__init__()
        self.owner=owner
        self.rgb=source.rgb;self.thumb=source.thumb;self.dark=source.dark
        self.r=source.r
        self._mode='manual'
        self.setMinimumSize(250,235)
        self.setAccessibleDescription('Read-only fit. Wheel to zoom, drag to pan. The two views move together.')

    def sync(self):
        for other in self.owner.views:
            if other is self:continue
            other.anchor=self.anchor.copy()
            other.zoom=self.zoom
            other.update()
        self.owner.mode='manual'

    def zoom_by(self,k,where=None):
        super().zoom_by(k,where);self.sync()

    def mouseMoveEvent(self,e):
        super().mouseMoveEvent(e)
        if self._moving:self.sync()

    def keyPressEvent(self,e):
        if e.key() in (Qt.Key_0,Qt.Key_F):self.owner.full();return
        if e.key()==Qt.Key_Escape:self.owner.reject();return
        super().keyPressEvent(e)
        if e.key() in (Qt.Key_Up,Qt.Key_Down):self.sync()

class CompareDialog(QDialog):
    def __init__(self,review):
        super().__init__(review)
        self.setWindowTitle('Compare junctions')
        self.setMinimumSize(690,505)
        self.mode='full'
        self.views=[];self.metrics=[];self.coords=[]
        self.r=review.session.r
        self.scan=review.session.doc['key']
        self.entries=[review.session.original.get(q['id']) for q in review.filtered()]
        self.entries=[q for q in self.entries if available(q)]
        self.index=next(i for i,q in enumerate(self.entries) if q['id']==review.current)
        root=box(True,self,20,10)
        self.title=label('','section')
        self.prev=button('',lambda:self.step(-1),'ghost','back','Previous comparable branch (Left)',True)
        self.next=button('',lambda:self.step(1),'ghost','next','Next comparable branch (Right)',True)
        self.zoom=button('Junction',self.closeup,'','cross','Zoom to junctions (J)',True)
        self.fit=button('Fit',self.full,'','fit','View both fits (F)',True)
        self.over=QCheckBox('Overlay');self.over.setChecked(True)
        self.over.toggled.connect(self.overlay)
        root.addLayout(row(self.title,None,self.prev,self.next,6,self.fit,self.zoom,5,self.over,gap=4))
        self.caption=label('','sub',True)
        root.addWidget(self.caption)
        root.addWidget(rule())
        panels=box(False,spacing=14)
        root.addLayout(panels,1)
        for name in (VISIBLE,CLEAR):
            pane=QWidget();column=box(True,pane,0,7)
            metric=label('','metric');self.metrics.append(metric)
            column.addLayout(row(label(name,'section'),None,metric))
            canvas=Pane(review.canvas,self)
            canvas.setAccessibleName(name+' original fit')
            self.views.append(canvas)
            column.addWidget(canvas,1)
            coord=label('','note',True);self.coords.append(coord)
            column.addWidget(coord);panels.addWidget(pane,1)
        root.addWidget(rule())
        root.addLayout(row(label('Original automatic fits only. Pan or zoom either view. This comparison leaves your review unchanged.','note',True),
                           button('Done',self.accept,'primary')))
        for key,fn in [('F',self.full),('0',self.full),('J',self.closeup),('Space',self.over.toggle),
                       ('Left',lambda:self.step(-1)),('Right',lambda:self.step(1))]:
            command(self,key,fn)
        self.resize(max(715,min(1140,review.window().width()-38)),max(530,min(765,review.window().height()-40)))
        self.show_fit()

    def show_fit(self):
        original=self.entries[self.index]
        key=f"{self.scan}-{original['id']:03d}"
        self.title.setText('Compare   ·   '+key)
        self.prev.setEnabled(self.index>0)
        self.next.setEnabled(self.index+1<len(self.entries))
        delta=original['clear_angle']-original['visible_angle']
        shift=np.linalg.norm(np.subtract(original['observed'],original['clear_vertex']))*5/self.r
        self.caption.setText(f"Clear minus visible   {delta:+.2f}°     ·     Junction shift   {shift:.3f} mm     ·     Same 10 mm circle")
        labels=['Visible inner fork','Projected intersection']
        for j,(canvas,method) in enumerate(zip(self.views,(VISIBLE,CLEAR))):
            q=apply_method(deepcopy(original),method,self.r)
            canvas.items=[q];canvas.current=q['id']
            self.metrics[j].setText(f"{q['angle']:.2f}°")
            x,y=q['vertex']
            self.coords[j].setText(f"{labels[j]}   ·   {x:.1f}, {y:.1f} px")
        if self.mode=='manual':self.mode='full'
        self.frame()

    def step(self,k):
        if 0<=self.index+k<len(self.entries):
            self.index+=k;self.show_fit()

    def full(self):
        self.mode='full';self.frame()

    def closeup(self):
        self.mode='near';self.frame()

    def frame(self):
        if self.mode=='manual' or len(self.views)!=2:return
        original=self.entries[self.index]
        points=np.asarray([original['observed'],original['clear_vertex']])
        r=self.r
        if self.mode=='near':
            a=points.min(0)-r*.54;b=points.max(0)+r*.54
        else:
            center=np.array(original['fitted_center'])
            a=np.minimum(points.min(0)-r*.43,center-r*1.2)
            b=np.maximum(points.max(0)+r*.43,center+r*1.2)
        z=min((min(v.width() for v in self.views)-18)/(b[0]-a[0]),
              (min(v.height() for v in self.views)-18)/(b[1]-a[1]))
        for v in self.views:
            v.anchor=(a+b)/2;v.zoom=z;v.update()

    def overlay(self,enabled):
        for v in self.views:v.overlay=enabled;v.update()

    def resizeEvent(self,e):
        super().resizeEvent(e)
        QTimer.singleShot(0,self.frame)

    def showEvent(self,e):
        super().showEvent(e);QTimer.singleShot(0,self.frame)
