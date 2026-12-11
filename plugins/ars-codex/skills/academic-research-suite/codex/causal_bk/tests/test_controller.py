import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import time

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import controller as c


def task(id,script,dependencies=None,outputs=None,timeout=10,always=False):
    return dict(id=id,kind='compute',argv=[sys.executable,'-c',script,'{output_dir}'],cwd=str(ROOT),
                depends_on=dependencies or [],outputs=outputs or ['result.json'],
                timeout_seconds=timeout,always_run=always)


def manifest(tasks):
    return dict(tasks=tasks,walltime_seconds=60,concurrency={'compute':1,'llm':1},poll_seconds=.1,
                environment={'OMP_NUM_THREADS':'1'})


GOOD="import json,sys;from pathlib import Path;Path(sys.argv[1],'result.json').write_text(json.dumps({'ok':True}))"


def launch(root):
    return subprocess.Popen([sys.executable,str(ROOT/'controller.py'),'run','--state',str(root)],
                            stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,
                            start_new_session=True)


def wait_for(predicate,timeout=15):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        answer=predicate()
        if answer:return answer
        time.sleep(.05)
    raise AssertionError('condition not reached')


def states(root):
    return {t['id']:t['status'] for t in c.status(root)['tasks']}


def test_dependency_failure_does_not_prevent_packaging(tmp_path):
    tasks=[task('bad',"raise SystemExit(7)"),task('dependent',GOOD,['bad']),
           task('independent',GOOD),task('pack',GOOD,['bad','dependent','independent'],always=True)]
    c.initialise(tmp_path,manifest(tasks))
    p=launch(tmp_path)
    _,err=p.communicate(timeout=20)
    assert p.returncode==0,err.decode()
    assert states(tmp_path)==dict(bad='failed',dependent='blocked',independent='accepted',pack='accepted')


def test_missing_artifact_is_not_accepted(tmp_path):
    c.initialise(tmp_path,manifest([task('missing','pass')]))
    p=launch(tmp_path);p.communicate(timeout=15)
    assert states(tmp_path)['missing']=='failed'


def test_controller_crash_adopts_live_worker_without_relaunch(tmp_path):
    script="import time;time.sleep(2);"+GOOD
    c.initialise(tmp_path,manifest([task('slow',script)]))
    p=launch(tmp_path)
    def started():
        entries=c.status(tmp_path)['tasks']
        return entries[0] if (entries[0].get('processes') or {}).get('child') else None
    item=wait_for(started)
    child=item['processes']['child'];worker=item['processes']['worker']
    assert child['pid']==child['sid'] and worker['pid']==worker['sid']
    assert os.readlink(f"/proc/{child['pid']}/fd/0")=='/dev/null'
    os.kill(p.pid,signal.SIGKILL);p.communicate(timeout=5)
    assert c.alive(child)
    p2=launch(tmp_path)
    _,err=p2.communicate(timeout=15)
    assert p2.returncode==0,err.decode()
    assert states(tmp_path)['slow']=='accepted'
    db=c.connection(tmp_path)
    assert db.execute('SELECT COUNT(*) FROM attempts').fetchone()[0]==1
    db.close()


def test_timeout_stops_owned_process(tmp_path):
    c.initialise(tmp_path,manifest([task('timeout','import time;time.sleep(20)',timeout=1)]))
    p=launch(tmp_path);_,err=p.communicate(timeout=15)
    assert p.returncode==0,err.decode()
    row=c.status(tmp_path)['tasks'][0]
    assert row['status']=='failed'
    assert not c.alive(row['processes']['child'])
    assert c.read(Path(row['directory'])/'exit.json')['reason']=='timeout'


def test_pause_prevents_launch(tmp_path):
    c.initialise(tmp_path,manifest([task('a',GOOD)]))
    db=c.connection(tmp_path);db.execute("UPDATE control SET value='true' WHERE key='paused'");db.commit();db.close()
    p=launch(tmp_path)
    wait_for(lambda:c.status(tmp_path)['controller_alive'])
    time.sleep(.3)
    assert states(tmp_path)['a']=='planned'
    db=c.connection(tmp_path);db.execute("UPDATE control SET value='false' WHERE key='paused'");db.commit();db.close()
    p.communicate(timeout=15)
    assert states(tmp_path)['a']=='accepted'


def test_cycle_rejected(tmp_path):
    with pytest.raises(AssertionError,match='dependency cycle'):
        c.initialise(tmp_path,manifest([task('a',GOOD,['b']),task('b',GOOD,['a'])]))


def test_quota_stops_later_models_but_computation_and_handoff_continue(tmp_path):
    q=task('quota',"import sys,json;from pathlib import Path;Path(sys.argv[1],'execution.json').write_text(json.dumps({'error_class':'quota'}));raise SystemExit(1)")
    q['kind']='llm'
    next_model=task('later_model',GOOD);next_model['kind']='llm'
    tasks=[q,next_model,task('numeric',GOOD),task('pack',GOOD,['quota','later_model','numeric'],always=True)]
    c.initialise(tmp_path,manifest(tasks))
    p=launch(tmp_path);_,err=p.communicate(timeout=15)
    assert p.returncode==0,err.decode()
    assert states(tmp_path)==dict(quota='waiting_for_quota',later_model='waiting_for_quota',numeric='accepted',pack='accepted')


def test_expired_deadline_still_packages(tmp_path):
    c.initialise(tmp_path,manifest([task('late',GOOD),task('pack',GOOD,['late'],always=True)]))
    c.atomic(tmp_path/'started.json',{'at':time.time()-100})
    p=launch(tmp_path);p.communicate(timeout=15)
    assert states(tmp_path)==dict(late='skipped',pack='accepted')
