import unittest

from gridlock.network import Network
from gridlock.sim import DemandMatrix, Simulation


class TestSimulation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.net = Network(4, 4)
        cls.sim = Simulation(cls.net, DemandMatrix({s: 1100.0 for s in "NSEW"}),
                             seed=3, duration=900.0, track_min_gap=True)
        cls.sim.run()

    def test_vehicle_on_empty_link_reaches_v0_in_sim(self):
        net = Network(2, 2, block=2000.0)
        sim = Simulation(net, demand=None, duration=120.0)
        lid = net.entry_links_by_side["W"][0]
        veh = sim.spawn_vehicle(lid, exit_node=net.links[lid].to_node.nid)
        for _ in range(200):
            sim.step()
        self.assertGreater(veh.speed, 0.97 * sim.params.v0)

    def test_headway_exceeds_car_length(self):
        # min bumper gap > 0  <=>  front-to-front headway > vehicle length
        self.assertGreater(self.sim.min_bumper_gap, 0.0)
        self.assertLess(self.sim.min_bumper_gap, float("inf"))

    def test_no_lost_vehicles(self):
        led = self.sim.ledger()
        self.assertEqual(led["arrived"], led["spawned"] + led["queued"])
        self.assertEqual(led["spawned"], led["active"] + led["completed"])
        self.assertEqual(led["completed"], len(self.sim.trips))
        self.assertGreater(led["completed"], 100)
        ids = [v.vid for v in self.sim.vehicles] + [t.vid for t in self.sim.trips]
        self.assertEqual(sorted(ids), list(range(led["spawned"])))

    def test_vehicles_stay_on_their_links(self):
        for v in self.sim.vehicles:
            self.assertGreaterEqual(v.pos, 0.0)
            self.assertLessEqual(v.pos, self.net.links[v.link].length + 1e-9)
            self.assertEqual(v.route[v.route_idx], v.link)

    def test_trip_times_not_faster_than_free_flow(self):
        for tr in self.sim.trips:
            self.assertGreater(tr.trip_time, 0.9 * tr.free_flow_time)

    def test_link_stats_include_transferred_vehicles(self):
        # vehicle-seconds summed over links equals vehicle-seconds of the
        # active fleet sampled every tick (no vehicle dropped after a transfer)
        net = Network(3, 3)
        sim = Simulation(net, DemandMatrix({s: 900.0 for s in "NSEW"}),
                         seed=5, duration=300.0)
        fleet_seconds = 0.0
        for _ in range(600):
            sim.step()
            fleet_seconds += len(sim.vehicles) * sim.dt
        self.assertAlmostEqual(sum(sim.link_vehicle_seconds), fleet_seconds,
                               places=6)
        hops_done = sum(int(round(tr.route_length / net.block))
                        for tr in sim.trips)
        self.assertEqual(sum(sim.link_departures),
                         hops_done + sum(v.route_idx for v in sim.vehicles))

    def test_red_light_holds_vehicle(self):
        net = Network(3, 3, ns_green=10, ns_yellow=3, ew_green=200, ew_yellow=3)
        sim = Simulation(net, demand=None, duration=60.0)
        lid = net.entry_links_by_side["N"][1]  # southbound, ns axis
        exit_node = net.nodes[net.links[lid].to_node.nid + 3].nid
        veh = sim.spawn_vehicle(lid, exit_node=exit_node)
        for _ in range(120):  # NS is red from t=13 s until t=213 s
            sim.step()
        self.assertEqual(veh.link, lid)
        self.assertLess(veh.speed, 0.1)
        self.assertGreater(veh.pos, net.links[lid].length - 10.0)

    def test_entry_wait_is_measured_from_arrival(self):
        net = Network(2, 2)
        sim = Simulation(net, demand=None, duration=60.0)
        lid = net.entry_links_by_side["W"][0]
        sim.queues[lid].extend([0.0, 0.0, 0.0])  # three cars arrive at t=0
        for _ in range(40):
            sim.step()
        waits = sorted(v.entry_wait for v in sim.vehicles) + \
            sorted(tr.entry_wait for tr in sim.trips)
        self.assertEqual(len(waits), 3)
        self.assertEqual(min(waits), 0.0)          # first one enters at once
        self.assertGreater(max(waits), 3.0)        # later ones wait for room

    def test_saturated_grid_reports_growing_entry_wait(self):
        from gridlock.metrics import summarize
        sim = Simulation(Network(3, 3), DemandMatrix({s: 2500.0 for s in "NSEW"}),
                         seed=1, duration=300.0)
        sim.run()
        summ = summarize(sim)
        self.assertGreater(summ["queued_end"], 100)
        self.assertGreater(summ["mean_entry_wait_s"], 30.0)
        self.assertGreater(summ["max_entry_wait_s"], 200.0)
        light = summarize(self.sim)
        self.assertLess(light["mean_entry_wait_s"], summ["mean_entry_wait_s"])

    def test_random_routes_spread_load_without_changing_demand(self):
        from gridlock.metrics import summarize
        def run(choice):
            sim = Simulation(Network(5, 5), DemandMatrix({s: 1200.0 for s in "NSEW"}),
                             seed=1, duration=600.0, route_choice=choice)
            sim.run()
            return sim, summarize(sim)
        fixed, fs = run("fixed")
        rand, rs = run("random")
        self.assertEqual(fixed.arrivals, rand.arrivals)
        self.assertLess(rs["hottest_links"][0]["density"],
                        fs["hottest_links"][0]["density"])
        self.assertLess(rs["mean_delay_s"], fs["mean_delay_s"])
        again, ags = run("random")
        self.assertEqual(ags, rs)
        self.assertRaises(ValueError, Simulation, Network(3, 3),
                          route_choice="scenic")

    def test_ring_gridlock_is_detected(self):
        from gridlock.metrics import format_summary, summarize
        net = Network(2, 2)
        sim = Simulation(net, DemandMatrix({s: 3000.0 for s in "NSEW"}),
                         seed=1, duration=600.0)
        sim.run()
        self.assertIsNotNone(sim.gridlock_at)
        self.assertGreaterEqual(sim.longest_standstill_s, sim.gridlock_after)
        summ = summarize(sim)
        self.assertEqual(summ["gridlock_at_s"], round(sim.gridlock_at, 1))
        self.assertIn("GRIDLOCK", format_summary(summ, net))

    def test_flowing_network_is_not_gridlocked(self):
        from gridlock.metrics import format_summary, summarize
        self.assertIsNone(self.sim.gridlock_at)
        self.assertLess(self.sim.longest_standstill_s, 10.0)
        self.assertNotIn("GRIDLOCK", format_summary(summarize(self.sim), self.net))

    def test_green_wave_offset_cuts_stops_for_its_direction(self):
        from gridlock.metrics import summarize
        def stops(offset):
            net = Network(8, 2, ns_green=25, ns_yellow=4, ew_green=25,
                          ew_yellow=4, offset_step=offset)
            sim = Simulation(net, DemandMatrix({"W": 300.0}), seed=2,
                             duration=900.0)
            sim.run()
            return summarize(sim)["mean_stops"]
        travel = 120.0 / 13.9
        flat, wave, against = stops(0.0), stops(-travel), stops(travel)
        self.assertLess(wave, 0.6 * flat)
        self.assertGreater(against, flat)

    def test_stops_are_counted_per_trip(self):
        for tr in self.sim.trips:
            self.assertGreaterEqual(tr.stops, 0)
        self.assertGreater(sum(tr.stops for tr in self.sim.trips), 0)

    def test_two_wide_grids_route_and_finish(self):
        # on 2xN grids an entry link can end at a boundary exit, so some
        # routes are just the entry link; those cars must still finish
        for cols, rows in ((2, 2), (2, 5), (6, 2)):
            net = Network(cols, rows)
            sim = Simulation(net, DemandMatrix({s: 400.0 for s in "NSEW"}),
                             seed=9, duration=300.0)
            sim.run()
            led = sim.ledger()
            self.assertEqual(led["spawned"], led["active"] + led["completed"])
            self.assertGreater(led["completed"], 20, (cols, rows))
            for tr in sim.trips:
                self.assertGreaterEqual(tr.route_length, net.block)

    def test_determinism(self):
        def run(seed):
            s = Simulation(Network(3, 3), DemandMatrix(), seed=seed,
                           duration=240.0)
            s.run()
            return s.frames, [(t.vid, t.trip_time) for t in s.trips]
        self.assertEqual(run(11), run(11))
        self.assertNotEqual(run(11), run(12))


if __name__ == "__main__":
    unittest.main()
