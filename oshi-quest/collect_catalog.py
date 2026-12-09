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
# Rebuild scan checkpoints, retain previously verified public items.
if state.get('version')!=5:
    state={};priority={};failures={}
last_done=state.get('completedAt')
if last_done and datetime.fromisoformat(last_done)<datetime.now(timezone.utc)-timedelta(days=7):
    state={}
# Retry only blocked categories on the next run, without losing valid progress.
for scan in state.get('scans',{}).values():
    if scan.get('blocked'):
        scan.pop('blocked',None);scan.pop('done',None)
        state.pop('completedAt',None)
deadline=time.monotonic()+690
if not state.get('completedAt'):
    for _ in range(190):
        if time.monotonic()>deadline:break
        try:
            r=catalog_step(state);state=r['state'];merge(r['goods'])
            if r['done']:state['completedAt']=datetime.now(timezone.utc).isoformat()
            save()
            if r['done']:break
            time.sleep(1.2)
        except Exception as e:warnings.append('listing: '+str(e));break
# Bounded details, prioritizing records whose artist association is known.
queue=sorted((g for g in items.values() if g.get('detailPending') and failures.get(g['id'],0)<3),key=lambda g:(not bool(g.get('people')),g['id']))[:90]
for i in range(0,len(queue),3):
    if time.monotonic()>deadline:break
    batch=queue[i:i+3]
    try:
        r=catalog_details({'goods':batch});merge(r['goods'])
        for k in r.get('failed',[]):failures[k]=failures.get(k,0)+1
        if i%30==0:save()
        time.sleep(1.2)
    except Exception as e:warnings.append('details: '+str(e));break
save()
print('Public catalog:',len(items),'records;',sum(bool(g.get('detailPending')) for g in items.values()),'pending;',len(warnings),'warnings')
