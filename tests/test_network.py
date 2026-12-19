import unittest

from gridlock.network import (EW_GREEN, EW_YELLOW, NS_GREEN, NS_YELLOW,
                              Network, SignalPlan)


class TestSignals(unittest.TestCase):
    def test_phase_cycle_order_and_period(self):
        plan = SignalPlan(ns_green=20, ns_yellow=4, ew_green=16, ew_yellow=4)
        self.assertEqual(plan.cycle_length, 44)
        seq = []
        for k in range(0, 88 * 2):
            ph = plan.phase(k * 0.5)
            if not seq or seq[-1] != ph:
                seq.append(ph)
        self.assertEqual(seq[:5], [NS_GREEN, NS_YELLOW, EW_GREEN, EW_YELLOW,
                                   NS_GREEN])
        for t in (0.0, 3.3, 19.9, 21.0, 30.0, 42.0):
            self.assertEqual(plan.phase(t), plan.phase(t + 44.0))

    def test_phase_durations_and_allows(self):
        plan = SignalPlan(ns_green=20, ns_yellow=4, ew_green=16, ew_yellow=4)
        counts = {}
        for k in range(440):
            ph = plan.phase(k * 0.1)
            counts[ph] = counts.get(ph, 0) + 1
        self.assertEqual(counts, {NS_GREEN: 200, NS_YELLOW: 40,
                                  EW_GREEN: 160, EW_YELLOW: 40})
        self.assertTrue(plan.allows(1.0, "ns"))
        self.assertFalse(plan.allows(1.0, "ew"))
        self.assertFalse(plan.allows(21.0, "ns"))  # yellow is not entry
        self.assertTrue(plan.allows(25.0, "ew"))
        self.assertRaises(ValueError, plan.allows, 0.0, "diag")

    def test_offset_shifts_cycle(self):
        a = SignalPlan(offset=0.0)
        b = SignalPlan(offset=10.0)
        self.assertEqual(a.phase(10.0), b.phase(0.0))


class TestNetwork(unittest.TestCase):
    def test_grid_counts_and_entries(self):
        net = Network(5, 5)
        self.assertEqual(len(net.nodes), 25)
        self.assertEqual(len(net.links), 2 * 2 * 5 * 4)
        self.assertEqual(len(net.exit_nodes), 16)
        for side in "NSEW":
            self.assertEqual(len(net.entry_links_by_side[side]), 5)

    def test_routes_are_connected_shortest_paths(self):
        net = Network(4, 3)
        for a in net.exit_nodes:
            for b in net.exit_nodes:
                route = net.route_links(a, b)
                na, nb = net.nodes[a], net.nodes[b]
                self.assertEqual(len(route), abs(na.i - nb.i) + abs(na.j - nb.j))
                cur = a
                for lid in route:
                    self.assertEqual(net.links[lid].from_node.nid, cur)
                    cur = net.links[lid].to_node.nid
                self.assertEqual(cur, b)

    def test_random_routes_are_shortest_and_cover_all_paths(self):
        import random
        net = Network(4, 4)
        rng = random.Random(0)
        a, b = net._node_grid[(0, 0)].nid, net._node_grid[(2, 2)].nid
        seen = set()
        for _ in range(300):
            route = net.random_route_links(a, b, rng)
            self.assertEqual(len(route), 4)
            cur = a
            for lid in route:
                self.assertEqual(net.links[lid].from_node.nid, cur)
                cur = net.links[lid].to_node.nid
            self.assertEqual(cur, b)
            seen.add(tuple(route))
        self.assertEqual(len(seen), 6)  # C(4, 2) staircases
        self.assertEqual(net.random_route_links(a, a, rng), [])


if __name__ == "__main__":
    unittest.main()
