from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from review_pilot import path_effect, wilson


def test_path_effect_matches_explicit_intervention_with_two_paths():
    # T -> M -> Y contributes 2*3; T -> Y contributes -1.
    c = {'B': [[0,0,0],[2,0,0],[-1,3,0]], 'treatment':0, 'outcome':2}
    y = lambda t, e1, e2: -t + 3*(2*t+e1)+e2
    assert path_effect(c) == y(4,7,9)-y(3,7,9) == 5
    c['treatment'],c['outcome'] = 2,0
    assert path_effect(c) == 0


def test_zero_success_wilson_still_has_nonzero_upper_bound():
    low, high = wilson(0,100)
    assert abs(low) < 1e-12 and 0.03 < high < 0.04
    assert wilson(0,0) == (None,None)
