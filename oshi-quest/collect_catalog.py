"""Refresh public product metadata only. Run from a scheduled CI job."""
import json, sys, time
from pathlib import Path
from datetime import datetime, timezone, timedelta
from server import catalog_step, catalog_details, artist_goods, official_product

dest=Path(sys.argv[1])
try: data=json.loads(dest.read_text())
except (FileNotFoundError,ValueError): data={}
items={g['id']:g for g in data.get('goods',[]) if g.get('id')}
state=data.get('state') or {}
priority=data.get('priority') or {}
failures=data.get('failures') or {}
warnings=[]
def merge(rows):
    for g in rows:
        if not official_product(g.get('url','')):continue
        k=g['id'];old=items.get(k,{})
        keep=old.get('detailPending') is False and g.get('detailPending') is True
        row={**old,**g}
        if keep:
            for key in ('name','price','image','status','deadlines','detailPending'):
                if key in old:row[key]=old[key]
        row['people']=sorted(set(old.get('people',[])+g.get('people',[])))
        row['tags']=sorted(set(old.get('tags',[])+g.get('tags',[])))
        items[k]=row
def save():
    dest.parent.mkdir(parents=True,exist_ok=True)
    out={'updatedAt':datetime.now(timezone.utc).isoformat(),'state':state,'priority':priority,'failures':failures,'warnings':warnings,'goods':sorted(items.values(),key=lambda g:g['id'])}
    tmp=dest.with_suffix('.tmp');tmp.write_text(json.dumps(out,ensure_ascii=False,separators=(',',':')));tmp.replace(dest)
# Prioritize the existing default featured artist once; all store categories still follow.
if not priority.get('done'):
    for _ in range(20):
        try:
            r=artist_goods({'name':'叢雲カゲツ','url':'https://shop.nijisanji.jp/1146','offset':priority.get('offset',0),'total':priority.get('total')})
            ids='|'.join(g['id'] for g in r['goods'])
            if ids and ids==priority.get('last'):raise ValueError('same artist page')
            merge(r['goods']);priority={'offset':r['nextOffset'],'total':r['total'],'done':r['done'],'last':ids};save()
            if r['done']:break
            time.sleep(1.2)
        except Exception as e:warnings.append('artist: '+str(e));break
# Start a fresh public listing scan weekly, retaining older products.
last_done=state.get('completedAt')
if last_done and datetime.fromisoformat(last_done)<datetime.now(timezone.utc)-timedelta(days=7):
    state={}
if not state.get('completedAt'):
    for _ in range(100):
        try:
            r=catalog_step(state);state=r['state'];merge(r['goods'])
            if r['done']:state['completedAt']=datetime.now(timezone.utc).isoformat()
            save()
            if r['done']:break
            time.sleep(1.2)
        except Exception as e:warnings.append('listing: '+str(e));break
# Bounded details, prioritizing records whose artist association is known.
queue=sorted((g for g in items.values() if g.get('detailPending') and failures.get(g['id'],0)<3),key=lambda g:(not bool(g.get('people')),g['id']))[:240]
for i in range(0,len(queue),3):
    batch=queue[i:i+3]
    try:
        r=catalog_details({'goods':batch});merge(r['goods'])
        for k in r.get('failed',[]):failures[k]=failures.get(k,0)+1
        if i%30==0:save()
        time.sleep(1.2)
    except Exception as e:warnings.append('details: '+str(e));break
save()
print('Public catalog:',len(items),'records;',sum(bool(g.get('detailPending')) for g in items.values()),'pending;',len(warnings),'warnings')
