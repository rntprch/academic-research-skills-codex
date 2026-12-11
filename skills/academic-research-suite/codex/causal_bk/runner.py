#!/usr/bin/env python3
"""One bounded Codex task with recorded artifacts; no recursive workers."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import time

from controller import atomic
from validate import local_file, read_json, require


def verify_inputs(state):
    inventory = read_json(state/'input_inventory.json')
    for row in inventory:
        path = local_file(state, row['snapshot'])
        require(hashlib.sha256(path.read_bytes()).hexdigest() == row['sha256'],
                'frozen input changed: '+row['snapshot'])
    for name, digest in read_json(state/'source_inventory.json').items():
        path = local_file(state, name)
        require(hashlib.sha256(path.read_bytes()).hexdigest() == digest,
                'frozen runtime changed: '+name)
    return inventory


def run(output, state):
    contract = read_json(state/'contract.json')
    inputs = verify_inputs(state)
    output.mkdir(parents=True, exist_ok=True)
    codex = shutil.which('codex')
    require(codex is not None, 'Codex CLI is not on PATH')
    prompt = (state/'task_prompt.txt').read_text(encoding='utf-8')
    command = [codex, 'exec', '--model', contract['model'], '-c',
               'model_reasoning_effort='+json.dumps(contract['reasoning_effort']),
               '-c', 'web_search='+json.dumps(contract['web_search']),
               '--approve-for-me', '--skip-git-repo-check', '--cd', str(output),
               '--json', '--output-schema', str(state/'code/result.schema.json'),
               '--output-last-message', str(output/'final.json'), prompt]
    env = os.environ.copy()
    env.pop('OPENAI_API_KEY', None)
    env.pop('CODEX_API_KEY', None)
    meta = dict(started=time.time(), requested_model=contract['model'],
                requested_reasoning_effort=contract['reasoning_effort'],
                identity_scope='requested CLI settings, not backend attestation',
                session_id=None, usage=None, error_class=None, paid_api_fallback=False,
                contract_sha256=hashlib.sha256((state/'contract.json').read_bytes()).hexdigest(),
                input_inventory=inputs)
    atomic(output/'execution.json', meta)
    errors = []
    with (output/'codex_stderr.log').open('w') as err, (output/'events.jsonl').open('w') as events:
        process = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=err, text=True, bufsize=1)
        for line in process.stdout:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue
            item = event.get('item') or {}
            if not isinstance(item, dict):
                continue
            if 'reasoning' in str(item.get('type', '')).lower() or 'reasoning' in str(event.get('type', '')).lower():
                continue
            if event.get('type') == 'thread.started':
                meta['session_id'] = event.get('thread_id')
            elif event.get('type') == 'turn.completed':
                meta['usage'] = event.get('usage')
            elif event.get('type') in ('error', 'turn.failed'):
                errors.append(event)
            events.write(json.dumps(event, ensure_ascii=False)+'\n')
            events.flush()
            atomic(output/'execution.json', meta)
        rc = process.wait()
    error_text = json.dumps(errors)+(output/'codex_stderr.log').read_text()[-12000:]
    if re.search(r'usage.limit|weekly.limit|quota.exceeded|insufficient.quota', error_text, re.I):
        meta['error_class'] = 'quota'
    elif rc:
        meta['error_class'] = 'codex_failed'
    meta.update(returncode=rc, finished=time.time(), errors=errors)
    try:
        verify_inputs(state)
        meta['inputs_unchanged'] = True
    except (ValueError, OSError) as exc:
        meta.update(inputs_unchanged=False, error_class='input_integrity', integrity_error=str(exc))
    atomic(output/'execution.json', meta)
    if rc or meta['error_class'] or not (output/'final.json').is_file():
        raise SystemExit(rc or 1)


def package(output, state):
    output.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(f'file:{state}/state.sqlite3?mode=ro', uri=True)
    rows = db.execute('SELECT t.id,t.status,a.directory FROM tasks t LEFT JOIN attempts a ON t.attempt=a.id').fetchall()
    db.close()
    tasks = []
    for ident, status, directory in rows:
        if ident == 'handoff':
            continue
        task = {'id': ident, 'artifact_status': status, 'scientific_status': 'unreviewed', 'directory': directory}
        if directory:
            task.update(task_outcome='no_final_result', usage=None)
            for name in ('final.json', 'execution.json'):
                path = Path(directory)/'outputs'/name
                if not path.is_file():
                    continue
                try:
                    receipt = read_json(path)
                    require(isinstance(receipt, dict), name+' must be an object')
                    if name == 'final.json':
                        task['task_outcome'] = receipt.get('status', 'invalid_final_result')
                    else:
                        task['usage'] = receipt.get('usage')
                except (ValueError, OSError) as exc:
                    task.setdefault('receipt_errors', []).append({'file': name, 'error': str(exc)})
                    if name == 'final.json':
                        task['task_outcome'] = 'invalid_final_result'
        tasks.append(task)
    atomic(output/'handoff.json', {'tasks': tasks, 'scope': 'artifact checks only; review scientific claims separately'})
    lines = ['# Causal-BK research task', '', 'Artifact acceptance and scientific review are separate.', '']
    lines.extend(f"- {t['id']}: {t['artifact_status']} / {t.get('task_outcome')}; {t['directory']}" for t in tasks)
    lines += ['', 'See execution.json for requested model, usage and errors; validation.log for artifact checks.']
    text = '\n'.join(lines)+'\n'
    (output/'START_HERE.md').write_text(text)
    temporary = state/'START_HERE.tmp'
    temporary.write_text(text)
    os.replace(temporary, state/'START_HERE.md')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['run', 'package'])
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--state', type=Path, required=True)
    a = p.parse_args()
    (run if a.action == 'run' else package)(a.output.resolve(), a.state.resolve())
