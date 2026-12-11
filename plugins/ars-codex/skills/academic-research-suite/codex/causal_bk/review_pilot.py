#!/usr/bin/env python3
"""Read-only arithmetic audit of the oracle-MEC pilot format; no model calls."""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import itertools
import json
import math
from pathlib import Path
import sqlite3
import statistics

from validate import require


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def path_effect(case):
    """Sum directed path products, cutting the treatment equation at intervention."""
    b = case['B']
    treatment, outcome = case['treatment'], case['outcome']
    cache, visiting = {}, set()
    def effect(node):
        if node == treatment:
            return 1.0
        if node in cache:
            return cache[node]
        require(node not in visiting, 'cycle in supplied SCM')
        visiting.add(node)
        value = sum(weight * effect(parent) for parent, weight in enumerate(b[node]) if weight)
        visiting.remove(node)
        cache[node] = value
        return value
    return effect(outcome)


def wilson(successes, n):
    if not n:
        return None, None
    z = 1.959963984540054
    p = successes/n
    denominator = 1+z*z/n
    center = (p+z*z/(2*n))/denominator
    half = z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/denominator
    return center-half, center+half


def audit(run, output):
    run, output = Path(run).resolve(), Path(output).resolve()
    require(run != output and run not in output.parents, 'audit output must be outside the frozen run')
    require(not output.exists(), 'audit destination already exists')
    db = sqlite3.connect(f'file:{run}/state.sqlite3?mode=ro', uri=True)
    tasks = db.execute('SELECT t.id,t.status,a.directory FROM tasks t LEFT JOIN attempts a ON t.attempt=a.id').fetchall()
    db.close()
    files, cases, groups, keys = {}, {}, defaultdict(list), set()
    rows_count = 0
    def remember(path):
        files[str(path)] = sha(path)
        return path
    protocol = json.loads(remember(run/'protocol.json').read_text())
    require(protocol.get('prior_count') == 10, 'unsupported prior-count protocol; importer expects the unit-flip pilot')
    grid = set(itertools.product(protocol['n'], protocol['false_claims'],
        ('none' if b == 'no_background_knowledge' else str(b) for b in protocol['budgets'])))
    simulations = [(ident, Path(directory)/'outputs') for ident, status, directory in tasks
                   if ident.startswith('sim_p') and status == 'accepted']
    require(simulations, 'no accepted simulation shards')
    for ident, directory in simulations:
        local_cases = {}
        with remember(directory/'cases.jsonl').open() as stream:
            for line in stream:
                c = json.loads(line)
                key = (c['p'], c['seed'])
                require(key not in cases, 'duplicate independent SCM identifier')
                require(len(c['prior_pairs']) == len(c['correct_claims']) == 10, 'invalid pilot knowledge count')
                require(sorted(c['error_order']) == list(range(10)), 'invalid error permutation')
                require(all(bool(c['B'][target][source]) == claim
                    for (source, target), claim in zip(c['prior_pairs'], c['correct_claims'])),
                    'original knowledge is not true in the supplied SCM')
                truth = path_effect(c)
                require(math.isclose(truth, c['true_effect'], abs_tol=1e-8, rel_tol=1e-8),
                        'true effect disagrees with directed path calculation')
                zero = abs(truth) < 1e-10
                stratum = ('structural_zero' if c['B'][c['treatment']][c['outcome']] else 'other_zero') if zero else 'nonzero'
                c['stratum'] = stratum
                cases[key] = local_cases[key] = c
        with remember(directory/'results.csv').open() as stream:
            for r in csv.DictReader(stream):
                rows_count += 1
                p, seed, n, errors = (int(r[k]) for k in ('p', 'seed', 'n', 'error_count'))
                budget = r['budget']
                key = (p, seed, n, errors, budget)
                require(key not in keys, 'duplicate scenario row'); keys.add(key)
                require((n, errors, budget) in grid, 'scenario absent from declared protocol')
                c = local_cases[(p, seed)]
                truth = float(r['true_effect'])
                require(math.isclose(truth, c['true_effect'], abs_tol=1e-8), 'row truth differs from SCM')
                require(int(r['zero_true_effect']) == int(abs(truth) < 1e-10), 'incorrect zero-effect label')
                retain = int(budget == 'none' or int(budget) >= errors)
                require(int(r['truth_retained']) == retain, 'retention invariant failed')
                empty, covered = int(r['empty']), int(r['ci_contains'])
                require(empty in (0, 1) and covered in (0, 1), 'invalid coverage/empty flag')
                require(empty == int(int(r['admissible_count']) == 0), 'empty count mismatch')
                width = None
                if empty:
                    require(covered == 0 and not r['ci_width'] and not retain, 'empty set reported as successful')
                else:
                    low, high, width = (float(r[k]) for k in ('ci_min', 'ci_max', 'ci_width'))
                    require(all(math.isfinite(x) for x in (low, high, width)) and low <= high, 'invalid CI')
                    require(math.isclose(width, high-low, abs_tol=1e-8, rel_tol=1e-8), 'CI width mismatch')
                    require(covered == int(low-1e-8 <= truth <= high+1e-8), 'CI coverage flag mismatch')
                if retain:
                    require(int(r['oracle_contains']) == 1, 'retained truth absent from oracle effect hull')
                value = (empty, covered, width)
                for stratum in ('all', c['stratum']):
                    groups[(p, n, errors, budget, stratum)].append(value)
    require(rows_count == len(cases)*len(grid), 'incomplete per-SCM scenario grid')
    require(rows_count == protocol['expected_result_rows'] and len(cases) == protocol['total_independent_trials'],
            'raw results disagree with declared run size')
    summaries = []
    for (p, n, errors, budget, stratum), values in sorted(groups.items()):
        count = len(values)
        empty_count = sum(v[0] for v in values)
        covered = sum(v[1] for v in values)
        widths = [v[2] for v in values if v[2] is not None]
        lo, hi = wilson(covered, count)
        summaries.append(dict(p=p, n=n, error_count=errors, budget=budget, stratum=stratum,
            independent_trials=count, empty_count=empty_count, nonempty_count=len(widths),
            empty_rate=empty_count/count, ci_covered_count=covered, ci_coverage=covered/count,
            coverage_wilson_low=lo, coverage_wilson_high=hi,
            conditional_coverage_nonempty=covered/len(widths) if widths else None,
            ci_width_median_nonempty=statistics.median(widths) if widths else None))
    usage = []
    for ident, status, directory in tasks:
        if not directory:
            continue
        path = Path(directory)/'outputs/execution.json'
        if path.is_file():
            execution = json.loads(remember(path).read_text())
            counts = execution.get('usage') or {}
            total, cached = counts.get('input_tokens'), counts.get('cached_input_tokens')
            usage.append({'task': ident, 'artifact_status': status, 'returncode': execution.get('returncode'),
                'requested_model': execution.get('requested_model'),
                'requested_effort': execution.get('requested_reasoning_effort'),
                'elapsed_seconds': execution['finished']-execution['started'],
                'reported_usage': counts,
                'input_minus_cached': total-cached if total is not None and cached is not None else None})
    require(all(sha(Path(path)) == digest for path, digest in files.items()), 'source changed during audit')
    output.mkdir(parents=True)
    with (output/'summary_by_effect.csv').open('w') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(summaries[0]))
        writer.writeheader(); writer.writerows(summaries)
    strata = Counter((c['p'], c['stratum']) for c in cases.values())
    result = {'scope': 'raw-row arithmetic, directed-path effects, provenance and regrouping; no new SCM samples or full estimator replay',
        'scenario_rows': rows_count, 'independent_scms': len(cases),
        'task_statuses': {i: s for i, s, _ in tasks},
        'effect_strata': [{'p': p, 'stratum': s, 'count': count} for (p, s), count in sorted(strata.items())],
        'usage': usage, 'inputs_sha256': files, 'inputs_unchanged': True,
        'uncertainty_note': 'Wilson bounds describe marginal Monte Carlo uncertainty, not a simultaneous grid or a causal-effect CI',
        'scientific_status': 'requires interpretation under oracle-MEC, linear Gaussian and independent-prior assumptions'}
    (output/'audit.json').write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
    selected = [s for s in summaries if s['p'] == 5 and s['n'] == 655 and s['stratum'] == 'all'
                and (s['error_count'], s['budget']) in ((0, '0'), (1, '0'), (1, '1'), (3, '0'), (3, '3'), (0, 'none'))]
    lines = ['# Повторная арифметическая проверка пилота', '',
        f'Проверено {rows_count} связанных строк из {len(cases)} независимых SCM.',
        'Новые системы и выборки не генерировались; исходные файлы сохранены.', '',
        '| Ошибок | Допуск | Всего | Пусто | Непусто | Покрытие CI | Медиана ширины по непустым |',
        '| ---: | --- | ---: | ---: | ---: | ---: | ---: |']
    for s in selected:
        lines.append(f"| {s['error_count']} | {s['budget']} | {s['independent_trials']} | {s['empty_count']} | {s['nonempty_count']} | {100*s['ci_coverage']:.1f}% | {s['ci_width_median_nonempty']:.6f} |")
    lines += ['', 'Срез: p=5, n=655. Класс графов задан оракулом. Допуск b≥e сохраняет истинный граф по определению.',
        'Основное покрытие включает пустые неуспехи. Ширина — медиана только среди непустых.',
        'Все три разреза эффектов и числители сохранены в summary_by_effect.csv.',
        'Счётчики токенов — сообщённые CLI значения; они не переводятся в квоту или стоимость Pro.']
    (output/'summary.md').write_text('\n'.join(lines)+'\n')
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    result = audit(a.run, a.output)
    print(json.dumps({k: result[k] for k in ('scenario_rows', 'independent_scms', 'inputs_unchanged')}))
