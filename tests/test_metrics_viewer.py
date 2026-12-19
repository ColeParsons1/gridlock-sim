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

    def test_viewer_has_keyboard_and_back_controls(self):
        sim = Simulation(Network(3, 3), DemandMatrix(), seed=2, duration=60.0)
        sim.run()
        html = render_html(sim)
        self.assertIn('id="back"', html)
        for key in ("'ArrowLeft'", "'ArrowRight'", "'Home'", "'End'", "' '"):
            self.assertIn("e.key === " + key, html)

    def test_payload_carries_link_inspector_data(self):
        net = Network(3, 3)
        sim = Simulation(net, DemandMatrix(), seed=2, duration=120.0)
        sim.run()
        html = render_html(sim)
        data = json.loads(re.search(r"const DATA = (\{.*?\});\n", html, re.S).group(1))
        self.assertEqual(len(data["linkEnds"]), len(net.links))
        self.assertEqual(len(data["avgDensity"]), len(net.links))
        link = net.links[5]
        self.assertEqual(data["linkEnds"][5], [link.from_node.i, link.from_node.j,
                                               link.to_node.i, link.to_node.j])
        self.assertIn('id="inspect"', html)

    def test_format_summary_lines(self):
        from gridlock.metrics import format_summary
        net = Network(3, 3)
        sim = Simulation(net, DemandMatrix(), seed=2, duration=180.0)
        sim.run()
        summ = summarize(sim)
        text = format_summary(summ, net)
        self.assertIn("throughput       : %.1f veh/h" % summ["throughput_vph"], text)
        self.assertIn("stops per trip", text)
        self.assertEqual(text.count("\n  link "), 5)
        self.assertNotIn("GRIDLOCK", text)
        self.assertEqual(percentile([7.0], 95), 7.0)

    def test_link_csv_matches_frames(self):
        import csv
        from gridlock.metrics import write_link_csv
        net = Network(3, 3)
        sim = Simulation(net, DemandMatrix(), seed=4, duration=200.0,
                         record_interval=20.0)
        sim.run()
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "links.csv")
            n = write_link_csv(sim, path)
            with open(path, newline="") as fh:
                rows = list(csv.DictReader(fh))
        self.assertEqual(n, len(rows))
        self.assertEqual(n, len(sim.frames) * len(net.links))
        last_t = sim.frames[-1][0]
        last = [r for r in rows if float(r["t"]) == last_t]
        self.assertEqual(sum(int(r["vehicles"]) for r in last),
                         len(sim.frames[-1][1]) // 3)
        for r in rows:
            if int(r["vehicles"]) == 0:
                self.assertEqual(r["mean_speed_kmh"], "")
            else:
                self.assertTrue(0.0 <= float(r["mean_speed_kmh"]) <= 51.0)


if __name__ == "__main__":
    unittest.main()
