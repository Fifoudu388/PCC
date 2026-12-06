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


def free_service_pair(sim: Simulation, span: int = 5):
    """Choisit un quai libre et une station d'arrivée dans le même sens."""
    occupied = {t.prev_station for t in sim.trains.values() if t.state == "DWELL"}
    for st in sim.net.stations[1:-span]:
        if st.id not in occupied and st.idx + span <= sim.net.last_idx:
            return st, sim.net.stations[st.idx + span]
    return sim.net.stations[0], sim.net.stations[span]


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

    def test_camera_coverage(self):
        sim = make_sim()
        cameras = sim.net.to_dict()["cameras"]
        self.assertEqual(len(cameras), sim.net.station_count * 2 + len(sim.net.segments) + 1)
        self.assertEqual(len({c["id"] for c in cameras}), len(cameras))
        self.assertEqual(sum(1 for c in cameras if c["kind"] == "tunnel"), len(sim.net.segments))
        self.assertTrue(any(c["kind"] == "depot" for c in cameras))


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


class TelecommandTests(unittest.TestCase):
    def test_emergency_stop_and_resume(self):
        sim = make_sim()
        leader = sorted(
            (t for t in sim.trains.values()
             if t.in_service and t.dir == 1 and t.state == "RUNNING"),
            key=lambda t: -t.phys)[0]
        result = sim.command("train_action", {"train": leader.id, "action": "emergency_stop"})
        self.assertTrue(result["ok"])
        self.assertTrue(leader.pcc_stop)
        advance(sim, 45)
        self.assertEqual(leader.state, "STOPPED")
        self.assertEqual(leader.speed, 0)
        self.assertGreater(sim.alarms.active_count(), 0)
        self.assertTrue(sim.command("train_action", {"train": leader.id, "action": "resume"})["ok"])
        self.assertFalse(leader.pcc_stop)
        advance(sim, 30)
        self.assertGreater(leader.speed, 0)

    def test_reset_refused_during_pcc_stop(self):
        sim = make_sim()
        train = next(t for t in sim.trains.values() if t.in_service)
        self.assertTrue(sim.command("train_action", {"train": train.id,
                                                     "action": "emergency_stop"})["ok"])
        result = sim.command("train_action", {"train": train.id, "action": "reset_train"})
        self.assertFalse(result["ok"])
        self.assertTrue(train.pcc_stop)
        self.assertTrue(sim.command("train_action", {"train": train.id, "action": "resume"})["ok"])
        self.assertTrue(sim.command("train_action", {"train": train.id, "action": "reset_train"})["ok"])

    def test_skip_refused_too_close_to_station(self):
        sim = make_sim()
        train = next(t for t in sim.trains.values()
                     if t.state == "RUNNING" and t.next_idx is not None
                     and not sim.net.stations[t.next_idx].is_terminus)
        target = sim.net.stations[train.next_idx]
        train.phys = target.km - 0.03 * train.sign
        result = sim.command("train_action", {"train": train.id, "action": "skip_next"})
        self.assertFalse(result["ok"])
        self.assertIsNone(train.skip_station)

    def test_drive_mode_changes_conduct(self):
        sim = make_sim()
        train = next(t for t in sim.trains.values() if t.in_service)
        result = sim.command("train_action", {"train": train.id, "action": "drive_mode",
                                                "mode": "DEGRADED"})
        self.assertTrue(result["ok"])
        self.assertEqual(train.drive_mode, "DEGRADED")
        self.assertFalse(sim.command("train_action", {"train": train.id, "action": "drive_mode",
                                                      "mode": "TURBO"})["ok"])

    def test_close_doors_shortens_dwell(self):
        sim = make_sim()
        train = next(t for t in sim.trains.values() if t.state == "DWELL")
        train.dwell_left = 25
        self.assertTrue(sim.command("train_action", {"train": train.id, "action": "close_doors"})["ok"])
        self.assertEqual(train.doors, "CLOSED")
        self.assertLessEqual(train.dwell_left, 1.5)
        self.assertTrue(sim.command("train_action", {"train": train.id, "action": "open_doors"})["ok"])
        self.assertEqual(train.doors, "OPEN")

    def test_skip_next_advances_target(self):
        sim = make_sim()
        train = next(t for t in sim.trains.values()
                     if t.state == "RUNNING" and t.next_idx is not None
                     and not sim.net.stations[t.next_idx].is_terminus)
        target = sim.net.stations[train.next_idx]
        train.phys = target.km - 0.30 * train.sign
        train.speed = 10
        result = sim.command("train_action", {"train": train.id, "action": "skip_next"})
        self.assertTrue(result["ok"])
        self.assertEqual(train.skip_station, target.id)
        sim._move_trains(0.25)
        self.assertNotEqual(train.next_idx, target.idx)
        self.assertIsNone(train.skip_station)

    def test_psd_closed_stops_boarding(self):
        sim = make_sim()
        station = sim.net.stations[5]
        result = sim.command("station_system", {"station": station.id, "system": "psd1",
                                                "state": "CLOSED"})
        self.assertTrue(result["ok"])
        self.assertFalse(sim.boarding_allowed(station, 1))
        self.assertTrue(sim.boarding_allowed(station, 2))
        self.assertFalse(sim.command("station_system", {"station": station.id, "system": "psd1",
                                                       "state": "BROKEN"})["ok"])
        psd = next(e for e in station.equipment if e.type == "psd" and e.meta.get("voie") == 1)
        self.assertEqual(psd.state, "OFFLINE")
        self.assertTrue(sim.command("station_system", {"station": station.id, "system": "psd1",
                                                       "state": "AUTO"})["ok"])
        self.assertEqual(psd.state, "OK")
        self.assertTrue(sim.command("station_system", {"station": station.id, "system": "psd1",
                                                       "state": "CLOSED"})["ok"])
        train = next(t for t in sim.trains.values() if t.in_service)
        train.state = "DWELL"
        train.dir = 1
        train.prev_station = station.id
        self.assertFalse(sim.command("train_action", {"train": train.id, "action": "open_doors"})["ok"])

    def test_equipment_reset_restores_station_system(self):
        sim = make_sim()
        station = sim.net.stations[4]
        psd = next(e for e in station.equipment if e.type == "psd" and e.meta.get("voie") == 1)
        sim.command("station_system", {"station": station.id, "system": "psd1", "state": "CLOSED"})
        self.assertEqual(psd.state, "OFFLINE")
        self.assertTrue(sim.command("equipment_action", {"equipment": psd.id, "action": "reset"})["ok"])
        self.assertEqual(psd.state, "OK")
        self.assertEqual(station.systems["psd1"], "AUTO")

    def test_switch_defect_requires_repair(self):
        sim = make_sim()
        switch = sim.net.switches[0]
        inc = sim.incidents.create("switch_failure", switch=switch, seeded=True)
        self.assertTrue(switch.defect)
        self.assertFalse(sim.command("switch_control", {"switch": switch.id, "mode": "LOCAL"})["ok"])
        self.assertFalse(sim.command("switch_control", {"switch": switch.id, "mode": "NORMAL"})["ok"])
        self.assertTrue(sim.command("incident_action", {"incident": inc.id,
                                                       "action": "local_mode"})["ok"])
        self.assertEqual(switch.state, "LOCAL")
        self.assertFalse(sim.command("switch_control", {"switch": switch.id, "mode": "NORMAL"})["ok"])
        self.assertTrue(sim.command("incident_action", {"incident": inc.id,
                                                       "action": "dispatch_repair"})["ok"])
        advance(sim, 130)
        self.assertFalse(switch.defect)
        self.assertEqual(switch.state, "NORMAL")
        self.assertTrue(sim.command("switch_control", {"switch": switch.id, "mode": "LOCAL"})["ok"])

    def test_psd_fault_blocks_boarding(self):
        sim = make_sim()
        station = sim.net.stations[6]
        psd = next(e for e in station.equipment if e.type == "psd" and e.meta.get("voie") == 1)
        sim.incidents.create("psd_fault", equipment=psd, seeded=True)
        self.assertEqual(psd.state, "DEFECT")
        self.assertTrue(sim.psd_closed(station, 1))
        self.assertFalse(sim.boarding_allowed(station, 1))
        self.assertTrue(sim.boarding_allowed(station, 2))
        psd.state = "OK"
        self.assertTrue(sim.boarding_allowed(station, 1))

    def test_psd_intervention_during_security_keeps_lock(self):
        sim = make_sim()
        station = sim.net.stations[7]
        psd = next(e for e in station.equipment if e.type == "psd" and e.meta.get("voie") == 1)
        sim.command("station_emergency", {"station": station.id, "kind": "EVACUATION"})
        self.assertTrue(sim.command("equipment_action", {"equipment": psd.id,
                                                        "action": "dispatch"})["ok"])
        advance(sim, 95)
        self.assertEqual(station.systems["psd1"], "CLOSED")
        self.assertEqual(psd.state, "OFFLINE")

    def test_equipment_intervention_completes(self):
        sim = make_sim()
        station = sim.net.stations[3]
        eq = next(e for e in station.equipment if e.type == "escalator")
        eq.state = "DEFECT"
        self.assertTrue(sim.command("equipment_action", {"equipment": eq.id,
                                                        "action": "dispatch"})["ok"])
        advance(sim, 95)
        self.assertEqual(eq.state, "OK")

    def test_station_emergency_and_clear(self):
        sim = make_sim()
        station = sim.net.stations[8]
        station.access_state = "RESTRICTED"
        result = sim.command("station_emergency", {"station": station.id, "kind": "FIRE"})
        self.assertTrue(result["ok"])
        self.assertEqual(station.security, "FIRE")
        self.assertEqual(station.access_state, "CLOSED")
        self.assertEqual(station.systems["psd1"], "CLOSED")
        self.assertEqual(station.systems["psd2"], "CLOSED")
        self.assertFalse(sim.station_is_served(station))
        self.assertGreater(sim.alarms.active_count(), 0)
        self.assertFalse(sim.command("station_access", {"station": station.id, "state": "OPEN"})["ok"])
        self.assertFalse(sim.command("station_system", {"station": station.id, "system": "psd1",
                                                      "state": "OPEN"})["ok"])
        self.assertFalse(sim.command("station_system", {"station": station.id, "system": "psd1",
                                                      "state": "AUTO"})["ok"])
        psd = next(e for e in station.equipment if e.type == "psd" and e.meta.get("voie") == 1)
        self.assertFalse(sim.command("equipment_action", {"equipment": psd.id,
                                                          "action": "reset"})["ok"])
        self.assertTrue(sim.command("station_clear_emergency", {"station": station.id})["ok"])
        self.assertEqual(station.security, "NORMAL")
        self.assertEqual(station.access_state, "RESTRICTED")
        # Les PSD restent condamnées après l'alerte : réouverture explicite par le PCC.
        self.assertEqual(station.systems["psd1"], "CLOSED")
        self.assertTrue(sim.command("station_system", {"station": station.id, "system": "psd1",
                                                      "state": "AUTO"})["ok"])
        self.assertEqual(station.systems["psd1"], "AUTO")
        self.assertEqual(sim.alarms.resolve_key(f"security:{station.id}"), 0)

    def test_station_announcement(self):
        sim = make_sim()
        station = sim.net.stations[3]
        result = sim.command("station_announcement", {"station": station.id, "text": "Trafic normal"})
        self.assertTrue(result["ok"])
        self.assertEqual(station.pa_message, "Trafic normal")
        self.assertEqual(station.systems["info"], "MESSAGE")
        self.assertTrue(any("Trafic normal" in msg.text for msg in sim.comms.messages))
        self.assertFalse(sim.command("station_announcement", {"station": station.id, "text": "   "})["ok"])

    def test_switch_local_mode(self):
        sim = make_sim()
        switch = sim.net.switches[4]
        self.assertTrue(sim.command("switch_control", {"switch": switch.id, "mode": "LOCAL"})["ok"])
        self.assertEqual(switch.state, "LOCAL")
        self.assertGreater(switch.penalty, 0)
        self.assertTrue(sim.command("switch_control", {"switch": switch.id, "mode": "NORMAL"})["ok"])
        self.assertEqual(switch.penalty, 0)

    def test_commands_survive_export(self):
        sim = make_sim()
        train = next(t for t in sim.trains.values() if t.in_service)
        station = sim.net.stations[2]
        sim.command("train_action", {"train": train.id, "action": "drive_mode", "mode": "MANUAL"})
        sim.command("station_system", {"station": station.id, "system": "hvac", "state": "ECO"})
        reserve = next(t for t in sim.trains.values() if t.state in ("GARAGE", "MAINTENANCE"))
        start, end = sim.net.stations[3], sim.net.stations[8]
        sim.command("train_service", {"train": reserve.id, "kind": "TEST",
                                      "start": start.id, "end": end.id})
        sim.command("line_section", {"section": 4, "mode": "SINGLE"})
        restored = Simulation.import_state(sim.export_state(), tempfile.mkdtemp(prefix="pcc-tele-"))
        self.assertEqual(restored.trains[train.id].drive_mode, "MANUAL")
        self.assertEqual(restored.net.station(station.id).systems["hvac"], "ECO")
        self.assertEqual(restored.trains[reserve.id].service_kind, "TEST")
        self.assertEqual(restored.trains[reserve.id].service_to, end.id)
        self.assertTrue(restored.net.segments[4].single_track)


class OperationsControlTests(unittest.TestCase):
    def test_custom_empty_service_runs_to_target(self):
        sim = make_sim()
        reserve = next(t for t in sim.trains.values() if t.state in ("GARAGE", "MAINTENANCE"))
        start, end = free_service_pair(sim, span=5)
        result = sim.command("train_service", {"train": reserve.id, "kind": "EMPTY",
                                               "start": start.id, "end": end.id})
        self.assertTrue(result["ok"])
        self.assertTrue(reserve.in_service)
        self.assertEqual(reserve.service_kind, "EMPTY")
        self.assertEqual(reserve.service_to, end.id)
        self.assertEqual(reserve.dir, 1)
        self.assertEqual(reserve.plan[-1]["station"], end.id)
        self.assertEqual(reserve.passengers, 0)
        reserve._arrive_station(sim, sim.sim_seconds, end, [])
        self.assertTrue(reserve.service_complete)
        self.assertIsNone(reserve.next_idx)
        self.assertEqual(reserve.state, "DWELL")
        advance(sim, 60)
        self.assertEqual(reserve.state, "DWELL")
        self.assertEqual(sim.kpis()["empty_trains"], 1)

    def test_test_train_speed_and_normal_service(self):
        sim = make_sim()
        reserve = next(t for t in sim.trains.values() if t.state in ("GARAGE", "MAINTENANCE"))
        start, end = free_service_pair(sim, span=5)
        self.assertTrue(sim.command("train_service", {
            "train": reserve.id, "kind": "TEST", "start": start.id, "end": end.id})["ok"])
        self.assertEqual(reserve.speed_override, 60)
        self.assertTrue(reserve.mission.startswith("TEST"))
        self.assertEqual(sim.kpis()["test_trains"], 1)
        reserve._arrive_station(sim, sim.sim_seconds, end, [])
        self.assertTrue(reserve.service_complete)
        self.assertTrue(sim.command("train_action", {"train": reserve.id,
                                                     "action": "normal_service"})["ok"])
        self.assertFalse(reserve.service_complete)
        self.assertEqual(reserve.service_kind, "COMMERCIAL")
        self.assertIsNone(reserve.service_to)
        self.assertEqual(reserve.plan[-1]["station"], sim.net.terminus_for(reserve.dir).id)

    def test_line_single_track_and_closure(self):
        sim = make_sim(incident_rate=0)
        seg = sim.net.segments[5]
        self.assertTrue(sim.command("line_section", {"section": seg.idx, "mode": "SINGLE"})["ok"])
        self.assertTrue(seg.single_track)
        self.assertFalse(seg.closed)
        self.assertLessEqual(seg.effective_limit, 40)
        advance(sim, 6)
        self.assertTrue(any(a.code == "ALM-IF-063" and a.state == "ACTIVE"
                            for a in sim.alarms.alarms))
        self.assertTrue(sim.command("line_section", {"section": seg.idx, "mode": "CLOSED"})["ok"])
        self.assertTrue(seg.closed)
        self.assertFalse(seg.single_track)
        advance(sim, 6)
        self.assertTrue(any(a.code == "ALM-IF-062" and a.state == "ACTIVE"
                            for a in sim.alarms.alarms))
        self.assertTrue(sim.command("line_section", {"section": seg.idx, "mode": "NORMAL"})["ok"])
        self.assertFalse(seg.closed or seg.single_track)

    def test_single_track_holds_opposing_train(self):
        sim = make_sim(incident_rate=0)
        seg = sim.net.segments[10]
        a, b = sim.trains["M001"], sim.trains["M002"]
        for train in (a, b):
            train.state = "RUNNING"
            train.speed = 12
            train.blocked = False
            train.pcc_stop = False
            train.dwell_left = 0
            train.service_complete = False
            train.hold_until = 0
        a.dir = 1
        a.prev_station = seg.from_id
        a.next_idx = sim.net.by_id[seg.to_id].idx
        a.phys = seg.km0 - 0.15
        b.dir = 2
        b.prev_station = seg.to_id
        b.next_idx = sim.net.by_id[seg.from_id].idx
        b.phys = seg.km1 + 0.15
        seg.single_track = True
        a_entered = False
        for _ in range(240):
            sim._move_trains(0.25)
            a_inside = seg.km0 < a.phys < seg.km1
            b_inside = seg.km0 < b.phys < seg.km1
            self.assertFalse(a_inside and b_inside, "deux rames en voie unique")
            a_entered = a_entered or a_inside
        self.assertTrue(a_entered)
        self.assertEqual(seg.single_dir, 1)

    def test_single_track_refused_with_opposing_occupants(self):
        sim = make_sim(incident_rate=0)
        seg = sim.net.segments[10]
        a, b = sim.trains["M001"], sim.trains["M002"]
        a.dir, b.dir = 1, 2
        a.phys = seg.km0 + 0.2
        b.phys = seg.km1 - 0.2
        result = sim.command("line_section", {"section": seg.idx, "mode": "SINGLE"})
        self.assertFalse(result["ok"])
        self.assertFalse(seg.single_track)

    def test_tunnel_evacuation_blocks_section(self):
        sim = make_sim(incident_rate=0)
        seg = sim.net.segments[8]
        train = next(t for t in sim.trains.values()
                     if t.in_service and t.state == "RUNNING" and t.dir == 1)
        train.phys = (seg.km0 + seg.km1) / 2
        train.prev_station = seg.from_id
        train.next_idx = seg.to_id and sim.net.by_id[seg.to_id].idx
        train.speed = 10
        result = sim.command("train_action", {"train": train.id, "action": "tunnel_evacuation"})
        self.assertTrue(result["ok"])
        self.assertEqual(train.evacuation, "TUNNEL")
        self.assertEqual(train.state, "IMMOBILIZED")
        self.assertEqual(train.passengers, 0)
        self.assertTrue(train.pcc_stop)
        self.assertFalse(sim.command("train_action", {"train": train.id, "action": "resume"})["ok"])
        self.assertFalse(sim.command("train_action", {"train": train.id,
                                                      "action": "send_depot"})["ok"])
        advance(sim, 5)
        self.assertTrue(any(a.code == "ALM-TR-040" and a.state == "ACTIVE"
                            for a in sim.alarms.alarms))
        self.assertTrue(sim.command("train_action", {"train": train.id,
                                                     "action": "end_tunnel_evacuation"})["ok"])
        self.assertIsNone(train.evacuation)
        self.assertFalse(train.pcc_stop)
        advance(sim, 30)
        self.assertIn(train.state, ("RUNNING", "STOPPED", "DWELL"))

    def test_tunnel_evacuation_refused_at_platform(self):
        sim = make_sim()
        train = next(t for t in sim.trains.values() if t.state == "DWELL")
        self.assertFalse(sim.command("train_action", {"train": train.id,
                                                      "action": "tunnel_evacuation"})["ok"])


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
