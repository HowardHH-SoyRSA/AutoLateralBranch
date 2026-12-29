"""BranchAngle for Windows. All analysis and training workers are local."""
from __future__ import annotations
import os,sys,argparse,traceback
from pathlib import Path
if '--self-test' in sys.argv:os.environ['QT_QPA_PLATFORM']='offscreen'
from PySide6.QtCore import Qt,QTimer,QUrl,QSize
from PySide6.QtGui import QIcon,QPixmap,QFontMetrics,QCloseEvent
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QFrame,QStackedWidget,QFileDialog,
        QMessageBox,QMenu,QDialog,QTextBrowser,QSizePolicy,QLabel)
from common import HOME,VERSION,RUNS,DEFAULT_MODEL,read_json,save_json,timestamp
from theme import C,icon,label,button,row,box,panel,role,rule,command,warning,install_theme
from desktop import Jobs,Tasks,log,launch_path
from batch import load_config,BOOK
from measure_ui import MeasurePage
from review_ui import ReviewPage
from train_ui import TrainPage

PREFS=RUNS/'preferences.json'
NAV=[('Measure','measure'),('Review','review'),('Train','train')]


class Window(QMainWindow):
    def __init__(self,pref_path=PREFS):
        super().__init__()
        self.setObjectName('window');self.setWindowTitle('BranchAngle GPU')
        self.setWindowIcon(icon('branch',C['action'],39))
        self.pref_path=pref_path
        try:self.prefs=read_json(pref_path,{})
        except (ValueError,OSError):self.prefs={}
        self.jobs=Jobs(self);self.tasks=Tasks(self)
        self.closing=False;self.alerting=False
        self.setMinimumSize(840,640);self.resize(1240,807)
        self.central=QWidget();self.central.setObjectName('main');self.setCentralWidget(self.central)
        root=box(False,self.central,0,0)
        self.side=QFrame();self.side.setObjectName('sidebar');self.side.setFixedWidth(218)
        sidebar=box(True,self.side,(14,21,14,16),5)
        self.logo=label();self.logo.setPixmap(self.windowIcon().pixmap(39,39));self.logo.setFixedSize(40,40)
        sidebar.addLayout(row(5,self.logo,label('BranchAngle','brand'),None,gap=8));sidebar.addSpacing(17)
        self.nav=[];self.mini=[]
        content=QWidget();right=box(True,content,0,0)
        self.compact=QFrame();self.compact.setObjectName('sidebar')
        line=box(False,self.compact,(10,6,10,6),4)
        for i,(title,glyph) in enumerate(NAV):
            big=button(title,lambda i=i:self.navigate(i),'nav',glyph,tip=title+f'   Ctrl+{i+1}')
            big.setCheckable(True)
            self.nav.append(big);sidebar.addWidget(big)
            small=button(title,lambda i=i:self.navigate(i),'ghost',glyph)
            small.setCheckable(True)
            self.mini.append(small);line.addWidget(small)
        self.open=button('Open results…',self.browse_results,'nav','folder')
        sidebar.addSpacing(6);sidebar.addWidget(self.open)
        sidebar.addSpacing(13);sidebar.addWidget(rule());sidebar.addSpacing(9)
        sidebar.addLayout(row(7,label('Recent','navhead'),None))
        self.recent=box(True,spacing=4);sidebar.addLayout(self.recent)
        sidebar.addStretch()
        self.worker_stat=button('',self.show_job,'recent','clock');self.worker_stat.hide()
        sidebar.addWidget(self.worker_stat)
        sidebar.addWidget(rule());sidebar.addSpacing(6)
        sidebar.addWidget(button('Guide',self.guide,'recent','help','Open the local user guide (F1)'))
        sidebar.addLayout(row(5,label(f'GPU   ·   v{VERSION}','note'),None,button('',self.preferences,'ghost','menu','Appearance and app details',True)))
        self.compact_status=button('',self.show_job,'ghost','clock','Show active job',True);self.compact_status.hide()
        line.addStretch();line.addWidget(self.compact_status)
        line.addWidget(button('Open results…',self.browse_results,'ghost','folder'))
        line.addWidget(button('',self.compact_more,'ghost','menu','Recent results and settings'))
        right.addWidget(self.compact)
        self.pages=QStackedWidget();right.addWidget(self.pages,1)
        root.addWidget(self.side);root.addWidget(content,1)
        self.measure=MeasurePage(self);self.pages.addWidget(self.measure)
        self.review=ReviewPage(self);self.pages.addWidget(self.review)
        self.train=TrainPage(self);self.pages.addWidget(self.train)
        self.jobs.changed.connect(self.update_job)
        self.jobs.finished.connect(self.end_job)
        self._select(0)
        self.update_recent()
        for i in range(3):command(self,'Ctrl+'+str(i+1),lambda i=i:self.navigate(i))
        command(self,'Ctrl+O',lambda:self.import_action(False))
        command(self,'Ctrl+Shift+O',lambda:self.import_action(True))
        command(self,'Ctrl+L',self.browse_results);command(self,'F1',self.guide)
        command(self,'Ctrl+Return',self.begin_shortcut)
        self.adjust_width()

    def pref(self,key,value):
        self.prefs[key]=value
        try:save_json(self.pref_path,self.prefs)
        except OSError as e:log('settings',e)

    def _select(self,i):
        self.pages.setCurrentIndex(i)
        for group in (self.nav,self.mini):
            for j,b in enumerate(group):b.setChecked(i==j)

    def navigate(self,i):
        current=self.pages.currentIndex()
        if current==1 and i!=current and not self.review.leave():
            self._select(1);return False
        self._select(i)
        if i==1 and self.review.folder and self.review.loaded:self.review.update_buttons()
        return True

    def adjust_width(self):
        if not hasattr(self,'compact'):return
        small=self.width()<1050
        self.side.setVisible(not small);self.compact.setVisible(small)
        if hasattr(self,'review') and hasattr(self,'train'):
            low=self.height()<(740 if small else 685)
            for root in [self.review.root,self.measure.root,self.train.root]:
                x=14 if small else 25
                root.setContentsMargins(x,10 if low else 21,x,12 if low else 19)
                root.setSpacing(8 if low else 13)
            self.measure.symbol.setVisible(not low or self.height()>=676)
            self.train.explain.setVisible(not low)
            self.review._header.setVisible(self.width()>=930)
            self.review.percent.setVisible(self.width()>881)

    def resizeEvent(self,e):
        super().resizeEvent(e);self.adjust_width()

    def import_action(self,folders):
        if self.navigate(0):
            if folders:self.measure.folder()
            else:self.measure.files()

    def begin_shortcut(self):
        if self.pages.currentIndex()==0:self.measure.start()

    def remember(self,folder,kind):
        value=str(Path(folder).resolve())
        entries=[dict(folder=value,kind=kind)]+[s for s in self.prefs.get('recent',[]) if s.get('folder')!=value]
        self.pref('recent',entries[:12]);self.update_recent()

    def recent_list(self):
        return [e for e in self.prefs.get('recent',[]) if Path(e.get('folder','??')).is_dir()]

    def recent_text(self,entry):
        d=Path(entry['folder']);kind=entry['kind']
        try:
            if kind=='batch':
                cfg=load_config(d)
                n=len(cfg['images'])
                s=Path(cfg['images'][0]['path']).parent.name
                return f'{s} · {n}'
            cfg=read_json(d/'config.json',{})
            return str(cfg.get('name',d.name))
        except Exception:return d.name

    def update_recent(self):
        while self.recent.count():
            item=self.recent.takeAt(0);w=item.widget()
            if w:w.hide();w.deleteLater()
        rows=self.recent_list()
        if not rows:
            hint=label('Completed batches and training runs appear here.','note',True)
            hint.setContentsMargins(10,3,5,0)
            self.recent.addWidget(hint)
        for entry in rows[:5]:
            title=self.recent_text(entry)
            name=QFontMetrics(self.font()).elidedText(title,Qt.ElideRight,145)
            b=button(name,lambda e=entry:self.visit(e),'recent','train' if entry['kind']=='train' else 'review',
                     title+'\n'+entry['folder'])
            b.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
            self.recent.addWidget(b)

    def visit(self,entry):
        folder=Path(entry['folder'])
        if entry['kind']=='batch':self.open_batch(folder)
        elif self.navigate(2):self.train.open(folder)

    def browse_results(self):
        folder=QFileDialog.getExistingDirectory(self,'Open a results folder',self.prefs.get('output',str(RUNS)))
        if folder:self.open_batch(Path(folder))

    def open_batch(self,folder):
        try:
            if self.review.load(Path(folder)):
                self._select(1);self.remember(folder,'batch')
        except Exception as exc:
            warning(self,exc,'Could not open batch')

    def resume_batch(self,folder):
        if self.jobs.busy() or not self.navigate(0):return
        try:
            cfg=load_config(Path(folder))
            self.measure.specs=cfg['images']
            self.measure.models(cfg['model']['path']);self.measure.output.setText(str(Path(folder).parent))
            self.measure.method.setCurrentText(cfg['method'])
            self.measure.dust.setChecked(cfg.get('filter_dust',False))
            self.measure.auto_orient.setChecked(cfg.get('auto_orient',False))
            self.measure.refresh();self.measure.begin(folder,True)
        except Exception as e:warning(self,e)

    def show_job(self):
        self.navigate(0 if self.jobs.kind=='batch' else 2)

    def update_job(self,kind,d):
        self.worker_stat.show();self.compact_status.show()
        self.worker_stat.setText(d.get('state','Working')[:20]+'…')
        if kind=='train':
            self.measure.start_btn.setEnabled(False)
            self.train.update_job(d)
        else:
            self.train.start_btn.setEnabled(False);self.train.control.setEnabled(False)
            self.measure.update_job(d)
        self.review.update_buttons()

    def end_job(self,kind,folder,d):
        self.worker_stat.hide();self.compact_status.hide()
        if kind=='train':
            self.train.update_job(d)
            self.measure.start_btn.setEnabled(bool(self.measure.specs) and not any(self.measure.scales))
        else:
            self.measure.finished(folder,d)
            self.train.start_btn.setEnabled(self.train.pack is not None)
            if self.train.folder:self.train.update_job(self.train.d)
        self.review.update_buttons();self.update_recent()
        if d['state']=='Error':
            self.closing=False;warning(self,d.get('message','Inspect the run log.'),'Processing stopped')
        elif self.closing:
            self.closing=False;QTimer.singleShot(0,self.close)
        elif kind=='batch' and d['state']=='Complete' and self.pages.currentIndex()==0:
            QTimer.singleShot(70,lambda:self.open_batch(folder))

    def compact_more(self):
        menu=QMenu(self)
        for entry in self.recent_list()[:6]:
            menu.addAction(self.recent_text(entry),lambda checked=False,e=entry:self.visit(e))
        menu.addSeparator()
        menu.addAction('Guide',self.guide);menu.addAction('Appearance and details',self.preferences)
        menu.exec(QCursorPos())

    def guide(self):
        dialog=QDialog(self);dialog.setWindowTitle('BranchAngle guide');dialog.resize(720,690)
        l=box(True,dialog,17,10)
        view=QTextBrowser();view.setOpenExternalLinks(False)
        view.setStyleSheet(f"QTextBrowser {{ border:0; color:{C['text']};background:{C['surface']};padding:10px; }}")
        path=HOME/'GUIDE.md'
        view.setMarkdown(path.read_text(encoding='utf-8-sig') if path.is_file() else '# BranchAngle\n\nChoose scans on Measure. Select a result in Review. Open Train to manage models.')
        view.setOpenLinks(False)
        # Give headings and numbered instructions some space at high DPI.
        cursor=view.textCursor()
        cursor.beginEditBlock()
        block=view.document().begin()
        while block.isValid():
            cursor.setPosition(block.position())
            fmt=block.blockFormat()
            level=fmt.headingLevel()
            if level:fmt.setTopMargin(6 if level==1 else 19)
            fmt.setBottomMargin(9 if level else 6)
            fmt.setLineHeight(115.,1)
            cursor.setBlockFormat(fmt)
            block=block.next()
        cursor.endEditBlock()
        view.verticalScrollBar().setValue(0)
        view.anchorClicked.connect(lambda url:launch_path(HOME/url.path()) if url.isRelative() else None)
        l.addWidget(view)
        l.addLayout(row(button('Open app folder',lambda:launch_path(HOME),'subtle','folder'),None,
                        button('Done',dialog.accept,'primary')))
        dialog.exec()

    def preferences(self):
        menu=QMenu(self)
        menu.addSection('Appearance at next launch')
        for k,s in [('system','Match Windows'),('light','Light'),('dark','Dark')]:
            a=menu.addAction(s);a.setCheckable(True)
            a.setChecked(k==self.prefs.get('appearance','system'))
            a.triggered.connect(lambda checked=False,k=k:self.pref('appearance',k))
        menu.addSeparator()
        menu.addAction('Open installation folder',lambda:launch_path(HOME))
        menu.addAction('Clear recent list',self.clear_recent)
        menu.exec(QCursorPos())

    def clear_recent(self):
        self.pref('recent',[]);self.update_recent()

    def closeEvent(self,event):
        if self.review.saving or self.train.creating:
            warning(self,'Wait for the current files to finish saving.');event.ignore();return
        if not self.review.leave():event.ignore();return
        if self.jobs.busy():
            event.ignore()
            if self.closing:return
            ans=QMessageBox.question(self,'Work in progress','Pause safely and close when the current step or image finishes?',
                        QMessageBox.Yes|QMessageBox.Cancel,QMessageBox.Yes)
            if ans==QMessageBox.Yes:
                self.closing=True;self.jobs.pause()
            return
        if self.tasks.pool.activeThreadCount():
            event.ignore();QTimer.singleShot(160,self.close);return
        event.accept()


def QCursorPos():
    from PySide6.QtGui import QCursor
    return QCursor.pos()


def main():
    pa=argparse.ArgumentParser(description=__doc__)
    pa.add_argument('--self-test',action='store_true')
    pa.add_argument('--open',dest='review')
    pa.add_argument('--train-run')
    pa.add_argument('files',nargs='*')
    args=pa.parse_args()
    app=QApplication([sys.argv[0]]);app.setApplicationName('BranchAngle');app.setApplicationVersion(VERSION)
    app.setOrganizationName('BranchAngle')
    pref=PREFS if not args.self_test else RUNS/'self-test-settings.json'
    try:prefs=read_json(pref,{})
    except (ValueError,OSError):prefs={}
    install_theme(app,prefs.get('appearance','system'))
    def errors(t,e,tb):
        log('desktop',''.join(traceback.format_exception(t,e,tb)))
        if args.self_test:app.exit(1)
        else:warning(app.activeWindow(),str(e) or str(t),'BranchAngle')
    sys.excepthook=errors
    win=Window(pref)
    bounds=app.primaryScreen().availableGeometry()
    win.resize(min(1280,max(840,bounds.width()-72)),min(850,max(640,bounds.height()-65)))
    win.show()
    if args.self_test:
        def test():
            try:
                from network import torch
                from engine import Detector
                models=[]
                for filename in ('Arabidopsis.safetensors','Arabidopsis Wide.safetensors'):
                    net=Detector(DEFAULT_MODEL.with_name(filename))
                    if net.device.type!='cuda' or any(p.device.type!='cuda' for p in net.model.parameters()):
                        raise RuntimeError('Unexpected model device')
                    with torch.inference_mode():
                        m=net.model(torch.zeros((1,3,192,192),device=net.device))
                    if m.device.type!='cuda' or tuple(m.shape)!=(1,6,192,192) or not torch.isfinite(m).all().item():
                        raise RuntimeError('Invalid output from '+filename)
                    models.append(dict(model=filename,epoch=net.metadata['epoch'],sha256=net.digest))
                win.navigate(2);win.navigate(1);win.navigate(0)
                if not win.isVisible() or win.train.start_btn.isEnabled():
                    raise RuntimeError('Initial desktop state is incorrect')
                save_json(RUNS/'self-test.json',dict(state='Passed',date=timestamp(),version=VERSION,
                    device='cuda',torch=str(torch.__version__),cuda=torch.version.cuda,models=models))
                app.exit(0)
            except Exception:
                log('self-test',traceback.format_exc())
                save_json(RUNS/'self-test.json',dict(state='Failed',date=timestamp(),error=traceback.format_exc()))
                app.exit(1)
        QTimer.singleShot(150,test)
    elif args.review:win.open_batch(Path(args.review))
    elif args.train_run:win.navigate(2);win.train.open(Path(args.train_run))
    elif args.files:win.measure.add(args.files)
    return app.exec()


if __name__=='__main__':
    try:sys.exit(main())
    except Exception:
        log('startup',traceback.format_exc());raise
