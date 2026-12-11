#!/usr/bin/env python3
"""Artifact and provenance checks, not scientific truth or semantic entailment."""
import argparse
import hashlib
import itertools
import json
from pathlib import Path

MODES = ('literature', 'theory', 'experiment_plan')
ARTIFACTS = {
    'literature': ['review.md', 'sources.json', 'evidence.json', 'search_log.json', 'references.bib'],
    'theory': ['review.md', 'claims.json'],
    'experiment_plan': ['review.md', 'experiment_plan.json'],
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def local_file(root, name):
    require(isinstance(name, str) and name, 'missing local artifact path')
    p = Path(name)
    require(not p.is_absolute() and '..' not in p.parts, 'artifact must be relative to outputs')
    root = Path(root).resolve()
    candidate = root / p
    require(root in candidate.resolve().parents, 'artifact escapes outputs')
    require(not any((root / Path(*p.parts[:i])).is_symlink() for i in range(1, len(p.parts)+1)),
            'symlink artifacts are not accepted')
    require(candidate.is_file() and candidate.stat().st_size > 0, 'missing or empty artifact: '+name)
    return candidate


def read_json(path):
    def reject_constant(value):
        raise ValueError('nonfinite JSON value: '+value)
    return json.loads(Path(path).read_text(encoding='utf-8'), parse_constant=reject_constant)


def records(value, key):
    require(isinstance(value, list) and value, 'nonempty record list required')
    require(all(isinstance(x, dict) for x in value), 'records must be objects')
    ids = [x.get(key) for x in value]
    require(all(isinstance(x, str) and x for x in ids) and len(ids) == len(set(ids)),
            'missing or duplicate '+key)


def nonempty_fields(row, fields):
    for k in fields:
        require(isinstance(row.get(k), str) and bool(row[k].strip()), 'missing text field: '+k)


def list_field(row, key):
    value = row.get(key)
    require(isinstance(value, list), 'list required: '+key)
    return value


def literature(root):
    sources = read_json(local_file(root, 'sources.json'))
    records(sources, 'source_id')
    by_id = {x['source_id']: x for x in sources}
    for s in sources:
        nonempty_fields(s, ['title', 'url', 'version'])
        require(s['url'].startswith('https://'), 'HTTPS source URL required')
        access, scope = s.get('access_level'), s.get('read_scope')
        allowed = {
            'full_text_available': {'full_work', 'selected_sections', 'abstract_only', 'metadata_only', 'not_read'},
            'abstract_only': {'abstract_only', 'metadata_only', 'not_read'},
            'metadata_only': {'metadata_only', 'not_read'},
            'unavailable': {'not_read'},
        }
        require(access in allowed and scope in allowed[access], 'incompatible access and read scope')
        sections = list_field(s, 'sections_read')
        list_field(s, 'limitations')
        if scope in ('full_work', 'selected_sections'):
            require(sections and all(isinstance(x, str) and x.strip() for x in sections),
                    'full-text reading requires explicit sections')
    evidence = read_json(local_file(root, 'evidence.json'))
    require(isinstance(evidence, list), 'evidence must be a list')
    seen, bound_sources, words, bound_count = set(), set(), {}, 0
    for e in evidence:
        nonempty_fields(e, ['claim_id', 'source_id', 'claim', 'locator'])
        sid = e['source_id']
        require(sid in by_id, 'unknown evidence source')
        key = (e['claim_id'], sid, e['locator'])
        require(key not in seen, 'duplicate evidence row'); seen.add(key)
        require(e.get('assessment') in ('supports', 'partly_supports', 'contradicts', 'unresolved'),
                'unknown evidence assessment')
        excerpt = e.get('excerpt')
        require(isinstance(excerpt, str), 'excerpt must be text')
        if e.get('source_file') is None:
            require(e.get('source_sha256') is None and not excerpt and e['assessment'] == 'unresolved',
                    'missing source cannot support a claim')
            continue
        require(by_id[sid]['access_level'] != 'unavailable' and by_id[sid]['read_scope'] != 'not_read',
                'source-bound evidence requires an available, read source')
        source = local_file(root, e['source_file'])
        require(hashlib.sha256(source.read_bytes()).hexdigest() == e.get('source_sha256'),
                'source hash mismatch')
        require(excerpt.strip() and excerpt in source.read_text(encoding='utf-8'),
                'excerpt does not match the saved source text')
        words[sid] = words.get(sid, 0) + len(excerpt.split())
        require(words[sid] <= 25, 'excerpt allowance exceeded for source '+sid)
        bound_sources.add(sid)
        bound_count += 1
    for s in sources:
        if s['read_scope'] in ('full_work', 'selected_sections'):
            require(s['source_id'] in bound_sources, 'declared full-text reading lacks source evidence')
    searches = read_json(local_file(root, 'search_log.json'))
    require(isinstance(searches, list) and searches, 'search log required')
    for search in searches:
        nonempty_fields(search, ['query', 'tool', 'outcome'])
    return {'sources': len(sources), 'evidence_rows': len(seen), 'source_bound_rows': bound_count,
            'full_work': sum(s['read_scope'] == 'full_work' for s in sources),
            'selected_sections': sum(s['read_scope'] == 'selected_sections' for s in sources)}


def theory(root):
    claims = read_json(local_file(root, 'claims.json'))
    records(claims, 'claim_id')
    for c in claims:
        nonempty_fields(c, ['statement', 'estimand'])
        assumptions = list_field(c, 'assumptions')
        citations = list_field(c, 'citations')
        status = c.get('status')
        require(status in ('known_result', 'proved_in_task', 'counterexample_found', 'conjecture', 'unresolved'),
                'unknown mathematical claim status')
        require(c.get('novelty') in ('known', 'not_established', 'candidate'),
                'novelty cannot be automatically certified')
        require(c.get('review_level') in ('model_checked', 'not_checked', 'formally_checked'),
                'unknown review level')
        if status in ('proved_in_task', 'counterexample_found'):
            require(assumptions and all(isinstance(a, str) and a.strip() for a in assumptions),
                    'proof/counterexample assumptions required')
            local_file(root, c.get('proof_file'))
            nonempty_fields(c, ['proof_locator'])
        if status == 'known_result':
            require(citations and all(isinstance(u, str) and u.startswith('https://') for u in citations),
                    'known result requires attribution')
        if c['review_level'] == 'formally_checked':
            receipt = read_json(local_file(root, c.get('formal_receipt_file')))
            nonempty_fields(receipt, ['checker', 'version', 'command'])
            require(receipt.get('returncode') == 0 and receipt.get('checked_claim_id') == c['claim_id'],
                    'formal receipt must name the checked claim and successful command')
    return {'claims': len(claims)}


def experiment_plan(root):
    p = read_json(local_file(root, 'experiment_plan.json'))
    nonempty_fields(p, ['question', 'estimand', 'knowledge_semantics', 'error_model',
                       'budget_selection', 'selection_assumptions', 'replicate_unit'])
    require(p.get('graph_semantics') in ('DAG', 'MAG', 'PAG', 'ADMG', 'cyclic_SCM'), 'unknown graph semantics')
    require(p.get('candidate_source') in ('oracle', 'fixed', 'learned_same_data', 'learned_separate_data'),
            'candidate selection provenance required')
    require(p.get('empty_set_policy') == 'count_failure_width_undefined', 'empty sets must count as failures')
    require({'nonzero', 'structural_zero', 'other_zero'} <= set(list_field(p, 'zero_effect_strata')),
            'zero-effect strata missing')
    require(list_field(p, 'pairing_keys'), 'paired comparison keys required')
    policies = list_field(p, 'policies')
    require(list_field(p, 'metrics'), 'metrics required')
    list_field(p, 'limitations')
    for key in ('query_policy_comparison', 'interaction_test'):
        require(type(p.get(key)) is bool, 'boolean required: '+key)
    if p['query_policy_comparison']:
        require('random' in policies, 'query comparison needs a random baseline')
    seeds = []
    for key in ('development_seeds', 'evaluation_seeds'):
        s = list_field(p, key)
        require(s and all(type(x) is int and x >= 0 for x in s) and len(s) == len(set(s)),
                'unique nonnegative seeds required')
        seeds.append(set(s))
    require(not seeds[0] & seeds[1], 'development/evaluation seed overlap')
    raw_subsets = list_field(p, 'error_subsets')
    require(all(isinstance(s, list) and all(type(x) is int and x >= 0 for x in s)
                and len(s) == len(set(s)) for s in raw_subsets), 'invalid error subsets')
    subsets = {frozenset(s) for s in raw_subsets}
    if p['interaction_test']:
        require(any(len(s) >= 2 for s in subsets), 'interaction needs a joint error set')
        for s in subsets:
            for size in range(len(s)+1):
                require(all(frozenset(t) in subsets for t in itertools.combinations(s, size)),
                        'interaction experiment lacks a paired subset')
    for key in ('max_runtime_seconds', 'max_compute_processes'):
        value = p.get(key)
        require(type(value) is int and 0 < value, 'positive integer required: '+key)
    return {'candidate_source': p['candidate_source'], 'interaction_test': p['interaction_test']}


def validate(root, mode):
    require(mode in MODES, 'unknown mode')
    result = read_json(local_file(root, 'final.json'))
    require(result.get('status') in ('completed', 'partial'), 'task blocked or not complete')
    nonempty_fields(result, ['summary'])
    list_field(result, 'limitations')
    names = list_field(result, 'artifacts')
    require(set(ARTIFACTS[mode]) <= set(names), 'required artifacts not declared')
    for name in names:
        local_file(root, name)
    for name in ARTIFACTS[mode]:
        local_file(root, name)
    details = globals()[mode](Path(root))
    return {'artifact_status': 'validated', 'scientific_status': 'unreviewed',
            'scope': 'structure, provenance and declared design checks; no semantic certification',
            'mode': mode, 'details': details}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--mode', choices=MODES, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(validate(args.output, args.mode), ensure_ascii=False))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.exit(1, str(exc)+'\n')
