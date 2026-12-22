import numpy as np

from sluice.stats import bootstrap_ci, compare, mcnemar_exact


def test_bootstrap_interval_brackets_the_mean_and_narrows_with_n():
    rng = np.random.default_rng(0)
    small, large = rng.random(100) < 0.7, rng.random(4000) < 0.7
    m, lo, hi = bootstrap_ci(small)
    assert lo < m < hi and 0.45 < lo and hi < 0.85
    m2, lo2, hi2 = bootstrap_ci(large)
    assert hi2 - lo2 < (hi - lo) / 3


def test_mcnemar_exact_known_values():
    a = [1] * 10 + [0] * 0 + [1] * 5
    b = [0] * 10 + [1] * 0 + [1] * 5
    n10, n01, p = mcnemar_exact(a, b)
    assert (n10, n01) == (10, 0) and abs(p - 2 / 2 ** 10) < 1e-12
    assert mcnemar_exact([1, 0, 1], [1, 0, 1])[2] == 1.0
    assert mcnemar_exact([1, 0], [0, 1])[2] == 1.0


def test_compare_reports_a_paired_difference():
    rng = np.random.default_rng(1)
    b = rng.random(900) < 0.6
    a = b | (rng.random(900) < 0.3)
    c = compare(a, b)
    assert c["diff"] > 0 and c["diff_lo"] > 0 and c["only_b_right"] == 0 and c["p"] < 1e-6
