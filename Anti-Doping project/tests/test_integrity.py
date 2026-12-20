"""Автономные проверки запуска. Используются только временные копии артефактов."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

def test_startup():
    here=Path(__file__).resolve().parents[1]/'service'
    with tempfile.TemporaryDirectory() as folder:
        tmp=Path(folder)
        shutil.copy(here/'service.py',tmp)
        models=tmp/'models'
        models.mkdir()
        for f in (here/'models').glob('*.json'):
            shutil.copy(f,models)
        env=os.environ.copy()
        env.pop('PLAN_TOKEN_FILE',None)
        env.pop('PLAN_MODE',None)

        def check(error):
            r=subprocess.run([sys.executable,'-B','-c','import service'],cwd=tmp,
                capture_output=True,text=True,env=env,timeout=40)
            assert r.returncode!=0 and error in r.stderr, r.stderr[-200:]
        check('PLAN_TOKEN_FILE')
        env['PLAN_MODE']='demo'
        plan=models/'plan.json'
        old=plan.read_bytes()
        plan.write_bytes(old+b' ')
        check('Контрольная сумма')
        def change(mutator,error):
            data=json.loads(old)
            mutator(data)
            plan.write_text(json.dumps(data,ensure_ascii=False))
            manifest=models/'manifest.json'
            hashes=json.loads(manifest.read_text())
            hashes['plan.json']=hashlib.sha256(plan.read_bytes()).hexdigest()
            manifest.write_text(json.dumps(hashes))
            check(error)
        change(lambda d:d.update(quarter='2026Q4'),'Несовместимая версия')
        change(lambda d:d['rows'][0].update(score=-1),'Проверка модели')
        change(lambda d:d['rows'].pop(),'Ошибка в списке')
        change(lambda d:d['rows'][0].update(baseline_rank=0),'Ошибка в контрольном рейтинге')
    print('Проверки отказа при запуске пройдены, всего 6')

if __name__=='__main__':
    test_startup()
