import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import prepare
import runner


def task_file(tmp_path):
    p = tmp_path/'request.md'
    p.write_text('Check the fixed candidate-set inclusion lemma. Output Russian.')
    return p


def test_preparation_does_not_launch_and_freezes_named_inputs(tmp_path):
    task = task_file(tmp_path)
    extra = tmp_path/'evidence.txt'; extra.write_text('Original evidence')
    run = prepare.prepare(tmp_path/'run', 'theory', task, [extra], timeout=30)
    assert not (run/'attempts').exists()
    extra.write_text('Changed after snapshot')
    runner.verify_inputs(run)
    snapshot = run/'inputs/001_evidence.txt'
    snapshot.write_text('Tampered snapshot')
    with pytest.raises(ValueError, match='frozen input changed'): runner.verify_inputs(run)


def test_explicit_model_selection_is_preserved_in_contract(tmp_path):
    run = prepare.prepare(tmp_path/'run', 'theory', task_file(tmp_path), model='user-selected-model', effort='high')
    contract = json.loads((run/'contract.json').read_text())
    assert (contract['model'], contract['reasoning_effort']) == ('user-selected-model', 'high')
    with pytest.raises(ValueError): prepare.prepare(run, 'theory', task_file(tmp_path))


FAKE = r'''#!/usr/bin/env python3
import json,os,sys
from pathlib import Path
args=sys.argv[1:]
assert args[args.index('--model')+1]=='gpt-6-astra'
assert 'model_reasoning_effort="max"' in args
assert 'OPENAI_API_KEY' not in os.environ and 'CODEX_API_KEY' not in os.environ
out=Path(args[args.index('--cd')+1])
(out/'review.md').write_text('Synthetic transport fixture, not a scientific run.')
(out/'proofs.md').write_text('M1: membership in a subset implies membership in its superset.')
(out/'claims.json').write_text(json.dumps([dict(claim_id='M1',statement='A subset is contained in its superset.',estimand='fixed set',assumptions=['A subset B'],status='proved_in_task',proof_file='proofs.md',proof_locator='M1',citations=[],novelty='known',review_level='model_checked')]))
Path(args[args.index('--output-last-message')+1]).write_text(json.dumps(dict(status='completed',summary='Synthetic fixture.',artifacts=['review.md','claims.json','proofs.md'],limitations=['No model called'])))
print(json.dumps(dict(type='thread.started',thread_id='fake-offline-transport')))
print(json.dumps(dict(type='item.completed',item=dict(type='reasoning',text='PRIVATE_TEST_SENTINEL'))))
print(json.dumps(dict(type='turn.completed',usage=dict(input_tokens=10,cached_input_tokens=5,output_tokens=2))))
'''


def test_end_to_end_detached_worker_and_artifact_gate(tmp_path, monkeypatch):
    fakebin = tmp_path/'bin'; fakebin.mkdir()
    cli = fakebin/'codex'; cli.write_text(FAKE); cli.chmod(0o755)
    import os
    monkeypatch.setenv('PATH', str(fakebin)+os.pathsep+os.environ['PATH'])
    monkeypatch.setenv('OPENAI_API_KEY', 'unused-test-secret')
    run = prepare.prepare(tmp_path/'run', 'theory', task_file(tmp_path), timeout=30)
    result = subprocess.run([sys.executable, str(run/'code/controller.py'), 'run', '--state', str(run)],
                            capture_output=True, timeout=40)
    assert result.returncode == 0, result.stderr.decode()
    db = sqlite3.connect(run/'state.sqlite3')
    assert dict(db.execute('SELECT id,status FROM tasks')) == {'theory':'accepted','handoff':'accepted'}
    directory = Path(db.execute("SELECT directory FROM attempts WHERE task_id='theory'").fetchone()[0]); db.close()
    execution = json.loads((directory/'outputs/execution.json').read_text())
    assert execution['session_id'] == 'fake-offline-transport' and execution['inputs_unchanged']
    assert 'PRIVATE_TEST_SENTINEL' not in (directory/'outputs/events.jsonl').read_text()
    identity = json.loads((directory/'identity.json').read_text())
    assert identity['worker']['pid'] == identity['worker']['sid']
    assert identity['child']['pid'] == identity['child']['sid']
    assert (run/'START_HERE.md').is_file()


def test_handoff_preserves_failures_even_with_corrupt_model_receipts(tmp_path):
    state = tmp_path/'run'; state.mkdir()
    attempt = state/'attempts'/'failed'; (attempt/'outputs').mkdir(parents=True)
    (attempt/'outputs/final.json').write_text('{"status":')
    (attempt/'outputs/execution.json').write_text('[]')
    db = sqlite3.connect(state/'state.sqlite3')
    db.executescript('CREATE TABLE tasks(id TEXT,status TEXT,attempt TEXT);'
                     'CREATE TABLE attempts(id TEXT,directory TEXT);')
    db.execute('INSERT INTO tasks VALUES(?,?,?)', ('theory','failed','a1'))
    db.execute('INSERT INTO attempts VALUES(?,?)', ('a1',str(attempt)))
    db.commit(); db.close()
    output = state/'handoff'
    runner.package(output, state)
    task = json.loads((output/'handoff.json').read_text())['tasks'][0]
    assert task['artifact_status'] == 'failed' and task['task_outcome'] == 'invalid_final_result'
    assert len(task['receipt_errors']) == 2 and task['usage'] is None
    assert (state/'START_HERE.md').is_file()
