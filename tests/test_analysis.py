import io
import unittest
from contextlib import redirect_stdout

from gridlock import cli
from gridlock.analysis import (format_diagram, fundamental_diagram, peak,
                               saturation_flow, shockwave_speeds)


class TestFundamentalDiagram(unittest.TestCase):
    """Freeze the rise-and-fall shape of the flow-density relationship."""

    @classmethod
    def setUpClass(cls):
        cls.rows = fundamental_diagram([200, 1000, 1400, 2400], cols=4, rows=4,
                                       minutes=10.0, seed=1)

    def test_density_grows_with_demand(self):
        dens = [r["density"] for r in self.rows]
        self.assertEqual(dens, sorted(dens))
        self.assertLess(dens[0], 5.0)       # free flow: nearly empty streets
        self.assertGreater(dens[-1], 40.0)  # congested

    def test_flow_rises_peaks_and_falls(self):
        flows = [r["flow"] for r in self.rows]
        top = peak(self.rows)
        self.assertNotIn(top, (self.rows[0], self.rows[-1]))  # interior peak
        self.assertLess(flows[0], flows[1])
        self.assertLess(flows[-1], 0.95 * top["flow"])  # congestion collapse
        # free-flow branch: almost every arrival completes its trip
        self.assertGreater(flows[0], 0.9 * 4 * 200)
        self.assertEqual(self.rows[0]["queued_end"], 0)
        self.assertGreater(self.rows[-1]["queued_end"], 100)

    def test_table_marks_the_peak(self):
        text = format_diagram(self.rows)
        self.assertEqual(text.count("<- peak"), 1)
        self.assertEqual(len(text.splitlines()), 2 + len(self.rows))

    def test_cli_sweep(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["--grid", "3x3", "--minutes", "2",
                             "--sweep", "200,800"])
        self.assertEqual(code, 0)
        self.assertIn("fundamental diagram", out.getvalue())
        self.assertIn("<- peak", out.getvalue())


class TestShockwaves(unittest.TestCase):
    def test_stop_wave_matches_lwr_theory(self):
        for headway in (3.0, 4.0, 6.0):
            r = shockwave_speeds(headway=headway)
            self.assertGreaterEqual(r["queue_cars"], 10)
            self.assertAlmostEqual(r["stop_wave_kmh"] / r["lwr_stop_wave_kmh"],
                                   1.0, delta=0.1, msg=(headway, r))

    def test_start_wave_in_empirical_band(self):
        r = shockwave_speeds(headway=2.5)
        self.assertTrue(10.0 <= r["start_wave_kmh"] <= 20.0, r)
        self.assertTrue(10.0 <= r["stop_wave_kmh"] <= 14.0, r)

    def test_denser_arrivals_make_faster_stop_waves(self):
        speeds = [shockwave_speeds(headway=h)["stop_wave_kmh"]
                  for h in (6.0, 4.0, 3.0)]
        self.assertEqual(speeds, sorted(speeds))

    def test_cli_waves(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["--waves"])
        self.assertEqual(code, 0)
        self.assertIn("LWR theory", out.getvalue())
        self.assertEqual(len(out.getvalue().strip().splitlines()), 10)
        self.assertIn("saturation flow:", out.getvalue())


class TestSaturationFlow(unittest.TestCase):
    def test_discharge_rate_is_measured(self):
        flow, headway, lost = saturation_flow(cars=40)
        self.assertAlmostEqual(flow, 3600.0 / headway)
        self.assertTrue(800.0 < flow < 2400.0, flow)
        self.assertTrue(0.0 <= lost < 10.0, lost)

    def test_brisker_drivers_discharge_faster(self):
        from gridlock.vehicles import IDMParams
        slow = saturation_flow(IDMParams(a_max=0.7), cars=40)[0]
        quick = saturation_flow(IDMParams(a_max=2.0), cars=40)[0]
        self.assertGreater(quick, slow)

    def test_discharge_is_not_throttled_at_the_intersection(self):
        # cars used to brake for a receiving link whose rear car was under
        # 7 m in, capping discharge near 1030 veh/h and tying it to the tick
        coarse = saturation_flow(cars=40, dt=0.5)[0]
        fine = saturation_flow(cars=40, dt=0.1)[0]
        self.assertGreater(coarse, 1350.0)
        self.assertAlmostEqual(coarse / fine, 1.0, delta=0.03)

    def test_rejects_queue_longer_than_block(self):
        self.assertRaises(ValueError, saturation_flow, cars=80)


if __name__ == "__main__":
    unittest.main()
