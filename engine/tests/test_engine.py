"""Tests fonctionnels du simulateur : réseau, circulation, commandes, incidents,
persistance et transport. Ils s'exécutent sans interface ni dépendance externe.
"""
from __future__ import annotations

import asyncio
import os
import statistics
import tempfile
import unittest

from engine.config import preset_config
from engine.incidents import Incident, TYPE_DEFS
from engine.persistence import Storage
from engine.simulation import Simulation
from engine import ws


def make_sim(**overrides) -> Simulation:
    tmp = tempfile.mkdtemp(prefix="pcc-test-")
    cfg = preset_config("free", overrides)
    cfg.seed = 424242
    return Simulation(cfg, tmp)


def advance(sim: Simulation, seconds: float, dt: float = 0.25) -> None:
    steps = int(round(seconds / dt))
    for _ in range(steps):
        sim.tick(dt)


class NetworkTests(unittest.TestCase):
    def test_topology(self):
        sim = make_sim()
        net = sim.net
        self.assertGreaterEqual(len(net.stations), 20)
        self.assertLessEqual(len(net.stations), 25)
        self.assertEqual(len(net.segments), len(net.stations) - 1)
        self.assertTrue(net.south.is_terminus)
        self.assertTrue(net.north.is_terminus)
        self.assertLess(net.south.km, net.north.km)
        self.assertEqual(len(net.switches), 6)
        self.assertEqual(len(net.depot_slots), 5)
        self.assertGreater(net.length_m, 15_000)
        self.assertLess(net.length_m, 20_000)
        # Cohérence des positions : stations strictement croissantes.
        kms = [st.km for st in net.stations]
        self.assertEqual(kms, sorted(kms))
        # Une correspondance et des équipements supervisés.
        self.assertTrue(any(st.kind == "correspondance" for st in net.stations))
        self.assertGreater(len(net.equipment), 50)

    def test_fleet_initial_spread(self):
        sim = make_sim()
        active = [t for t in sim.trains.values() if t.in_service]
        self.assertGreaterEqual(len(active), 15)
        self.assertLessEqual(len(active), 25)
        positions = sorted(t.phys for t in active)
        self.assertGreater(positions[-1] - positions[0], 1.0)
        line_km = sim.net.length_m / 1000.0
        self.assertTrue(all(0 <= t.phys <= line_km for t in active))

    def test_headways_and_cycle(self):
        sim = make_sim()
        required = sim.trains_required()
        self.assertGreater(required, 0)
        self.assertGreater(sim.nominal_cycle_time(), 3000)


class TrafficTests(unittest.TestCase):
    def test_trains_move_and_serve(self):
        sim = make_sim()
        start = {t.id: t.phys for t in sim.trains.values()}
        advance(sim, 240)
        moved = sum(1 for t in sim.trains.values() if abs(t.phys - start[t.id]) > 0.05)
        self.assertGreater(moved, 5)
        self.assertGreater(sum(t.odometer for t in sim.trains.values()), 0)
        self.assertTrue(any(t.trips > 0 for t in sim.trains.values()))
        line_km = sim.net.length_m / 1000.0
        self.assertTrue(all(0 <= t.phys <= line_km + 0.01 for t in sim.trains.values()))

    def test_no_negative_speed(self):
        sim = make_sim()
        advance(sim, 120)
        self.assertTrue(all(t.speed >= 0 for t in sim.trains.values()))

    def test_delays_are_recorded(self):
        sim = make_sim()
        advance(sim, 600)
        kpi = sim.kpis()
        self.assertIn("punctuality", kpi)
        self.assertGreaterEqual(kpi["punctuality"], 0)
        self.assertLessEqual(kpi["punctuality"], 100)
        self.assertGreaterEqual(kpi["in_service"], 15)


class StartOfServiceTests(unittest.TestCase):
    def test_trip_plan_starts_at_departure_station(self):
        """Le plan doit démarrer sur la station courante, pas sur la suivante."""
        sim = make_sim()
        reserve = next(t for t in sim.trains.values() if t.state in ("GARAGE", "MAINTENANCE"))
        self.assertTrue(sim._insert_train(reserve, terminus="north"))
        self.assertEqual(reserve.plan[0]["station"], sim.net.north.id)
        self.assertEqual(reserve.plan[1]["station"], sim.net.stations[reserve.next_idx].id)
        self.assertEqual(reserve.plan[0]["idx"], sim.net.last_idx)
        self.assertEqual(reserve.plan[1]["idx"], sim.net.last_idx - 1)

    def test_initial_headways_are_regular(self):
        """Les premières minutes ne doivent pas produire de trou de service."""
        sim = make_sim(incident_rate=0)
        departures = []
        original = sim.on_train_departure

        def record(train, station, t):
            departures.append((station.id, train.dir, t))
            return original(train, station, t)

        sim.on_train_departure = record
        advance(sim, 600)
        by_platform = {}
        for station_id, direction, t in departures:
            by_platform.setdefault((station_id, direction), []).append(t)
        gaps = [b - a for times in by_platform.values()
                for a, b in zip(times, times[1:]) if a < 540]
        self.assertGreaterEqual(len(gaps), 20)
        target = sim.cfg.headway
        self.assertLess(max(gaps), target * 1.45,
                        f"intervalle maximal {max(gaps):.0f} s pour une cible de {target} s")
        self.assertGreater(statistics.median(gaps), target * 0.82)

    def test_auto_service_alternates_terminals(self):
        cfg = preset_config("full_day")
        cfg.seed = 424242
        sim = Simulation(cfg, tempfile.mkdtemp())
        insertions = sim.planned_insertions
        self.assertGreaterEqual(len(insertions), 10)
        self.assertEqual({item["terminus"] for item in insertions}, {"north", "south"})
        gaps = [b["time"] - a["time"] for a, b in zip(insertions, insertions[1:])]
        self.assertTrue(all(abs(g - sim.cfg.headway / 2) < 1 for g in gaps))
        advance(sim, 420)
        directions = {t.dir for t in sim.trains.values() if t.in_service}
        self.assertEqual(directions, {1, 2})


class CommandTests(unittest.TestCase):
    def test_hold_and_release(self):
        sim = make_sim()
        train = next(t for t in sim.trains.values() if t.state == "DWELL")
        result = sim.command("train_action", {"train": train.id, "action": "hold", "seconds": 120})
        self.assertTrue(result["ok"])
        self.assertGreater(train.hold_until, sim.sim_seconds)
        self.assertTrue(sim.command("train_action", {"train": train.id, "action": "release"})["ok"])
        self.assertEqual(train.hold_until, 0)

    def test_headway_command(self):
        sim = make_sim()
        before = sim.kpis()["target_headway"]
        result = sim.command("set_headway", {"seconds": 150})
        self.assertTrue(result["ok"])
        self.assertEqual(sim.cfg.headway, 150)
        self.assertEqual(result["headway"], 150)
        self.assertNotEqual(before, 150)

    def test_speed_restriction(self):
        sim = make_sim()
        segment = sim.net.segments[3]
        result = sim.command("set_restriction", {"segment": segment.idx, "kmh": 35})
        self.assertTrue(result["ok"])
        self.assertEqual(segment.restriction, 35)
        self.assertLessEqual(segment.effective_limit, 35)
        self.assertTrue(sim.command("clear_restriction", {"segment": segment.idx})["ok"])
        self.assertIsNone(segment.restriction)

    def test_station_access(self):
        sim = make_sim()
        station = sim.net.stations[4]
        self.assertTrue(sim.command("station_access", {"station": station.id, "state": "CLOSED"})["ok"])
        self.assertEqual(station.access_state, "CLOSED")
        self.assertTrue(sim.command("station_access", {"station": station.id, "state": "OPEN"})["ok"])
        self.assertEqual(station.access_state, "OPEN")

    def test_equipment_dispatch_and_reset(self):
        sim = make_sim()
        equipment = sim.net.equipment[0]
        equipment.state = "FAULT"
        result = sim.command("equipment_action", {"equipment": equipment.id, "action": "dispatch"})
        self.assertTrue(result["ok"])
        self.assertIn("intervention", equipment.meta)
        self.assertTrue(sim.command("equipment_action", {"equipment": equipment.id, "action": "reset"})["ok"])
        self.assertEqual(equipment.state, "OK")

    def test_reserve_insertion(self):
        sim = make_sim()
        before = sim.kpis()["in_service"]
        reserve = next(t for t in sim.trains.values() if t.state in ("GARAGE", "MAINTENANCE"))
        result = sim.command("insert_reserve", {"train": reserve.id})
        self.assertTrue(result["ok"])
        self.assertEqual(result["train"], reserve.id)
        self.assertGreater(sim.kpis()["in_service"], before)

    def test_unknown_command_and_bad_args(self):
        sim = make_sim()
        self.assertFalse(sim.command("frobnicate", {})["ok"])
        self.assertFalse(sim.command("set_headway", {"bogus": 1})["ok"])

    def test_acknowledge_alarms(self):
        sim = make_sim()
        sim.incidents.create("switch_failure", switch=sim.net.switches[0], seeded=True)
        self.assertGreater(sim.alarms.active_count(), 0)
        result = sim.command("ack_all", {})
        self.assertTrue(result["ok"])
        self.assertGreaterEqual(result["count"], 1)
        # Acquitter ne résout pas la cause.
        self.assertGreater(sim.alarms.active_count(), 0)


class IncidentTests(unittest.TestCase):
    def test_incident_has_effect_and_action(self):
        sim = make_sim()
        advance(sim, 30)
        train = next(t for t in sim.trains.values() if t.in_service)
        incident = sim.incidents.create("door_fault", train=train, seeded=True)
        self.assertIsNotNone(incident)
        self.assertEqual(train.tech["doors"], "FAULT")
        self.assertGreater(sim.alarms.active_count(), 0)
        action_ids = {a["id"] for a in incident.actions}
        self.assertIn("isolate_door", action_ids)
        result = sim.command("incident_action", {"incident": incident.id, "action": "isolate_door"})
        self.assertTrue(result["ok"])
        self.assertEqual(train.tech["doors"], "ISOLATED")
        advance(sim, 310)
        self.assertIn(incident.state, ("RÉSOLU", "CLÔTURÉ"))

    def test_immobilization_blocks_traffic(self):
        sim = make_sim()
        advance(sim, 60)
        train = sim.trains["M005"]
        incident = sim.incidents.create("immobilization", train=train, seeded=True)
        self.assertEqual(train.state, "IMMOBILIZED")
        self.assertEqual(train.speed, 0)
        actions = {a["id"] for a in incident.actions}
        self.assertTrue(actions & {"restart", "tow", "secure"})
        advance(sim, 30)
        self.assertEqual(train.speed, 0)

    def test_crowding_changes_dwell(self):
        sim = make_sim()
        station = sim.net.stations[7]
        before = station.crowd
        incident = sim.incidents.create("crowding", station=station, seeded=True)
        self.assertGreater(station.crowd, before)
        self.assertIsNotNone(incident.resolve_at)
        self.assertTrue(sim.incidents.has("crowding", station=station))
        advance(sim, 2)
        self.assertGreaterEqual(station.dwell_penalty, 0)

    def test_switch_failure_degrades_turnback(self):
        sim = make_sim()
        switch = sim.net.switches[0]
        sim.incidents.create("switch_failure", switch=switch, seeded=True)
        self.assertNotEqual(switch.state, "NORMAL")
        self.assertGreater(switch.penalty, 0)

    def test_incident_export_fields(self):
        sim = make_sim()
        incident = sim.incidents.create("power_anomaly", station=sim.net.stations[2], seeded=True)
        data = incident.to_dict()
        for key in ("id", "title", "severity", "state", "description", "impact", "created", "actions"):
            self.assertIn(key, data)
        self.assertIn(data["severity"], ("INFO", "ATTENTION", "DEFAUT", "CRITIQUE"))


class PersistenceTests(unittest.TestCase):
    def test_export_import_roundtrip(self):
        sim = make_sim()
        advance(sim, 120)
        payload = sim.export_state()
        restored = Simulation.import_state(payload, tempfile.mkdtemp(prefix="pcc-restore-"))
        self.assertAlmostEqual(restored.sim_seconds, sim.sim_seconds, places=0)
        self.assertEqual(len(restored.trains), len(sim.trains))
        self.assertEqual(restored.clock, sim.clock)
        for ident, train in sim.trains.items():
            self.assertAlmostEqual(restored.trains[ident].phys, train.phys, places=1)
            self.assertEqual(restored.trains[ident].state, train.state)

    def test_sqlite_storage(self):
        with tempfile.TemporaryDirectory(prefix="pcc-storage-") as tmp:
            storage = Storage(os.path.join(tmp, "pcc.db"))
            sim = make_sim()
            payload = sim.export_state()
            session_id = storage.save("Test", sim.mode, payload, sim.clock, 1, None, False)
            self.assertGreater(session_id, 0)
            rows = storage.list_sessions()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["name"], "Test")
            loaded = storage.load(session_id)
            self.assertIn("trains", loaded)
            storage.save_report("Test", 1, {"grade": "A", "punctuality": 98.0})
            reports = storage.list_reports()
            self.assertEqual(len(reports), 1)
            self.assertEqual(reports[0]["report"]["grade"], "A")
            self.assertTrue(storage.delete(session_id))
            self.assertEqual(storage.list_sessions(), [])

    def test_demo_database_seeded(self):
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        db = os.path.join(root, "data", "pcc.db")
        if not os.path.exists(db):
            self.skipTest("base de démonstration absente")
        storage = Storage(db)
        self.assertGreaterEqual(len(storage.list_sessions()), 1)


class TransportTests(unittest.TestCase):
    def test_frame_roundtrip(self):
        payload = {"type": "ping", "text": "ligne H — été"}

        async def scenario():
            reader = asyncio.StreamReader()
            frame = ws.encode_frame(__import__("json").dumps(payload).encode())
            reader.feed_data(frame)
            reader.feed_eof()
            opcode, data = await ws.read_frame(reader)
            return opcode, data

        opcode, data = asyncio.run(scenario())
        self.assertEqual(opcode, 0x1)
        self.assertEqual(__import__("json").loads(data.decode()), payload)

    def test_large_frame(self):
        async def scenario():
            reader = asyncio.StreamReader()
            raw = b"x" * 70_000
            reader.feed_data(ws.encode_frame(raw))
            reader.feed_eof()
            return await ws.read_frame(reader)

        opcode, data = asyncio.run(scenario())
        self.assertEqual(opcode, 0x1)
        self.assertEqual(len(data), 70_000)


if __name__ == "__main__":
    unittest.main()
