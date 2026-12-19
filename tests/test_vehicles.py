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

    def test_fast_idm_matches_reference_exactly(self):
        from gridlock.vehicles import make_idm
        for p in (IDMParams(), IDMParams(T=1.0, a_max=1.5, delta=3)):
            acc = make_idm(p)
            for v in (0.0, 0.3, 5.0, 13.9, 16.0):
                self.assertEqual(acc(v, None, 0.0), idm_acceleration(p, v, None, 0.0))
                for gap in (-1.0, 0.05, 0.5, 3.0, 25.0, 400.0):
                    for lead in (0.0, 4.0, 14.0):
                        self.assertEqual(acc(v, gap, lead),
                                         idm_acceleration(p, v, gap, lead))


if __name__ == "__main__":
    unittest.main()
