"""Integration check against an already running demonstration API."""
import sys,json,re,urllib.request,urllib.error,urllib.parse,time
base=sys.argv[1] if len(sys.argv)>1 else 'http://127.0.0.1:8080'
def get(path,status=200):
    try:
        r=urllib.request.urlopen(base+path,timeout=8)
    except urllib.error.HTTPError as ex:
        r=ex
    assert r.status==status,(r.status,path)
    return r.read().decode() if path=='/metrics' else json.loads(r.read())
for trial in range(25):
    try:
        health=get('/health')
        break
    except (OSError,ConnectionError):
        if trial==24: raise
        time.sleep(1)
assert health['dataset']=='synthetic' and health['candidates']==10033
plan=get('/v1/plan')
assert plan['dataset']=='synthetic' and plan['quarter']=='2027Q1'
assert [r['rank'] for r in plan['items']]==list(range(1,51))
assert [r['baseline_rank'] for r in get('/v1/plan?method=baseline')['items']]==list(range(1,51))
for item in plan['items']:
    assert re.fullmatch('спорт-[0-9]{3}',item['sport']) and re.fullmatch('регион-[0-9]{2}',item['region'])
assert get('/plan?'+urllib.parse.urlencode(dict(sport=plan['items'][0]['sport'],limit=1)))['items']==plan['items'][:1]
for q in ['limit=0','limit=101','limit=1&limit=2','method=unknown']:
    get('/v1/plan?'+q,400)
get('/missing',404)
assert 'plan_errors_total' in get('/metrics')
print(json.dumps(get('/v1/plan?limit=1'),ensure_ascii=False))
