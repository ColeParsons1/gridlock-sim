import io
import unittest
from contextlib import redirect_stdout

from gridlock import cli
from gridlock.analysis import format_diagram, fundamental_diagram, peak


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


if __name__ == "__main__":
    unittest.main()
