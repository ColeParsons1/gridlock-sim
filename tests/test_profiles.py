import io
import random
import unittest
from contextlib import redirect_stdout

from gridlock import cli
from gridlock.metrics import windows
from gridlock.network import Network
from gridlock.sim import DemandMatrix, Simulation, profile_multiplier


def thirds(profile, seed=1):
    net = Network(5, 5)
    arr = DemandMatrix({s: 1200.0 for s in "NSEW"}, profile=profile) \
        .sample_arrivals(net, random.Random(seed), 1800.0)
    return [sum(1 for t, _ in arr if k * 600 <= t < (k + 1) * 600)
            for k in range(3)]


class TestDemandProfiles(unittest.TestCase):
    def test_multiplier_interpolates(self):
        self.assertEqual(profile_multiplier("peak", 0.0), 0.5)
        self.assertEqual(profile_multiplier("peak", 0.5), 1.5)
        self.assertAlmostEqual(profile_multiplier("peak", 0.25), 1.0)
        self.assertAlmostEqual(profile_multiplier("ramp", 1.0), 1.75)
        self.assertEqual(profile_multiplier("flat", 0.7), 1.0)

    def test_arrivals_follow_the_profile(self):
        early, mid, late = thirds("peak")
        self.assertGreater(mid, 1.3 * early)
        self.assertGreater(mid, 1.3 * late)
        a, b, c = thirds("ramp")
        self.assertLess(a, b)
        self.assertLess(b, c)
        # every profile averages 1x, so totals stay close to the flat run
        flat = sum(thirds("flat"))
        for name in ("peak", "ramp"):
            self.assertAlmostEqual(sum(thirds(name)) / flat, 1.0, delta=0.06)

    def test_unknown_profile_rejected(self):
        self.assertRaises(ValueError, DemandMatrix, profile="weekend")

    def test_windows_partition_the_run(self):
        sim = Simulation(Network(3, 3), DemandMatrix({s: 600.0 for s in "NSEW"},
                                                     profile="peak"),
                         seed=2, duration=600.0)
        sim.run()
        rows = windows(sim, window=120.0)
        self.assertEqual(len(rows), 5)
        self.assertEqual(sum(r["completed"] for r in rows), len(sim.trips))
        self.assertEqual(sum(r["arrived"] for r in rows), sim.ledger()["arrived"])
        self.assertEqual(rows[-1]["end"], 600.0)

    def test_cli_profile_prints_windows(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["--grid", "3x3", "--minutes", "10", "--profile",
                             "peak", "--out", ""])
        self.assertEqual(code, 0)
        self.assertIn("by 5-minute window (peak demand profile)", out.getvalue())


if __name__ == "__main__":
    unittest.main()
