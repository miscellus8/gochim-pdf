"""화면 자동 테스트: 실제 창을 띄워 마우스·키보드 입력으로 확인한다."""
import sys,os,time,traceback; H=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,os.path.join(H,'..','src'))
if sys.platform!='win32': os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
os.environ['LOCALAPPDATA']=os.path.join(H,'appdata'); os.environ['HOME']=os.path.join(H,'appdata') if sys.platform!='win32' else os.environ.get('HOME','')
import shutil; shutil.rmtree(os.path.join(H,'appdata'),ignore_errors=True)
from PySide6.QtWidgets import *; from PySide6.QtGui import *; from PySide6.QtCore import *; from PySide6.QtTest import QTest
import pymupdf
app=QApplication([])
from ui import theme; from core.paths import settings
theme.load_fonts(); theme.apply(app,'light')
from ui.mainwindow import MainWindow
from ui import dialogs as D, jobs, widgets
O=os.path.join(H,'out'); SHOT=os.path.join(H,'shot'); shutil.rmtree(SHOT,ignore_errors=True); os.makedirs(SHOT,exist_ok=True)
err=[]; sys.excepthook=lambda *a:(err.append(a[1]),traceback.print_exception(*a,file=sys.stdout))
from ui.widgets import SoftTips; tips=SoftTips(app); w=MainWindow(); w.resize(1440,900); w.show()
def spin(ms=60):
    t=time.time()+ms/1000
    while time.time()<t: app.processEvents(); time.sleep(.004)
def shot(n): spin(350); w.grab().save(f'{SHOT}/{n}.png')
ex_=[x for x in (sys.argv[1:] or []) if os.path.exists(x)]
shot2=lambda n: w.grab().save(SHOT+f'/{n}.png')
def grab_view(v):
    import numpy as np
    m=v.viewport().grab().toImage().convertToFormat(QImage.Format_RGB888); return np.frombuffer(m.constBits(),np.uint8).reshape(m.height(),m.bytesPerLine())[:,:m.width()*3].reshape(m.height(),m.width(),3).astype(int)
res=[]
def test(name):
    def deco(fn):
        n=len(err); t=time.time()
        try: r=fn(); spin(); ok=len(err)==n
        except Exception: ok=False; traceback.print_exc(limit=-4,file=sys.stdout); r=''
        res.append((name,ok)); print('OK  ' if ok else 'FAIL',name,f'{time.time()-t:.2f}s',r or '',flush=True)
    return deco
V=lambda: w.view
def pt(n,x,y): return V().mapFromScene(V().items_[n].local.mapToScene(QPointF(x,y)))
def see(n,x,y):
    if not V().viewport().rect().adjusted(5,5,-5,-5).contains(pt(n,x,y)): V().show_rect(n,(x-5,y-5,x+5,y+5)); spin(20)
def click(n,x,y,mod=Qt.NoModifier): see(n,x,y); QTest.mouseMove(V().viewport(),pt(n,x,y)); QTest.mouseClick(V().viewport(),Qt.LeftButton,mod,pt(n,x,y)); spin(20)
def drag(n,a,b,mod=Qt.NoModifier):
    see(n,*b); see(n,*a); vp=V().viewport(); p,q=pt(n,*a),pt(n,*b); QTest.mousePress(vp,Qt.LeftButton,mod,p)
    for i in range(1,7): 
        m=p+(q-p)*i/6; app.sendEvent(vp,QMouseEvent(QEvent.MouseMove,QPointF(m),QPointF(vp.mapToGlobal(m)),Qt.NoButton,Qt.LeftButton,mod)); spin(5)
    QTest.mouseRelease(vp,Qt.LeftButton,mod,q); spin(20)
def text(n): return V().s.doc[n].get_text()
@test('첫 화면')
def _(): shot('0_welcome')
@test('열기')
def _(): w.open_file(O+'/base.pdf'); spin(500); shot('1_open'); assert len(w.views)==1 and V().items_[0].pm
@test('글자 직접 편집(클릭→입력→마침)')
def _():
    w.set_tool('edit'); click(0,120,70); assert V().box; b=V().box; shot('2_edit'); b.text.setFocus(); QTest.keyClick(V().viewport(),Qt.Key_End); QTest.keyClicks(V().viewport(),' Hello'); assert 'Hello' in b.doc.toPlainText(), b.doc.toPlainText()
    e=QInputMethodEvent('한',[]); app.sendEvent(V(),e); e=QInputMethodEvent(); e.setCommitString('한글'); app.sendEvent(V(),e); assert b.doc.toPlainText().endswith('Hello한글'), b.doc.toPlainText()
    QTest.keyClick(V().viewport(),Qt.Key_Escape); assert not V().box; assert 'Hello한글' in text(0),text(0)[:80]; assert V().s.states[-1].label=='텍스트 편집'
@test('내용 안 바꾸면 이력 안 남음')
def _(): n=len(V().s.states); click(0,120,120); assert V().box; QTest.keyClick(V().viewport(),Qt.Key_Escape); assert len(V().s.states)==n and '본문' in text(0)
@test('서식: 선택 글자만·전체')
def _():
    click(0,120,120); b=V().box; c=b.cursor(); c.setPosition(0); c.setPosition(2,QTextCursor.KeepAnchor); b.text.setTextCursor(c)
    for k,v in (('w',700),('c','#ff0000'),('z',18.0),('u',True)): w._char(k,v)
    r=b.result()['paras'][0]['runs']; assert r[0]['t']=='본문' and r[0]['z']==18 and r[0]['c']=='#ff0000' and r[1]['z']==11, r[:2]
    c.clearSelection(); b.text.setTextCursor(c); w._char('ls',.5); w._char('hs',90); w._char('a',.6); w._char('i',True); w._para('lh',2.0); w._para('al','center'); shot('3_format'); V().finish_box(); assert V().s.dirty
@test('글상자 이동·크기·회전')
def _():
    click(0,120,120); b=V().box; r=b.rect(); x0,w0=b.x(),b.w; y=b.y(); m=(b.x()-3,b.y()+b.h/2-9); drag(0,m,(m[0]+30,m[1]+20)); assert abs(b.x()-x0-30)<2,(b.x(),x0)
    drag(0,(b.x()+b.w,b.y()+b.h/2),(b.x()+b.w-100,b.y()+b.h/2)); assert abs(b.w-(w0-100))<3,(b.w,w0); w._boxed('angle',10); shot('4_box'); V().finish_box(); assert '본문' in text(0)
    w.undo(); w.undo(); w.redo()
@test('실행 취소·이력')
def _(): i=V().s.index; w.undo(); assert V().s.index==i-1; w.redo(); assert V().s.index==i; w.show_side('history'); shot('5_history'); w.restore(0); assert V().s.index==0; w.restore(i)
@test('여러 글상자 선택·일괄 서식·이동·삭제')
def _():
    w.restore(0); w.set_tool('edit'); drag(0,(50,440),(430,560)); assert len(V().sel)==12,len(V().sel); w._char('c','#0a7aff'); assert len(V().sel)==12; shot('6_multi'); QTest.keyClick(V(),Qt.Key_Right); QTest.keyClick(V(),Qt.Key_Delete); assert '수량' not in text(0); w.undo(); assert '수량' in text(0)
@test('글상자 추가')
def _():
    w.set_tool('addtext'); click(1,300,600); assert V().box; QTest.keyClicks(V().viewport(),'New box 123'); V().finish_box(); assert 'New box 123' in text(1)
@test('이미지 선택·이동·삭제')
def _():
    w.set_tool('edit'); click(0,150,330); assert V().obj and V().obj['kind']=='image'; shot('7_image'); drag(0,(150,330),(250,360)); assert V().obj and abs(V().obj['ref'].bbox.x0-160)<2,V().obj and V().obj['ref'].bbox; w._action('img:w:100'); assert abs(V().obj['ref'].bbox.width-100)<1; QTest.keyClick(V(),Qt.Key_Delete); assert not V().obj
@test('본문 선택·형광펜·복사')
def _():
    w.set_tool('select'); drag(1,(65,113),(250,113)); assert V().text_sel; w.copy(); assert QGuiApplication.clipboard().text(); w.set_tool('highlight'); assert len(list(V().s.doc[1].annots()))==1; w.set_tool('underline'); drag(1,(65,130),(250,130)); w.set_tool('strike'); drag(1,(65,148),(250,148)); assert len(list(V().s.doc[1].annots()))==3
@test('끄는 도중 도구·문서가 바뀌어도 괜찮음')
def _():
    vp=V().viewport(); mv=lambda q: app.sendEvent(vp,QMouseEvent(QEvent.MouseMove,QPointF(q),QPointF(vp.mapToGlobal(q)),Qt.NoButton,Qt.LeftButton,Qt.NoModifier)); a=QPoint(200,200); n=len(V().s.states)
    for x,y in (('edit','select'),('rect','highlight'),('select','pen'),('pen','edit'),('redact','strike')):
        w.set_tool(x); QTest.mousePress(vp,Qt.LeftButton,Qt.NoModifier,a); mv(QPoint(230,240)); w.set_tool(y); mv(QPoint(300,300)); QTest.mouseRelease(vp,Qt.LeftButton,Qt.NoModifier,QPoint(300,300)); spin(10)
    w.set_tool('rect'); QTest.mousePress(vp,Qt.LeftButton,Qt.NoModifier,a); mv(QPoint(230,240)); w.undo(); w.redo(); mv(QPoint(300,300)); QTest.mouseRelease(vp,Qt.LeftButton,Qt.NoModifier,QPoint(300,300)); assert len(V().s.states)==n,(n,len(V().s.states)); w.set_tool('select')
@test('도형·선·화살표·펜')
def _():
    for k in ('rect','ellipse','line','arrow','pen'):
        w._kind(k); i=['rect','ellipse','line','arrow','pen'].index(k); drag(1,(60+i*90,640),(130+i*90,700)); w.set_tool('select')
    w.set_tool('select'); V().clear_object(); assert len(list(V().s.doc[1].annots()))==8
    click(1,275,670); assert V().obj and V().obj['type']=='line',V().obj; r=V().obj['frame'].rect(); V().set_object_rect(pymupdf.Rect(r.left()+10,r.top()+40,r.right()+10,r.bottom()+40)); w._style('stroke','#0000ff'); V().go_to(1); shot('8_annots')
@test('주석 목록·일괄 삭제')
def _(): w.show_side('annots'); assert w.side.alist.count()==8; w.side._delete({'highlight'}); assert w.side.alist.count()==7; w.side._delete(None); assert w.side.alist.count()==0
@test('찾기·바꾸기')
def _():
    w.show_side('search'); s=w.side; s.query.setText('apple'); s.find(); spin(200); assert len(s.hits)==8,len(s.hits); shot('9_search'); s.case.setChecked(True); spin(200); assert len(s.hits)==4; s.repl.setText('Banana'); s._replace(False); spin(200); assert len(s.hits)==3,len(s.hits); s._replace(True); spin(200); assert not s.hits; assert 'Banana words' in ' '.join(text(2).split()),text(2)[:300]; s.case.setChecked(False)
@test('목차')
def _(): w.show_side('outline'); w.side._auto_toc(); spin(); r=V().s.doc.get_toc(); assert len(r)>=4 and r[0][1].startswith('제1장'),r; shot('10_toc'); w.side.toc.setCurrentItem(w.side.toc.topLevelItem(1)); w.side._level(1); spin(); assert V().s.doc.get_toc()[1][0]==2; w.side.toc.setCurrentItem(w.side.toc.topLevelItem(0)); w.side._del_toc()
@test('페이지 패널 작업')
def _():
    w.show_side('pages'); n=V().s.doc.page_count; w.side.pages.select([1]); w.rotate(90); assert V().s.doc[1].rotation==90; w.dup_pages(); assert V().s.doc.page_count==n+1; w.side.pages.select([0,1]); w.move_pages([0,1],n+1); shot('11_pages'); w.del_pages(); assert V().s.doc.page_count==n-1,V().s.doc.page_count
@test('자르기')
def _(): w.set_tool('crop'); V().go_to(0); drag(0,(50,40),(400,420)); assert V().crop; shot('12_crop'); w.apply_crop(); assert abs(V().s.doc[0].cropbox.width-350)<3,V().s.doc[0].cropbox
@test('민감 정보')
def _():
    w.set_tool('redact'); from core import search
    n=1
    for h in search.find_sensitive(V().s.doc[n],['주민등록번호']): V().add_marks(n,h.rects)
    V().go_to(n); shot('13_redact'); import ui.mainwindow as M; M.ask=lambda *a,**k:True; w.apply_redact(); assert '1234567' not in text(n)
def snap(d,n): d.show(); spin(250); d.grab().save(f'{SHOT}/{n}.png'); d.close()
@test('대화상자 화면')
def _():
    s=V().s; sc=lambda: w._scope_box()
    pm=QPixmap(200,280); pm.fill(Qt.white)
    snap(D.Security(w,s),'d_security'); snap(D.Resize(w,sc(),595,842),'d_resize'); snap(D.Split(w,4),'d_split'); snap(D.Compress(w,5e6),'d_compress'); snap(D.Compressed(w,{'before':5e6,'after':2e6,'kept':False}),'d_compressed'); snap(D.Convert(w,sc()),'d_convert'); snap(D.Ocr(w,sc()),'d_ocr'); snap(D.Watermark(w,sc(),pm,(595,842)),'d_wm'); snap(D.Files(w,'merge',[O+'/base.pdf']),'d_merge')
    d=D.Signature(w); d.show(); d.tab.set('draw'); d._show('draw'); d.pad.strokes=[[(60+i*3,100+40*__import__('math').sin(i/6),1) for i in range(100)]]; snap(d,'d_sign'); d=D.Signature(w); d.name.setText('홍길동인'); d.tab.set('seal'); d._show('seal'); snap(d,'d_seal')
    f=D.FindSensitive(w,s.doc,sc()); f.scan(); snap(f,'d_find')
@test('서명 넣기·이동')
def _():
    from core import marks
    w.set_tool('stamp'); V().stamp=(marks.make_seal('홍길동인'),52,'도장'); V().go_to(2); click(2,400,700); assert V().obj and V().obj['type']=='stamp'; drag(2,(400,700),(300,650)); assert abs(V().obj['frame'].x()-274)<3,V().obj['frame'].x(); shot('14_stamp')
@test('별도 프로세스 작업(변환)')
def _(): r=jobs.run(w,'변환',{'job':'convert','file':V().s.state_file,'pages':[0],'format':'png','target':O,'stem':'uijob','dpi':72,'quality':80}); assert r and os.path.exists(r[0]); return r
@test('비교 창')
def _():
    from ui.compareview import CompareWindow
    r=jobs.run(w,'비교',{'job':'compare','file':O+'/base.pdf','other':O+'/base2.pdf'}); c=CompareWindow(w,O+'/base.pdf',O+'/base2.pdf',('base.pdf','base2.pdf'),r); c.show(); c.list.setCurrentRow(1); spin(300); c.grab().save(SHOT+'/15_compare.png'); c.close()
@test('OCR 편집 텍스트')
def _():
    from core.ocrtext import write_editable
    w.open_file(O+'/scan.pdf'); spin(300); r=jobs.run(w,'OCR',{'job':'ocr','file':V().s.state_file,'pages':[0],'mode':'multi'}); write_editable(V().s,{int(k):v for k,v in r.items()}); V().s.commit('OCR'); w._changed(); shot('16_ocr'); w.set_tool('edit'); click(0,120,115); assert V().box; shot('17_ocredit'); return V().box.doc.toPlainText()[:60]
@test('저장·어두운 화면')
def _(): V().finish_box(); V().s.save(O+'/ui_saved.pdf'); assert not V().s.dirty; w.set_theme('dark'); shot('18_dark')
@test('홈 화면·문서 비교 선택·툴팁')
def _():
    import glob
    ex=[x for x in (sys.argv[1:] or []) if os.path.exists(x)]
    w.set_theme('light')
    for q in w.views: q.s.saved=q.s.index
    while w.views: assert w.close_tab(0)
    settings.set('recent',ex+[O+'/base.pdf',O+'/sec.pdf',O+'/ui_saved.pdf',O+'/base2.pdf']); w.welcome.refresh(); spin(1200); w.grab().save(SHOT+'/19_home.png'); assert w.welcome.list.count()>=4 and w.acts['compare'].isEnabled()
    d=D.ComparePick(w,{}); assert not d.ok.isEnabled(); d._many([O+'/base.pdf',O+'/base2.pdf',O+'/m.pdf']); assert not d.a.file and d.warn.text(); d._many([O+'/base.pdf',O+'/base2.pdf']); assert d.ok.isEnabled(); d._swap(); assert d.a.file.endswith('base2.pdf'); snap(d,'20_pick')
    old=D.ComparePick.exec; D.ComparePick.exec=lambda self:(self._many(ex[:2] if len(ex)>1 else [O+'/base.pdf',O+'/base2.pdf']),1)[1]; import ui.mainwindow as M; got=[]; M.CompareWindow.exec=lambda self:(self.show(),spin(500),self.list.setCurrentRow(0),spin(200),self.grab().save(SHOT+'/21_compare.png'),got.append(self.list.count()),self.done(0)); w.compare(); D.ComparePick.exec=old; assert got
    b=w.tb['find']; app.sendEvent(b,QHelpEvent(QEvent.ToolTip,QPoint(5,5),b.mapToGlobal(QPoint(5,5)))); spin(300); assert tips.tip.isVisible(); tips.tip.grab().save(SHOT+'/22_tip.png'); tips.tip.vanish(); spin(250); assert not tips.tip.isVisible(); w.resize(1000,700); spin(100); w.grab().save(SHOT+'/23_small.png'); w.resize(1440,900)
    if ex: w.open_file(ex[0]); w.set_tool('edit'); V().go_to(3); spin(300); click(3,360,250); shot('24_mag')
    return got
@test('화면 분할')
def _():
    fs=(ex_ if len(ex_)>1 else [O+'/base.pdf',O+'/base2.pdf'])+[O+'/sec2.pdf' if os.path.exists(O+'/sec2.pdf') else O+'/m.pdf']; P=w.panes
    for q in w.views: q.s.saved=q.s.index
    while w.views: assert w.close_tab(0)
    w.side_by_side(3); assert len(P.list)==3 and w.stack.currentWidget() is P; spin(80); shot2('25_split_empty'); P.open_many(P.list[0],fs[:3]); spin(700); assert [p.view.s.name for p in P.list]==[os.path.basename(f) for f in fs[:3]],[p.view and p.view.s.name for p in P.list]
    shot2('26_split3'); y=[p.view.verticalScrollBar().value() for p in P.list]; w.sync_act.setChecked(True); b=P.list[0].view.verticalScrollBar(); b.setValue(b.value()+900); spin(50); assert P.list[1].view.verticalScrollBar().value()>y[1]; w.sync_act.setChecked(False)
    QTest.mouseClick(P.list[1].view.viewport(),Qt.LeftButton,Qt.NoModifier,QPoint(60,60)); spin(50); assert w.view is P.list[1].view and P.active is P.list[1]; w.set_tool('edit'); QTest.mouseClick(P.list[0].view.viewport(),Qt.LeftButton,Qt.NoModifier,QPoint(5,5)); spin(50); assert w.view is P.list[0].view and w.view.tool=='edit'
    a,b=P.list[0].view,P.list[1].view; P.assign(P.list[0],b); assert P.list[0].view is b and P.list[1].view is a; P.drop(P.list[2]); assert len(P.list)==2 and len(w.views)==3; w.side_by_side(1); spin(80); assert len(P.list)==1 and w.view is P.list[0].view; w.side_by_side(2); spin(200); shot2('27_split2'); w.side_by_side(1)
@test('설정 막대·메모 제거')
def _():
    from ui import annots
    O_=w.opts; assert not {'insp','note','more'}&set(w.tb) and not hasattr(w,'insp') and '메모' not in str([a.text() for m in w.menuBar().actions() for a in m.menu().actions()])
    tops=[x.mapTo(w,QPoint(0,0)).y() for x in (w.tb['open'],O_,w.tabs,w.split)]; assert tops==sorted(tops),tops
    vis=lambda x: x.isVisible() and x.visibleRegion().boundingRect().width()>=x.width()-2
    w.set_tool('highlight'); spin(60); shot2('28a_mark'); assert O_.marks.isVisible() and vis(O_.s_op) and not O_.shapes.isVisible(); QTest.mouseClick(O_.marks.buttons['underline'],Qt.LeftButton); assert V().tool=='underline' and w.tb['mark'].isChecked(); QTest.mouseClick(O_.marks.buttons['highlight'],Qt.LeftButton)
    QTest.mouseClick(O_.s_mark.dots[1],Qt.LeftButton); assert w.style_['highlight']=='#34c759'; O_.s_op.setValue(60); assert w.style_['mark_opacity']==.6
    v=V(); n=v.current; v._drag_text(n,0,12); k=v.s.index; v.markup('highlight'); pg_=v.s.doc[n]; a=[x for x in pg_.annots()][-1]; assert v.s.index==k+1 and abs(a.opacity-.6)<.02 and annots.style_of(a)['stroke']=='#34c759',(a.opacity,annots.style_of(a)); O_.s_op.setValue(100)
    w._kind('rect'); spin(60); shot2('28b_shape'); assert vis(O_.s_op) and vis(O_.s_fill) and not O_.marks.isVisible(); QTest.mouseClick(O_.shapes.buttons['arrow'],Qt.LeftButton); assert v.tool=='arrow' and not O_.s_fill.isVisible()
    w.set_tool('edit'); r=max(v.outlines(n)[0],key=lambda r:r.width*r.height); click(n,(r.x0+r.x1)/2,(r.y0+r.y1)/2); spin(100); assert v.box
    for W_ in (1440,1310,1300,1100,1090,980):
        w.resize(W_,800); spin(80); bad=[x.toolTip() or x.text() for x in O_.pages['text'].findChildren(QWidget) if x.parent() is O_.pages['text'] and x.isVisible() and x is not O_.t_hint and not vis(x)]; xs=sorted((x.geometry() for x in O_.pages['text'].findChildren(QWidget) if x.parent() is O_.pages['text'] and x.isVisible() and x is not O_.t_hint),key=lambda r:r.left()); assert all(p.right()<q.left() for p,q in zip(xs,xs[1:])),W_; assert not bad,(W_,bad); shot2(f'28c_text{W_}')
    D_=[x for x in O_.pages['text'].children() if x.metaObject().className()=='Drop']; assert len(D_)==3
    for q,x in enumerate(D_): x.click(); spin(40); x.box.grab().save(SHOT+f'/28d_{q}.png'); assert x.box.isVisible(); x.box.hide()
    O_.ls.setValue(1.5); assert abs(v.box.current_run()['ls']-1.5)<.02; v.cancel_box(); v.s.revert(); v.reload(); w.resize(1440,900)
    for t in ('redact','crop'): w.set_tool(t); spin(40); shot2('28e_'+t)
    w.set_tool('select')
@test('패널 끌기 부드러움·보던 위치 유지')
def _():
    import time
    while w.views: V().s.saved=V().s.index; assert w.close_tab(0)
    w.open_file(ex_[-1] if ex_ else O+'/base.pdf'); w.resize(1440,900); v=V(); v.set_fit('width'); v.go_to(3); spin(700); y0=v.mapToScene(0,0).y(); h=w.split.handle(1); c=h.rect().center(); T_=[]; n=[0]; o=v.render_page; v.render_page=lambda *a: (n.__setitem__(0,n[0]+1),o(*a))[1]
    QTest.mousePress(h,Qt.LeftButton,Qt.NoModifier,c)
    for i in list(range(0,500,10))+list(range(500,0,-10)): t=time.perf_counter(); w.split.moveSplitter(252+i,1); app.processEvents(); T_.append((time.perf_counter()-t)*1000)
    QTest.mouseRelease(h,Qt.LeftButton,Qt.NoModifier,c); m=n[0]; assert m==0,m; spin(500); assert n[0]>0 and abs(v.items_[v.current].scale_-v.device_scale())<1e-3; assert abs(v.mapToScene(0,0).y()-y0)<8,(v.mapToScene(0,0).y(),y0); T_.sort(); v.render_page=o; assert T_[-1]<80,T_[-5:]
    return '평균 %.1fms 최대 %.1fms'%(sum(T_)/len(T_),T_[-1])
@test('알림 창')
def _():
    from ui.widgets import Alert; W=set()
    for i,(t,x,b,k,d) in enumerate((("저장하지 못했습니다","다른 프로그램에서 열려 있거나 쓰기 권한이 없는 위치입니다. 다른 이름으로 저장해 보세요.",[("확인",1,"primary")],"info",""),("표시한 3곳을 영구 삭제할까요?","글자, 이미지, 선을 파일 데이터에서 실제로 제거합니다. 저장하면 되살릴 수 없습니다.\n저장하기 전까지는 실행 취소할 수 있습니다.",[("취소",0,""),("영구 삭제",1,"danger")],"warn",""),("변경 내용을 저장할까요?","저장하지 않으면 마지막으로 저장한 뒤에 바꾼 내용이 사라집니다.",[("취소",0,""),("저장 안 함",2,"danger"),("저장",1,"primary")],"ask","202612102233347881.pdf"))): q=Alert(w,t,x,b,k,d); q.show(); spin(60); q.grab().save(SHOT+f'/a{i}.png'); W.add(q.width()); q.close()
    [a.deleteLater() for a in w.findChildren(Alert)]; app.sendPostedEvents(None,QEvent.DeferredDelete); assert W=={540},W
@test('문구·메뉴')
def _():
    def walk(m): return [x for a in m.actions() for x in ([a.text()]+(walk(a.menu()) if a.menu() else []))]
    M={a.text():walk(a.menu()) for a in w.menuBar().actions()}; al=sum(M.values(),[]); assert not any('영구' in x or '오늘 날짜' in x for x in al); assert '민감한 정보 제거' in M['보호(&S)'] and {'화면 모드','라이트 모드','다크 모드'}<=set(M['도움말(&H)']) and '화면 모드' not in M['보기(&V)']; assert not [b.text() for b in w.findChildren(QPushButton)+w.findChildren(QLabel) if '영구' in b.text()]
@test('바뀐 쪽만 다시 그리기')
def _():
    import numpy as np
    v=V(); v.set_fit('page'); rnd=[]; old=v.render_page
    def fresh(n):
        it=v.items_[n]; v.render_page(it); a=it.pm.toImage().copy(); return a
    v.go_to(2); spin(400); keep=v.items_[1].rev; v._add_annot(2,'rect',QRectF(200,200,50,40)); v.clear_object(); spin(200); assert v.items_[1].rev==keep==v.s.stamp(1) and v.s.stamp(2)>keep
    w.undo(); spin(200); assert v.s.stamp(1)==keep; 
    for n in (1,2,3): a=v.items_[n].pm.toImage(); assert a==fresh(n),n
app.removeEventFilter(tips)
print(f'{sum(o for _,o in res)}/{len(res)} 통과',[n for n,o in res if not o])
for v in w.views: v.s.saved=v.s.index
w.close()
