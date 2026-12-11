import copy
import hashlib
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import validate as v


def put(root, name, value):
    (root/name).write_text(json.dumps(value))


def literature(root):
    text = 'The theorem assumes an oracle candidate class.'
    (root/'source.txt').write_text(text)
    sources = [dict(source_id='S1', title='Synthetic fixture', url='https://example.org/fixture',
        version='fixture-v1', access_level='full_text_available', read_scope='selected_sections',
        sections_read=['Theorem 1'], limitations=['Synthetic test source'])]
    evidence = [dict(claim_id='C1', source_id='S1', claim='The guarantee is conditional on an oracle class.',
        assessment='supports', locator='Theorem 1', source_file='source.txt',
        source_sha256=hashlib.sha256(text.encode()).hexdigest(), excerpt=text)]
    put(root, 'sources.json', sources); put(root, 'evidence.json', evidence)
    put(root, 'search_log.json', [dict(query='fixture', tool='test fixture', outcome='synthetic text')])
    return sources, evidence


def test_source_bound_excerpt_is_accepted_without_certifying_semantics(tmp_path):
    literature(tmp_path)
    assert v.literature(tmp_path)['selected_sections'] == 1


@pytest.mark.parametrize('defect', ['hash', 'excerpt', 'invented_source', 'missing_file', 'scope', 'duplicate'])
def test_literature_rejects_unverifiable_evidence(tmp_path, defect):
    sources, evidence = literature(tmp_path)
    if defect == 'hash': evidence[0]['source_sha256'] = '0'*64
    if defect == 'excerpt': evidence[0]['excerpt'] = 'A guarantee without assumptions.'
    if defect == 'invented_source': evidence[0]['source_id'] = 'S2'
    if defect == 'missing_file': evidence[0]['source_file'] = None
    if defect == 'scope': sources[0]['access_level'] = 'abstract_only'
    if defect == 'duplicate': sources.append(copy.deepcopy(sources[0]))
    put(tmp_path, 'sources.json', sources); put(tmp_path, 'evidence.json', evidence)
    with pytest.raises(ValueError): v.literature(tmp_path)


def test_unavailable_source_cannot_be_promoted_to_full_reading(tmp_path):
    sources, evidence = literature(tmp_path)
    sources[0].update(access_level='unavailable', read_scope='not_read', sections_read=[])
    evidence[0].update(assessment='unresolved', source_file=None, source_sha256=None, excerpt='')
    put(tmp_path, 'sources.json', sources); put(tmp_path, 'evidence.json', evidence)
    result = v.literature(tmp_path)
    assert result['selected_sections'] == 0 and result['source_bound_rows'] == 0
    sources[0]['read_scope'] = 'full_work'; put(tmp_path, 'sources.json', sources)
    with pytest.raises(ValueError): v.literature(tmp_path)


def test_evidence_path_cannot_escape_or_follow_symlink(tmp_path):
    root = tmp_path/'output'; root.mkdir()
    secret = tmp_path/'outside.txt'; secret.write_text('outside')
    with pytest.raises(ValueError): v.local_file(root, '../outside.txt')
    (root/'alias.txt').symlink_to(secret)
    with pytest.raises(ValueError): v.local_file(root, 'alias.txt')


def test_proof_claim_requires_assumptions_and_proof_artifact(tmp_path):
    c = dict(claim_id='M1', statement='Nested candidate sets give nested effect hulls.',
        estimand='fixed Q', assumptions=['Fixed effect functional'], status='proved_in_task',
        proof_file='proofs.md', proof_locator='M1', citations=[], novelty='not_established', review_level='model_checked')
    put(tmp_path, 'claims.json', [c])
    with pytest.raises(ValueError): v.theory(tmp_path)
    (tmp_path/'proofs.md').write_text('M1: image inclusion implies hull inclusion.')
    assert v.theory(tmp_path)['claims'] == 1
    c['novelty'] = 'certified_new'; put(tmp_path, 'claims.json', [c])
    with pytest.raises(ValueError): v.theory(tmp_path)


def protocol():
    return dict(question='Measure interactions', estimand='ATE', graph_semantics='DAG',
        candidate_source='oracle', knowledge_semantics='directed-edge predicates', error_model='paired flips',
        budget_selection='fixed before data', selection_assumptions='oracle candidate class',
        replicate_unit='SCM', pairing_keys=['seed'], development_seeds=[1], evaluation_seeds=[2],
        policies=['random', 'effect_sensitivity'], metrics=['coverage'],
        empty_set_policy='count_failure_width_undefined', zero_effect_strata=['nonzero','structural_zero','other_zero'],
        query_policy_comparison=True, interaction_test=True, error_subsets=[[],[0],[1],[0,1]],
        max_runtime_seconds=60, max_compute_processes=1, limitations=['toy model'])


@pytest.mark.parametrize('defect', ['missing_subset', 'seed_overlap', 'no_random', 'empty_zero', 'nonfinite'])
def test_experiment_design_detects_invalid_comparisons(tmp_path, defect):
    p = protocol()
    if defect == 'missing_subset': p['error_subsets'] = [[],[0],[0,1]]
    if defect == 'seed_overlap': p['evaluation_seeds'] = [1]
    if defect == 'no_random': p['policies'] = ['effect_sensitivity']
    if defect == 'empty_zero': p['empty_set_policy'] = 'zero_effect'
    if defect == 'nonfinite': p['max_runtime_seconds'] = float('nan')
    put(tmp_path, 'experiment_plan.json', p)
    with pytest.raises(ValueError): v.experiment_plan(tmp_path)


def test_fully_paired_protocol_and_partial_outcome_are_preserved(tmp_path):
    put(tmp_path, 'experiment_plan.json', protocol())
    (tmp_path/'review.md').write_text('A diagnostic plan with known limitations.')
    put(tmp_path, 'final.json', dict(status='partial', summary='Design ready, baseline code pending.',
        artifacts=v.ARTIFACTS['experiment_plan'], limitations=['No model run']))
    receipt = v.validate(tmp_path, 'experiment_plan')
    assert receipt['artifact_status'] == 'validated'
    assert receipt['scientific_status'] == 'unreviewed'
