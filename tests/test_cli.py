import io
import unittest
from contextlib import redirect_stderr, redirect_stdout

from gridlock import cli
from gridlock.network import Network
from gridlock.sim import Simulation


class TestCliValidation(unittest.TestCase):
    def assert_usage_error(self, argv, fragment):
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(SystemExit) as cm:
            cli.main(argv + ["--out", ""])
        self.assertEqual(cm.exception.code, 2, argv)
        self.assertIn(fragment, err.getvalue())

    def test_rejects_unrunnable_values(self):
        self.assert_usage_error(["--minutes", "0"], "--minutes must be positive")
        self.assert_usage_error(["--minutes", "-3"], "--minutes must be positive")
        self.assert_usage_error(["--demand", "-5"], "--demand must be")
        self.assert_usage_error(["--block", "5"], "--block must be at least")
        self.assert_usage_error(["--green", "0"], "--green and --yellow")
        self.assert_usage_error(["--yellow", "-1"], "--green and --yellow")
        self.assert_usage_error(["--dt", "0"], "--dt must be between")
        self.assert_usage_error(["--dt", "2"], "--dt must be between")
        self.assert_usage_error(["--record", "0"], "--record must be at least")
        self.assert_usage_error(["--grid", "1x5"], "at least 2x2")
        self.assert_usage_error(["--grid", "five"], "grid must look like 5x5")
        self.assert_usage_error(["--sweep", "200,abc"], "comma-separated")
        self.assert_usage_error(["--sides", "N=100,X=5"], "SIDE=VEH_PER_HOUR")
        self.assert_usage_error(["--sides", "N=-1"], "must be >= 0")
        self.assert_usage_error(["--sides", "N=1,N=2"], "given twice")
        self.assert_usage_error(["--sides", "N=fast"], "not a number")
        self.assert_usage_error(["--green-ns", "0"], "--green-ns and --green-ew")
        self.assert_usage_error(["--min-green", "70"], "--min-green must be")
        self.assert_usage_error(["--headway", "0"], "--headway must be")
        self.assert_usage_error(["--accel", "9"], "--accel must be")
        self.assert_usage_error(["--speed", "500"], "--speed must be")
        self.assert_usage_error(["--sweep", "-1"], "demands >= 0")

    def test_short_run_prints_summary(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["--grid", "3x3", "--minutes", "2", "--out", ""])
        self.assertEqual(code, 0)
        self.assertIn("throughput", out.getvalue())

    def test_per_side_demand(self):
        self.assertEqual(cli.parse_sides("n=1500, S=900"), {"N": 1500.0, "S": 900.0})
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["--grid", "3x3", "--minutes", "3", "--sides",
                             "N=1500,S=1500", "--out", ""])
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("3000 veh/h demand", text)
        self.assertIn("demand by side   : N 1500, E 0, S 1500, W 0", text)

    def test_per_axis_green(self):
        args = cli.build_parser().parse_args(["--green", "25", "--green-ew", "40"])
        self.assertEqual(cli.greens(args), (25.0, 40.0))
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["--grid", "3x3", "--minutes", "2", "--green-ns",
                             "35", "--green-ew", "15", "--out", ""])
        self.assertEqual(code, 0)
        self.assertIn("signal plan      : N/S green 35 s, E/W green 15 s, "
                      "yellow 4 s, cycle 58 s", out.getvalue())

    def test_csv_option(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "l.csv")
            out = io.StringIO()
            with redirect_stdout(out):
                cli.main(["--grid", "3x3", "--minutes", "1", "--record", "10",
                          "--csv", path, "--out", ""])
            self.assertTrue(os.path.exists(path))
        self.assertIn("(168 rows: 7 frames x 24 links)", out.getvalue())

    def test_json_report(self):
        import json
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "run.json")
            with redirect_stdout(io.StringIO()):
                cli.main(["--grid", "3x3", "--minutes", "6", "--sides",
                          "N=900,E=300", "--json", path, "--out", ""])
            with open(path) as fh:
                report = json.load(fh)
        self.assertEqual(report["settings"]["grid"], [3, 3])
        self.assertEqual(report["settings"]["demand_vph"], {"N": 900.0, "E": 300.0})
        summ = report["summary"]
        self.assertEqual(summ["sim_seconds"], 360.0)
        self.assertEqual(len(report["windows"]), 2)
        self.assertEqual(sum(w["completed"] for w in report["windows"]),
                         summ["completed"])

    def test_driver_options(self):
        args = cli.build_parser().parse_args([])
        p = cli.driver(args)
        self.assertEqual((p.v0, p.T, p.a_max, p.b_comfort), (13.9, 1.5, 1.0, 1.5))
        args = cli.build_parser().parse_args(["--headway", "1.0", "--accel",
                                              "1.5", "--speed", "36"])
        p = cli.driver(args)
        self.assertEqual((p.T, p.a_max), (1.0, 1.5))
        self.assertAlmostEqual(p.v0, 10.0)
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["--waves", "--headway", "1.0", "--accel", "1.5"])
        self.assertIn("saturation flow: 1895 veh/h", out.getvalue())

    def test_library_rejects_bad_values(self):
        self.assertRaises(ValueError, Network, 3, 3, block=10.0)
        self.assertRaises(ValueError, Simulation, Network(3, 3), dt=0.0)
        self.assertRaises(ValueError, Simulation, Network(3, 3), duration=-1)


if __name__ == "__main__":
    unittest.main()
