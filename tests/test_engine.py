"""엔진 전체 자동 테스트"""
import sys,os,time,io,json,shutil; H=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,os.path.join(H,'..','src'))
if sys.platform!='win32': os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtWidgets import QApplication; app=QApplication([])
import pymupdf, traceback
from PIL import Image, ImageDraw
from core import textmodel as T, fonts as F, pages as P, redact, search, marks, content, convert, compress, compare, session, worker, ocr
W=sys.platform=='win32'; FT='Malgun Gothic' if W else 'Noto Sans CJK KR'; SF='Batang' if W else 'Noto Serif CJK KR'
O=os.path.join(H,'out'); shutil.rmtree(O,ignore_errors=True); os.makedirs(O)
R,PA,BX=T.new_run,T.new_para,T.new_box
res=[]
def test(name):
    def deco(fn):
        t=time.time()
        try: r=fn(); res.append((name,True)); print('OK  ',name,f'{time.time()-t:.2f}s',r or '')
        except Exception: res.append((name,False)); print('FAIL',name); traceback.print_exc(limit=-3,file=sys.stdout)
    return deco
def img(color,text='IMG',size=(400,300)):
    im=Image.new('RGB',size,color); ImageDraw.Draw(im).text((150,130),text,fill='white'); b=io.BytesIO(); im.save(b,'JPEG',quality=95); return b.getvalue()
S=session.Session()
def make():
    d=S.doc
    for i in range(3): d.new_page(width=595,height=842)
    for i in range(4):
        pg=d[i]
        T.write_box(d,pg,BX(60,50,475,paras=[PA(runs=[R(f'제{i+1}장 문서 제목',f=[FT],z=20,w=700)])]),S.pool)
        T.write_box(d,pg,BX(60,100,475,paras=[PA(al='justify',lh=1.6,runs=[R(f'본문 {i+1}페이지입니다. 이 문서는 자동 시험용으로 만든 문서이며 홍길동의 주민등록번호는 900101-1234567이고 전화는 010-1234-5678, 이메일은 test@example.com 입니다. Second sentence with Apple and apple words for searching.',f=[FT],z=11)])]),S.pool)
        pg.insert_image(pymupdf.Rect(60,250,260,400),stream=img((40+50*i,90,160),f'P{i+1}'))
        for r in range(4):
            for c in range(3):
                pg.draw_rect(pymupdf.Rect(60+c*120,450+r*24,180+c*120,474+r*24),width=.7)
        ops=[BX(66+c*120,455+r*24,110,paras=[PA(runs=[R([['항목','수량','금액'],['사과','3','1,500'],['배','12','24,000'],['합계','15','25,500']][r][c],f=[FT],z=10)])]) for r in range(4) for c in range(3)]
        for b in ops: T.write_box(d,pg,b,S.pool)
    S.commit('본문 작성')
@test('문서 작성·이력')
def _(): make(); assert S.can_undo and len(S.states)==2; S.goto(0); assert S.doc.page_count==1; S.goto(1); assert S.doc.page_count==4; return os.path.getsize(S.state_file)
@test('텍스트 상자 다시 읽기·수정')
def _():
    pg=S.doc[0]; bs=T.page_boxes(S.doc,pg,S.chooser); n=len(bs); b=next(x for x in bs if '본문' in T.box_text(x)); assert b.get('own')
    T.remove_box(S.doc,pg,b); b['paras'][0]['runs'][0]['t']=b['paras'][0]['runs'][0]['t'].replace('홍길동','김철수'); T.write_box(S.doc,pg,b,S.pool); S.commit('수정')
    t=S.doc[0].get_text(); assert '김철수' in t and '홍길동' not in t; return n
@test('모델 없는 외부 문서처럼 읽기')
def _():
    d=pymupdf.open(S.state_file); e=F.EmbeddedFonts(); pg=d[0]; d.xref_set_key(pg.xref,'PEBoxes','null')
    bs=T.page_boxes(d,pg,T.FontChooser(d,e)); r=[(b['paras'][0]['runs'][0]['f'][0],b['paras'][0]['al'],round(b['paras'][0]['lh'],2)) for b in bs][:3]
    for b in bs: T.remove_box(d,pg,b)
    assert not pg.get_text().strip(), pg.get_text(); assert len(pg.get_drawings())>=12 and len(pg.get_images())==1; return r
@test('내장 글꼴만으로 편집')
def _():
    d=pymupdf.open(S.state_file); pg=d[0]; d.xref_set_key(pg.xref,'PEBoxes','null'); e=F.EmbeddedFonts(); ch=T.FontChooser(d,e); old=F.index.resolve; F.index.resolve=lambda n:None
    try:
        b=T.page_boxes(d,pg,ch)[1]; r=b['paras'][0]['runs'][0]; assert '원본' in r['f'][0], r['f']; T.remove_box(d,pg,b); b['paras'][0]['runs'][-1]['t']+=' 뷁 새글자'; T.write_box(d,pg,b,session.FontPool(d))
        d.save(O+'/emb.pdf'); pg.get_pixmap(dpi=90).save(O+'/emb.png'); assert '새글자' in ''.join(pg.get_text().split()); return r['f']
    finally: F.index.resolve=old
@test('글꼴 이름이 겉과 속에서 다르게 적힌 문서')
def _():
    f=os.path.join(H,'..','src/assets/fonts/Pretendard-Bold.otf'); r=[]
    for a,b in (('Pretendard-Bold','Pretendard#20Bold'),('Pretendard#20Bold','Pretendard-Bold'),('AAAAAA+Pretendard-Bold','BBBBBB+Pretendard#20Bold')):
        d=pymupdf.open(); p=d.new_page(); p.insert_font('F0',fontfile=f); p.insert_text((50,100),'제목 Title',fontname='F0',fontsize=20); x=p.get_fonts(full=True)[0][0]; d.xref_set_key(x,'BaseFont','/'+a); d.xref_set_key(F._descendant(d,x),'BaseFont','/'+b)
        d=pymupdf.open('pdf',d.tobytes()); p=d[0]; n=p.get_text('dict')['blocks'][0]['lines'][0]['spans'][0]['font']; g=F.EmbeddedFonts().family(d,p,n); assert g and '원본' in g[0] and g[1]==700,(a,b,n,g)
@test('찾기·개인정보 찾기')
def _():
    pg=S.doc[1]; a=search.find(pg,search.build_pattern('apple')); b=search.find(pg,search.build_pattern('apple',case=True)); assert (len(a),len(b))==(2,1),(len(a),len(b))
    k=search.find_sensitive(pg,search.PATTERNS); assert {h.kind for h in k}>={'주민등록번호','전화번호','이메일'},[(h.kind,h.text) for h in k]; return [(h.kind,h.text) for h in k]
@test('민감정보 영구 삭제')
def _():
    m={}; w=[]
    for pg in S.doc:
        for h in search.find_sensitive(pg,['주민등록번호','전화번호']): m.setdefault(pg.number,[]).extend(h.rects); w.append(h.text)
        m.setdefault(pg.number,[]).append(pymupdf.Rect(60,250,150,300))
    left=redact.apply(S.doc,m,words=w); assert not left,left; S.commit('삭제'); S.save(O+'/red.pdf')
    d=pymupdf.open(O+'/red.pdf'); d[0].get_pixmap(dpi=90).save(O+'/red.png')
    raw=''.join((d.xref_object(x)+(d.xref_stream(x) or b'').decode('latin-1')) for x in range(1,d.xref_length())); 
    for s in ('1234567','1234-5678'):
        assert s not in raw and s.encode('utf-16-be').hex().upper() not in raw.upper(), s
    t=d[1].get_text(); assert '1234567' not in t and '주민등록번호는' in t and '이고 전화는' in t and 'test@example.com' in t, t
@test('제거: 줄 가운데를 지워도 남은 글은 제자리, 다른 표시는 보존')
def _():
    from core.search import page_chars
    for op in (b'[(ABCDEFGHIJ mmwwiill 1234567890)]TJ',b'(ABCDEFGHIJ mmwwiill 1234567890)Tj',b'[(ABC)-90(DEFGHIJ m)30(mwwii)-15.5(ll 1234\\(\\)567890)]TJ'):
        for cut in (.2,.35,.49,.51,.65,.8):
            d=pymupdf.open(); pg=d.new_page(); pg.insert_text((60,100),'x',fontsize=14); d.update_stream(pg.get_contents()[0],b'q BT 1 0 0 1 60 742 Tm /helv 14 Tf '+op+b' ET Q'); t,c=page_chars(pg); a,b=t.index('D'),t.index('w')
            pg.add_redact_annot((300,300,320,320)); x0=c[a][0]+(c[a][2]-c[a][0])*cut; x1=c[b][0]+(c[b][2]-c[b][0])*cut; r=pymupdf.Rect(x0,c[a][1],x1,c[a][3]); left=redact.apply(d,{0:[r]}); q=pymupdf.open(stream=d.tobytes())[0]; t2,c2=page_chars(q); now=[(z,round(k[0],1)) for z,k in zip(t2,c2) if k]
            assert not left and all((z,round(k[0],1)) in now for z,k in zip(t,c) if k and (k[2]<=x0 or k[0]>=x1) and z!=' '),(op,cut,left,now); assert not any(x0<k[0]+(k[2]-k[0])/2<x1 for z,k in zip(t2,c2) if k and z!=' '); assert [x.type[1] for x in q.annots()]==['Redact']
@test('이미지 이동·교체·삭제')
def _():
    S.goto(2); pg=S.doc[0]; i=content.list_images(S.doc,pg); assert len(i)==1; content.place_image(S.doc,pg,i[0],(300,200,400,300)); j=content.list_images(S.doc,pg)[0]; assert abs(j.bbox-pymupdf.Rect(300,200,400,300))<1,j.bbox
    content.replace_image(S.doc,pg,j,img((200,0,0),'NEW')); L=[(k.name,k.nested,k.bbox) for k in content.list_images(S.doc,pg)]; assert len(L)==1,L; content.delete_image(S.doc,pg,content.list_images(S.doc,pg)[0]); assert not content.list_images(S.doc,pg); S.revert()
@test('페이지 관리')
def _():
    d=S.doc; T_=lambda: [p.get_text()[:2] for p in d]; d.set_toc([[1,'A',1],[1,'B',3]]); P.move(d,[2],0); assert d[0].get_text().startswith('제3장'); assert [r[2] for r in d.get_toc()]==[2,1],d.get_toc()
    P.duplicate(d,[0,1]); assert d.page_count==6 and d[1].get_text().startswith('제3장') and d[3].get_text().startswith('제1장'); P.rotate(d,[0],90); P.delete(d,[1]); P.insert_blank(d,1,300,300); assert d[1].rect.width==300
    d[2].add_highlight_annot(pymupdf.Rect(60,100,200,120)); P.resize(d,[2],300,424); assert round(d[2].rect.width)==300; _p=d[2]; a=next(_p.annots()).rect; assert a.x1<120,a; P.crop(d,[3],(50,50,400,400)); assert round(d[3].rect.width)==350
    P.resize(d,[0],842,595); d[0].get_pixmap().save(O+'/rs.png'); s=pymupdf.open(S.state_file); P.insert_from(d,s,2); assert d.page_count==10; P.replace(d,0,pymupdf.open(S.state_file),3); assert d[0].get_text().startswith('제4장'); S.commit('페이지'); return d.page_count
@test('회전된 페이지 텍스트')
def _():
    S.goto(2); pg=S.doc[0]; pg.set_rotation(90)
    with T.unrotated(pg):
        b=T.page_boxes(S.doc,pg,S.chooser)[0]; T.remove_box(S.doc,pg,b); b['paras'][0]['runs'][0]['t']='회전 수정'; T.write_box(S.doc,pg,b,S.pool)
    assert '회전 수정' in pg.get_text(); S.revert()
@test('워터마크')
def _():
    S.doc[1].set_rotation(90); marks.watermark(S.doc,S.pool,range(4),{'kind':'text','text':'대외비','font':FT,'size':80,'color':'#ff0000','alpha':.25,'angle':-45,'pos':'center'}); marks.watermark(S.doc,S.pool,range(4),{'kind':'image','image':img((0,120,0)),'scale':.2,'alpha':.5,'angle':20,'pos':'bottom-right'})
    S.doc[0].get_pixmap(dpi=60).save(O+'/w0.png'); S.doc[1].get_pixmap(dpi=60).save(O+'/w1.png'); n=marks.remove_watermarks(S.doc); assert n==8,n; assert '대외비' not in S.doc[0].get_text(); S.revert()
@test('암호 설정·해제')
def _():
    n=len(S.states); S.set_security('open1','own1',{'print':False,'copy':False}); S.save(O+'/sec.pdf')
    try: session.Session(O+'/sec.pdf'); assert 0
    except session.PasswordNeeded: pass
    a=session.Session(O+'/sec.pdf','open1'); assert not a.full_access and not a.allowed('copy') and not a.allowed('print') and a.allowed('modify'); assert not a.unlock('x') and a.unlock('own1') and a.full_access; a.set_security(); a.save(O+'/open.pdf'); a.goto(0); assert not a.allowed('copy') or a.full_access; a.close()
    d=pymupdf.open(O+'/open.pdf'); assert not d.is_encrypted and not d.needs_pass; S.goto(S.index-1)
@test('저장 후 원본 보존')
def _(): S.save(O+'/base.pdf'); assert not S.dirty; return os.path.getsize(O+'/base.pdf')
def job(**k):
    p=O+'/job.json'; json.dump(k,open(p,'w',encoding='utf-8'),ensure_ascii=False); 
    if os.path.exists(p+'.out'): os.remove(p+'.out')
    worker.main(p); r=json.loads(open(p+'.out',encoding='utf-8').read().splitlines()[-1]); assert 'done' in r, r.get('trace') or r; return r['done']
for f in ('jpg','png','webp','txt','html','docx','pptx','xlsx'):
    @test('변환 '+f)
    def _(): 
        r=job(job='convert',file=O+'/base.pdf',pages=[0,1],format=f,target=O if f in('jpg','png','webp') else O+'/c.'+f,stem='c',dpi=100,quality=85); return [os.path.getsize(x) for x in r]
@test('변환: 다른 프로그램이 만든 PDF·겹친 문단·아주 작은 쪽')
def _():
    d=pymupdf.open(); p=d.new_page(); y=80
    for i in range(12): p.insert_text((60,y),f'Outside text line {i} with several words in it',fontsize=11+i%2*4); y+=(9 if i%4==3 else 17)
    d.save(O+'/raw.pdf'); q=pymupdf.open(); q.new_page(width=50,height=30).insert_text((4,18),'tiny',fontsize=8); q.save(O+'/tiny.pdf')
    H0=os.path.dirname(os.path.abspath(__file__)); fs=[x for x in (O+'/raw.pdf',O+'/tiny.pdf',os.path.join(H0,'latex.pdf'),os.path.join(H0,'..','tests','latex.pdf')) if os.path.exists(x)]
    for x in fs:
        for f in ('txt','html','docx','pptx','xlsx'): r=job(job='convert',file=x,pages=[0],format=f,target=O+'/r.'+f); assert os.path.getsize(r[0])>0
    job(job='convert',file=O+'/raw.pdf',pages=[0],format='txt',target=O+'/r.txt'); assert 'Outside text line 7' in open(O+'/r.txt',encoding='utf-8-sig').read(); return len(fs)
@test('엑셀 내용')
def _():
    import openpyxl; w=openpyxl.load_workbook(O+'/c.xlsx').worksheets[0]; v=[c.value for r in w for c in r]; assert 24000 in v and '사과' in v, v
@test('이미지→PDF·병합·분할')
def _():
    for n,c in enumerate(('red','green')): Image.new('RGBA' if n else 'RGB',(300,200),c).save(f'{O}/i{n}.'+('webp' if n else 'png'))
    convert.images_to_pdf([O+'/i0.png',O+'/i1.webp'],O+'/imgs.pdf'); job(job='merge',files=[[O+'/base.pdf',''],[O+'/imgs.pdf',''],[O+'/i0.png','']],target=O+'/m.pdf'); d=pymupdf.open(O+'/m.pdf'); assert d.page_count==7 and len(d.get_toc())==3
    r=job(job='split',file=O+'/m.pdf',groups=[[0,2,4,6],[1,3,5]],names=['홀수','짝수'],target=O,stem='s'); assert [pymupdf.open(x).page_count for x in r]==[4,3]; assert P.parse_ranges('1-3, 5, 6-',7)==[[0,1,2],[4],[5,6]]
@test('압축')
def _():
    d=pymupdf.open(); pg=d.new_page(); im=Image.effect_noise((2400,3000),70).convert('RGB'); b=io.BytesIO(); im.save(b,'JPEG',quality=95); pg.insert_image(pg.rect,stream=b.getvalue()); d.save(O+'/big.pdf'); r={}
    for k,o in compress.PRESETS.items(): r[k]=job(job='compress',file=O+'/big.pdf',target=O+f'/z_{k}.pdf',options=o)
    assert r['high']['after']<r['normal']['after']<r['low']['after']<r['low']['before'], r; return {k:v['after'] for k,v in r.items()}, r['low']['before']
@test('비교')
def _():
    a=session.Session(O+'/base.pdf'); d=a.doc; pg=d[1]; b=next(x for x in T.page_boxes(d,pg,a.chooser) if '본문' in T.box_text(x)); T.remove_box(d,pg,b); b['paras'][0]['runs'][0]['t']=b['paras'][0]['runs'][0]['t'].replace('자동 시험용','수동 검사용'); T.write_box(d,pg,b,a.pool); pg=d[2]; i=content.list_images(d,pg)[0]; content.replace_image(d,pg,i,img((250,0,0))); d[3].draw_circle((400,650),40); d.new_page(0); a.commit('x'); a.save(O+'/base2.pdf'); a.close()
    r=job(job='compare',file=O+'/base.pdf',other=O+'/base2.pdf'); s=[(x['a'],x['b'],[(q['type'],q['a'][:20],q['b'][:20]) for q in x['diffs']]) for x in r]; assert r[0]['a'] is None and len(r)==5 and s[1][2]==[] and s[2][2][0][0]=='mod' and s[3][2][0][0]=='img' and s[4][2][0][0]=='shape',s; return s[2][2]
@test('OCR')
def _():
    src=pymupdf.open(O+'/base.pdf'); px=src[0].get_pixmap(dpi=200); d=pymupdf.open(); pg=d.new_page(width=595,height=842); pg.insert_image(pg.rect,stream=px.tobytes('jpg')); d.save(O+'/scan.pdf'); r=job(job='ocr',file=O+'/scan.pdf',pages=[0],mode='ko'); txt=' '.join(l['t'] for l in r['0']); ocr.write_layer(d,{0:r['0']}); h=search.find(d[0],search.build_pattern('010-1234-5678')); assert h, txt; d.save(O+'/scan_ocr.pdf',garbage=3,deflate=True); return h[0].rects, txt[:260]
@test('특수 글꼴(OTF·가변·Type 1)')
def _():
    from PySide6.QtGui import QFontDatabase
    from core.paths import ASSETS
    QFontDatabase.addApplicationFont(str(ASSETS/'fonts/Pretendard-Regular.otf')); F.index._families=None
    d=pymupdf.open(); pg=d.new_page(); pool=session.FontPool(d); fams=[f for f in ('Pretendard','Bahnschrift','Segoe UI Variable','DM Sans','Bitter') if f in F.index.families]
    T.write_box(d,pg,BX(50,50,400,paras=[PA(runs=[R(f'{f} 한글 Test 123',f=[f],z=16,w=w)]) for f in fams for w in (400,700)]),pool); d.save(O+'/fonts.pdf',garbage=3); pg.get_pixmap(dpi=90).save(O+'/fonts.png')
    t=pymupdf.open(O+'/fonts.pdf')[0].get_text(); assert t.count('Test 123')==2*len(fams),t
    x=os.path.join(H,'latex.pdf')
    if os.path.exists(x):
        a=session.Session(x); b=T.page_boxes(a.doc,a.doc[0],a.chooser); assert any('원본' in r['f'][0] for q in b for p in q['paras'] for r in p['runs']); a.close()
    return fams
S.close()
bad=[n for n,o in res if not o]; print(f'\n{len(res)-len(bad)}/{len(res)} 통과', bad)
