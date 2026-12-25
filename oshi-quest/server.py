from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, FileResponse, HTMLResponse, Response
from starlette.middleware.gzip import GZipMiddleware
from starlette.concurrency import run_in_threadpool
from bs4 import BeautifulSoup
import requests,re,json,os,time,hashlib,threading
from urllib.parse import urljoin,urlparse,quote,parse_qs
from datetime import datetime,timezone,timedelta
from pathlib import Path

ROOT=Path(__file__).resolve().parent
app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
app.add_middleware(GZipMiddleware,minimum_size=1024,compresslevel=4)
@app.get('/oq-worker.js')
def public_worker():
    return Response("const key='oq-public-shell-v1';\nasync function refresh(){\n const response=await fetch('/',{cache:'no-store'});\n if(response.ok&&!response.redirected&&response.headers.has('X-Oshi-Quest-Version')){\n  const cache=await caches.open(key);\n  await cache.put('/',response.clone());\n  return response;\n }\n throw Error('unavailable');\n}\nself.addEventListener('install',ev=>ev.waitUntil(refresh().then(()=>self.skipWaiting())));\nself.addEventListener('activate',ev=>ev.waitUntil(self.clients.claim()));\nself.addEventListener('fetch',ev=>{\n const u=new URL(ev.request.url);\n if(ev.request.method!=='GET'||ev.request.mode!=='navigate'||u.origin!==self.location.origin||u.pathname!=='/'||u.search)return;\n const fresh=refresh().catch(()=>null);\n ev.waitUntil(fresh.then(()=>{}));\n ev.respondWith((async()=>{\n const stored=await caches.open(key).then(c=>c.match('/')).catch(()=>null);\n return await Promise.race([fresh,new Promise(r=>setTimeout(()=>r(null),450))])||stored||await fresh||fetch(ev.request);\n })());\n});",media_type='application/javascript',headers={'Cache-Control':'no-cache'})
STORE='https://shop.nijisanji.jp'
API='https://holodex.net/api/v2'
HEAD={'User-Agent':'OshiQuestPersonalCatalog/1.0 (personal collection; low-frequency public pages)'}
CAT=[('M01',None),('M02',None),('M01','販売終了'),('M02','販売終了')]
HOSTS={'shop.nijisanji.jp','holodex.net','wikiwiki.jp','www.youtube.com','www.nijisanji.jp','nijisanji.jp'}
roster=json.loads((ROOT/'verified_data.json').read_text())['talents']
valid={t['name'] for t in roster}
lock=threading.Lock()
slots=threading.BoundedSemaphore(3)
last={}
def req(url,params=None,headers=None):
    for _ in range(4):
        u=urlparse(url)
        if u.scheme!='https' or u.netloc not in HOSTS:raise ValueError('取得先が許可されていません')
        with lock:
            wait=max(0,.55-(time.monotonic()-last.get(u.netloc,0)))
            if wait:time.sleep(wait)
            last[u.netloc]=time.monotonic()
        r=requests.get(url,params=params,headers=headers or HEAD,timeout=(5,18),allow_redirects=False)
        if r.is_redirect:
            url=urljoin(r.url,r.headers['Location']);params=None;continue
        r.raise_for_status()
        if len(r.content)>12_000_000:raise ValueError('取得データが大きすぎます')
        return r
    raise ValueError('リダイレクトが多すぎます')
def soup(url,params=None):return BeautifulSoup(req(url,params).text,'html.parser')
def text(el):return ' '.join(el.stripped_strings) if el else ''
def full(url):return urljoin(STORE+'/',url or '') if url else ''
def img(el):
    i=el if el and el.name=='img' else el.find('img') if el else None
    if not i:return ''
    for key in ['data-src','data-original','src']:
        v=i.get(key,'')
        if v and not v.startswith('data:') and not re.search(r'placeholder|noimage|no-image|loading',v,re.I):return full(v)
    return ''
def price(t):
    x=re.search(r'[¥￥]\s*([\d,]+)',t or '')
    return int(x.group(1).replace(',','')) if x else None
def status(t):
    for a,b in [('販売終了','販売終了'),('まもなく販売','発売予定'),('販売開始前','発売予定'),('在庫なし','在庫なし'),('販売中','販売中'),('まもなく終了','販売中')]:
        if a in t:return b
    return '未確認'
def product_id(url):
    p=urlparse(url).path.rsplit('/',1)[-1]
    return p[:-5] if p.lower().endswith('.html') else ''
def official_product(url):
    u=urlparse(url)
    return u.scheme=='https' and u.netloc=='shop.nijisanji.jp' and bool(re.search(r'/[^/]+\.html$',u.path)) and bool(re.search(r'\d',u.path))
def listing(doc):
    out={}
    for a in doc.find_all('a',href=True):
        url=full(a['href']);ident=product_id(url)
        if not official_product(url):continue
        node=a
        tile=a.find_parent(class_=re.compile(r'(^|\s)(product-tile|product-grid-item|product)(\s|$)'))
        for i in range(5):
            if price(text(node)) is not None:break
            if not node.parent:break
            node=node.parent
        if tile and price(text(tile)) is not None and len(text(tile))<500:node=tile
        raw=text(node);p=price(raw)
        if p is None or len(raw)>500:continue
        name=text(a)
        for sel in ['.product-name','.pdp-link','.tile-body .link','[itemprop=name]']:
            z=node.select_one(sel)
            if text(z):name=text(z);break
        if not name or name in ['商品詳細','詳しく見る']:
            im=node.find('img');name=im.get('alt','') if im else ''
        name=re.split(r'[¥￥]',name)[0].strip()
        name=re.sub(r'^(?:(?:NEW|再販|在庫なし|まもなく販売|まもなく終了|販売終了)\s*)+','',name)
        if not name:continue
        out[ident]={'id':ident,'name':name,'price':p,'image':img(node) or img(a),'url':url,'source':'公式','status':status(raw),'people':[n for n in valid if n in name],'tags':[],'detailPending':True,'isNew':bool(re.search(r'\bNEW\b',raw)),'priceRange':bool(re.search(r'[¥￥][\d,]+\s*[〜～~]',raw))}
    return list(out.values())
def namekey(s):
    import unicodedata
    return re.sub(r'\s+','',unicodedata.normalize('NFKC',s or '')).casefold()
def wiki_colors():
    url='https://wikiwiki.jp/nijisanji/'+quote('カラーコードまとめ',safe='')
    doc=soup(url);result={}
    for tr in doc.find_all('tr'):
        cells=tr.find_all(['td','th'],recursive=False)
        if len(cells)<5:continue
        nm=text(cells[0]);col=text(cells[1])
        if not re.fullmatch(r'#[0-9a-fA-F]{6}',col):continue
        if not all(re.fullmatch(r'\d{1,3}',text(c)) for c in cells[2:5]):continue
        result.setdefault(namekey(nm),col.upper())
    # Some public wiki responses expose wiki markup instead of a rendered table.
    for m in re.finditer(r'\|\~\[\[([^|\]\n]+)\]\]\|BGCOLOR\((#[0-9A-Fa-f]{6})\):[^|\n]+\|\d{1,3}\|\d{1,3}\|\d{1,3}\|',doc.get_text()):
        result.setdefault(namekey(m[1].split('>')[0]),m[2].upper())
    return result
def artist_index():
    result={namekey(t['name']):{'name':t['name'],'group':t.get('group','nijisanji')} for t in roster}
    errors=[]
    for group in ['nijisanji','nijisanji_en']:
        try:
            doc=soup(STORE+'/search/artist',{'cgid':group})
            found=0
            for a in doc.find_all('a',href=True):
                url=full(a['href']);path=urlparse(url).path
                if not re.fullmatch(r'/\d+/?',path):continue
                im=a.find('img')
                candidates=[text(a),im.get('alt','') if im else '',a.get('title','')]
                name=next((n for n in candidates if namekey(n) in result), '')
                if not name:
                    name=next((n for n in candidates if n and len(n)<45 and not re.search(r'商品|詳しく|一覧|公式',n)), '')
                if not name:continue
                k=namekey(name);row=result.setdefault(k,{'name':name,'group':group})
                image=img(a)
                if not image and im:
                    ss=im.get('data-srcset') or im.get('srcset','')
                    if ss:image=full(ss.split(',')[0].strip().split(' ')[0])
                if image and 'placeholder' not in image.lower():row['image']=image
                row['url']=url;found+=1
            if not found:errors.append(group+' 公式一覧解析不可')
        except Exception:errors.append(group+' 公式一覧接続失敗')
    try:
        colors=wiki_colors()
        aliases={'アイアアマレ':'Aia Amare','アルバーン・ノックス':'Alban Knox','浮奇・ヴィオレタ':'Uki Violeta','エナー・アールウェット':'Enna Alouette','エリーラペンドラ':'Elira Pendora','ヴェザリウスバンデージ':'Vezalius Bandage','ヴェールヴァーミリオン':'Ver Vermillion','ヴォックス・アクマ':'Vox Akuma','狂蘭メロコ':'Meloco Kyoran','クララチャームウッド':'Klara Charmwood','クロードクローマーク':'Claude Clawmark','ケイリクス・デボネア':'Kaelix Debonair','サニー・ブリスコー':'Sonny Brisko','ジール・ギンジョウカ':'Zeal Ginjoka','スカーレヨナグニ':'Scarle Yonaguni','セイブル':'Seible','ドッピオドロップサイト':'Doppio Dropscythe','フィナーナ竜宮':'Finana Ryugu','フリオドール':'Freodore','ベンタクロウブリンガー':'Vantacrow Bringer','ペトラグリン':'Petra Gurin','マリアマリオネット':'Maria Marionette','ミリー・パフェ':'Millie Parfait','闇ノシュウ':'Shu Yamino','ユウQウィルソン':'Yu Q Wilson','凉舞バレンウォート':'Ryoma Barrenwort','ルカ・カネシロ':'Luca Kaneshiro','レンゾット':'Ren Zotto'}
        for k,row in result.items():
            c=colors.get(k) or colors.get(namekey(aliases.get(k,'')))
            if c:row['color']=c;row['colorSource']='にじさんじ非公式Wiki カラーコードまとめ'
        if not colors:errors.append('Wikiカラー一覧解析不可')
    except Exception:errors.append('Wikiカラー一覧接続失敗')
    rows=list(result.values())
    return {'talents':rows,'images':sum(bool(x.get('image')) for x in rows),'colors':sum(bool(x.get('color')) for x in rows),'warnings':errors}
DATE_END=re.compile(r'(?:(\d{4})\s*[年/.-]\s*)?(\d{1,2})\s*[月/.-]\s*(\d{1,2})\s*日?(?:\s*[\(（][^）)]{1,10}[）)])?\s*(?:(\d{1,2}):(\d{2}))?')
def deadlines_from_text(raw):
    result=[]
    for m in re.finditer(r'(受注期間|販売期間|受付期間|申込期間|応募期間|予約期間|抽選期間|先行抽選|シリアル受付期間|販売締切|申込締切|受付締切)',raw):
        section=raw[m.end():m.end()+170]
        dates=list(DATE_END.finditer(section))
        if not dates:continue
        # Require a range or an explicit end marker; do not infer a deadline from a start alone.
        d=dates[1] if len(dates)>=2 and re.fullmatch(r'\s*(?:[〜～~]|から)\s*',section[dates[0].end():dates[1].start()]) else dates[0] if re.search(r'まで|締切|終了',section[dates[0].end():dates[0].end()+15]) else None
        if not d:continue
        year=d[1] or dates[0][1]
        if not year:continue
        if d is not dates[0] and not d[1] and int(d[2])<int(dates[0][2]):year=str(int(year)+1)
        try:
            day=datetime(int(year),int(d[2]),int(d[3])).date().isoformat()
            hour=f'{int(d[4]):02d}:{d[5]}' if d[4] is not None else ''
            if hour and (int(d[4])>23 or int(d[5])>59):continue
        except ValueError:continue
        row={'date':day,'time':hour,'label':m[1]}
        if row not in result:result.append(row)
    # Products often put the range before the phrase 'までの期間販売'.
    for m in re.finditer(r'(?:までの期間販売|まで販売)',raw):
        segment=raw[max(0,m.start()-110):m.start()]
        ds=list(DATE_END.finditer(segment))
        if not ds:continue
        d=ds[-1];year=d[1] or next((x[1] for x in reversed(ds) if x[1]),None)
        if not year:continue
        try:
            day=datetime(int(year),int(d[2]),int(d[3])).date().isoformat()
            hour=f'{int(d[4]):02d}:{d[5]}' if d[4] is not None else ''
        except ValueError:continue
        if not any(x['date']==day and x['time']==hour for x in result):result.append({'date':day,'time':hour,'label':'販売期限'})
    return result
def deadline_scan(body):
    # Bounded page scan; preserve source link and separate incomplete coverage.
    mode=body.get('mode','index')
    if mode=='index':
        urls=[];warnings=[]
        for u in [STORE+'/',STORE+'/M02-01','https://www.nijisanji.jp/events']:
            try:
                d=soup(u)
                for a in d.find_all('a',href=True):
                    x=urljoin(u,a['href']);p=urlparse(x)
                    if official_product(x):x=x.split('?')[0]
                    elif p.netloc in ('www.nijisanji.jp','nijisanji.jp') and re.fullmatch(r'/events/[^/]+/?',p.path):x=p.scheme+'://'+p.netloc+p.path
                    else:continue
                    if x not in urls:urls.append(x)
            except Exception:warnings.append(u+' 取得不可')
        return {'urls':urls[:100],'warnings':warnings,'limited':len(urls)>100}
    urls=body.get('urls',[])
    if not isinstance(urls,list) or len(urls)>3:raise ValueError('締切取得は3ページずつ')
    result=[];warnings=[]
    for u in urls:
        p=urlparse(u)
        if not (official_product(u) or (p.scheme=='https' and p.netloc in ('www.nijisanji.jp','nijisanji.jp') and re.fullmatch(r'/events/[^/]+/?',p.path))):continue
        try:
            doc=soup(u);main=doc.select_one('.product-detail') or doc.select_one('main') or doc
            title=text(main.find('h1')) or text(doc.find('h1')) or text(doc.find('title'))
            meta=doc.select_one('meta[property="og:image"]');image=(meta.get('content','') if meta else '')
            if official_product(u):
                product_images=[img(i) for i in main.find_all('img')]
                image=next((i for i in product_images if 'master-catalog' in i),image)
            if not image:image=next((img(i) for i in main.find_all('img') if img(i)), '')
            raw=text(main)
            people=[n for n in valid if n in raw]
            cat='チケット' if '/events/' in p.path else 'ボイス' if re.search(r'ボイス|voice',title,re.I) else 'グッズ'
            for d in deadlines_from_text(raw):
                if d['date']<datetime.now(timezone(timedelta(hours=9))).date().isoformat():continue
                result.append({**d,'id':hashlib.sha1((u+d['date']+d['label']+d['time']).encode()).hexdigest()[:20],'title':title,'url':u,'people':people,'category':'チケット' if 'シリアル' in d['label'] or '抽選' in d['label'] else cat,'source':'公式','image':full(image)})
        except Exception:warnings.append(u+' 取得不可')
    return {'deadlines':result,'warnings':warnings}
def details(url,fallback=None):
    if not official_product(url):raise ValueError('にじストアの公式商品URLのみ使用できます')
    doc=soup(url);h=doc.select_one('h1.product-name,h1[itemprop=name]') or next((h for h in doc.find_all('h1') if text(h)),None)
    title=text(h) or (fallback or {}).get('name','')
    if not title:raise ValueError('商品名が取得できません')
    root=doc.select_one('.product-detail') or doc
    p=None
    for sel in ['.prices .sales .value','.price .sales .value','[itemprop=price]','.price']:
        z=root.select_one(sel)
        if z:
            val=z.get('content') or z.get('data-value')
            try:p=int(float(val)) if val else price(text(z))
            except:p=price(text(z))
            if p is not None:break
    if p is None:p=(fallback or {}).get('price')
    if p is None:
        for z in list(h.next_elements)[:150] if h else []:
            if isinstance(z,str) and price(z) is not None:p=price(z);break
    if p is None:raise ValueError('価格が取得できません')
    people=[];tags=[]
    for a in root.find_all('a',href=True):
        path=urlparse(full(a['href'])).path;n=text(a)
        if re.fullmatch(r'/\d+/?',path) and n in valid and n not in people:people.append(n)
        if n.startswith(('＃','#')) and n[1:] not in tags:tags.append(n[1:])
    for n in valid:
        if n in title and n not in people:people.append(n)
    meta=doc.select_one('meta[property="og:image"]');image=(meta.get('content','') if meta else '') or (fallback or {}).get('image','')
    if not image:
        for i in root.find_all('img'):
            a=img(i)
            if 'master-catalog' in a:image=a;break
    st=status(text(root)[:8000]);st=st if st!='未確認' else (fallback or {}).get('status','未確認')
    if st=='未確認' and root.select_one('button.add-to-cart:not([disabled])'):st='販売中'
    base={'id':product_id(url),'name':title,'price':p,'image':full(image),'url':url,'source':'公式','status':st,'people':people,'tags':tags,'detailPending':False,'deadlines':deadlines_from_text(text(root))}
    variants=[];seen=set()
    for el in root.select('input[type=radio],input[type=checkbox],option'):
        ident=el.get('id','');val=el.get('data-pid') or el.get('value','')
        lab=doc.find('label',attrs={'for':ident}) if ident else None
        s=text(lab) or text(el)
        if not s or price(s) is None:s=text(el.parent)
        if price(s) is None or len(s)>250:continue
        matched=[n for n in people if n in s]
        if not matched:continue
        nm=re.split('[¥￥]',s)[0].strip()
        if len(nm)<2:continue
        key=val if val and re.search(r'\d{3,}',val) else hashlib.sha1(nm.encode()).hexdigest()[:12]
        if key in seen:continue
        seen.add(key)
        variants.append({**base,'id':base['id']+':'+key,'parentId':base['id'],'variantLabel':nm,'name':title+' / '+nm,'price':price(s),'people':matched,'image':img(lab or el.parent) or base['image'],'status':status(s) if status(s)!='未確認' else st})
    if len(variants)>1:base['variantCount']=len(variants)
    return [base]+variants if len(variants)>1 else [base]
def sale_filter(doc):
    # Discover the public storefront's actual refinement URL, not a guessed flag.
    for el in doc.find_all(['label','a','button','span']):
        if text(el)!='販売終了も含める':continue
        nodes=[el,el.parent,el.parent.parent if el.parent else None]
        if el.get('for'):nodes.append(doc.find(id=el['for']))
        for x in list(nodes):
            if x:nodes.extend(x.find_all(['input','a','button'],limit=10))
        for x in nodes:
            if not x:continue
            for attr in ('data-href','data-url','data-refinement-url','href','value'):
                u=x.get(attr,'')
                if not isinstance(u,str) or '?' not in u:continue
                p=urlparse(full(u));q=parse_qs(p.query)
                if p.netloc!=urlparse(STORE).netloc:continue
                if any(k.startswith('prefn') or 'sale' in k.lower() or 'end' in k.lower() for k in q):
                    return {k:v[0] for k,v in q.items() if k.startswith(('prefn','prefv')) or 'sale' in k.lower() or 'end' in k.lower()}
    return None
def catalog_page(category,offset,extra=None,seen=None):
    # Store uses pageNo as well as start/sz. Try the full category URL first.
    extra=extra or {};seen=set(seen or [])
    variants=[(STORE+'/'+category,{'start':offset,'sz':48,'pageNo':offset//48+1}),
              (STORE+'/searchAjax',{'cgid':category,'start':offset,'sz':48,'pageNo':offset//48+1}),
              (STORE+'/'+category,{'start':offset,'sz':12,'pageNo':offset//12+1}),
              (STORE+'/searchAjax',{'cgid':category,'start':offset,'sz':12,'pageNo':offset//12+1})]
    errors=[]
    for url,params in variants:
        try:
            doc=soup(url,{**params,**extra});rows=listing(doc)
            m=re.search(r'全\s*([\d,]+)\s*件',text(doc));total=int(m.group(1).replace(',','')) if m else None
            sig=hashlib.sha1('|'.join(sorted(x['id'] for x in rows)).encode()).hexdigest()
            if rows and sig not in seen:return rows,total,sig
            if not rows and total is not None and offset>=total:return rows,total,sig
            errors.append('同じページまたは空欄')
        except Exception as e:errors.append(str(e))
    raise ValueError(category+' 開始位置 '+str(offset)+'：ページ送り確認不可 / '+str(errors[-1] if errors else ''))
def catalog_step(st):
    st=dict(st or {})
    if st.get('version')!=5:st={'version':5,'category':0,'count':0,'issues':[],'scans':{},'cursor':0}
    scans=st['scans'];available=[i for i in range(len(CAT)) if not scans.get(str(i),{}).get('done')]
    if not available:return {'state':st,'goods':[],'done':True,'message':'一覧巡回終了 / 未確認 '+str(len(st['issues']))+'件'}
    cat=next((i for i in available if i>=st.get('cursor',0)),available[0]);st['cursor']=(cat+1)%len(CAT)
    c,flag=CAT[cat];scan=scans.setdefault(str(cat),{'offset':0,'seen':[],'ids':[]})
    offset=int(scan['offset'])
    if not 0<=offset<=100000:raise ValueError('同期状態が不正です')
    try:
        if flag and 'extra' not in scan:
            extra=sale_filter(soup(STORE+'/'+c))
            if not extra:raise ValueError('販売終了フィルター未確認')
            scan['extra']=extra
        rows,total,sig=catalog_page(c,offset,scan.get('extra'),scan['seen'])
        if total is not None:scan['total']=total
        ids=set(scan['ids']);fresh=[g for g in rows if g['id'] not in ids]
        if rows and not fresh:raise ValueError('新規商品なし（ページ送り未確認）')
        scan['ids']=sorted(ids|{g['id'] for g in rows});scan['seen'].append(sig);scan['offset']+=len(rows);st['count']+=len(fresh)
        scan.pop('error',None)
        if not rows or (scan.get('total') is not None and scan['offset']>=scan['total']):
            scan['done']=True
            if scan.get('total') is not None and len(scan['ids'])<scan['total']:scan['error']='表示件数と取得件数に差あり'
    except Exception as e:
        rows=[];scan['error']=str(e);scan['blocked']=True;scan['done']=True
    st['issues']=[CAT[int(k)][0]+(' 販売終了含む' if CAT[int(k)][1] else '')+'：'+x['error'] for k,x in scans.items() if x.get('error')]
    st['category']=cat
    done=all(scans.get(str(i),{}).get('done') for i in range(len(CAT)))
    msg=c+' '+str(len(scan['ids']))+'/'+str(scan.get('total','?'))+' 商品ページ / '+str(len(st['issues']))+'件要確認'
    return {'state':st,'goods':rows,'done':done,'message':msg}
def artist_goods(body):
    name=body.get('name','');url=body.get('url','')
    if name not in valid:raise ValueError('公式一覧にないライバーです')
    if name=='叢雲カゲツ':url=STORE+'/1146'
    p=urlparse(url)
    if p.scheme!='https' or p.netloc!='shop.nijisanji.jp' or not re.fullmatch(r'/\d+/?',p.path):
        rows=artist_index()['talents'];row=next((x for x in rows if namekey(x['name'])==namekey(name)),{})
        url=row.get('url','');p=urlparse(url)
    if p.netloc!='shop.nijisanji.jp' or not re.fullmatch(r'/\d+/?',p.path):raise ValueError('ライバー別公式商品一覧を特定できません')
    category=p.path.strip('/');offset=int(body.get('offset',0))
    if not 0<=offset<=10000:raise ValueError('開始位置が不正です')
    rows,total,sig=catalog_page(category,offset,seen=body.get('seen',[]))
    for g in rows:g['people']=list(dict.fromkeys(g['people']+[name]))
    total=total if total is not None else body.get('total')
    if not rows and (total is None or offset<total):raise ValueError('ライバー別商品一覧を解析できません')
    return {'goods':rows,'total':total,'nextOffset':offset+len(rows),'signature':sig,'done':not rows or (total is not None and offset+len(rows)>=total)}
def catalog_details(body):
    rows=body.get('goods',[])
    if not isinstance(rows,list) or len(rows)>3:raise ValueError('詳細は最大3件ずつ')
    result=[];failed=[]
    for row in rows:
        url=row.get('url','')
        if not official_product(url):continue
        try:result.extend(details(url,row))
        except Exception:failed.append(row.get('id',''))
    return {'goods':result,'failed':failed}
def holo(path,key,params):
    if not key:raise ValueError('設定でHolodex APIキーを入力してください')
    j=req(API+path,params,{'X-APIKEY':key,'User-Agent':HEAD['User-Agent']}).json()
    return j.get('items',[]) if isinstance(j,dict) else j
def clean_name(c):
    return (c.get('name') or '').split(' / ')[0].split('【')[0].strip() or c.get('english_name','')
def format_talent(c):return {'name':clean_name(c),'channel':c.get('id',''),'image':c.get('photo','')}
CHANNEL_ALIASES={'アイアアマレ':'Aia Amare','アルバーン・ノックス':'Alban Knox','浮奇・ヴィオレタ':'Uki Violeta','エナー・アールウェット':'Enna Alouette','エリーラペンドラ':'Elira Pendora','ヴェザリウスバンデージ':'Vezalius Bandage','ヴェールヴァーミリオン':'Ver Vermillion','ヴォックス・アクマ':'Vox Akuma','狂蘭メロコ':'Meloco Kyoran','クララチャームウッド':'Klara Charmwood','クロードクローマーク':'Claude Clawmark','ケイリクス・デボネア':'Kaelix Debonair','サニー・ブリスコー':'Sonny Brisko','ジール・ギンジョウカ':'Zeal Ginjoka','スカーレヨナグニ':'Scarle Yonaguni','セイブル':'Seible','ドッピオドロップサイト':'Doppio Dropscythe','フィナーナ竜宮':'Finana Ryugu','フリオドール':'Freodore','ベンタクロウブリンガー':'Vantacrow Bringer','ペトラグリン':'Petra Gurin','マリアマリオネット':'Maria Marionette','ミリー・パフェ':'Millie Parfait','闇ノシュウ':'Shu Yamino','ユウQウィルソン':'Yu Q Wilson','凉舞バレンウォート':'Ryoma Barrenwort','ルカ・カネシロ':'Luca Kaneshiro','レンゾット':'Ren Zotto'}
def canonical_channel(c,known):
    ident=c.get('id','')
    if ident in known:return known[ident]
    candidates=[namekey(c.get('name')),namekey(c.get('english_name'))]
    for n in sorted(valid,key=len,reverse=True):
        k=namekey(n)
        if k and any(k in v for v in candidates):return n
    for n in valid:
        alias=CHANNEL_ALIASES.get(namekey(n),'')
        if alias and any(namekey(alias) in v for v in candidates):return n
    return clean_name(c)
def channel_profiles(arr,known):
    out={}
    for c in arr:
        if not isinstance(c,dict):continue
        n=canonical_channel(c,known)
        if n in valid and c.get('id'):
            out[n]={'name':n,'channel':c['id'],'ytImage':c.get('photo') or c.get('thumbnail') or ''}
    return list(out.values())
def station_page(body,mode):
    key=body.get('key','') or os.getenv('HOLODEX_API_KEY','')
    if not key:raise ValueError('設定でHolodex APIキーを入力してください')
    known={t['channel']:t['name'] for t in body.get('channels',[]) if t.get('channel')}
    offset=max(0,int(body.get('offset',0)))
    if offset>20000:raise ValueError('取得範囲上限です')
    params={'org':'Nijisanji','limit':50,'offset':offset}
    if mode=='station-check':
        ids=body.get('ids',[])
        if not isinstance(ids,list) or len(ids)>5 or any(not re.fullmatch(r'[A-Za-z0-9_-]{11}',str(i)) for i in ids):raise ValueError('確認対象が不正です')
        out=[];profiles=[]
        for vid in ids:
            try:
                data=req(API+'/videos/'+vid,None,{'X-APIKEY':key,'User-Agent':HEAD['User-Agent']}).json()
                if not isinstance(data,dict) or not data.get('id'):continue
                profiles.extend(channel_profiles([data.get('channel') or {}],known))
                out.append(normalize(data,known))
            except requests.RequestException:continue
        return {'videos':out,'talents':profiles}
    if mode=='channel-profiles':
        rows=holo('/channels',key,{**params,'type':'vtuber','sort':'id','order':'asc'})
        return {'talents':channel_profiles(rows,known),'nextOffset':offset+50 if len(rows)==50 else None}
    status=body.get('status','live')
    if status not in ('live','upcoming','past'):raise ValueError('状態が不正です')
    params.update({'status':status,'type':'stream','sort':'available_at','order':'asc','include':'mentions,live_info'})
    if status=='past':
        day=datetime.strptime(body.get('day',''),'%Y-%m-%d').replace(hour=4,tzinfo=timezone(timedelta(hours=9)))
        params.update({'from':day.isoformat(),'to':(day+timedelta(days=1)-timedelta(milliseconds=1)).isoformat()})
    if status=='upcoming':params['to']=(datetime.now(timezone.utc)+timedelta(days=90)).isoformat()
    rows=holo('/videos',key,params)
    profiles=channel_profiles([v.get('channel') or {} for v in rows],known)
    for c in profiles:known[c['channel']]=c['name']
    videos=[normalize(v,known) for v in rows if v.get('id') and v.get('status')==status]
    return {'videos':videos,'talents':profiles,'nextOffset':offset+50 if len(rows)==50 else None,'count':len(rows)}
def video_duration(v):
    try:
        n=float(v.get('duration') or 0)
        if n>0:return n
        start=v.get('start_actual') or v.get('start_scheduled')
        end=v.get('end_actual')
        if start and end:return max(0,(datetime.fromisoformat(end.replace('Z','+00:00'))-datetime.fromisoformat(start.replace('Z','+00:00'))).total_seconds())
    except (TypeError,ValueError):pass
    return 0
def short_video(v):
    t=v.get('title','') or ''
    topic=str(v.get('topic_id') or '').lower()
    duration=video_duration(v)
    return bool(v.get('is_short') or v.get('isShort') or str(v.get('type','')).lower() in ('short','shorts') or topic in ('short','shorts','youtube_shorts') or re.search(r'#\s*shorts?\b|\bshorts\b|ショート動画|ショート版|切り抜き',t,re.I) or (0<duration<=180))
def confirmed_archive(v):
    # Holodex's stream type also covers regular uploads: require actual live timing.
    t=v.get('title','') or ''
    if v.get('type')!='stream' or v.get('status')!='past' or not (v.get('start_actual') or v.get('start_scheduled') or v.get('end_actual')):return False
    if short_video(v) or re.search(r'プレミア公開',t,re.I):return False
    try:
        duration=float(v.get('duration') or 0)
        if duration<=180 and v.get('end_actual') and (v.get('start_actual') or v.get('start_scheduled')):
            duration=(datetime.fromisoformat(v['end_actual'].replace('Z','+00:00'))-datetime.fromisoformat((v.get('start_actual') or v.get('start_scheduled')).replace('Z','+00:00'))).total_seconds()
        return duration>180
    except (TypeError,ValueError):return False
def normalize(v,known):
    c=v.get('channel') or {};ch=v.get('channel_id') or c.get('id','');n=known.get(ch) or canonical_channel(c,known);t=v.get('title','');topic=(v.get('topic_id') or '').lower();ps=[]
    for x in v.get('mentions') or []:
        if not isinstance(x,dict):continue
        m=x.get('channel') or x;mn=known.get(m.get('id')) or canonical_channel(m,known)
        if mn and mn!=n:ps.append(mn)
    music=not short_video(v) and (topic in ['music_cover','cover'] or bool(re.search(r'歌ってみた|\bcover\b|カバー',t,re.I)))
    collab=bool(ps) or bool(re.search(r'コラボ|\bcollab\b|\bduo\b|\btrio\b',t,re.I))
    kind='music' if music else ('collab' if collab else 'solo') if confirmed_archive(v) else None
    return {'id':v['id'],'title':t,'person':n,'people':ps,'kind':kind,'status':v.get('status'),'date':v.get('start_actual') or v.get('start_scheduled') or v.get('available_at') or v.get('published_at'),'startActual':v.get('start_actual'),'startScheduled':v.get('start_scheduled'),'endActual':v.get('end_actual'),'channelId':ch,'channelImage':c.get('photo',''),'videoType':v.get('type'),'duration':video_duration(v),'isShort':short_video(v),'topic':v.get('topic_id'),'confirmedArchive':confirmed_archive(v)}
def wiki_video_batch(body):
    names=[n for n in body.get('names',[]) if n in valid]
    if body.get('all'):names=[t['name'] for t in roster]
    offset=max(0,int(body.get('offset',0)));size=1;picked=names[offset:offset+size]
    if not picked:return {'videos':[],'talents':[],'nextOffset':0}
    out={};errors=[]
    for name in picked:
        url='https://wikiwiki.jp/nijisanji/'+quote(name,safe='')+'/'+quote('動画一覧',safe='')
        try:doc=soup(url)
        except requests.RequestException:errors.append(name);continue
        for a in doc.find_all('a',href=True):
            u=urlparse(a['href']);title=text(a);vid=''
            if u.netloc in ('www.youtube.com','youtube.com','m.youtube.com') and u.path=='/watch':vid=parse_qs(u.query).get('v',[''])[0]
            elif u.netloc=='youtu.be':vid=u.path.strip('/')
            if not re.fullmatch(r'[A-Za-z0-9_-]{11}',vid) or len(title)<6 or title.startswith(('http','YouTube')):continue
            if short_video({'title':title}):continue
            if re.search(r'歌ってみた|\bcover\b|カバー',title,re.I):kind='music'
            elif re.search(r'コラボ|\bw/|\bduo\b|\bcollab\b',title,re.I):kind='collab'
            else:continue
            if kind!=body.get('kind'):continue
            out[vid]={'id':vid,'title':title,'person':name,'people':[],'kind':kind,'status':'past','date':'','source':url}
    return {'videos':list(out.values()),'talents':[],'nextOffset':offset+size if offset+size<len(names) else 0,'source':'wiki','unavailable':errors}
def video_batch(body,mode):
    key=body.get('key','') or os.getenv('HOLODEX_API_KEY','')
    if not key and mode=='videos':return wiki_video_batch(body)
    if not key:raise ValueError('設定でHolodex APIキーを入力してください')
    names=body.get('names',[]);known={t['channel']:t['name'] for t in body.get('channels',[]) if t.get('channel')}
    params={'org':'Nijisanji','limit':50,'include':'mentions,live_info','sort':'available_at','order':'desc','offset':max(0,int(body.get('offset',0)))}
    if mode=='live':
        arr=holo('/live',key,params);return {'videos':[normalize(v,known) for v in arr if v.get('id')],'talents':[]}
    cs=[]
    if names and not body.get('all'):
        if not all(n in known.values() for n in names):
            for off in range(0,600,50):
                a=holo('/channels',key,{'org':'Nijisanji','type':'vtuber','limit':50,'offset':off});cs.extend(a)
                for c in a:
                    for n in names:
                        if n==canonical_channel(c,known) or n==clean_name(c) or n in c.get('name',''):known[c['id']]=n
                if len(a)<50 or all(n in known.values() for n in names):break
        ids=[x for x,n in known.items() if n in names]
        if not ids:raise ValueError('対象ライバーのYouTubeチャンネルを解決できません')
    else:ids=[]
    if mode in ('calendar','dex-calendar'):
        y=int(body['year']);m=int(body['month']);start=datetime(y,m,1,4,tzinfo=timezone(timedelta(hours=9)));end=datetime(y+(m==12),m%12+1,1,4,tzinfo=start.tzinfo);params.update({'from':start.isoformat(),'to':(end-timedelta(milliseconds=1)).isoformat(),'type':'stream'})
        if mode=='dex-calendar':params['status']='past'
    else:
        params['status']='past'
        if body.get('kind')=='music':params['topic']='Music_Cover'
        else:params['type']='stream'
    out=[];offset=params['offset'];batches=[]
    # Bound requests per action; larger selections use an organization-wide page and client-side filter.
    if len(ids)>4:ids=[]
    for ch in ids or [None]:
        q=dict(params)
        if ch:q['channel_id']=ch
        a=holo('/videos',key,q);batches.append(len(a));out.extend(normalize(v,known) for v in a if v.get('id'))
        if mode=='videos' and body.get('kind')=='collab' and ch:
            q.pop('channel_id',None);q['mentioned_channel_id']=ch;other=holo('/videos',key,q);out.extend(normalize(v,known) for v in other if v.get('id'));batches.append(len(other))
    result={v['id']:v for v in out}
    return {'videos':list(result.values()),'talents':channel_profiles(cs,known),'nextOffset':offset+50 if any(n==50 for n in batches) else 0,'rawCount':sum(batches)}
def music_library(body):
    key=body.get('key','') or os.getenv('HOLODEX_API_KEY','')
    if not key:raise ValueError('設定でHolodex APIキーを入力してください')
    offset=max(0,int(body.get('offset',0)))
    if offset>20000:raise ValueError('取得範囲上限です')
    known={t['channel']:t['name'] for t in body.get('channels',[]) if t.get('channel')}
    params={'org':'Nijisanji','status':'past','topic':'Music_Cover','limit':50,'offset':offset,'sort':'available_at','order':'desc','include':'mentions'}
    rows=holo('/videos',key,params)
    out=[]
    for v in rows:
        if not v.get('id') or not re.fullmatch(r'[A-Za-z0-9_-]{11}',v['id']):continue
        title=v.get('title','') or ''
        topic=str(v.get('topic_id') or '').lower()
        # Unlike archive gacha, short full-length songs are valid. Exclude explicit shorts and clips only.
        if v.get('is_short') or v.get('isShort') or str(v.get('type','')).lower() in ('clip','short','shorts') or re.search(r'#\s*shorts?\b|ショート動画|ショート版|切り抜き',title,re.I):continue
        if topic not in ('music_cover','cover') and not re.search(r'歌って(?:みた|描いてみた)|\bcover(?:ed)?\b|カバー',title,re.I):continue
        n=normalize(v,known)
        n['kind']='music'
        n['views']=v.get('view_count') if isinstance(v.get('view_count'),(int,float)) else None
        out.append(n)
    return {'videos':out,'nextOffset':offset+50 if len(rows)==50 else None,'rawCount':len(rows)}
# Shared, read-only public metadata. Private ownership/audio never leaves the browser.
PUBLIC_CATALOG_URL='https://raw.githubusercontent.com/z4t7rmv2h6-cmyk/sumicraft-web/oshi-quest-catalog/oshi-quest/public_catalog.json'
catalog_cache={}
catalog_lock=threading.Lock()
def shared_catalog(b):
    with catalog_lock:
        now=time.monotonic()
        if not catalog_cache or now-catalog_cache.get('fetched',0)>300:
            try:
                r=requests.get(PUBLIC_CATALOG_URL,headers={'User-Agent':HEAD['User-Agent'],'If-None-Match':catalog_cache.get('etag','')},timeout=(5,20),allow_redirects=False)
                if r.status_code==404 and not catalog_cache:return {'goods':[],'total':0,'pending':0,'next':0,'updatedAt':None,'message':'共通カタログ初回作成未完了'}
                if r.status_code==304:catalog_cache['fetched']=now
                else:
                    r.raise_for_status()
                    if len(r.content)>35_000_000:raise ValueError('共通カタログのサイズ上限')
                    data=r.json()
                    if not isinstance(data.get('goods'),list):raise ValueError('共通カタログ形式不正')
                    catalog_cache.update(data=data,etag=r.headers.get('ETag',''),fetched=now)
            except (requests.RequestException,ValueError):
                if not catalog_cache:raise
                catalog_cache['fetched']=now-240
        data=catalog_cache['data']
        rows=data['goods'];offset=max(0,int(b.get('offset',0)));size=500
        revision=data.get('updatedAt')
        if offset and b.get('revision')!=revision:return {'restart':True,'goods':[],'total':len(rows),'next':0,'updatedAt':revision}
        if not offset and b.get('revision')==revision and not b.get('force'):return {'unchanged':True,'goods':[],'total':len(rows),'next':0,'updatedAt':revision}
        state=data.get('state',{})
        return {'goods':rows[offset:offset+size],'total':len(rows),'productTotal':len({product_id(g.get('url','')).casefold() for g in rows if g.get('url')}),'pending':sum(bool(g.get('detailPending')) for g in rows if ':' not in g['id']),'next':offset+size if offset+size<len(rows) else 0,'updatedAt':revision,'message':'公式公開一覧 '+('要再確認' if state.get('issues') else '巡回済み' if state.get('completedAt') else '巡回中')+' / 要確認 '+str(len(state.get('issues',[]))+len(data.get('warnings',[])))+'件'}

def voice_art_key(s):
    import unicodedata
    s=unicodedata.normalize('NFKC',str(s or '')).casefold()
    if re.search(r'welcome[\s_-]*voice|ウェルカム[\s_-]*ボイス',s):return 'welcomevoice'
    s=re.sub(r'(?:常設|再販|ルート選択ボイス|にじさんじ)','',s)
    s=re.sub(r'\s*[-–—]\s*[a-z]\s*グループ.*$','',s)
    s=re.sub(r'(?:ex|another|アナザー)(?=ボイス|voice)|(?:\b(?:ex|another)\b)|本編|通常版|特典','',s)
    return ''.join(c for c in s if c.isalnum())
def voice_art(b):
    person=str(b.get('person','')).strip();series=str(b.get('series','')).strip()
    if person not in valid and person!='Ike Eveland':raise ValueError('ライバー名を確認してください')
    if not 1<=len(series)<=100 or not re.search(r'ボイス|voice|asmr',series,re.I):return {'image':''}
    target=voice_art_key(series)
    if target=='ささやき寝かしつけボイス':
        return {'image':'https://images.microcms-assets.io/assets/5694fd90407444338a64d654e407cc0e/dd8b24bac2d9464fa6ba272720ca5fd1/%E3%81%AB%E3%81%98%E3%81%95%E3%82%93%E3%81%98%20%E3%81%95%E3%81%95%E3%82%84%E3%81%8D%E5%AF%9D%E3%81%8B%E3%81%97%E3%81%A4%E3%81%91%E3%83%9C%E3%82%A4%E3%82%B9_%E6%AD%A3%E6%96%B9%E5%BD%A2.png?h=400&w=400','url':'https://www.anycolor.co.jp/news/8fcj3qwok'}
    known={('叢雲カゲツ','welcomevoice'):'dig-01262',('叶','welcomevoice'):'dig-00852'}
    def match(g):
        name=g.get('name','')
        if re.search(r'コンプリートセット|キービジュアルセット|ビジュアルカード|ランダム|アクリル',name):return False
        return voice_art_key(name.replace(person,''))==target
    def cover(g):
        image=g.get('image','');u=urlparse(image)
        if u.scheme=='https' and u.netloc=='shop.nijisanji.jp' and 'master-catalog' in u.path:return {'image':image,'url':g['url']}
        return None
    pid=known.get((person,target))
    if pid:
        try:
            for g in details(STORE+'/'+pid+'.html'):
                if match(g) and person in g.get('people',[]):
                    result=cover(g)
                    if result:return result
        except Exception:pass
    rows=listing(soup(STORE+'/search',{'q':series,'cgid':'M02'}))
    for row in [g for g in rows if match(g) and g['id'].lower().startswith('dig-')][:6]:
        try:
            for g in details(row['url'],row):
                if match(g) and person in g.get('people',[]):
                    result=cover(g)
                    if result:return result
        except Exception:continue
    return {'image':''}

@app.get('/')
def home():return FileResponse(ROOT/'index.html',headers={'Cache-Control':'no-store, max-age=0, must-revalidate','X-Oshi-Quest-Version':'15.2'})
@app.get('/cloud-config')
def cloud_config():
    url=os.environ.get('OSHI_SUPABASE_URL','').rstrip('/')
    key=os.environ.get('OSHI_SUPABASE_PUBLISHABLE_KEY','')
    enabled=bool(re.fullmatch(r'https://[a-z0-9-]+\.supabase\.co',url) and key.startswith('sb_publishable_'))
    return JSONResponse({'enabled':enabled,**({'url':url,'key':key} if enabled else {})},headers={'Cache-Control':'no-store'})
@app.get('/health')
def health():return {'status':'ok','version':'15.2','initial_roster':len(roster)}
@app.post('/api/{action}')
async def api(action:str,request:Request):
    if not slots.acquire(blocking=False):return JSONResponse({'error':'サーバー混雑中。少し間を空けて再試行してください'},status_code=429)
    try:
        raw=await request.body()
        if len(raw)>600000:return JSONResponse({'error':'リクエストが大きすぎます'},status_code=413)
        try:b=json.loads(raw)
        except Exception:b={}
        if not isinstance(b,dict):raise ValueError('リクエスト形式が不正です')
        return await run_in_threadpool(handle,action,b)
    finally:slots.release()
def handle(action,b):
    try:
        if action=='music-library':return music_library(b)
        if action=='voice-art':return voice_art(b)
        if action=='shared-catalog':return shared_catalog(b)
        if action=='talents':return artist_index()
        if action in ['station','station-check','channel-profiles']:return station_page(b,action)
        if action=='catalog-step':return catalog_step(b.get('state'))
        if action=='catalog-details':return catalog_details(b)
        if action=='artist-goods':return artist_goods(b)
        if action=='deadlines':return deadline_scan(b)
        if action=='product':return {'goods':details(b.get('url',''))}
        if action in ['videos','live','calendar','dex-calendar']:return video_batch(b,action)
        return JSONResponse({'error':'不明な操作'},status_code=404)
    except requests.HTTPError as ex:return JSONResponse({'error':f'外部サービス HTTP {ex.response.status_code}：APIキー・公開範囲・アクセス制限を確認'},status_code=502)
    except requests.RequestException:return JSONResponse({'error':'外部サービスへ接続できませんでした'},status_code=502)
    except (ValueError,KeyError,TypeError) as ex:return JSONResponse({'error':str(ex)},status_code=400)
    except Exception:return JSONResponse({'error':'取得処理エラー。外部サイトの構造を確認してください'},status_code=502)

@app.get('/recovery')
def recovery():
    return HTMLResponse('<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>セーブの救出 | OSHI QUEST</title><style>*{box-sizing:border-box}body{font:16px/1.6 system-ui;color:#223a34;background:#edf6f2;margin:16px auto;padding:0 14px;max-width:680px}section{padding:14px;background:white;border:2px solid #78958b;margin:12px 0}button,input{font:inherit;padding:8px;max-width:100%;margin:4px}small{display:block}p{overflow-wrap:anywhere}</style><h1>セーブの救出</h1><p>ゲームを起動せず、保存候補を読み取ります。このページで自動同期やセーブの置き換えは行いません。複数の候補は別々のファイルに保管できます。</p><main id="out"></main><section><h2>クラウドの候補</h2><button id="check">このブラウザーのログインで確認</button><details><summary>以前使ったアカウントで確認</summary><form id="login"><input name="email" type="email" autocomplete="username" placeholder="登録メール" required><input name="pass" type="password" autocomplete="current-password" placeholder="パスワード" required><button>ログインして読み取り</button></form><small>認証先は設定済みのSupabaseです。ここでのログイン情報は保存しません。</small></details><p id="msg" role="status"></p><div id="remote"></div></section><script>\nconst el=id=>document.getElementById(id);\nfunction card(where,name,s,stamp=\'\'){let d=document.createElement(\'section\'),h=document.createElement(\'h2\'),p=document.createElement(\'p\');h.textContent=name;d.append(h,p);where.append(d);if(!s){p.textContent=\'保存が見つかりません\';return}let names=a=>Array.isArray(a)&&a.length?a.join(\'、\'):\'なし\';p.textContent=\'推し：\'+names(s.oshi)+\' ／ お気に入り：\'+names(s.fav)+\' ／ 所持グッズ：\'+Object.values(s.owned||{}).reduce((n,q)=>n+(Number(q)||0),0)+\'個 ／ 支出：\'+(s.expenses||[]).length+\'件 ／ ガチャ記録：\'+(s.draws||[]).length+\'件 ／ プレイリスト：\'+(s.playlists||[]).length+\'件\'+(stamp?\' ／ \'+stamp:\'\');let b=document.createElement(\'button\');b.textContent=\'この候補をファイルに退避\';b.onclick=()=>{const copy={...s,config:{...(s.config||{}),key:\'\'}};let a=document.createElement(\'a\');a.download=\'oshi-quest-救出-\'+name+\'-\'+new Date().toISOString().replace(/[:.]/g,\'-\')+\'.json\';a.href=URL.createObjectURL(new Blob([JSON.stringify(copy)],{type:\'application/json\'}));a.click();setTimeout(()=>URL.revokeObjectURL(a.href),60000)};d.append(b)}\nfunction notice(t){let p=document.createElement(\'p\');p.textContent=t;el(\'out\').append(p)}\n(async()=>{try{let data=await new Promise((res,rej)=>{let r=indexedDB.open(\'oshi-quest-v1\');r.onupgradeneeded=()=>{r.transaction.abort();res(null)};r.onerror=()=>rej(r.error);r.onsuccess=()=>{let db=r.result;if(!db.objectStoreNames.contains(\'data\')){db.close();res(null);return}let tx=db.transaction(\'data\',\'readonly\'),q=tx.objectStore(\'data\').get(\'state\');q.onsuccess=()=>res(q.result);q.onerror=()=>rej(q.error);tx.oncomplete=()=>db.close()}});card(el(\'out\'),\'端末メイン\',data)}catch{notice(\'端末メインを読み取れませんでした。\')}try{card(el(\'out\'),\'端末予備\',JSON.parse(localStorage.getItem(\'oshi-quest\')||\'null\'))}catch{notice(\'端末予備を読み取れませんでした。\')}})();\nasync function cloud(f){el(\'msg\').textContent=\'確認中…\';el(\'remote\').replaceChildren();try{let c=await(await fetch(\'/cloud-config\',{cache:\'no-store\'})).json();if(!c.enabled||!/^https:\\/\\/[a-z0-9-]+\\.supabase\\.co$/.test(c.url))throw Error(\'クラウド未接続です\');let ses;if(f){let r=await fetch(c.url+\'/auth/v1/token?grant_type=password\',{method:\'POST\',headers:{apikey:c.key,\'Content-Type\':\'application/json\'},body:JSON.stringify({email:f.email.value.trim(),password:f.pass.value})});f.pass.value=\'\';if(!r.ok)throw Error(\'ログインできませんでした。\');ses=await r.json()}else ses=JSON.parse(localStorage.getItem(\'oshi-cloud-session-v1\')||\'null\');if(!ses?.access_token||!ses.user?.id)throw Error(\'以前使ったアカウントで確認してください。\');let r=await fetch(c.url+\'/rest/v1/oshi_saves?select=payload,updated_at,revision&user_id=eq.\'+encodeURIComponent(ses.user.id),{cache:\'no-store\',headers:{apikey:c.key,Authorization:\'Bearer \'+ses.access_token}});if(!r.ok)throw Error(\'ログイン期限切れなどで取得できません。以前使ったアカウントで確認してください。\');let a=await r.json();card(el(\'remote\'),\'クラウド\',a[0]?.payload,a[0]?\'保存日時 \'+new Date(a[0].updated_at).toLocaleString(\'ja-JP\'):\'\');el(\'msg\').textContent=\'読み取り完了。音声ファイルはクラウド・JSONの対象外です。\'}catch(e){el(\'msg\').textContent=e.message}finally{if(f)f.pass.value=\'\'}}\nel(\'check\').onclick=()=>cloud();el(\'login\').onsubmit=e=>{e.preventDefault();cloud(e.target)}\n</script></html>\n',headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer'})
