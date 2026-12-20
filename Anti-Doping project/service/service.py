"""Локальный сервис квартального рейтинга. Только числовые симметричные деревья CatBoost."""
import json, math, os, threading, time, struct
from collections import Counter
from pathlib import Path
import hashlib,hmac,re,datetime
from urllib.parse import urlsplit,parse_qs

root=Path(__file__).parent/'models'
manifest=json.loads((root/'manifest.json').read_text())
for name in ['plan.json','model_42.json','model_123.json','model_456.json']:
    if hashlib.sha256((root/name).read_bytes()).hexdigest()!=manifest[name]:
        raise RuntimeError('Контрольная сумма файла не совпала')
version=manifest['plan.json'][:16]
mode=os.getenv('PLAN_MODE','protected')
if mode not in ('demo','protected'):
    raise RuntimeError('PLAN_MODE must be demo or protected')
token=Path(os.environ['PLAN_TOKEN_FILE']).read_text().strip() if mode=='protected' else ''
if mode=='protected' and not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',token):
    raise RuntimeError('Invalid token format')
plan=json.loads((root/'plan.json').read_text(encoding='utf8'))
rows=plan['rows']
if (plan['quarter'],plan['through'],plan['seeds'])!=('2027Q1','2026Q3',[42,123,456]) or len(plan['features'])!=52:
    raise ValueError('Несовместимая версия плана')
if len(rows)!=10033 or len({(r['sport'],r['region']) for r in rows})!=len(rows):
    raise ValueError('Ошибка в списке кандидатов')
if sorted(r['baseline_rank'] for r in rows)!=list(range(1,len(rows)+1)):
    raise ValueError('Ошибка в контрольном рейтинге')
def single(state):
    model=json.loads((root/f'model_{state}.json').read_text())
    scale,bias=model['scale_and_bias']
    assert [v['feature_id'] for v in model['features_info']['float_features']]==plan['features']
    trees=[]
    for tree in model['oblivious_trees']:
        rules=[]
        for bit,s in enumerate(tree['splits'] or []):
            assert s['split_type']=='FloatFeature'
            border=struct.unpack('f',struct.pack('f',s['border']))[0]
            rules.append((s['float_feature_index'],border,1<<bit))
        trees.append((rules,tree['leaf_values']))
    def predict(x):
        value=0.
        for rules,leaves in trees:
            idx=0
            for i,cut,mask in rules:
                if x[i]>cut:
                    idx|=mask
            value+=leaves[idx]
        return math.exp(scale*value+bias[0])
    return predict

# Каждый запуск восстанавливает оценки по деревьям и сверяет их с эталоном CatBoost.
predictors=[single(s) for s in plan['seeds']]
for i,(row,vector) in enumerate(zip(rows,plan.pop('matrix'),strict=True),1):
    score=sum(f(vector) for f in predictors)/len(predictors)
    if row['rank']!=i or not math.isclose(score,row['score'],abs_tol=1e-10):
        raise ValueError(f'Проверка модели не пройдена в строке {i}')
    row['score']=round(score,12)
if any(a['score']+1e-10<b['score'] for a,b in zip(rows,rows[1:])):
    raise ValueError('Нарушена сортировка')
by_base=sorted(rows,key=lambda a:a['baseline_rank'])
stats=Counter()
lock=threading.Lock()
def clean(s):
    return ' '.join(s.lower().replace('ё','е').split())

from collections import defaultdict
from http import HTTPStatus

index = {}
for method,ordered in [('ensemble',rows),('baseline',by_base)]:
    group=defaultdict(list)
    for r in ordered:
        s,a=clean(r['sport']),clean(r['region'])
        for key in [(None,None),(s,None),(None,a),(s,a)]:
            group[key].append(r)
    index[method]=dict(group)

def dispatch(env):
    path=env['PATH_INFO']
    if env['REQUEST_METHOD']!='GET':
        return 405,{'error':'Используйте GET'}
    if path not in ('/health','/metrics','/plan','/v1/plan'):
        return 404,{'error':'Нет такого маршрута'}
    if mode=='protected' and path!='/health':
        auth=env.get('HTTP_AUTHORIZATION','').encode()
        if not hmac.compare_digest(auth,('Bearer '+token).encode()):
            return 401,{'error':'Требуется токен'}
    raw=env.get('QUERY_STRING','')
    if len(raw)>2048 or re.search(r'%(?![0-9a-fA-F]{2})',raw) or (raw and path in ('/health','/metrics')):
        return 400,{'error':'Некорректный запрос'}
    expired=datetime.datetime.now(datetime.timezone.utc).date()>datetime.date(2027,3,31)
    if path=='/health':
        return 200,dict(model='trained-v1',dataset='synthetic',status='ok',candidates=len(rows),quarter=plan['quarter'],version=version,expired=expired)
    if path=='/metrics':
        with lock:
            return 200,(f"plan_requests_total {stats['requests']}\nplan_errors_total {stats['errors']}\n"
                        f"plan_candidates {len(rows)}\nplan_expired {int(expired)}\n"
                        f"plan_request_duration_seconds_sum {stats['seconds']:.6f}\n"
                        f"plan_request_duration_seconds_count {stats['requests']}\n")
    if mode=='protected' and expired:
        return 410,{'error':'Период плана завершен'}
    try:
        args=parse_qs(raw,keep_blank_values=True,strict_parsing=True,max_num_fields=4,errors='strict')
        if any(len(v)!=1 or not v[0].strip() or len(v[0])>180 or re.search(r'[\x00-\x1f]',v[0]) for v in args.values()):
            raise ValueError
        params={k:clean(v[0]) for k,v in args.items()}
        if set(params)-{'limit','method','region','sport'}:
            raise ValueError
        limit=params.get('limit','50')
        method=params.get('method','ensemble')
        if not re.fullmatch('[1-9][0-9]?|100',limit) or method not in index:
            raise ValueError
    except ValueError:
        return 400,{'error':'Проверьте параметры запроса'}
    items=index[method].get((params.get('sport'),params.get('region')),[])[:int(limit)]
    if not items:
        return 404,{'error':'Нет такого направления'}
    return 200,dict(model="trained-v1",dataset="synthetic",version=version,quarter=plan['quarter'],through=plan['through'],expired=expired,method=method,items=items)

def application(env,start_response):
    started=time.perf_counter()
    try:
        status,data=dispatch(env)
    except Exception:
        status,data=500,{'error':'Ошибка обработки запроса'}
    if isinstance(data,str):
        body,mime=data.encode(),'text/plain; version=0.0.4'
    else:
        body,mime=json.dumps(data,ensure_ascii=False,allow_nan=False).encode(),'application/json'
    with lock:
        stats['requests']+=1
        stats['errors']+=int(status>=400)
        stats['seconds']+=time.perf_counter()-started
    headers=[('Content-Type',mime+'; charset=utf-8'),('Content-Length',str(len(body))),
             ('Cache-Control','no-store'),('X-Content-Type-Options','nosniff')]
    if status==405:headers.append(('Allow','GET'))
    if status==401:headers.append(('WWW-Authenticate','Bearer'))
    start_response(f'{status} {HTTPStatus(status).phrase}',headers)
    return [body]
