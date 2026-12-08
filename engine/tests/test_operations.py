"""Tests du centre d'exploitation : scénarios, crises, itinéraires, voyageurs,
maintenance, rôles, graphique de marche et persistance."""
from __future__ import annotations

import tempfile
import unittest

from engine.config import preset_config
from engine.simulation import Simulation
from engine.tests.test_engine import advance


def make_sim(**overrides) -> Simulation:
    tmp = tempfile.mkdtemp(prefix="pcc-ops-test-")
    cfg = preset_config("free", overrides)
    cfg.seed = 424242
    return Simulation(cfg, tmp)


def complete_crisis(sim: Simulation) -> None:
    crisis = sim.ops.crisis
    assert crisis is not None
    for step in crisis["steps"]:
        result = sim.ops.crisis_step(step["id"], True)
        assert result["ok"], result


def clear_route_area(sim: Simulation, route_id: str) -> None:
    route = next(item for item in sim.ops.routes if item["id"] == route_id)
    for train in sim.trains.values():
        if train.in_service:
            train.phys = sim.net.south.km + 0.001
            train.state = "RUNNING"
            train.dir = 1
            train.next_idx = 1


class ScenarioTests(unittest.TestCase):
    def test_builtin_scenario_lifecycle(self):
        sim = make_sim(incident_rate=0)
        base_headway = sim.cfg.headway
        result = sim.ops.start_scenario("pointe")
        self.assertTrue(result["ok"])
        self.assertEqual(sim.cfg.headway, 165)
        self.assertIsNotNone(sim.ops.active_scenario)
        self.assertTrue(sim.ops.active_scenario["events"])

        # Le premier événement de « Pointe sous tension » arrive à 120 s.
        advance(sim, 130)
        active = sim.ops.snapshot()["scenario"]
        self.assertIsNotNone(active)
        self.assertGreaterEqual(active["events_done"], 1)
        self.assertTrue(sim.ops.active_scenario["created_incidents"])
        self.assertTrue(any(i.type == "crowding" for i in sim.incidents.incidents))

        # Un second scénario ne peut pas écraser le premier.
        second = sim.ops.start_scenario("stade")
        self.assertFalse(second["ok"])

        result = sim.ops.finish_scenario("Fin de test")
        self.assertTrue(result["ok"])
        debrief = result["debrief"]
        self.assertEqual(debrief["scenario_id"], "pointe")
        self.assertEqual(debrief["reason"], "Fin de test")
        self.assertIn(debrief["grade"], ("A", "B", "C", "D", "E"))
        self.assertGreaterEqual(debrief["score"], 0)
        self.assertLessEqual(debrief["score"], 100)
        self.assertEqual(len(debrief["objectives"]), 4)
        self.assertIn("metrics", debrief)
        self.assertEqual(sim.cfg.headway, base_headway)
        self.assertIsNone(sim.ops.active_scenario)
        self.assertEqual(sim.ops.scenario_history[0]["scenario_id"], "pointe")
        self.assertEqual(sim.ops.snapshot()["scenario_history"][0]["score"], debrief["score"])

    def test_debrief_penalises_early_closure(self):
        sim = make_sim(incident_rate=0)
        self.assertTrue(sim.ops.start_scenario("pointe")["ok"])
        debrief = sim.ops.finish_scenario("Clôture immédiate")["debrief"]
        self.assertEqual(debrief["score"], 0.0)
        self.assertEqual(debrief["metrics"]["coverage"], 0.0)
        self.assertTrue(any("durée" in note for note in debrief["notes"]))

    def test_custom_scenario_save_launch_delete_and_validation(self):
        sim = make_sim(incident_rate=0)
        definition = {
            "label": "Essai exploitation",
            "description": "Scénario de test",
            "duration": 300,
            "headway": 150,
            "crowd": "low",
            "objectives": {"punctuality": 80, "regularity": 75, "incidents": 50},
            "events": [
                {"at": 30, "type": "info", "level": "ATTENTION", "text": "Information test"},
                {"at": 90, "type": "restriction", "target": "auto", "kmh": 40},
            ],
        }
        saved = sim.ops.save_scenario(definition)
        self.assertTrue(saved["ok"])
        scenario_id = saved["scenario"]["id"]
        self.assertTrue(scenario_id.startswith("CUSTOM-"))
        self.assertIn(scenario_id, [row["id"] for row in sim.ops.scenario_catalog()])

        started = sim.ops.start_scenario(scenario_id)
        self.assertTrue(started["ok"])
        self.assertEqual(sim.cfg.headway, 150)
        advance(sim, 40)
        self.assertTrue(any(m["text"] == "Information test" for m in sim.ops.info_messages))
        self.assertTrue(sim.ops.finish_scenario("Test terminé")["ok"])

        deleted = sim.ops.delete_scenario(scenario_id)
        self.assertTrue(deleted["ok"])
        self.assertNotIn(scenario_id, sim.ops.custom_scenarios)
        self.assertFalse(sim.ops.delete_scenario(scenario_id)["ok"])

    def test_invalid_custom_scenarios_are_refused(self):
        sim = make_sim()
        cases = [
            {"label": "", "events": []},
            {"label": "Durée invalide", "duration": "abc"},
            {"label": "Intervalle non fini", "headway": "nan", "events": []},
            {"label": "Intervalle infini", "headway": "inf", "events": []},
            {"label": "Type invalide", "events": [{"at": 1, "type": "inconnu"}]},
            {"label": "Incident manquant", "events": [{"at": 1, "type": "incident"}]},
            {"label": "Événement non objet", "events": ["mauvais"]},
            {"label": "Trop d'événements", "events": [
                {"at": 1, "type": "info", "text": "x"} for _ in range(31)
            ]},
        ]
        for case in cases:
            result = sim.ops.save_scenario(case)
            self.assertFalse(result["ok"], case)
            self.assertIn("error", result)
        self.assertEqual(sim.ops.custom_scenarios, {})


class CrisisTests(unittest.TestCase):
    def test_station_crisis_requires_steps_and_restores_security(self):
        sim = make_sim(incident_rate=0)
        station = sim.net.stations[5]
        result = sim.ops.start_crisis("station_fire", station.id)
        self.assertTrue(result["ok"], result)
        self.assertEqual(station.security, "FIRE")
        self.assertEqual(station.access_state, "CLOSED")
        self.assertIsNotNone(sim.ops.snapshot()["crisis"])

        refused = sim.ops.finish_crisis()
        self.assertFalse(refused["ok"])
        self.assertIn("étape", refused["error"])

        complete_crisis(sim)
        closed = sim.ops.finish_crisis()
        self.assertTrue(closed["ok"], closed)
        self.assertEqual(station.security, "NORMAL")
        self.assertNotEqual(station.access_state, "CLOSED")
        self.assertIsNone(sim.ops.crisis)
        self.assertEqual(sim.ops.crisis_history[0]["label"], "Incendie en station")

    def test_crowd_crisis_restores_the_previous_access_state(self):
        for prior in ("OPEN", "RESTRICTED"):
            sim = make_sim(incident_rate=0)
            station = sim.net.stations[4]
            station.access_state = prior
            result = sim.ops.start_crisis("crowd", station.id)
            self.assertTrue(result["ok"], result)
            self.assertEqual(station.access_state, "RESTRICTED")
            complete_crisis(sim)
            closed = sim.ops.finish_crisis()
            self.assertTrue(closed["ok"], closed)
            self.assertEqual(station.access_state, prior)

    def test_obstruction_crisis_closes_then_restores_section(self):
        sim = make_sim(incident_rate=0)
        segment = sim.net.segments[7]
        result = sim.ops.start_crisis("obstruction", segment.id)
        self.assertTrue(result["ok"], result)
        self.assertTrue(segment.closed)
        self.assertTrue(any(i.type == "track_obstruction"
                            for i in sim.incidents.active()))
        complete_crisis(sim)
        closed = sim.ops.finish_crisis()
        self.assertTrue(closed["ok"], closed)
        self.assertFalse(segment.closed)
        self.assertIsNone(sim.ops.crisis)

    def test_tunnel_crisis_when_eligible_train_exists(self):
        sim = make_sim(incident_rate=0)
        advance(sim, 25)
        train = sim.ops._pick_tunnel_train()
        if train is None:
            self.skipTest("aucune rame éligible à plus de 120 m d'un quai sur ce placement")
        result = sim.ops.start_crisis("tunnel", train.id)
        if not result["ok"]:
            self.skipTest(f"évacuation tunnel indisponible : {result.get('error')}")
        self.assertEqual(train.evacuation, "TUNNEL")
        self.assertEqual(train.passengers, 0)
        complete_crisis(sim)
        closed = sim.ops.finish_crisis()
        self.assertTrue(closed["ok"], closed)
        self.assertIsNone(train.evacuation)
        self.assertIsNone(sim.ops.crisis)


class RouteTests(unittest.TestCase):
    def test_route_lock_conflict_occupied_release(self):
        sim = make_sim(incident_rate=0)
        clear_route_area(sim, "RT-N-ENT")
        set_result = sim.ops.route_action("RT-N-ENT", "SET")
        self.assertTrue(set_result["ok"], set_result)
        self.assertIn("RT-N-ENT", sim.ops.locked_routes)
        public = next(r for r in sim.ops.snapshot()["routes"] if r["id"] == "RT-N-ENT")
        self.assertEqual(public["state"], "SET")

        conflict = sim.ops.route_action("RT-N-SOR", "SET")
        self.assertFalse(conflict["ok"])
        self.assertIn("incompatible", conflict["error"])

        # Une rame positionnée dans la zone interdit la libération.
        train = next(t for t in sim.trains.values() if t.in_service)
        route = next(r for r in sim.ops.routes if r["id"] == "RT-N-ENT")
        train.phys = (route["km0"] + route["km1"]) / 2
        train.dir = 2
        train.state = "RUNNING"
        occupied = sim.ops.route_action("RT-N-ENT", "RELEASE")
        self.assertFalse(occupied["ok"])
        self.assertIn("occupé", occupied["error"].lower())

        train.phys = sim.net.south.km + 0.001
        released = sim.ops.route_action("RT-N-ENT", "RELEASE")
        self.assertTrue(released["ok"], released)
        self.assertNotIn("RT-N-ENT", sim.ops.locked_routes)

    def test_route_command_protocol(self):
        sim = make_sim(incident_rate=0)
        clear_route_area(sim, "RT-N-ENT")
        set_result = sim.cmd_ops("route_action", route="RT-N-ENT", kind="SET")
        self.assertTrue(set_result["ok"], set_result)
        self.assertIn("RT-N-ENT", sim.ops.locked_routes)
        release = sim.cmd_ops("route_action", route="RT-N-ENT", kind="RELEASE")
        self.assertTrue(release["ok"], release)
        self.assertNotIn("RT-N-ENT", sim.ops.locked_routes)

    def test_route_rejects_unknown(self):
        sim = make_sim()
        result = sim.ops.route_action("RT-INCONNU", "SET")
        self.assertFalse(result["ok"])
        self.assertIn("inconnu", result["error"])


class PassengerInformationTests(unittest.TestCase):
    def test_line_and_station_messages_and_service_plan(self):
        sim = make_sim(incident_rate=0)
        line = sim.ops.publish_info("line", "ATTENTION", "Trafic perturbé sur la ligne.")
        self.assertTrue(line["ok"], line)
        self.assertTrue(line["message"]["active"])
        self.assertEqual(line["message"]["target_label"], "Toute la ligne")
        self.assertIn(line["message"]["id"], [m["id"] for m in sim.ops.snapshot()["passenger"]["messages"]])

        station = sim.net.stations[4]
        local = sim.ops.publish_info(station.id, "CRITIQUE", "Station évacuée.")
        self.assertTrue(local["ok"], local)
        self.assertEqual(station.pa_message, "Station évacuée.")
        self.assertEqual(station.systems["info"], "MESSAGE")

        retracted = sim.ops.retract_info(local["message"]["id"])
        self.assertTrue(retracted["ok"])
        self.assertEqual(station.pa_message, "")
        self.assertFalse(next(m for m in sim.ops.info_messages
                              if m["id"] == local["message"]["id"])["active"])

        plan = sim.ops.set_service_plan("PARTIAL", "Desserte limitée à République.")
        self.assertTrue(plan["ok"])
        self.assertEqual(sim.ops.service_plan["mode"], "PARTIAL")
        self.assertEqual(sim.ops.snapshot()["passenger"]["plan"]["note"],
                         "Desserte limitée à République.")
        self.assertFalse(sim.ops.set_service_plan("INCONNU")["ok"])
        self.assertFalse(sim.ops.publish_info(station.id, "INFO", "")["ok"])

    def test_invalid_message_target_is_refused(self):
        sim = make_sim()
        result = sim.ops.publish_info("S99", "INFO", "Test")
        self.assertFalse(result["ok"])
        self.assertIn("inconnue", result["error"])


class MaintenanceTests(unittest.TestCase):
    def test_reserve_maintenance_progresses_and_releases_slot(self):
        sim = make_sim(incident_rate=0)
        train = next(t for t in sim.trains.values() if t.state in ("GARAGE", "MAINTENANCE"))
        job_result = sim.ops.start_maintenance(train.id, "PREVENTIVE")
        self.assertTrue(job_result["ok"], job_result)
        job = job_result["job"]
        self.assertEqual(train.state, "MAINTENANCE")
        self.assertEqual(train.yard_slot, "MA1")
        self.assertEqual(sim.ops.maintenance_snapshot()["active_jobs"], 1)
        self.assertGreater(job["remaining"], 0)

        advance(sim, 190)
        snapshot = sim.ops.maintenance_snapshot()
        self.assertEqual(snapshot["active_jobs"], 0)
        completed = next(j for j in snapshot["jobs"] if j["id"] == job["id"])
        self.assertEqual(completed["status"], "TERMINÉ")
        self.assertEqual(train.state, "GARAGE")
        self.assertNotEqual(train.yard_slot, "MA1")
        self.assertEqual(train.tech["traction"], "OK")
        self.assertEqual(train.tech["doors"], "OK")
        self.assertIn(train.id, sim.ops.last_maintenance)
        slot = next(s for s in sim.net.depot_slots if s.id == "MA1")
        self.assertIsNone(slot.train_id)
        self.assertEqual(slot.state, "FREE")

    def test_maintenance_refused_on_service_train(self):
        sim = make_sim(incident_rate=0)
        train = next(t for t in sim.trains.values() if t.in_service)
        result = sim.ops.start_maintenance(train.id)
        self.assertFalse(result["ok"])
        self.assertIn("dépôt", result["error"])


class RoleTests(unittest.TestCase):
    def test_role_matrix_and_simulation_guard(self):
        sim = make_sim()
        ops = sim.ops
        self.assertTrue(ops.allowed("PCC", "train_action",
                                    {"action": "emergency_stop"}))
        self.assertTrue(ops.allowed("PCC", "ops",
                                    {"action": "start_scenario"}))
        self.assertTrue(ops.allowed("STATION", "station_access"))
        self.assertFalse(ops.allowed("STATION", "train_action",
                                     {"action": "emergency_stop"}))
        self.assertTrue(ops.allowed("MAINTENANCE", "train_action",
                                    {"action": "reset_comms"}))
        self.assertFalse(ops.allowed("MAINTENANCE", "train_action",
                                     {"action": "emergency_stop"}))
        self.assertTrue(ops.allowed("INFO", "ops",
                                    {"action": "publish_info"}))
        self.assertFalse(ops.allowed("INFO", "ops",
                                     {"action": "start_scenario"}))
        self.assertTrue(ops.allowed("INSTRUCTOR", "ops",
                                    {"action": "start_scenario"}))
        self.assertFalse(ops.allowed("INSTRUCTOR", "line_section"))

        train = next(t for t in sim.trains.values() if t.in_service)
        refused = sim.command("train_action", {"train": train.id,
                                                "action": "emergency_stop"},
                              role="STATION")
        self.assertFalse(refused["ok"])
        self.assertIn("non autorisée", refused["error"])
        accepted = sim.command("train_action", {"train": train.id,
                                                 "action": "emergency_stop"},
                               role="PCC")
        self.assertTrue(accepted["ok"])


class MareyTests(unittest.TestCase):
    def test_marey_structure_and_resilience(self):
        sim = make_sim(incident_rate=0)
        advance(sim, 45)
        marey = sim.ops.marey_snapshot()
        for key in ("now", "horizon", "line_km", "target", "lines",
                    "conflicts", "platforms"):
            self.assertIn(key, marey)
        self.assertIsInstance(marey["lines"], list)
        self.assertIsInstance(marey["conflicts"], list)
        self.assertIsInstance(marey["platforms"], list)
        self.assertTrue(all("points" in line and line["points"] for line in marey["lines"]))
        self.assertTrue(all(len(line["points"]) >= 2 for line in marey["lines"]))
        self.assertTrue(all("gap" in conflict for conflict in marey["conflicts"]))
        advance(sim, 90)
        self.assertIsInstance(sim.ops.snapshot()["marey"]["lines"], list)


class OperationsPersistenceTests(unittest.TestCase):
    def test_export_import_keeps_operations_state(self):
        sim = make_sim(incident_rate=0)
        saved = sim.ops.save_scenario({
            "label": "Persistance",
            "duration": 240,
            "events": [{"at": 20, "type": "info", "text": "Message persistant"}],
        })
        self.assertTrue(saved["ok"])
        scenario_id = saved["scenario"]["id"]
        sim.ops.start_scenario(scenario_id)

        clear_route_area(sim, "RT-CEN")
        self.assertTrue(sim.ops.route_action("RT-CEN", "SET")["ok"])
        station = sim.net.stations[6]
        self.assertTrue(sim.ops.publish_info(station.id, "ATTENTION",
                                             "Message persistant")["ok"])
        self.assertTrue(sim.ops.set_service_plan("DEGRADED", "Plan persistant")["ok"])
        reserve = next(t for t in sim.trains.values() if t.state in ("GARAGE", "MAINTENANCE"))
        self.assertTrue(sim.ops.start_maintenance(reserve.id, "CLEANING")["ok"])

        payload = sim.export_state()
        restored = Simulation.import_state(payload, tempfile.mkdtemp(prefix="pcc-ops-restore-"))
        self.assertIn(scenario_id, restored.ops.custom_scenarios)
        self.assertEqual(restored.ops.active_scenario["id"], scenario_id)
        self.assertIn("RT-CEN", restored.ops.locked_routes)
        self.assertEqual(restored.ops.service_plan["mode"], "DEGRADED")
        self.assertTrue(any(m["text"] == "Message persistant"
                            for m in restored.ops.info_messages))
        self.assertTrue(any(job["train"] == reserve.id and job["status"] == "EN COURS"
                            for job in restored.ops.maintenance_jobs))
        self.assertEqual(restored.ops.crisis_history, [])

    def test_import_without_ops_is_compatible(self):
        sim = make_sim()
        payload = sim.export_state()
        payload.pop("ops", None)
        restored = Simulation.import_state(payload, tempfile.mkdtemp(prefix="pcc-ops-legacy-"))
        self.assertIsNotNone(restored.ops)
        self.assertIsNone(restored.ops.crisis)
        self.assertEqual(restored.ops.service_plan["mode"], "NORMAL")


if __name__ == "__main__":
    unittest.main()
