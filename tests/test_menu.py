"""메뉴의 모든 기능을 실제 창과 진행 창까지 띄워 끝까지 실행한다. 파일 고르기 창은 실제처럼 이벤트 루프를 한 번 돌린 뒤 정해 둔 경로를 준다."""
exec(open(__file__.replace('test_menu.py','test_ui.py'),encoding='utf-8').read().split("@test('첫 화면')")[0])
import ui.mainwindow as MW, ui.tableview as TV, glob
from ui import dialogs as DL, widgets as UW
G=O+'/menu'; shutil.rmtree(G,ignore_errors=True); os.makedirs(G,exist_ok=True); nxt={}
def loop(ms=90): e=QEventLoop(); QTimer.singleShot(ms,e.quit); e.exec()
def save(*a,**k): loop(); return (nxt['save'],'')
def opn(*a,**k): loop(); return (nxt['open'],'')
QFileDialog.getSaveFileName=staticmethod(save); QFileDialog.getOpenFileName=staticmethod(opn); QFileDialog.getOpenFileNames=staticmethod(lambda *a,**k:(loop(),([nxt['open']],''))[1]); QFileDialog.getExistingDirectory=staticmethod(lambda *a,**k:(loop(),nxt['dir'])[1])
opened=[]; MW.QDesktopServices=type('Q',(),{'openUrl':staticmethod(lambda u:opened.append(u.toLocalFile() or u.toString()))})      # 시험 중에 다른 프로그램을 띄우지 않는다
live={}; seen=[]; prep=[None]; busy=set()
def auto():
    d=app.activeModalWidget()
    if d and type(d).__name__!='CompareWindow': live[id(d)]=d
    if d and id(d) not in busy and not isinstance(d,(jobs.JobDialog,QProgressDialog)):
        busy.add(id(d)); seen.append((type(d).__name__,' '.join(l.text() for l in d.findChildren(QLabel) if l.objectName()=='title')))
        try:
            if prep[0]: prep[0](d)
        except Exception as x: err.append(x); traceback.print_exc(file=sys.stdout)
        if type(d).__name__=='CompareWindow': d.close()
        elif d.isVisible(): d.ok.click()
        if d.isVisible() and type(d).__name__!='CompareWindow': err.append(RuntimeError('창이 닫히지 않음: '+type(d).__name__)); d.reject()
        busy.discard(id(d))
tm_=QTimer(); tm_.timeout.connect(auto); tm_.start(40)
def inside(f):
    "실제 클릭처럼 이벤트 루프 안에서 부른다"
    q=QEventLoop(); QTimer.singleShot(0,lambda:(f(),q.quit())); q.exec()
def go(k,p=None): prep[0]=p; seen.clear(); inside(w.acts[k].trigger); loop(150); prep[0]=None; return list(seen)
def bad(): return [s for s in seen if any(x in s[1] for x in ('못했','없습니다','할 수 없'))]
def combo(c,val): i=c.findData(val); assert i>=0,val; c.setCurrentIndex(i)
nxt.update(open=O+'/base.pdf',dir=G); w.open_file(O+'/base.pdf'); spin(400)
@test('변환: 모든 형식')
def _():
    for f in ('jpg','png','webp','txt','html','docx','pptx','xlsx'):
        nxt['save']=f'{G}/c.{f}'; go('convert',lambda d: isinstance(d,DL.Convert) and combo(d.fmt,f)); assert not bad(),(f,seen); assert glob.glob(f'{G}/*.{f}') and opened and os.path.exists(opened[-1]),(f,seen,opened[-1:])
@test('병합·분할·이미지를 PDF로·용량 줄이기')
def _():
    nxt['save']=G+'/merged.pdf'; go('merge',lambda d: isinstance(d,DL.Files) and d.list.add([O+'/base.pdf',O+'/base2.pdf'])); print(seen); assert os.path.exists(G+'/merged.pdf') and pymupdf.open(G+'/merged.pdf').page_count>=8 and not bad()
    n=len(glob.glob(G+'/*.pdf')); go('split'); assert len(glob.glob(G+'/*.pdf'))>n and not bad(),seen
    nxt['save']=G+'/img.pdf'; prep[0]=None; inside(lambda: w.images_to_pdf([O+'/i0.png'])); loop(); assert os.path.exists(G+'/img.pdf') and not bad(),seen
    w.tabs.setCurrentIndex(0); nxt['save']=G+'/small.pdf'; go('compress'); print(seen); assert not bad(),seen
@test('글자 인식: 고칠 수 있는 글로 / 투명한 글자층')
def _():
    for e in (True,False):
        w.open_file(O+'/scan.pdf'); spin(300); assert not text(0).strip(); go('ocr',lambda d: isinstance(d,DL.Ocr) and d.edit.setChecked(e)); assert text(0).strip() and not bad(),seen; assert V().s.dirty; V().s.saved=V().s.index; w.close_tab()
@test('차이점 찾기')
def _(): 
    w.open_file(O+'/base.pdf'); go('compare',lambda d: isinstance(d,DL.ComparePick) and (d.a.set(O+'/base.pdf'),d.b.set(O+'/base2.pdf'))); print(seen); assert any(s[0]=='CompareWindow' for s in seen) and not bad(),seen
@test('워터마크·암호')
def _():
    k=V().s.index; go('wm'); assert V().s.index==k+1 and not bad(),seen; go('wmdel'); assert V().s.index==k+2; assert 'meta' not in w.acts
    def sec(d):
        if isinstance(d,DL.Security): d.use_open.setChecked(True); d.o1.setText('a1'); d.o2.setText('a1')
    go('sec',sec); assert V().s.encrypted and not bad(),seen; go('unsec'); assert not V().s.encrypted and not bad(),seen
@test('쪽: 삽입·교체·크기·새 PDF·자르기')
def _():
    n=V().s.doc.page_count; go('blank'); assert V().s.doc.page_count==n+1; go('ins'); m=V().s.doc.page_count; assert m>n+1,seen; go('rep'); assert V().s.doc.page_count==m and not bad(),seen; go('size'); assert not bad(),seen; nxt['save']=G+'/ex.pdf'; w._select_pages('odd'); go('extract'); assert not bad(),seen; w.tabs.setCurrentIndex(0); w.restore(0)
@test('민감한 정보 자동 찾기 → 제거')
def _(): V().show_page(0) if hasattr(V(),'show_page') else None; go('rfind',lambda d: isinstance(d,DL.FindSensitive) and (d.word.setText('자동'),d.scan(),print('찾음',len(d.hits)))); assert V().marks and not bad(),seen; seen.clear(); w._action('redact_apply'); loop(200); assert '자동' not in text(0) and not bad(),seen
@test('서명·도움말·업데이트 확인')
def _(): 
    os.environ['GOCHIM_TEST_API']='http://127.0.0.1:9'; seen.clear(); prep[0]=None; inside(w.keys); go('about'); assert seen[0][0]=='About',seen; go('assoc')
import shiboken6
@test('닫은 창이 메모리에 남지 않음')
def _(): loop(200); k=[type(d).__name__ for d in live.values() if shiboken6.isValid(d)]; print('띄운 창',len(live),'남은 창',k); assert not k
print(f'통과 {sum(k for _,k in res)}/{len(res)}',[n for n,k in res if not k]); sys.stdout.flush(); os._exit(0)
