import unittest

from gridlock.network import (EW_GREEN, EW_YELLOW, NS_GREEN, NS_YELLOW,
                              MaxPressureSignal, Network)
from gridlock.sim import DemandMatrix, Simulation


class TestMaxPressureSignal(unittest.TestCase):
    def test_holds_min_green_then_follows_pressure(self):
        s = MaxPressureSignal(min_green=10, max_green=60, yellow=4)
        t = 0.0
        while t < 10.0:
            s.update(t, 0, 50)          # E/W pressure, but min green holds
            self.assertEqual(s.phase(t), NS_GREEN)
            t += 0.5
        s.update(t, 0, 50)
        self.assertEqual(s.phase(t), NS_YELLOW)
        self.assertFalse(s.allows(t, "ns"))
        self.assertFalse(s.allows(t, "ew"))
        t += 4.0
        s.update(t, 0, 50)
        self.assertEqual(s.phase(t), EW_GREEN)
        self.assertTrue(s.allows(t, "ew"))
        self.assertEqual(s.switches, 1)

    def test_keeps_green_while_own_pressure_is_higher(self):
        s = MaxPressureSignal(min_green=5, max_green=60, yellow=3)
        for k in range(100):
            s.update(k * 0.5, 9, 2)
        self.assertEqual(s.phase(50.0), NS_GREEN)

    def test_max_green_forces_a_switch(self):
        s = MaxPressureSignal(min_green=5, max_green=30, yellow=3)
        for k in range(61):
            s.update(k * 0.5, 9, 0)
        self.assertEqual(s.phase(30.0), NS_YELLOW)

    def test_rejects_bad_timing(self):
        self.assertRaises(ValueError, MaxPressureSignal, 30, 20)
        self.assertRaises(ValueError, MaxPressureSignal, 10, 20, 0)
        self.assertRaises(ValueError, Network, 3, 3, control="psychic")


class TestActuatedSimulation(unittest.TestCase):
    def test_runs_safely_and_switches(self):
        net = Network(4, 4, control="maxpressure")
        sim = Simulation(net, DemandMatrix({"N": 1200.0, "S": 1200.0,
                                            "E": 300.0, "W": 300.0}),
                         seed=3, duration=600.0, track_min_gap=True)
        sim.run()
        led = sim.ledger()
        self.assertEqual(led["arrived"], led["spawned"] + led["queued"])
        self.assertEqual(led["spawned"], led["active"] + led["completed"])
        self.assertGreater(led["completed"], 200)
        self.assertGreater(sim.min_bumper_gap, 0.0)
        switched = [n.signal.switches for n in net.nodes]
        self.assertGreater(sum(switched), 0)
        # phases recorded for the viewer use the same one-letter codes
        self.assertTrue(set("".join(f[3] for f in sim.frames)) <= set("GYgy"))


if __name__ == "__main__":
    unittest.main()
