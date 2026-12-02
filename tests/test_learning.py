"""Physics, chronology and leakage regressions for the optional PyTorch pipeline."""

import math
import unittest

import numpy as np

try:
    import torch
except ImportError:
    torch = None

if torch is not None:
    from imu_thesis.learning_data import BINS, HISTORY_S, SECOND, Record, binned_imu, contiguous_starts, window_indices
    from imu_thesis.correction_model import CorrectionModel
    from imu_thesis.learning_evaluation import evaluate
    from imu_thesis.strapdown import advance, conjugate, cumulative_rotation, heading, qexp, qmul, rotate, rotation_residual


@unittest.skipUnless(torch is not None, "PyTorch için requirements-learning.txt gerekli.")
class LearningTests(unittest.TestCase):
    def setUp(self):
        self.q = torch.tensor([[1., 0., 0., 0.]], dtype=torch.float64)
        self.zero = torch.zeros(1, 3, dtype=torch.float64)
        self.g = torch.tensor([9.79], dtype=torch.float64)
        self.imu = torch.zeros(1, BINS, 6, dtype=torch.float64)
        self.imu[..., 5] = self.g.item()

    def test_tilted_stationary_with_earth_and_sensor_offsets(self):
        q = qexp(torch.tensor([[0.4, -0.2, 0.7]], dtype=torch.float64))
        earth = torch.tensor([[0., 6.7e-5, 2.8e-5]], dtype=torch.float64)
        bg = torch.tensor([[.002, .001, -.003]], dtype=torch.float64)
        ba = torch.tensor([[.03, -.07, .01]], dtype=torch.float64)
        self.imu[..., :3] = rotate(conjugate(q), earth)[:, None] + bg[:, None]
        self.imu[..., 3:] = rotate(conjugate(q), self.imu[:, 0, 3:])[:, None] + ba[:, None]
        q1, v1 = advance(q, self.zero, self.imu, bg, ba, earth, self.g)
        torch.testing.assert_close(q1, q)
        torch.testing.assert_close(v1, self.zero, atol=1e-9, rtol=0)

    def test_turn_and_accelerate(self):
        self.imu[..., 2] = -math.pi/2
        self.imu[..., 4] = 1.
        q, v = advance(self.q, self.zero, self.imu, self.zero, self.zero, self.zero, self.g)
        self.assertAlmostEqual(heading(q).item(), math.pi/2, places=7)
        np.testing.assert_allclose(v[0].numpy(), [2/math.pi, 2/math.pi, 0.], atol=8e-5)

    def test_noncommuting_prefix_and_antipodal_rotation(self):
        turns = torch.randn(2, 23, 3, generator=torch.Generator().manual_seed(12)) * .04
        inc = qexp(turns)
        ref = self.q.float().expand(2, 4)
        prefix = cumulative_rotation(inc)
        for i in range(inc.shape[1]):
            ref = qmul(ref, inc[:, i])
            torch.testing.assert_close(prefix[:, i], ref)
        torch.testing.assert_close(rotation_residual(-ref, ref), torch.zeros_like(ref[:, 1:]), atol=1e-6, rtol=0)

    def test_past_history_unchanged_at_and_after_prediction_time(self):
        times = np.arange(0, 4*SECOND+1, 5_000_000, dtype=np.int64)
        vals = np.ones((len(times), 6))
        a, before = binned_imu(times, vals, np.array([2*SECOND]))
        vals[times >= 2*SECOND] = 9
        b, after = binned_imu(times, vals, np.array([2*SECOND]))
        torch.testing.assert_close(a, b)
        torch.testing.assert_close(after - before, torch.ones_like(after)*8)

    def test_bad_clocks_and_gaps_never_bridged(self):
        times = np.arange(0, 15*SECOND+1, 5_000_000, dtype=np.int64)
        epochs = np.arange(0, 16)*SECOND
        times = times[(times < 6*SECOND) | (times >= 7*SECOND)]
        idx, rejected = window_indices(times, epochs)
        self.assertGreater(rejected["imu_gap"], 0)
        self.assertFalse(any(5 <= i < 9 for i in idx))
        starts = epochs[idx]
        for start in contiguous_starts(starts, 3):
            self.assertEqual(starts[start+2] - starts[start], 2*SECOND)
        with self.assertRaises(ValueError):
            window_indices(times[::-1], epochs)

    def test_no_reference_reset_inside_rollout(self):
        n = 10
        v = torch.zeros(n, 3)
        q = self.q.float().expand(n, 4).clone()
        imu = self.imu.float().expand(n, BINS, 6).clone()
        imu[..., 3] = .5
        history = torch.zeros(n, HISTORY_S*BINS, 6)
        record = Record("synthetic", np.arange(n)*SECOND, history, imu, q.clone(), q.clone(),
                        v.clone(), v.clone(), v.clone(), self.g.float().expand(n), {})
        model = CorrectionModel("cnn").eval()
        _, original = evaluate(record, {"cnn": model}, v.new_zeros(6), horizons=(n,))
        record.q0[1:] = torch.tensor([0., 0., 0., 1.])
        record.v0[1:] = 850.
        record.v1[:-1] = -420.
        _, changed = evaluate(record, {"cnn": model}, v.new_zeros(6), horizons=(n,))
        np.testing.assert_allclose(original.velocity_m_s_median, 5, atol=1e-5)
        np.testing.assert_allclose(original.velocity_m_s_median, changed.velocity_m_s_median)


if __name__ == "__main__":
    unittest.main()
