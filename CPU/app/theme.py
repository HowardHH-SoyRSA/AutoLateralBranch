"""Shared presentation and accessible controls for the Windows desktop."""
from __future__ import annotations
from pathlib import Path
import os
import sys
from PySide6.QtCore import Qt,QSize,QRectF,QPointF,Signal
from PySide6.QtGui import QColor,QIcon,QPixmap,QPainter,QFont,QPalette,QKeySequence,QShortcut
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QApplication,QWidget,QLabel,QFrame,QHBoxLayout,QVBoxLayout,QGridLayout,
                                QPushButton,QSizePolicy,QMessageBox,QToolButton,QLineEdit,QComboBox)
PALE={'surface':'#FFFFFF','sidebar':'#F1F5F4','text':'#152C2B','detail':'#556668',
    'action':'#00695E','signal':'#994911','line':'#D9E2DF','subtle':'#F6F9F8','selected':'#D7EFEB',
    'hover':'#EDF4F2','onaction':'#FFFFFF','pressed':'#005146','danger':'#A02C42','disabled':'#859391',
    'canvas':'#111718','rose':'#B63465','focus':'#087CBE','tip':'#FFF1DF'}
DEEP={'surface':'#1B2123','sidebar':'#151B1D','text':'#ECF1F0','detail':'#ABBABC',
    'action':'#6BDAC6','signal':'#FFB878','line':'#364345','subtle':'#21292B','selected':'#1C4541',
    'hover':'#283335','onaction':'#102623','pressed':'#95E5D7','danger':'#FF9BAD','disabled':'#819091',
    'canvas':'#0D1213','rose':'#FF88A6','focus':'#87CFFF','tip':'#492F1B'}
C=PALE.copy()

GLYPH={
    'filter':'<path d="M3 5h18l-7 8v5l-4 2v-7z"/>',
    'measure':'<path d="M5 3v17h16M6 17L18 5M12 10a9 9 0 0 1 3 7"/><circle cx="5" cy="20" r="1.3"/>',
    'review':'<rect x="4" y="3" width="16" height="18" rx="3"/><path d="m8 9 2 2 5-5 M8 16h8"/>',
    'train':'<rect x="5" y="5" width="14" height="14" rx="3"/><path d="M9 2v3m6-3v3m-6 14v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3M9 9h6v6H9z"/>',
    'folder':'<path d="M3 7V5a2 2 0 0 1 2-2h5l3 3h6a2 2 0 0 1 2 2v11a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V7Zm0 2h18"/>',
    'photo':'<rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="8" cy="9" r="1.4"/><path d="m4 17 5-4 3 2 4-5 5 6"/>',
    'help':'<circle cx="12" cy="12" r="9"/><path d="M9 9a3 3 0 1 1 4.5 2.6q-1.5.8-1.5 2.4m0 3h.01"/>',
    'add':'<path d="M5 12h14M12 5v14"/>',
    'minus':'<path d="M5 12h14"/>',
    'close':'<path d="m6 6 12 12m0-12L6 18"/>',
    'ruler':'<path d="m3 15 12-12 6 6L9 21zM7 11l3 3m0-6 2 2m1-5 3 3"/>',
    'pause':'<path d="M8 5v14M16 5v14" stroke-width="3.5"/>',
    'go':'<path d="M5 12h14m-6-6 6 6-6 6"/>',
    'accept':'<path d="m4 13 5 5L20 6"/>',
    'back':'<path d="m14 6-6 6 6 6"/>',
    'next':'<path d="m10 6 6 6-6 6"/>',
    'save':'<path d="M4 14v5a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-5M12 3v13m-5-5 5 5 5-5"/>',
    'sheet':'<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18M9 9v11m6-11v11M3 14h18"/>',
    'fit':'<path d="M4 10V4h6m4 0h6v6M4 14v6h6m4 0h6v-6"/>',
    'cross':'<circle cx="12" cy="12" r="7"/><path d="M12 2v5m0 10v5M2 12h5m10 0h5"/>',
    'rotate':'<path d="M4 12a8 8 0 1 0 3-6M3 3v6h6"/>',
    'clock':'<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>',
    'undo':'<path d="M3 10h11a6 6 0 1 1 0 12H9M9 4l-6 6 6 6"/>',
    'redo':'<path d="M21 10H10a6 6 0 1 0 0 12h5M15 4l6 6-6 6"/>',
    'menu':'<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
    'edit':'<path d="m5 14 12-12 5 5-12 12-7 2zM14 5l5 5"/>',
    'eye':'<path d="M2 12q10-15 20 0-10 15-20 0Z"/><circle cx="12" cy="12" r="3"/>',
    'alert':'<path d="M12 3 2 20h20zM12 9v5m0 3h.01"/>',
    'branch':'<path d="M17 3v18M17 17Q9 15 5 5"/><circle cx="11" cy="7" r="3"/>',
}
def svg(body,w,h):
    return QSvgRenderer(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}">{body}</svg>'.encode())

def icon(name,color=None,sz=18):
    if not name:return QIcon()
    ink=color or C['text']
    r=svg(f'<g fill="none" stroke="{ink}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{GLYPH[name]}</g>',24,24)
    pm=QPixmap(sz*3,sz*3);pm.fill(Qt.transparent)
    p=QPainter(pm);r.render(p);p.end();pm.setDevicePixelRatio(3.)
    a=QIcon(pm);a.addPixmap(pm,QIcon.Active);a.addPixmap(pm,QIcon.Selected)
    return a


def install_theme(app,choice='system'):
    if app.platformName() in ('offscreen','minimal'):
        from PySide6.QtGui import QFontDatabase
        for fn in ('segoeui.ttf','seguisb.ttf','segoeuib.ttf','msyh.ttc','msyhbd.ttc'):
            QFontDatabase.addApplicationFont(str(Path(os.environ.get('WINDIR',r'C:\Windows'))/'Fonts'/fn))
    dark=choice=='dark' or (choice=='system' and app.styleHints().colorScheme()==Qt.ColorScheme.Dark)
    C.update(DEEP if dark else PALE)
    app.setStyle('Fusion')
    p=app.palette()
    for token,k in [('Window','surface'),('Base','surface'),('Button','surface'),('Text','text'),
                    ('ButtonText','text'),('WindowText','text'),('AlternateBase','subtle'),
                    ('Highlight','selected'),('HighlightedText','text'),('PlaceholderText','detail'),
                    ('ToolTipBase','surface'),('ToolTipText','text'),('Link','action')]:
        p.setColor(getattr(QPalette.ColorRole,token),QColor(C[k]))
    app.setPalette(p)
    f=QFont('Segoe UI');f.setPixelSize(14);app.setFont(f)
    sheet="""
    QWidget {color:@text; selection-color:@text; selection-background-color:@selected;}
    QMainWindow, QDialog, QMessageBox {background:@surface;}
    QWidget#main, QStackedWidget, QFrame#surface {background:@surface;}
    QFrame#sidebar {background:@sidebar; border:0px; border-right:1px solid @line;}
    QFrame#bar {background:@subtle;border:1px solid @line;border-radius:13px;}
    QFrame#panel {background:@surface;border:1px solid @line;border-radius:13px;}
    QFrame#rule {background:@line; border:0px;}
    QFrame#inspector {background:@subtle;border:1px solid @line;border-radius:12px;}
    QLabel {background:transparent;}
    QLabel[role="title"] {font-size:26px;font-weight:650;letter-spacing:-.6px;}
    QLabel[role="brand"] {font-size:18px;font-weight:650;letter-spacing:-.3px;}
    QLabel[role="section"] {font-size:17px;font-weight:600;}
    QLabel[role="metric"] {font-size:28px;font-weight:600;color:@action;}
    QLabel[role="note"] {font-size:13px;color:@detail;}
    QLabel[role="sub"] {color:@detail;}
    QLabel[role="tag"] {font-size:13px;color:@action;font-weight:600;}
    QLabel[role="warn"] {font-size:13px;color:@signal;font-weight:600;}
    QLabel[role="navhead"] {font-size:13px;color:@detail;font-weight:600;}
    QPushButton {font-size:14px;background:@surface;border:1px solid @line;
                 border-radius:8px;padding:6px 12px;min-height:20px;font-weight:500;}
    QPushButton:hover {background:@hover;}
    QPushButton[role="primary"] {background:@action;color:@onaction;border-color:@action;font-weight:600;}
    QPushButton[role="primary"]:hover {background:@pressed;}
    QPushButton[role="subtle"],QPushButton[role="ghost"] {background:transparent;border-color:transparent;color:@action;}
    QPushButton[role="subtle"]:hover,QPushButton[role="ghost"]:hover {background:@hover;}
    QPushButton[role="ghost"] {color:@text;padding:5px 8px;}
    QPushButton[role="nav"],QPushButton[role="recent"] {background:transparent;border-color:transparent;
                text-align:left;padding:8px 11px;font-size:15px;}
    QPushButton[role="recent"] {font-size:13px;color:@detail;padding:6px 7px;}
    QPushButton[role="nav"]:hover,QPushButton[role="recent"]:hover {background:@hover;}
    QPushButton:pressed,QPushButton:checked,QPushButton[role="nav"]:checked {background:@selected;color:@action;border-color:transparent;font-weight:600;}
    QPushButton[role="danger"] {color:@danger;}
    QPushButton[mini="true"] {padding:4px 7px;font-size:13px;}
    QPushButton:disabled,QPushButton[role="primary"]:disabled {background:@subtle;color:@disabled;border:1px solid @line;}
    QComboBox,QLineEdit,QSpinBox,QDoubleSpinBox,QTextEdit {background:@surface;border:1px solid @line;
                border-radius:7px;padding:6px 8px;min-height:20px;selection-background-color:@selected;}
    QComboBox {padding-right:24px;}
    QComboBox::drop-down {subcontrol-origin:border;subcontrol-position:top right;width:24px;border:none;}
    QComboBox QAbstractItemView {background:@surface; color:@text;padding:4px;border:1px solid @line;}
    QComboBox QAbstractItemView::item {min-height:26px}
    QSpinBox,QDoubleSpinBox {padding:5px 23px 5px 8px;}
    QSpinBox::up-button,QDoubleSpinBox::up-button,QSpinBox::down-button,QDoubleSpinBox::down-button {
        subcontrol-origin:border;width:21px;height:15px;border:0;background:transparent;}
    QSpinBox::up-button,QDoubleSpinBox::up-button {subcontrol-position:top right;margin-top:1px;}
    QSpinBox::down-button,QDoubleSpinBox::down-button {subcontrol-position:bottom right;margin-bottom:1px;}
    QWidget:disabled {color:@disabled;}
    QCheckBox {spacing:7px;}
    QListWidget,QTableWidget,QListView,QTableView {background:@surface;alternate-background-color:@subtle;
                border:1px solid @line;border-radius:9px;padding:2px;outline:none;gridline-color:@line;}
    QTableWidget::item,QListWidget::item {border:0;padding-left:6px;padding-right:4px;}
    QTableWidget::item:selected,QListWidget::item:selected {background:@selected;color:@text;}
    QHeaderView {border:0;background:@subtle;}
    QHeaderView::section {background:@subtle;border:0;border-bottom:1px solid @line;color:@detail;
                font-size:13px;font-weight:600;padding:7px 6px;}
    QMenu {border:1px solid @line;background:@surface;color:@text;padding:5px;}
    QMenu::item {padding:6px 22px 6px 16px;}
    QMenu::item:selected {background:@selected;color:@text;}
    QMenu::separator {height:1px;background:@line;margin:4px 6px;}
    QProgressBar {background:@line;border:none;border-radius:4px;min-height:8px;max-height:8px;}
    QProgressBar::chunk {background:@action;border-radius:4px;}
    QToolTip {background:@surface;color:@text;border:1px solid @line;padding:5px;}
    QScrollArea {border:0;background:@surface;}
    QSplitter::handle {background:transparent;}
    QSplitter::handle:hover {background:@line;border-radius:3px;}
    QPushButton:focus,QComboBox:focus,QSpinBox:focus,QDoubleSpinBox:focus,QTableWidget:focus,QListWidget:focus,QLineEdit:focus {
                border:2px solid @focus;}
    QPushButton[role="primary"]:focus,QPushButton[role="nav"]:focus,QPushButton[role="ghost"]:focus {
                border:2px solid @focus;}
    """
    for k in sorted(C,key=len,reverse=True):sheet=sheet.replace('@'+k,C[k])
    app.setStyleSheet(sheet)


def role(w,name):
    w.setProperty('role',name)
    w.style().unpolish(w);w.style().polish(w)
    return w


def label(text='',kind='',wrap=False):
    l=QLabel()
    l.setTextFormat(Qt.PlainText);l.setText(text)
    if kind:l.setProperty('role',kind)
    if wrap:
        l.setWordWrap(True)
        l.setMinimumWidth(40)
        l.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Preferred)
    return l


def button(title,action=None,kind='',symbol=None,tip='',mini=False):
    b=QPushButton(title)
    b.setAutoDefault(False)
    if kind:b.setProperty('role',kind)
    if mini:b.setProperty('mini',True)
    if symbol:
        col='onaction' if kind=='primary' else ('action' if kind in ('subtle','nav') else 'text')
        b.setIcon(icon(symbol,C[col]));b.setIconSize(QSize(17,17) if mini else QSize(19,19))
    if tip:b.setToolTip(tip)
    b.setAccessibleName(title.replace('&','').replace('…','') or tip)
    b.setCursor(Qt.PointingHandCursor)
    if action:b.clicked.connect(lambda *_:action())
    return b


def box(vertical=True,parent=None,margin=0,spacing=10):
    b=(QVBoxLayout if vertical else QHBoxLayout)(parent)
    if isinstance(margin,int):margin=(margin,)*4
    b.setContentsMargins(*margin);b.setSpacing(spacing)
    return b


def row(*controls,gap=8):
    b=box(False,spacing=gap)
    elastic=any(isinstance(a,QLabel) and a.wordWrap() for a in controls)
    for a in controls:
        if a is None:
            if not elastic:b.addStretch()
        elif isinstance(a,int):b.addSpacing(a)
        elif isinstance(a,QWidget):b.addWidget(a,1 if isinstance(a,QLabel) and a.wordWrap() else 0)
        else:b.addLayout(a)
    return b


def panel(kind='bar',margin=16,spacing=10):
    w=QFrame();w.setObjectName(kind)
    return w,box(True,w,margin,spacing)


def rule():
    w=QFrame();w.setObjectName('rule');w.setFixedHeight(1)
    return w


def combo(name,minw=80):
    w=QComboBox();w.setAccessibleName(name)
    w.setMinimumWidth(minw)
    w.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
    w.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    return w


def warning(parent,message,title='BranchAngle'):
    dialog=QMessageBox(parent)
    dialog.setWindowTitle(title);dialog.setTextFormat(Qt.PlainText)
    dialog.setText(str(message));dialog.setIcon(QMessageBox.Warning);dialog.exec()


def command(w,seq,fn,children=True):
    key=QShortcut(QKeySequence(seq),w)
    key.activated.connect(fn)
    if children:key.setContext(Qt.WidgetWithChildrenShortcut)
    return key


def sameheight(widgets):
    for w in widgets:w.setMinimumHeight(36)
