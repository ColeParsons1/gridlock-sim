import unittest

from gridlock.vehicles import (IDMParams, Vehicle, idm_acceleration,
                               integrate_free_road)


class TestIDM(unittest.TestCase):
    def test_free_road_reaches_desired_speed(self):
        p = IDMParams()
        speeds = integrate_free_road(p, 0.0, 0.5, 240)  # 2 minutes
        self.assertGreater(speeds[-1], 0.97 * p.v0)
        self.assertLessEqual(max(speeds), p.v0 + 1e-9)
        # monotonic approach from standstill
        self.assertTrue(all(b >= a for a, b in zip(speeds, speeds[1:])))

    def test_close_leader_brakes(self):
        p = IDMParams()
        self.assertLess(idm_acceleration(p, 10.0, 3.0, 0.0), -p.b_comfort)
        self.assertGreater(idm_acceleration(p, 0.0, 100.0, 0.0), 0.0)

    def test_vehicle_slots_hold_acceleration(self):
        v = Vehicle(0, [1, 2], 1, 0.0, 0.0, 0.0)
        v._a = 0.5  # would raise AttributeError if missing from __slots__
        self.assertEqual(v._a, 0.5)
        self.assertEqual(v.next_link, 2)
        self.assertFalse(v.finished)


if __name__ == "__main__":
    unittest.main()
