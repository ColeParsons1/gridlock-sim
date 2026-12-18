import json
import os
import re
import tempfile
import unittest

from gridlock.metrics import link_heat, percentile, summarize
from gridlock.network import Network
from gridlock.sim import DemandMatrix, Simulation
from gridlock.viewer import render_html, write_viewer


class TestMetricsAndViewer(unittest.TestCase):
    def test_percentile(self):
        self.assertEqual(percentile([], 50), 0.0)
        self.assertEqual(percentile([1, 2, 3, 4, 5], 50), 3)
        self.assertAlmostEqual(percentile([0, 10], 95), 9.5)

    def test_summary_and_viewer(self):
        net = Network(3, 3)
        sim = Simulation(net, DemandMatrix(), seed=2, duration=300.0)
        sim.run()
        summ = summarize(sim)
        self.assertEqual(summ["completed"], len(sim.trips))
        self.assertGreater(summ["throughput_vph"], 0)
        heat = link_heat(sim)
        self.assertEqual(len(heat), len(net.links))
        self.assertTrue(all(0.0 <= h["heat"] <= 1.0 for h in heat))
        html = render_html(sim)
        m = re.search(r"const DATA = (\{.*?\});\n", html, re.S)
        self.assertIsNotNone(m)
        data = json.loads(m.group(1))
        self.assertEqual(len(data["frames"]), len(sim.frames))
        self.assertEqual(len(data["links"]), len(net.links))
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "v.html")
            size = write_viewer(sim, path)
            self.assertEqual(size, os.path.getsize(path))
            self.assertLess(size, 5 * 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
