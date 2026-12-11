#!/usr/bin/env python3
"""Small local queue. Workers survive the scheduler; results require validation."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import time
import uuid

TERMINAL = {'accepted', 'failed', 'blocked', 'skipped', 'waiting_for_quota'}


def atomic(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    with tmp.open('w') as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except FileNotFoundError:
        return default


def identity(pid=None):
    pid = pid or os.getpid()
    try:
        fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
        return dict(pid=pid, sid=os.getsid(pid), start_ticks=fields[19],
                    boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                    zombie=fields[0] == 'Z')
    except (OSError, ProcessLookupError):
        return None


def alive(saved):
    if not saved:
        return False
    now = identity(saved['pid'])
    return bool(now and not now['zombie'] and all(now[k] == saved[k]
                for k in ('pid', 'start_ticks', 'boot_id')))


def connection(root):
    db = sqlite3.connect(Path(root) / 'state.sqlite3', timeout=30)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA journal_mode=WAL')
    return db


def event(db, kind, value):
    db.execute('INSERT INTO events VALUES(?,?,?)', (time.time(), kind, json.dumps(value)))
    db.commit()


def initialise(root, manifest):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    if (root / 'state.sqlite3').exists():
        raise ValueError('State already exists; use start to resume it')
    ids = {x['id'] for x in manifest['tasks']}
    assert len(ids) == len(manifest['tasks']) and ids
    by_id = {x['id']: x for x in manifest['tasks']}
    seen = set()
    def visit(k, stack):
        assert k not in stack, 'dependency cycle'
        if k in seen:
            return
        for d in by_id[k].get('depends_on', []):
            assert d in ids
            visit(d, stack | {k})
        seen.add(k)
    for spec in manifest['tasks']:
        visit(spec['id'], set())
        assert spec['kind'] in ('compute', 'llm')
        assert spec['argv'] and all(isinstance(s, str) for s in spec['argv'])
        assert 0 < spec['timeout_seconds'] <= manifest['walltime_seconds']
        assert Path(spec['cwd']).is_dir()
        for output in spec['outputs']:
            assert not Path(output).is_absolute() and '..' not in Path(output).parts
    atomic(root / 'manifest.json', manifest)
    db = connection(root)
    db.executescript('''
        CREATE TABLE tasks(id TEXT PRIMARY KEY, spec TEXT, status TEXT, attempt TEXT);
        CREATE TABLE attempts(id TEXT PRIMARY KEY, task_id TEXT, directory TEXT, started REAL);
        CREATE TABLE events(at REAL, kind TEXT, payload TEXT);
        CREATE TABLE control(key TEXT PRIMARY KEY, value TEXT);
    ''')
    for spec in manifest['tasks']:
        db.execute('INSERT INTO tasks VALUES(?,?,?,NULL)',
                   (spec['id'], json.dumps(spec), 'planned'))
    db.execute('INSERT INTO control VALUES(?,?)', ('paused', 'false'))
    db.commit()
    event(db, 'initialised', {'task_count': len(ids)})
    db.close()


def expand(argv, output, root):
    return [s.replace('{output_dir}', str(output)).replace('{state_dir}', str(root)) for s in argv]


def job_environment(manifest):
    env = os.environ.copy()
    # This pilot uses saved ChatGPT login, with no paid API fallback.
    env.pop('OPENAI_API_KEY', None)
    env.pop('CODEX_API_KEY', None)
    env.update(manifest.get('environment', {}))
    return env


def stop_owned(saved):
    if alive(saved) and saved['sid'] == saved['pid']:
        os.killpg(saved['pid'], signal.SIGTERM)
        until = time.monotonic() + 5
        while alive(saved) and time.monotonic() < until:
            time.sleep(.1)
        if alive(saved):
            os.killpg(saved['pid'], signal.SIGKILL)


def worker(root, attempt):
    directory = Path(root) / 'attempts' / attempt
    payload = read(directory / 'launch.json')
    spec = payload['spec']
    lock = (directory / 'worker.lock').open('w')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if (directory / 'exit.json').exists():
        return
    output = directory / 'outputs'
    output.mkdir(exist_ok=True)
    meta = dict(worker=identity(), child=None, started=time.time())
    atomic(directory / 'identity.json', meta)
    proc = None
    receipt = {'returncode': -1, 'reason': 'worker_error'}
    def interrupt(signum, frame):
        raise InterruptedError(f'signal {signum}')
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    try:
        with (directory / 'job.log').open('w') as log:
            proc = subprocess.Popen(expand(spec['argv'], output, root), cwd=spec['cwd'],
                                    env=job_environment(payload['manifest']),
                                    stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                    start_new_session=True)
            meta['child'] = identity(proc.pid)
            atomic(directory / 'identity.json', meta)
            try:
                rc = proc.wait(timeout=payload['timeout_seconds'])
                receipt = {'returncode': rc, 'reason': 'exit'}
            except subprocess.TimeoutExpired:
                stop_owned(meta['child'])
                proc.wait(timeout=10)
                receipt = {'returncode': -1, 'reason': 'timeout'}
    except BaseException as e:
        if proc and proc.poll() is None:
            stop_owned(meta['child'])
            proc.wait(timeout=10)
        receipt = {'returncode': -1, 'reason': type(e).__name__, 'message': str(e)}
    finally:
        receipt.update(finished=time.time(), elapsed_seconds=time.time() - meta['started'])
        atomic(directory / 'exit.json', receipt)


def validate(root, directory, spec, manifest):
    output = directory / 'outputs'
    hashes = {}
    for name in spec['outputs']:
        p = output / name
        if not p.is_file() or p.stat().st_size == 0:
            return {'ok': False, 'error': 'missing or empty output: ' + name}
        if p.suffix == '.json':
            try:
                read(p)
            except (ValueError, OSError) as exc:
                return {'ok': False, 'error': str(exc)}
        hashes[name] = hashlib.sha256(p.read_bytes()).hexdigest()
    if spec.get('validate_argv'):
        with (directory / 'validation.log').open('w') as log:
            proc = subprocess.Popen(expand(spec['validate_argv'], output, root), cwd=spec['cwd'],
                                    env=job_environment(manifest), stdin=subprocess.DEVNULL,
                                    stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            owned = identity(proc.pid)
            try:
                rc = proc.wait(timeout=90)
            except subprocess.TimeoutExpired:
                stop_owned(owned)
                proc.wait(timeout=10)
                return {'ok': False, 'error': 'validator_timeout'}
        if rc:
            return {'ok': False, 'error': 'validator_failed', 'returncode': rc}
    return {'ok': True, 'sha256': hashes, 'scope': 'artifact_and_declared_checks_not_scientific_truth'}


def reconcile(db, root, manifest):
    rows = db.execute("SELECT t.*, a.directory, a.started FROM tasks t JOIN attempts a ON t.attempt=a.id WHERE t.status='running'").fetchall()
    for row in rows:
        directory = Path(row['directory'])
        receipt = read(directory / 'exit.json')
        status = None
        detail = {}
        if receipt:
            if receipt['returncode'] == 0:
                detail = validate(root, directory, json.loads(row['spec']), manifest)
                atomic(directory / 'validation.json', detail)
                status = 'accepted' if detail['ok'] else 'failed'
            else:
                detail = receipt
                classification = read(directory / 'outputs' / 'execution.json', {})
                status = 'waiting_for_quota' if classification.get('error_class') == 'quota' else 'failed'
        else:
            meta = read(directory / 'identity.json', {})
            if alive(meta.get('worker')) or alive(meta.get('child')):
                continue
            if time.time() - row['started'] < 15:
                continue
            status, detail = 'failed', {'reason': 'lost_worker_without_receipt', 'automatic_retry': False}
        if status:
            db.execute('UPDATE tasks SET status=? WHERE id=?', (status, row['id']))
            event(db, 'task_' + status, {'id': row['id'], 'detail': detail})


def launch_task(db, root, row, manifest, remaining):
    attempt = row['id'] + '-' + uuid.uuid4().hex[:12]
    directory = Path(root) / 'attempts' / attempt
    directory.mkdir(parents=True)
    spec = json.loads(row['spec'])
    atomic(directory / 'launch.json', dict(spec=spec, manifest=manifest,
                                         timeout_seconds=min(spec['timeout_seconds'], max(1, remaining))))
    with db:
        db.execute('INSERT INTO attempts VALUES(?,?,?,?)', (attempt, row['id'], str(directory), time.time()))
        db.execute("UPDATE tasks SET status='running', attempt=? WHERE id=?", (attempt, row['id']))
    with (directory / 'wrapper.log').open('w') as log:
        proc = subprocess.Popen(['nohup', 'setsid', sys.executable, str(Path(__file__).resolve()),
                                 'worker', '--state', str(root), '--attempt', attempt],
                                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                close_fds=True)
    event(db, 'launched', {'id': row['id'], 'attempt': attempt, 'launcher_pid': proc.pid})
    return proc


def run(root):
    root = Path(root).resolve()
    lock = (root / 'controller.lock').open('w')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    manifest = read(root / 'manifest.json')
    started = read(root / 'started.json')
    if not started:
        started = {'at': time.time()}
        atomic(root / 'started.json', started)
    deadline = started['at'] + manifest['walltime_seconds']
    meta = {'identity': identity(), 'started': time.time(), 'deadline': deadline, 'finished': None}
    atomic(root / 'controller.json', meta)
    db = connection(root)
    event(db, 'controller_started', meta)
    processes = []
    try:
        while True:
            processes = [p for p in processes if p.poll() is None]
            reconcile(db, root, manifest)
            rows = db.execute('SELECT * FROM tasks ORDER BY rowid').fetchall()
            states = {r['id']: r['status'] for r in rows}
            if all(s in TERMINAL for s in states.values()):
                break
            paused = db.execute("SELECT value FROM control WHERE key='paused'").fetchone()[0] == 'true'
            running = {'compute': 0, 'llm': 0}
            for row in rows:
                if row['status'] == 'running':
                    running[json.loads(row['spec'])['kind']] += 1
            for row in rows:
                if row['status'] != 'planned':
                    continue
                spec = json.loads(row['spec'])
                deps = [states[k] for k in spec.get('depends_on', [])]
                terminal_deps = all(s in TERMINAL for s in deps)
                if deps and terminal_deps and not spec.get('always_run') and any(s != 'accepted' for s in deps):
                    db.execute("UPDATE tasks SET status='blocked' WHERE id=?", (row['id'],))
                    event(db, 'task_blocked', {'id': row['id']})
                    continue
                remaining = deadline - time.time()
                if remaining <= 0 and not spec.get('always_run'):
                    db.execute("UPDATE tasks SET status='skipped' WHERE id=?", (row['id'],))
                    event(db, 'deadline_skip', {'id': row['id']})
                    continue
                if paused or not terminal_deps:
                    continue
                if spec['kind'] == 'llm' and 'waiting_for_quota' in states.values():
                    db.execute("UPDATE tasks SET status='waiting_for_quota' WHERE id=?", (row['id'],))
                    event(db, 'quota_no_further_model_launch', {'id': row['id']})
                    continue
                if running[spec['kind']] < manifest['concurrency'][spec['kind']]:
                    # A final packaging task gets a bounded grace period, even after the deadline.
                    left = spec['timeout_seconds'] if spec.get('always_run') else remaining
                    processes.append(launch_task(db, root, row, manifest, left))
                    running[spec['kind']] += 1
            time.sleep(manifest.get('poll_seconds', 1))
    finally:
        meta['finished'] = time.time()
        atomic(root / 'controller.json', meta)
        event(db, 'controller_stopped', meta)
        db.close()


def status(root):
    db = connection(root)
    rows = []
    for row in db.execute('SELECT t.*, a.directory FROM tasks t LEFT JOIN attempts a ON t.attempt=a.id ORDER BY t.rowid'):
        item = {'id': row['id'], 'status': row['status'], 'attempt': row['attempt'], 'directory': row['directory']}
        if row['directory']:
            item['processes'] = read(Path(row['directory']) / 'identity.json')
        rows.append(item)
    db.close()
    controller = read(Path(root) / 'controller.json', {})
    return {'controller_alive': alive(controller.get('identity')), 'controller': controller, 'tasks': rows}


def start(root):
    root = Path(root).resolve()
    if alive(read(root / 'controller.json', {}).get('identity')):
        raise ValueError('Controller already running')
    with (root / 'controller.log').open('a') as log:
        p = subprocess.Popen(['nohup', 'setsid', sys.executable, str(Path(__file__).resolve()),
                              'run', '--state', str(root)], stdin=subprocess.DEVNULL,
                             stdout=log, stderr=subprocess.STDOUT, close_fds=True)
    until = time.monotonic() + 8
    while time.monotonic() < until:
        if alive(read(root / 'controller.json', {}).get('identity')):
            return status(root)
        if p.poll() is not None:
            break
        time.sleep(.1)
    raise RuntimeError('Controller did not start; inspect controller.log')


def main():
    p = argparse.ArgumentParser()
    p.add_argument('command', choices=['init', 'run', 'start', 'status', 'worker', 'pause', 'resume'])
    p.add_argument('--state', required=True)
    p.add_argument('--manifest')
    p.add_argument('--attempt')
    a = p.parse_args()
    if a.command == 'init':
        initialise(a.state, read(a.manifest))
    elif a.command == 'run':
        run(a.state)
    elif a.command == 'start':
        print(json.dumps(start(a.state), ensure_ascii=False, indent=2))
    elif a.command == 'worker':
        worker(a.state, a.attempt)
    elif a.command == 'status':
        print(json.dumps(status(a.state), ensure_ascii=False, indent=2))
    else:
        db = connection(a.state)
        db.execute("UPDATE control SET value=? WHERE key='paused'", ('true' if a.command == 'pause' else 'false',))
        db.commit()
        db.close()
        if a.command == 'resume' and not alive(read(Path(a.state) / 'controller.json', {}).get('identity')):
            print(json.dumps(start(a.state), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
