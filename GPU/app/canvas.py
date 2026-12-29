"""Interactive calibrated specimen view with reversible point picking."""
from __future__ import annotations
import math
import numpy as np
import cv2
from PySide6.QtCore import Qt,Signal,QPointF,QRectF,QSize
from PySide6.QtWidgets import QWidget,QSizePolicy
from PySide6.QtGui import QImage,QPainter,QPen,QBrush,QColor,QFont,QPolygonF,QPainterPath
from theme import C,svg

def as_image(a):
    return QImage(a.data,a.shape[1],a.shape[0],a.strides[0],QImage.Format_RGB888)

def pt(v):return QPointF(float(v[0]),float(v[1]))

def pen(color,width=1.,style=Qt.SolidLine):
    p=QPen(QColor(color),float(width),style,Qt.RoundCap,Qt.RoundJoin)
    return p


class Specimen(QWidget):
    """A small diagram of the actual 10 mm measurement geometry."""
    def __init__(self):
        super().__init__()
        self.setFixedSize(206,118)
        self.setAccessibleName('Branch with an inscribed 10 millimeter circle and a junction pointer')

    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
        bg=C['selected'];fg=C['action'];hint=C['rose']
        art=svg(f'''<ellipse cx="105" cy="60" rx="77" ry="52" fill="{bg}" opacity=".43"/>
        <g stroke="{fg}" stroke-linecap="round" fill="none">
          <path d="M145 13Q137 48 143 109" stroke-width="6.6"/>
          <path d="M140 96C110 85 78 64 53 17" stroke-width="5.5"/>
          <path d="M137 91L78 41M137 91L136 39" stroke-width="1" opacity=".75"/>
          <circle cx="110" cy="42" r="25.5" stroke-width="1.8"/>
          <path d="M85 42H135M85 38V46M135 38V46" stroke-dasharray="3 3" stroke-width="1.3"/>
          <path d="M125 79L133 84L133 75" stroke-width="3.5" stroke="{hint}"/>
        </g>''',206,118)
        art.render(p)
        f=QFont('Segoe UI');f.setPixelSize(11);f.setWeight(QFont.DemiBold);p.setFont(f)
        p.setPen(QColor(fg));p.drawText(QRectF(83,22,55,17),Qt.AlignCenter,'10 mm')
        p.end()


class Canvas(QWidget):
    picked=Signal(float,float)
    selected=Signal(int)
    scaleChanged=Signal(float)
    cancelled=Signal()
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setMinimumSize(210,220)
        self.setFocusPolicy(Qt.StrongFocus);self.setMouseTracking(True)
        self.setAccessibleName('Specimen image')
        self.setAccessibleDescription('Wheel to zoom, drag to pan. Select a numbered branch or use the table.')
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
        self.rgb=None;self.thumb=None;self.overlay=True;self.dark=True
        self.items=[];self.current=0;self.r=0.;self.zoom=1.;self.anchor=np.zeros(2)
        self._mode='all';self._picking=False;self._grab=None;self._moving=False
        self.ruler=[];self.guide=None;self.caption='Choose a scan to inspect'
        self.preview=None

    def set_image(self,rgb,r=0.,items=None):
        self.rgb=rgb
        self.thumb=None
        self.items=items if items is not None else []
        self.r=r;self.current=0;self.ruler=[];self.guide=None
        if rgb is not None:
            h,w=rgb.shape[:2]
            if max(w,h)>2600:
                factor=2400/max(w,h)
                self.thumb=cv2.resize(rgb,(round(w*factor),round(h*factor)),interpolation=cv2.INTER_AREA)
            self.dark=bool(np.median(rgb[::max(1,h//50),::max(1,w//50)])<130)
        self.fit()

    def set_pick(self,active):
        self._picking=bool(active)
        self.setCursor(Qt.CrossCursor if active else Qt.OpenHandCursor)
        self.guide=None;self.update()

    def center(self):return np.array([self.width(),self.height()])*.5

    def xy(self,p):
        return self.center()+(np.array(p)-self.anchor)*self.zoom

    def image_point(self,v):
        return self.anchor+(v-self.center())/self.zoom

    def full_rect(self):
        h,w=self.rgb.shape[:2]
        a=np.array([-.5,-.5]);b=np.array([w-.5,h-.5])
        for item in self.items:
            if item.get('angle') and item['state']!='Excluded':
                c=np.array(item['center']);a=np.minimum(a,c-self.r*1.08);b=np.maximum(b,c+self.r*1.08)
        return a,b

    def fit_bounds(self,a,b):
        self.anchor=(a+b)*.5
        self.zoom=max(.003,min((self.width()-18)/max(1.,float(b[0]-a[0])),
                               (self.height()-18)/max(1.,float(b[1]-a[1]))))
        self.scaleChanged.emit(self.zoom);self.update()

    def fit(self):
        self._mode='all'
        if self.rgb is None:self.update();return
        self.fit_bounds(*self.full_rect())

    def item(self):
        return next((q for q in self.items if q['id']==self.current),None)

    def branch(self):
        q=self.item()
        if not q:return
        c=np.array(q['center']);p=np.array(q['vertex'])
        a=np.minimum(c-self.r*1.48,p-self.r*.78)
        b=np.maximum(c+self.r*1.48,p+self.r*.78)
        self._mode='branch';self.fit_bounds(a,b)

    def choose(self,k,focus=True):
        self.current=k
        if focus:self.branch()
        self.update()

    def zoom_by(self,k,where=None):
        if self.rgb is None:return
        self._mode='manual'
        if where is None:where=self.center()
        fixed=self.image_point(where)
        h,w=self.rgb.shape[:2]
        lo=.35*min(self.width()/w,self.height()/h)
        self.zoom=float(np.clip(self.zoom*k,max(.003,lo),16.))
        self.anchor=fixed-(where-self.center())/self.zoom
        self.scaleChanged.emit(self.zoom)
        self.update()

    def resizeEvent(self,e):
        super().resizeEvent(e)
        if self._mode=='all':self.fit()
        elif self._mode=='branch':self.branch()

    def wheelEvent(self,e):
        if not e.angleDelta().y():return
        self.zoom_by(1.22**(e.angleDelta().y()/120),np.array([e.position().x(),e.position().y()]))
        e.accept()

    def mousePressEvent(self,e):
        if e.button()==Qt.RightButton:self.cancelled.emit();return
        if self.rgb is None:return
        if e.button() in (Qt.LeftButton,Qt.MiddleButton):
            self._grab=(np.array([e.position().x(),e.position().y()]),self.anchor.copy());self._moving=False

    def mouseMoveEvent(self,e):
        if self.rgb is None:return
        v=np.array([e.position().x(),e.position().y()])
        if self._grab:
            d=v-self._grab[0]
            if np.linalg.norm(d)>3 or self._moving:
                self._moving=True;self._mode='manual'
                self.setCursor(Qt.ClosedHandCursor);self.anchor=self._grab[1]-d/self.zoom
                self.update()
        elif self._picking:self.guide=v;self.update()

    def mouseReleaseEvent(self,e):
        if not self._grab or self.rgb is None:return
        self._grab=None
        self.setCursor(Qt.CrossCursor if self._picking else Qt.OpenHandCursor)
        if self._moving:return
        v=np.array([e.position().x(),e.position().y()])
        x=self.image_point(v)
        if self._picking:self.picked.emit(float(x[0]),float(x[1]));return
        if self.items:
            def distance(a):
                p=np.array(a['vertex']);c=np.array(a['center'])
                return min(np.linalg.norm(x-p),np.linalg.norm(x-c))
            a=min(self.items,key=distance)
            if distance(a)*self.zoom<max(21,self.r*self.zoom*1.28):self.selected.emit(a['id'])

    def keyPressEvent(self,e):
        k=e.key()
        if k in (Qt.Key_Plus,Qt.Key_Equal):self.zoom_by(1.3)
        elif k==Qt.Key_Minus:self.zoom_by(1/1.3)
        elif k==Qt.Key_0:self.fit()
        elif k==Qt.Key_Escape:self.cancelled.emit()
        elif k in (Qt.Key_Left,Qt.Key_Right,Qt.Key_Up,Qt.Key_Down):
            delta={Qt.Key_Left:[-1,0],Qt.Key_Right:[1,0],Qt.Key_Up:[0,-1],Qt.Key_Down:[0,1]}[k]
            self.anchor+=np.array(delta)*24/self.zoom;self._mode='manual';self.update()
        else:super().keyPressEvent(e)

    def draw_item(self,painter,q):
        selected=q['id']==self.current
        if q['state']=='Excluded' and not selected:return
        v=self.xy(q['vertex']);c=self.xy(q['center'])
        rr=self.r*self.zoom
        if (np.maximum(v,c)+rr<0).any() or (np.minimum(v,c)-rr>np.array([self.width(),self.height()])).any():return
        ink='#65E5D5' if self.dark else '#005D62'
        amber='#FFCA79' if self.dark else '#994300'
        text='#FAFCFA' if self.dark else '#182B35'
        rose='#FF8DAC' if self.dark else '#AD124A'
        tint=amber if q['state']=='Check' else ink
        painter.save();painter.setBrush(Qt.NoBrush)
        painter.setOpacity(1. if selected or self._mode=='all' else .64)
        if q.get('angle') is None:c=v+[0.,-rr*.57]
        else:
            for g in q['guides']:
                if len(g)==2:
                    painter.setPen(pen('#81BCFF' if self.dark else '#0A4EAD',1.7,Qt.DashLine))
                    painter.drawLine(pt(self.xy(g[0])),pt(self.xy(g[1])))
            painter.setPen(pen(text,1.15 if rr>28 else .8))
            for t in q['tangents']:painter.drawLine(pt(v),pt(self.xy(t)))
            painter.setPen(pen(tint,1.75 if selected else 1.))
            painter.drawEllipse(pt(c),rr,rr)
            if rr>16. or selected:
                d=(c-v)/max(1.e-9,np.linalg.norm(c-v))
                a=np.array([-d[1],d[0]])
                tip=v+2.3*d
                painter.setPen(pen(rose,2.7 if selected else 2.))
                for sign in [-1,1]:painter.drawLine(pt(tip),pt(tip+d*10+a*sign*3.4))
        if selected and self._mode=='all':
            painter.setPen(pen(rose,2));painter.drawEllipse(pt(c),rr+4,rr+4)
        if rr>=7 or selected:
            font=QFont('Segoe UI');font.setPixelSize(round(np.clip(rr*.34,10,23)))
            font.setWeight(QFont.DemiBold);painter.setFont(font);painter.setPen(QColor(tint))
            s=str(q['id'])+(' ?' if q.get('angle') is None else '')
            painter.drawText(QRectF(c[0]-50,c[1]-17-(10 if rr>46 else 0),100,34),Qt.AlignCenter,s)
            if rr>46 and q.get('angle'):
                font.setPixelSize(15);font.setWeight(QFont.Normal)
                painter.setFont(font);painter.setPen(QColor(text))
                painter.drawText(QRectF(c[0]-60,c[1]+3,120,24),Qt.AlignCenter,f"{q['angle']:.2f}°")
        painter.restore()

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        bg=QPainterPath();bg.addRoundedRect(QRectF(self.rect()),10,10)
        p.fillPath(bg,QColor(C['canvas']));p.setClipPath(bg)
        if self.rgb is None:
            p.setPen(QColor('#DFE6E7'));p.drawText(self.rect(),Qt.AlignCenter,self.caption);p.end();return
        h,w=self.rgb.shape[:2]
        a=self.xy([-.5,-.5]);b=self.xy([w-.5,h-.5])
        img=self.thumb if self.thumb is not None and self.zoom<.21 else self.rgb
        p.setRenderHint(QPainter.SmoothPixmapTransform,self.zoom<2.1)
        target=QRectF(pt(a),pt(b)).intersected(QRectF(self.rect()))
        if not target.isEmpty():
            k=np.array([img.shape[1],img.shape[0]])/(b-a)
            f=(np.array([target.left(),target.top()])-a)*k
            size=np.array([target.width(),target.height()])*k
            p.drawImage(target,as_image(img),QRectF(f[0],f[1],size[0],size[1]))
        if self.overlay:
            for q in self.items:self.draw_item(p,q)
        if self.ruler:
            p.setPen(pen('#FF77A8',2.))
            pts=[self.xy(a) for a in self.ruler]
            for a in pts:p.drawEllipse(pt(a),4.,4.)
            for i in range(1,len(pts),2):p.drawLine(pt(pts[i-1]),pt(pts[i]))
            if len(pts)%2 and self.guide is not None:p.drawLine(pt(pts[-1]),pt(self.guide))
        if self.guide is not None and self._picking:
            p.setPen(pen('#F98DB5',1.35))
            for v in (np.array([1.,0.]),np.array([0.,1.])):
                p.drawLine(pt(self.guide-9*v),pt(self.guide+9*v))
        if self.hasFocus():
            p.setPen(pen(C['focus'],3));p.setBrush(Qt.NoBrush);p.drawPath(bg)
        p.end()
