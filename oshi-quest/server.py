from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, FileResponse
from starlette.concurrency import run_in_threadpool
from bs4 import BeautifulSoup
import requests,re,json,os,time,hashlib,threading
from urllib.parse import urljoin,urlparse,quote,parse_qs
from datetime import datetime,timezone,timedelta
from pathlib import Path

ROOT=Path(__file__).resolve().parent
app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
STORE='https://shop.nijisanji.jp'
API='https://holodex.net/api/v2'
HEAD={'User-Agent':'OshiQuestPersonalCatalog/1.0 (personal collection; low-frequency public pages)'}
CAT=[('M01',None),('M02',None),('M01','販売終了'),('M02','販売終了')]
HOSTS={'shop.nijisanji.jp','holodex.net','wikiwiki.jp','www.youtube.com'}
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
        if v and not v.startswith('data:'):return full(v)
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
        for i in range(4):
            if price(text(node)) is not None:break
            if not node.parent:break
            node=node.parent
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
        out[ident]={'id':ident,'name':name,'price':p,'image':img(node),'url':url,'source':'公式','status':status(raw),'people':[],'tags':[]}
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
        if re.fullmatch(r'/\d+/?',path) and n and n not in people:people.append(n)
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
    base={'id':product_id(url),'name':title,'price':p,'image':full(image),'url':url,'source':'公式','status':st,'people':people,'tags':tags}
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
        variants.append({**base,'id':base['id']+':'+key,'name':nm,'price':price(s),'people':matched,'image':img(lab or el.parent) or base['image'],'status':status(s) if status(s)!='未確認' else st})
    if len(variants)>1:base['status']='種類選択あり'
    return [base]+variants if len(variants)>1 else [base]
def catalog_step(st):
    st=dict(st or {})
    for k,v in {'category':0,'offset':0,'detailIndex':0,'queue':[],'count':0,'issues':[],'totals':{},'seen':[]}.items():st.setdefault(k,v)
    cat=int(st['category']);idx=int(st['detailIndex']);queue=st['queue']
    if not 0<=cat<=len(CAT) or not 0<=int(st['offset'])<=100000 or not 0<=idx<=len(queue) or len(queue)>100:raise ValueError('同期状態が不正です')
    if idx<len(queue):
        row=queue[idx]
        if not official_product(row.get('url','')):raise ValueError('商品URLが不正です')
        try:goods=details(row['url'],row);err=''
        except Exception:goods=[row];err='商品詳細未確認: '+str(row.get('id',''));st['issues']=(st['issues']+[err])[-500:]
        st['detailIndex']=idx+1;st['count']+=1
        return {'state':st,'goods':goods,'done':False,'message':f"商品詳細 {st['count']}件処理"+((' / '+err) if err else '')}
    if cat>=len(CAT):
        return {'state':st,'goods':[],'done':True,'message':f"巡回終了：商品詳細 {st['count']} 件・要確認 {len(st['issues'])} 件。完全性未保証。"}
    c,flag=CAT[cat];params={'cgid':c,'start':st['offset'],'sz':12}
    if flag:params.update({'prefn1':'endOfSale','prefv1':flag})
    doc=soup(STORE+'/searchAjax',params);rows=listing(doc)
    total=re.search(r'全\s*([\d,]+)\s*件',text(doc));total=int(total.group(1).replace(',','')) if total else None
    st['totals'][str(cat)]=total
    if not rows and (total is None or total>st['offset']):raise ValueError(f'一覧解析ができません: {c} / {flag or "全商品"} / 開始位置 {st["offset"]}。取得済みは保持しました')
    sig=hashlib.sha1('|'.join(x['id'] for x in rows).encode()).hexdigest()
    if rows and sig in st['seen']:raise ValueError('同じ一覧ページが再取得されました。ページ送り仕様を確認してください')
    if rows:st['seen'].append(sig)
    st['queue']=rows;st['detailIndex']=0;st['offset']+=len(rows)
    if not rows or (total is not None and st['offset']>=total):
        st['category']+=1;st['offset']=0;st['seen']=[]
    return {'state':st,'goods':rows,'done':False,'message':f"一覧 {c} / {flag or '全商品'}： {len(rows)} 件取得（公式表示総数 {total if total is not None else '不明'}）"}
def holo(path,key,params):
    if not key:raise ValueError('設定でHolodex APIキーを入力してください')
    j=req(API+path,params,{'X-APIKEY':key,'User-Agent':HEAD['User-Agent']}).json()
    return j.get('items',[]) if isinstance(j,dict) else j
def clean_name(c):
    return (c.get('name') or '').split(' / ')[0].split('【')[0].strip() or c.get('english_name','')
def format_talent(c):return {'name':clean_name(c),'channel':c.get('id',''),'image':c.get('photo','')}
def normalize(v,known):
    c=v.get('channel') or {};ch=v.get('channel_id') or c.get('id','');n=known.get(ch) or clean_name(c);t=v.get('title','');topic=(v.get('topic_id') or '').lower();ps=[]
    for x in v.get('mentions') or []:
        if not isinstance(x,dict):continue
        m=x.get('channel') or x;mn=known.get(m.get('id')) or clean_name(m)
        if mn and mn!=n:ps.append(mn)
    music=topic in ['music_cover','cover'] or bool(re.search(r'歌ってみた|\bcover\b|カバー',t,re.I))
    collab=bool(ps) or bool(re.search(r'コラボ|\bcollab\b|\bduo\b|\btrio\b',t,re.I))
    kind='music' if music else ('collab' if collab else 'solo') if v.get('type')=='stream' else None
    return {'id':v['id'],'title':t,'person':n,'people':ps,'kind':kind,'status':v.get('status'),'date':v.get('start_actual') or v.get('start_scheduled') or v.get('available_at') or v.get('published_at')}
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
    params={'org':'Nijisanji','limit':50,'include':'mentions','offset':max(0,int(body.get('offset',0)))}
    if mode=='live':
        arr=holo('/live',key,params);return {'videos':[normalize(v,known) for v in arr if v.get('id')],'talents':[]}
    cs=[]
    if names and not body.get('all'):
        if not all(n in known.values() for n in names):
            for off in range(0,600,50):
                a=holo('/channels',key,{'org':'Nijisanji','type':'vtuber','limit':50,'offset':off});cs.extend(a)
                for c in a:
                    for n in names:
                        if n==clean_name(c) or n in c.get('name',''):known[c['id']]=n
                if len(a)<50 or all(n in known.values() for n in names):break
        ids=[x for x,n in known.items() if n in names]
        if not ids:raise ValueError('対象ライバーのYouTubeチャンネルを解決できません')
    else:ids=[]
    if mode=='calendar':
        y=int(body['year']);m=int(body['month']);start=datetime(y,m,1,tzinfo=timezone(timedelta(hours=9)));end=datetime(y+(m==12),m%12+1,1,tzinfo=start.tzinfo);params.update({'from':start.isoformat(),'to':end.isoformat(),'type':'stream'})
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
    return {'videos':list(result.values()),'talents':[format_talent(c) for c in cs if clean_name(c) in names],'nextOffset':offset+50 if any(n==50 for n in batches) else 0}
@app.get('/')
def home():return FileResponse(ROOT/'index.html',headers={'Cache-Control':'no-cache'})
@app.get('/health')
def health():return {'status':'ok','initial_roster':len(roster)}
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
        if action=='talents':return artist_index()
        if action=='catalog-step':return catalog_step(b.get('state'))
        if action=='product':return {'goods':details(b.get('url',''))}
        if action in ['videos','live','calendar']:return video_batch(b,action)
        return JSONResponse({'error':'不明な操作'},status_code=404)
    except requests.HTTPError as ex:return JSONResponse({'error':f'外部サービス HTTP {ex.response.status_code}：APIキー・公開範囲・アクセス制限を確認'},status_code=502)
    except requests.RequestException:return JSONResponse({'error':'外部サービスへ接続できませんでした'},status_code=502)
    except (ValueError,KeyError,TypeError) as ex:return JSONResponse({'error':str(ex)},status_code=400)
    except Exception:return JSONResponse({'error':'取得処理エラー。外部サイトの構造を確認してください'},status_code=502)
