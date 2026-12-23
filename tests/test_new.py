"""이번 요청(글 내용 보기·글꼴·표·복구·업데이트·단축키 표시) 시험"""
exec(open(__file__.replace('test_new.py','test_ui.py'),encoding='utf-8').read().split("@test('첫 화면')")[0])
from core import fonts,session,textmodel as tm,tables,update,search,assoc; from ui import fontask,tableview,updater,options as OP,widgets as UW, about
import threading,json,subprocess,zipfile,hashlib,http.server
A,B=(ex_+[None,None])[:2]; o=w.opts
def dlg(fn,wait=4000):
    """창이 뜨면 fn(창)을 부른다."""
    t0=time.time(); seen=[]
    def tick():
        d=app.activeModalWidget()
        if d and d not in seen: seen.append(d); fn(d)
        elif time.time()-t0<wait/1000: QTimer.singleShot(30,tick)
    QTimer.singleShot(30,tick); return seen
def btn(d,t): return next(b for b in d.findChildren(QPushButton) if b.text().startswith(t))
def typ(s): e=QInputMethodEvent(); e.setCommitString(s); app.sendEvent(V(),e); spin(60)
@test('Alt: 첫 화면·작업 화면에 단축키 표시, 떼면 사라짐')
def _():
    K=w.hints; h=w.windowHandle(); ev=lambda t,k,m=Qt.NoModifier: app.sendEvent(h,QKeyEvent(t,k,m)); ev(QEvent.KeyPress,Qt.Key_Alt,Qt.AltModifier); spin(260); assert K.layer.isVisible(); a={t for _,t in K.layer.tags}; shot2('n1_alt_home'); assert {'Ctrl+O','Ctrl+N','Ctrl+M','Ctrl+G'}<=a,a; ev(QEvent.KeyRelease,Qt.Key_Alt); spin(30); assert not K.layer.isVisible()
    ev(QEvent.KeyPress,Qt.Key_Alt,Qt.AltModifier); spin(30); ev(QEvent.KeyRelease,Qt.Key_Alt); spin(200); assert not K.layer.isVisible()
@test('열기와 단축키(도형·이미지 등 새 글쇠)')
def _():
    w.open_file(A or O+'/base.pdf'); spin(700); V().setFocus()
    for k,t in (('R','rect'),('D','redact'),('B','table'),('E','edit'),('T','addtext'),('H','highlight'),('V','select')): QTest.keyClick(V(),k.lower()); spin(20); assert V().tool==t,(k,V().tool)
    w.acts['pnext'].trigger(); spin(30); assert V().current==1; w.acts['pprev'].trigger(); spin(30); assert V().current==0
    ev=lambda t: app.sendEvent(w.windowHandle(),QKeyEvent(t,Qt.Key_Alt,Qt.AltModifier))
    for W_ in (1440,980): w.resize(W_,900); spin(100); ev(QEvent.KeyPress); spin(260); shot2(f'n2_alt{W_}'); T_=w.hints.layer.tags; assert len(T_)>=18,len(T_); assert not any(p.intersects(q) for i,(p,_) in enumerate(T_) for q,_ in T_[i+1:]); assert all(w.rect().contains(p) for p,_ in T_); ev(QEvent.KeyRelease)
    w.resize(1440,900); spin(80); assert '180' not in str([a.text() for m in w.menuBar().actions() for a in m.menu().actions()])
@test('선택: 끌면 그 내용이 보임')
def _():
    n=22 if A else 0; V().go_to(n); spin(400); w.set_tool('select'); assert not o.d_peek.text(); V()._drag_text(n,0,40); spin(40); t=o.d_peek.text(); assert t and t==' '.join(V().text_sel['text'].split()) and o.d_peek.isVisible() and not o.d_info.isVisible() and '자' in o.d_count.text(); shot2('n3_select'); QTest.keyClick(V(),Qt.Key_Escape); spin(30); assert not o.d_peek.text() and o.d_info.isVisible(); return t[:30]
@test('편집: 누른 글상자의 내용이 보임, 입력하면 따라감')
def _():
    n=V().current; w.set_tool('edit'); r=max(V().outlines(n)[0],key=lambda r:r.width*r.height); click(n,(r.x0+r.x1)/2,(r.y0+r.y1)/2); b=V().box; assert b and o.t_peek.isVisible() and o.t_peek.text()==' '.join(tm.box_text(b.result()).split()); QTest.keyClick(V().viewport(),Qt.Key_Home,Qt.ControlModifier); typ('앞'); assert o.t_peek.text().startswith('앞'); shot2('n4_edit'); w.resize(1100,800); spin(80); shot2('n4_edit1100'); print('폭',o.t_peek.width()); assert o.t_peek.width()>60; w.resize(1440,900); spin(50); V().cancel_box(); V().s.revert(); V().reload(True); w.set_tool('edit')
@test('찾기 순서: 위에서 아래로, 왼쪽 단부터')
def _():
    if not A: return
    w.find(); w.side.query.setText('토지대장'); w.side.find(); spin(1500); h=w.side.hits; assert [x.page+1 for x in h]==[23,23,23,24,24]; y=[x.rects[0].y0 for x in h[:3]]; assert y==sorted(y),y; assert '지적도·토지대장' in h[0].context and h[1].context.startswith('2027년 3월') and h[2].context.startswith('그동안'); w.side.hlist.setCurrentRow(0); spin(200); shot2('n5_find'); assert not w.side.hlist.horizontalScrollBar().isVisible(); w.show_side('pages')
@test('글꼴 목록: 이름을 그 글꼴로')
def _():
    w.set_tool('addtext'); spin(40); fb=o.font; t=time.time(); fb.showPopup(); spin(200); el=time.time()-t; v=fb.view(); v.window().grab().save(SHOT+'/n6_fonts.png'); it=[fb.itemData(i) for i in range(fb.count())]; k=sum(1 for f,_ in OP._FontRow._fonts.items()); fb.hidePopup(); f=fb.itemData(3); g=OP._FontRow._font(f,fb.itemText(3)); assert g[1] or g[0].family()==f; assert k<=40,k; return f'{len(it)}개, 여는 시간 {el-.2:.2f}s, 읽은 글꼴 {k}'
def lostpdf():
    d=pymupdf.open(); pg=d.new_page(); pg.insert_text((60,100),'x',fontsize=14); x=pg.get_contents()[0]
    f=d.get_new_xref(); d.update_object(f,'<</Type/Font/Subtype/TrueType/BaseFont/NoSuchFontXYZ/Encoding/WinAnsiEncoding/FirstChar 32/LastChar 126/Widths['+' '.join(['600']*95)+']/FontDescriptor<</Type/FontDescriptor/FontName/NoSuchFontXYZ/Flags 32/FontBBox[0 -200 1000 900]/ItalicAngle 0/Ascent 900/Descent -200/CapHeight 700/StemV 80>>>>'); d.xref_set_key(pg.xref,'Resources',f'<</Font<</F1 {f} 0 R>>>>'); d.update_stream(x,b'BT /F1 20 Tf 60 700 Td (Missing font line) Tj ET BT /F1 20 Tf 60 600 Td (Second line here) Tj ET'); d.save(O+'/lost.pdf')
@test('없는 글꼴: 경고, 취소하면 그대로, 고르면 그 글꼴로')
def _():
    lostpdf(); w.open_file(O+'/lost.pdf'); spin(500); w.set_tool('edit'); D1=[]
    def no(d): D1.append((d.findChildren(QLabel)[0].text(),d.ok.isEnabled())); d.grab().save(SHOT+'/n7_ask.png'); btn(d,'편집 취소').click()
    dlg(no); click(0,100,136); spin(60); assert D1 and '없는 글꼴' in D1[0][0] and D1[0][1],D1; assert not V().box and not V().s.dirty and 'Missing' in text(0)
    fam=next(f for f in ('Malgun Gothic','DejaVu Sans','Noto Sans CJK KR') if f in fonts.index.families)
    def yes(d): i=d.box.findData(fam); d.box.setCurrentIndex(i); d.box.activated.emit(i); assert d.ok.isEnabled(); d.grab().save(SHOT+'/n7_ask2.png'); d.ok.click()
    s1=dlg(yes); click(0,100,136); spin(80); assert s1 and V().box and V().box.current_run()['f'][0]==fam,V().box and V().box.current_run()['f']; QTest.keyClick(V().viewport(),Qt.Key_End); QTest.keyClicks(V().viewport(),' ok'); V().finish_box(); assert 'ok' in text(0)
    s2=dlg(lambda d:d.reject(),500); click(0,100,236); spin(600); assert not s2 and V().box; V().finish_box(); w.close_tab.__self__; V().s.saved=V().s.index; w.close_tab()
@test('원본 글꼴에 없는 글자 입력: 경고, 취소하면 그 글자만 빠짐, 고르면 들어감')
def _():
    if not A: return
    n=22; V().go_to(n); spin(400); w.set_tool('edit'); r=max(V().outlines(n)[0],key=lambda r:r.width*r.height); click(n,(r.x0+r.x1)/2,(r.y0+r.y1)/2); b=V().box; f=b.current_run()['f'][0]; assert '원본' in f,f; QTest.keyClick(V().viewport(),Qt.Key_End); t0=b.doc.toPlainText(); got=[]
    s0=dlg(lambda d:d.reject(),500); typ('의'); spin(600); assert not s0 and b.doc.toPlainText()!=t0
    def no(d): got.append([x.text() for x in d.findChildren(QLabel)][:3]); d.grab().save(SHOT+'/n8_char.png'); btn(d,'입력 취소').click()
    t1=b.doc.toPlainText(); dlg(no); typ('뷁'); spin(150); assert got and '글꼴에 없는 글자' in got[0][0],got; assert b.doc.toPlainText()==t1,(b.doc.toPlainText()[-9:],t1[-9:]); assert V().box is b
    fam=next(f for f in ('Malgun Gothic','Noto Sans CJK KR') if f in fonts.index.families)
    def yes(d): i=d.box.findData(fam); d.box.setCurrentIndex(i); d.box.activated.emit(i); d.ok.click()
    s1=dlg(yes); typ('뷁'); spin(150); assert s1 and '뷁' in b.doc.toPlainText(); rs=[r for p in b.result()['paras'] for r in p['runs'] if '뷁' in r['t']]; assert rs and rs[0]['f'][0]==fam,rs
    s2=dlg(lambda d:d.reject(),400); typ('쀍'); spin(500); assert not s2; V().finish_box(); assert '뷁' in text(n)
    s3=dlg(lambda d:d.reject(),400); click(n,(r.x0+r.x1)/2,(r.y0+r.y1)/2); spin(500); assert not s3 and V().box; V().finish_box(); w.undo()
@test('찾아 바꾸기: 글꼴에 없는 글자는 물어봄')
def _():
    if not A: return
    s=w.side; w.find(); s.query.setText('지적통합증명부'); s.find(); spin(1500); V().s.swap.clear(); s.repl.setText('꿹'); n=V().s.index; sw=[]; dlg(lambda d:(sw.append(d.findChildren(QLabel)[0].text()),btn(d,'입력 취소').click())); s._replace(False); spin(600); assert sw and V().s.index==n and not V().s.swap and '꿹' not in text(22); spin(3500)
    fam=next(f for f in ('Malgun Gothic','Noto Sans CJK KR') if f in fonts.index.families); dlg(lambda d:(d.box.setCurrentIndex(d.box.findData(fam)),d.box.activated.emit(d.box.currentIndex()),d.ok.click()),3000); s._replace(False); spin(1500); assert V().s.index==n+1 and '꿹' in text(22); w.undo(); w.show_side('pages'); spin(2000)
@test('표 추출: 누르기·끌기·엑셀·CSV·복사')
def _():
    w.open_file(O+'/base.pdf'); spin(400); V().go_to(0); w.set_tool('table'); spin(1500); g=V()._grids[0][1]; assert len(g)==1 and '1개' in o.b_hint.text(),(g,o.b_hint.text()); shot2('n9_table'); f=O+'/표.xlsx'; got=[]
    tableview.ask_file=lambda p,n,k: got.append(n) or O+'/표.'+k
    def act(d): got.append(d.rows()); d.grab().save(SHOT+'/n9_view.png'); btn(d,'복사').click(); btn(d,'CSV').click(); spin(20); (app.activeModalWidget()).ok.click()
    c=g[0]; dlg(act); click(0,(c.x0+c.x1)/2,(c.y0+c.y1)/2); spin(100); assert got[0]==[['항목','수량','금액'],['사과','3','1,500'],['배','12','24,000'],['합계','15','25,500']],got; assert QGuiApplication.clipboard().text().split('\n')[1]=='사과\t3\t1,500'
    import openpyxl; ws=openpyxl.load_workbook(f).active; assert ws['C2'].value==1500 and ws['C2'].number_format=='#,##0' and ws['A1'].value=='항목'; assert open(O+'/표.csv',encoding='utf-8-sig').read().startswith('항목,수량,금액')
    got.clear(); dlg(lambda d:(got.append(d.rows()),d._merge(1,True),got.append(d.rows()),d._drop([0],[2]),got.append(d.rows()),d.reject())); drag(0,(c.x0-6,c.y0-4),(c.x1+6,c.y1+4)); spin(100); assert len(got[0])==4 and got[1][0][0]=='항목\n사과' and got[2]==[['배','12'],['합계','15']],got
    from ui import tableview as TV; w._tables_of(range(V().s.doc.page_count)); assert len(openpyxl.load_workbook(O+'/표.xlsx').sheetnames)>=1; V().set_tool('select')
@test('자동 저장·복구: 저장하지 않은 편집과 쓰던 글')
def _():
    from core.paths import TEMP
    n0=len(w.views); s=V().s; w.set_tool('edit'); click(1,120,120); QTest.keyClick(V().viewport(),Qt.Key_End); QTest.keyClicks(V().viewport(),' first'); V().finish_box(); click(1,120,120); QTest.keyClicks(V().viewport(),'DRAFT'); assert V().box.modified; V()._keep_draft(); spin(300); d=s.dir; assert (d/'journal.json').exists() and (d/'draft.json').exists()
    c=TEMP/'1_dead'; shutil.rmtree(c,ignore_errors=True); shutil.copytree(d,c); (c/'lock').write_text('999999'); e=TEMP/'2_clean'; e.mkdir(); (e/'0.pdf').write_bytes(b'x'); V().finish_box(); assert not (d/'draft.json').exists()
    u=session.unfinished(); assert [x['dir'].name for x in u]==['1_dead'] and not e.exists() and d.exists(),u
    q=[]; dlg(lambda x:(q.append([l.text() for l in x.findChildren(QLabel)]),x.grab().save(SHOT+'/n10_rec.png'),btn(x,'복구').click())); w.offer_recovery(); spin(200); assert len(w.views)==n0+1,q; t=text(1); assert 'first' in t and 'DRAFT' in t,t[:200]; assert V().s.dirty and V().s.can_undo and V().s.path==s.path; k=len(V().s.states); w.undo(); assert 'DRAFT' not in text(1) and 'first' in text(1); w.undo(); assert 'first' not in text(1); w.redo(); V().s.saved=V().s.index; r=V().s.dir; w.close_tab(); assert not r.exists(); return f'이력 {k}'
@test('복구: 버리기, 암호 문서, 쓰다 만 파일')
def _():
    from core.paths import TEMP
    S=session.Session(O+'/base.pdf'); S.set_security('pw1','pw1'); S.doc[0].insert_text((50,50),'locked'); S.commit('글',0); time.sleep(.4); c=TEMP/'3_lock'; shutil.copytree(S.dir,c); (c/'lock').write_text('999999'); c2=TEMP/'4_cut'; shutil.copytree(S.dir,c2); (c2/'lock').write_text('999999'); j=json.loads((c2/'journal.json').read_text()); assert j['locked']; assert 'pw1' not in (c2/'journal.json').read_text(); S.close()
    try: session.Session.recover(c,''); assert 0
    except session.PasswordNeeded: pass
    R=session.Session.recover(c,'pw1'); assert 'locked' in R.doc[0].get_text(); R.close(); f=c2/j['states'][-1][0]; f.write_bytes(f.read_bytes()[:300]); R=session.Session.recover(c2,'pw1'); assert R.doc.page_count==4 and 'locked' not in R.doc[0].get_text(); R.close()
@test('글꼴 목록 중복 없음, 언어별 이름은 한 글꼴로')
def _():
    fb=OP.FontBox(); fb.fill(); n=[fb.itemText(i) for i in range(fb.count())]; I=fonts.index; dup=[x for x in set(n) if n.count(x)>1]; assert not dup,dup
    I.families; two=[f for f in I.families if I.one(f)!=f]; assert all(I.one(f) in I.families and fb.findData(f)<0 for f in two)
    if '굴림' in I.families and 'Gulim' in I.families: assert I.one('굴림')=='Gulim' and n.count('굴림')==1; fb.show_font('굴림'); assert fb.currentText()=='굴림' and fb.currentData()=='Gulim'; assert fontask._default()=='Gulim'
    return f'전체 {len(I.families)} → {len(n)}, 합친 이름 {len(two)}'
@test('글꼴 경고: 5분·항상 무시, 도구 메뉴')
def _():
    from core.paths import settings as S
    def reopen(): lostpdf(); w.open_file(O+'/lost.pdf'); spin(400); w.set_tool('edit')
    def shut(): V().finish_box(); V().s.saved=V().s.index; w.close_tab(); spin(50)
    fontask.mute('show'); m=next(a.menu() for a in next(a.menu() for a in w.menuBar().actions() if '도구' in a.text()).actions() if a.text()=='없는 글꼴 경고'); on=lambda:(m.aboutToShow.emit(),[a.text() for a in m.actions() if a.isChecked()])[1]; assert on()==['항상 표시']
    got=[]
    def f5(d): d.never.setChecked(True); d.five.setChecked(True); got.append((d.never.isChecked(),d.box.currentText(),[l.text() for l in d.findChildren(QLabel)])); d.grab().save(SHOT+'/n12_ask.png'); d.ok.click()
    reopen(); dlg(f5); click(0,100,136); spin(100); assert got and not got[0][0] and '대체 글꼴' in got[0][2] and V().box; shut(); assert on()==['5분간 무시']
    reopen(); s=dlg(lambda d:d.reject(),400); click(0,100,136); spin(500); assert not s and V().box and V().s.swap; shut()
    S.set('font_warn',time.time()-1); assert on()==['항상 표시']; reopen(); s=dlg(lambda d:(d.never.setChecked(True),d.ok.click())); click(0,100,136); spin(100); assert s; shut(); assert on()==['항상 무시']
    reopen(); s=dlg(lambda d:d.reject(),400); click(0,100,136); spin(500); assert not s and V().box; shut()
    next(a for a in m.actions() if a.text()=='항상 표시').trigger(); assert fontask.muted()=='show'; reopen(); s=dlg(lambda d:d.reject()); click(0,100,136); spin(100); assert s and not V().box; shut()
@test('정보 창·메뉴·패널 문구')
def _():
    keep=update.latest; out=[]
    def run(v,name):
        update.latest=(lambda:v) if not isinstance(v,Exception) else (lambda:(_ for _ in ()).throw(v)); d=about.About(w); d.show(); spin(50); d.btn.click(); spin(250); out.append((d.state.text(),d.btn.text(),d.state.styleSheet())); d.grab().save(SHOT+f'/n13_{name}.png'); t=' '.join(l.text() for l in d.findChildren(QLabel)); assert '버전 1.0' in t and 'AGPL' in t and '오픈소스 고지' in t and not any(x in t for x in ('만든이','지원 환경','홈페이지','오류 신고')),t; h0=d.height(); d.more.click(); spin(80); T_=d.text.toPlainText(); assert d.text.isVisible() and 'AFFERO GENERAL PUBLIC LICENSE' in T_ and 'END OF TERMS' in T_; d.grab().save(SHOT+f'/n13_{name}_all.png'); [(d.pick.setCurrentIndex(i),d.text.toPlainText()) for i in range(d.pick.count())]; assert len(d.text.toPlainText())>800; d.more.click(); spin(50); assert not d.text.isVisible() and d.height()==h0,(d.height(),h0); d.close(); d.deleteLater()
    run(None,'ok'); run({'version':'9.0.0','notes':'','url':'','size':0,'sha':'','page':''},'new'); run(OSError('x'),'off'); update.latest=keep
    assert out[0][0]=='최신버전입니다.' and theme.C['good'] in out[0][2] and out[1][0]=='업데이트가 있습니다.' and theme.C['danger'] in out[1][2] and '확인하지' in out[2][0],out
    M={a.text():[x.text() for x in a.menu().actions()] for a in w.menuBar().actions()}; al=sum(M.values(),[]); assert not {'왼쪽 패널','전체 화면','화면 분할','단축키','업데이트 확인'}&set(al),M
    w.open_file(O+'/base2.pdf') if os.path.exists(O+'/base2.pdf') else w.open_file(O+'/lost.pdf'); spin(300); w.activateWindow(); w.raise_(); spin(150); V().setFocus(); a=w.side.isVisible(); QTest.keyClick(w.windowHandle(),Qt.Key_F4); spin(300); b=w.side.isVisible() and w.side.width()>20; QTest.keyClick(w.windowHandle(),Qt.Key_F4); spin(300); assert a!=b,(a,b); QTest.keyClick(w.windowHandle(),Qt.Key_2,Qt.ControlModifier|Qt.AltModifier); spin(200); assert len(w.panes.list)==2; w.side_by_side(1); spin(100)
    w.show_side('annots'); spin(200); shot2('n14_annots'); assert w.side.a_empty.isVisible()==(w.side.alist.count()==0) and w.side.a_empty.text()=='현재 주석이 없습니다.'; w.show_side('history'); spin(200); shot2('n15_hist')
@test('분할 단추: 문서가 없으면 꺼짐')
def _():
    while w.views: V().s.saved=V().s.index; w.close_tab(); spin(30)
    w.side_by_side(1); spin(50); b=w.tb['panes']; assert not b.isEnabled(); w.welcome.tiles[2][0].click(); spin(80); assert not w.tb['side'].isChecked(); assert len(w.panes.list)==2 and b.isEnabled(); w.side_by_side(1); spin(50); assert not b.isEnabled() and w.stack.currentWidget() is w.welcome; w.open_file(O+'/lost.pdf'); spin(200); assert b.isEnabled()
@test('분할하여 보기: 왼쪽 2분할, 오른쪽 3분할')
def _():
    while w.views: V().s.saved=V().s.index; w.close_tab(); spin(30)
    w.side_by_side(1); spin(50); b=w.welcome.tiles[2][0]; assert b.text()=='분할하여 보기'; W_,H_=b.width(),b.height()
    def mv(x): q=QPointF(x,H_/2); app.sendEvent(b,QMouseEvent(QEvent.MouseMove,q,QPointF(b.mapToGlobal(q.toPoint())),Qt.NoButton,Qt.NoButton,Qt.NoModifier)); spin(30)
    app.sendEvent(b,QEnterEvent(QPointF(20,40),QPointF(20,40),QPointF(20,40))); assert b.half==0; shot2('n16_half2'); mv(W_-20); assert b.half==1; shot2('n17_half3'); app.sendEvent(b,QEvent(QEvent.Leave)); assert b.half is None
    for x,n in ((20,2),(W_-20,3)): QTest.mouseClick(b,Qt.LeftButton,Qt.NoModifier,QPoint(x,40)); spin(80); assert len(w.panes.list)==n,(n,len(w.panes.list)); w.side_by_side(1); spin(50); assert b.half is None
@test('패널 단추: 문서가 없으면 꺼짐, 열면 지난 상태')
def _():
    from core.paths import settings as S; sb=w.tb['side']
    for keep in (True,False):
        while w.views: V().s.saved=V().s.index; w.close_tab(); spin(30)
        w.side_on=keep; S.set('side',keep); w._refresh(); spin(50); assert w.focusWidget() is w.welcome,w.focusWidget(); assert not sb.isEnabled() and not [k for k,b in w.tb.items() if b.isChecked()]; w.toggle_side(); assert S.get('side')==keep; w.open_file(O+'/lost.pdf'); spin(150); assert w.tb['select'].isChecked() and sb.isEnabled() and sb.isChecked()==keep==w.side.isVisible(),(keep,sb.isChecked())
    w.show_side('pages'); assert S.get('side') is True and sb.isChecked()
@test('버전 비교')
def _(): N=update.numbers; assert N('v1.2')==(1,2,0,0) and N('1.0.0')<N('1.0.1')<N('1.10') and N('1.1-beta') is None and N('2.0b1') is None and N('')is None
class H_(http.server.BaseHTTPRequestHandler):
    data={}
    def do_GET(s): b=s.data.get(s.path.split('?')[0]); s.send_response(200 if b else 404); s.send_header('Content-Length',str(len(b or b''))); s.end_headers(); s.wfile.write(b or b'')
    def log_message(s,*a): pass
@test('업데이트: 베타·초안 제외, 새 버전 알림, 확인과 압축 풀기')
def _():
    srv=http.server.ThreadingHTTPServer(('127.0.0.1',0),H_); threading.Thread(target=srv.serve_forever,daemon=True).start(); base=f'http://127.0.0.1:{srv.server_port}'; os.environ['GOCHIM_TEST_API']=base; from pathlib import Path
    z=Path(O)/'up.zip'
    with zipfile.ZipFile(z,'w') as q: q.writestr('고침 PDF/고침 PDF.exe','new'); q.writestr('고침 PDF/_internal/a.txt','1')
    b=z.read_bytes(); rel=lambda t,pre=False,draft=False,a=True: {'tag_name':t,'prerelease':pre,'draft':draft,'body':'바뀐 점\n- 하나','html_url':'x','assets':[{'name':'GochimPDF-2.0.zip','size':len(b),'digest':'sha256:'+hashlib.sha256(b).hexdigest(),'browser_download_url':base+'/f.zip'}] if a else []}
    P='/repositories/1508526371/releases'; put=lambda *r: H_.data.update({P:json.dumps(r).encode() if r else b'[]','/f.zip':b})
    assert update.latest() is None; put(); assert update.latest() is None; put(rel('1.0')); assert update.latest() is None; put(rel('1.0.0')); assert update.latest() is None; put(rel('2.0.0',pre=True),rel('1.9.0-beta'),rel('3.0',draft=True),rel('4.0',a=False)); assert update.latest() is None; put(rel('2.0.0',pre=True),rel('1.0.2'),rel('v1.1.0'),rel('1.0.9')); i=update.latest(); assert i['version']=='1.1.0',i
    seen=[]; dlg(lambda d:(seen.append([l.text() for l in d.findChildren(QLabel)]+[x.text() for x in d.findChildren(QPushButton)]),d.grab().save(SHOT+'/n11_up.png'),btn(d,'아니요').click())); w.check_update(); spin(900); assert seen and any('업데이트 하시겠습니까' in x for x in seen[0]) and '예' in seen[0],seen
    root=Path(O)/'inst'/'고침 PDF'; shutil.rmtree(root.parent,ignore_errors=True); root.mkdir(parents=True); assert update.writable(root); new=update.fetch(i,root); assert (new/'고침 PDF.exe').read_text()=='new' and new.parent.parent==update.stage_dir(root); assert not (update.stage_dir(root)/'new.zip').exists()
    f=updater.Fetch(w,i,root); f.exec(); assert f.new and not f.error
    try: update.fetch({**i,'sha':'0'*64},root); assert 0
    except update.UpdateError: pass
    assert not update.stage_dir(root).exists(); assert update.fetch(i,root,stop=lambda:True) is None; seen.clear(); H_.data.clear(); dlg(lambda d:(seen.append([l.text() for l in d.findChildren(QLabel)]),d.accept())); w.check_update(); spin(700); assert not seen,seen; srv.shutdown(); srv.server_close(); os.environ['GOCHIM_TEST_API']='http://127.0.0.1:9'; n=len(seen); w.check_update(); spin(500); assert len(seen)==n; del os.environ['GOCHIM_TEST_API']
@test('오른쪽 맞춤·양식 칸 유지·아랍어 안내')
def _():
    from core import textmodel as T
    d=pymupdf.open(); p=d.new_page()
    for i,t in enumerate(('Short line','A somewhat longer line','Mid length line')): p.insert_text((400-pymupdf.get_text_length(t,'helv',12),100+i*18),t,fontname='helv',fontsize=12)
    k=pymupdf.Widget(); k.field_type=pymupdf.PDF_WIDGET_TYPE_TEXT; k.field_name='f'; k.rect=pymupdf.Rect(60,300,260,330); k.border_color=(1,0,0); k.border_width=2; k.field_value='value'; p.add_widget(k)
    f=O+'/right.pdf'; d.save(f); w.open_file(f); spin(400); v=w.view; n=lambda: sum(1 for x in range(60,260,4) if v.items_[0].pm.toImage().pixelColor(int(x*v.items_[0].scale_),int(301*v.items_[0].scale_)).green()<120)
    a=n(); w.set_tool('edit'); b=T.page_boxes(v.s.doc,v.s.doc[0],v.s.chooser)[0]; assert {q['al'] for q in b['paras']}=={'right'},b['paras']; v.open_box(0,b); assert a>30 and n()==a,(a,n()); v.cancel_box(); v.s.revert(0)
    d=pymupdf.open(); p=d.new_page()
    for r in range(6):
        for a,b in ((60,110),(110,180)): p.draw_rect((a,60+r*14,b,74+r*14),width=.5)
        t=f'{(r+1)*7345:,}'; p.insert_text((108-pymupdf.get_text_length(t,'helv',9),71+r*14),t,fontname='helv',fontsize=9); p.insert_text((112,71+r*14),f'note {r+1}',fontname='helv',fontsize=9)
    p.insert_text((60,300),'one',fontname='helv',fontsize=12); p.insert_text((60+pymupdf.get_text_length('one','helv',12),300),' ',fontname='helv',fontsize=12); p.insert_text((60+pymupdf.get_text_length('one ','helv',12),300),'two',fontname='helv',fontsize=12)
    x=[T.box_text(b) for b in T.page_boxes(d,p,v.s.chooser)]; assert any('7,345' in q and 'note' not in q for q in x) and 'one two' in x,x
    assert T.is_rtl({'paras':[{'runs':[{'t':'\u0627\u0644'}]}]}) and not T.is_rtl({'paras':[{'runs':[{'t':'가나 abc'}]}]}); w.close_tab()
@test('업데이트 확인: 다른 단추가 깜박이지 않음')
def _():
    from ui import about; d=about.About(w); d.show(); spin(250); d.activateWindow(); spin(100)
    d.checker.start=lambda: QTimer.singleShot(150,lambda: d.checker.found.emit(None))
    see=lambda: (d.size().toTuple(),d.more.geometry().getRect(),d.more.hasFocus(),d.more.grab().toImage())
    a=see()
    for _ in range(40):                 # 창이 다 그려진 뒤의 모습을 기준으로 삼는다
        spin(60); b=see()
        if a==b: break
        a=b
    bad=[]; QTest.mouseClick(d.btn,Qt.LeftButton)
    for _ in range(60): spin(8); bad+=[1] if see()!=a else []
    assert not bad and d.state.text()=='최신버전입니다.' and not d.busy,(len(bad),d.state.text()); d.close(); return '60번 모두 그대로'
@test('첫 화면 안내·민감 정보 제거 이름·찾기 기본 체크 없음')
def _():
    old=settings.get('recent',[]); h=w.findChild(__import__('ui.home',fromlist=['Home']).Home); vs=list(w.views)
    while w.views: w.close_tab()
    settings.set('recent',[]); h.refresh(); spin(150); e=h.empty; assert e.isVisible() and e.text()=='PDF 파일을 이 곳에 끌어다 놓아도 됩니다.' and not h.head.isVisible() and not h.list.isVisible() and not h.clear.isVisible(); w.grab().save(SHOT+'/n_home.png')
    c=e.mapTo(h,e.rect().center()); assert abs(c.x()-h.width()/2)<3,c; settings.set('recent',[O+'/right.pdf']); h.refresh(); spin(150); assert not e.isVisible() and h.head.isVisible() and h.list.count()==1; settings.set('recent',old)
    w.open_file(O+'/right.pdf'); spin(300); assert w.tools['redact'].text()=='민감 정보 제거',w.tools['redact'].text(); w.grab().save(SHOT+'/n_bar.png')
    f=D.FindSensitive(w,w.view.s.doc,w._scope_box()); f.show(); spin(80); assert not any(c.isChecked() for c in f.c.values()); f.scan(); assert f.tree.topLevelItemCount()==0 and '체크하거나' in f.warn.text(); f.grab().save(SHOT+'/n_find.png'); f.c['이메일'].setChecked(True); f.scan(); assert not f.warn.isVisible(); f.close()
@test('색 추가·이름')
def _(): from ui.colors import Picker; p=Picker(o.color,False); p._details(); assert '색 추가' in [b.text() for b in p.findChildren(QPushButton)]; assert w.windowTitle().endswith('고침 PDF'),w.windowTitle()
print(f'통과 {sum(k for _,k in res)}/{len(res)}',[n for n,k in res if not k]); sys.stdout.flush(); os._exit(0)
