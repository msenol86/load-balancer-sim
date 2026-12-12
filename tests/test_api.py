"""API tests. Run with:  python -m unittest discover -s tests -v"""

import json
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from api.main import DEFAULT_SERVERS_FILE, PROJECT_ROOT, app, get_requests_file, get_run_file, get_servers_file
from engine import SimServer, load_requests, simulate
from engine.loader import load_servers, save_servers


class HealthEndpointTest(unittest.TestCase):
    def test_health_returns_ok(self):
        client = TestClient(app)
        response = client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})


# --- /servers ---------------------------------------------------------------


class ServersBaseTestCase(unittest.TestCase):
    """Points the API at a temporary servers.json, so tests never touch data/servers.json."""

    servers = [
        SimServer(id="s1", cpu_units_per_tick=10, mem_mb=1024, rate_limit_per_sec=2),
        SimServer(id="s2", cpu_units_per_tick=5, mem_mb=512, rate_limit_per_sec=0),
    ]

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.servers_file = Path(self.tmp_dir.name) / "servers.json"
        save_servers(self.servers_file, self.servers)
        app.dependency_overrides[get_servers_file] = lambda: self.servers_file
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.tmp_dir.cleanup()


class ListServers(ServersBaseTestCase):
    def test_returns_all_servers_in_file_order(self):
        response = self.client.get("/api/servers")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            [
                {"id": "s1", "cpu_units_per_tick": 10, "mem_mb": 1024, "rate_limit_per_sec": 2},
                {"id": "s2", "cpu_units_per_tick": 5, "mem_mb": 512, "rate_limit_per_sec": 0},
            ],
        )


class ListServersEmpty(ServersBaseTestCase):
    servers = []

    def test_returns_empty_list_when_file_has_no_servers(self):
        response = self.client.get("/api/servers")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])


class CreateServer(ServersBaseTestCase):
    NEW_SERVER = {"id": "s3", "cpu_units_per_tick": 8, "mem_mb": 2048, "rate_limit_per_sec": 3}

    def test_creates_server_and_saves_it(self):
        response = self.client.post("/api/servers", json=self.NEW_SERVER)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json(), self.NEW_SERVER)
        saved_ids = [server.id for server in load_servers(self.servers_file)]
        self.assertEqual(saved_ids, ["s1", "s2", "s3"])


class CreateServerDraining(ServersBaseTestCase):
    def test_accepts_rate_limit_zero(self):
        draining = {"id": "s3", "cpu_units_per_tick": 8, "mem_mb": 2048, "rate_limit_per_sec": 0}
        response = self.client.post("/api/servers", json=draining)
        self.assertEqual(response.status_code, 201)


class CreateServerDuplicateId(ServersBaseTestCase):
    def test_returns_409_and_leaves_file_unchanged(self):
        file_before = self.servers_file.read_text(encoding="utf-8")
        duplicate = {"id": "s1", "cpu_units_per_tick": 1, "mem_mb": 1, "rate_limit_per_sec": 1}
        response = self.client.post("/api/servers", json=duplicate)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), {"detail": "Server 's1' already exists"})
        self.assertEqual(self.servers_file.read_text(encoding="utf-8"), file_before)


class CreateServerInvalid(ServersBaseTestCase):
    def test_returns_422_for_each_broken_rule_and_leaves_file_unchanged(self):
        file_before = self.servers_file.read_text(encoding="utf-8")
        invalid = {"id": "", "cpu_units_per_tick": 0, "mem_mb": 512, "rate_limit_per_sec": -1}
        response = self.client.post("/api/servers", json=invalid)
        self.assertEqual(response.status_code, 422)
        broken_fields = sorted(error["loc"][-1] for error in response.json()["detail"])
        self.assertEqual(broken_fields, ["cpu_units_per_tick", "id", "rate_limit_per_sec"])
        self.assertEqual(self.servers_file.read_text(encoding="utf-8"), file_before)


class UpdateServer(ServersBaseTestCase):
    NEW_SETTINGS = {"cpu_units_per_tick": 20, "mem_mb": 4096, "rate_limit_per_sec": 0}

    def test_updates_server_and_keeps_its_position(self):
        response = self.client.put("/api/servers/s1", json=self.NEW_SETTINGS)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"id": "s1", **self.NEW_SETTINGS})
        saved = load_servers(self.servers_file)
        self.assertEqual([server.id for server in saved], ["s1", "s2"])
        self.assertEqual(saved[0].model_dump(), {"id": "s1", **self.NEW_SETTINGS})
        self.assertEqual(saved[1], self.servers[1])  # s2 untouched


class UpdateServerNotFound(ServersBaseTestCase):
    def test_returns_404_and_leaves_file_unchanged(self):
        file_before = self.servers_file.read_text(encoding="utf-8")
        settings = {"cpu_units_per_tick": 1, "mem_mb": 1, "rate_limit_per_sec": 1}
        response = self.client.put("/api/servers/s9", json=settings)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"detail": "Server 's9' not found"})
        self.assertEqual(self.servers_file.read_text(encoding="utf-8"), file_before)


class UpdateServerIgnoresIdInBody(ServersBaseTestCase):
    def test_id_always_comes_from_the_url(self):
        # An "id" field in the body is not part of UpdateSimServer, so Pydantic ignores it
        settings_with_id = {"id": "s9", "cpu_units_per_tick": 1, "mem_mb": 1, "rate_limit_per_sec": 1}
        response = self.client.put("/api/servers/s1", json=settings_with_id)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], "s1")
        self.assertEqual([server.id for server in load_servers(self.servers_file)], ["s1", "s2"])


class UpdateServerInvalid(ServersBaseTestCase):
    def test_returns_422_and_leaves_file_unchanged(self):
        file_before = self.servers_file.read_text(encoding="utf-8")
        invalid = {"cpu_units_per_tick": 0, "mem_mb": 512, "rate_limit_per_sec": 1}
        response = self.client.put("/api/servers/s1", json=invalid)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.servers_file.read_text(encoding="utf-8"), file_before)


class DeleteServer(ServersBaseTestCase):
    def test_deletes_server_and_keeps_the_others(self):
        response = self.client.delete("/api/servers/s1")
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")
        self.assertEqual(load_servers(self.servers_file), [self.servers[1]])


class DeleteLastServer(ServersBaseTestCase):
    def test_deleting_every_server_leaves_an_empty_list(self):
        self.client.delete("/api/servers/s1")
        self.client.delete("/api/servers/s2")
        self.assertEqual(self.client.get("/api/servers").json(), [])


class DeleteServerNotFound(ServersBaseTestCase):
    def test_returns_404_and_leaves_file_unchanged(self):
        file_before = self.servers_file.read_text(encoding="utf-8")
        response = self.client.delete("/api/servers/s9")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"detail": "Server 's9' not found"})
        self.assertEqual(self.servers_file.read_text(encoding="utf-8"), file_before)


class ResetServers(ServersBaseTestCase):
    NEW_SERVER = {"id": "s3", "cpu_units_per_tick": 8, "mem_mb": 2048, "rate_limit_per_sec": 3}

    def test_creates_and_resets_default_servers(self):
        # Add a server first, so the file differs from the defaults
        response = self.client.post("/api/servers", json=self.NEW_SERVER)
        self.assertEqual(response.status_code, 201)
        saved_ids = [server.id for server in load_servers(self.servers_file)]
        self.assertEqual(saved_ids, ["s1", "s2", "s3"])

        # Reset: the file must contain exactly the default servers again
        response = self.client.post("/api/servers/reset")
        self.assertEqual(response.status_code, 200)
        default_servers = load_servers(DEFAULT_SERVERS_FILE)
        self.assertEqual(response.json(), [server.model_dump() for server in default_servers])
        self.assertEqual(load_servers(self.servers_file), default_servers)


# --- /requests --------------------------------------------------------------


class ListRequestsTest(unittest.TestCase):
    requests_file = PROJECT_ROOT / "data" / "requests.csv"

    def setUp(self):
        app.dependency_overrides[get_requests_file] = lambda: self.requests_file
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()

    def test_returns_all_requests_in_file_order(self):
        response = self.client.get("/api/requests")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([request["request_id"] for request in response.json()], ["r1", "r2", "r3", "r4"])
        self.assertEqual(response.json()[0], {"request_id": "r1", "t": 0, "work_units": 20, "mem_mb": 200, "seq": 0})


# --- /simulations -----------------------------------------------------------


class SimulationBaseTestCase(unittest.TestCase):
    """Runs simulations on the company's default servers and requests.csv.

    servers.json and run.jsonl are temporary files. requests.csv is the real one: the API only reads it.
    """

    servers = load_servers(DEFAULT_SERVERS_FILE)
    requests_file = PROJECT_ROOT / "data" / "requests.csv"

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.servers_file = Path(self.tmp_dir.name) / "servers.json"
        self.run_file = Path(self.tmp_dir.name) / "output" / "run.jsonl"
        save_servers(self.servers_file, self.servers)
        app.dependency_overrides[get_servers_file] = lambda: self.servers_file
        app.dependency_overrides[get_requests_file] = lambda: self.requests_file
        app.dependency_overrides[get_run_file] = lambda: self.run_file
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.tmp_dir.cleanup()

    def run_file_events(self) -> list[dict]:
        return [json.loads(line) for line in self.run_file.read_text(encoding="utf-8").splitlines()]


class RunSimulation(SimulationBaseTestCase):
    def test_writes_run_jsonl_and_returns_summary(self):
        response = self.client.post("/api/simulations")  # no body: default config
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "total_requests": 4,
                "started": 4,
                "finished": 4,
                "dropped": 0,
                "avg_wait_ticks": 0.25,
                "p50_wait_ticks": 0,
                "p95_wait_ticks": 1,
                "max_wait_ticks": 1,
                "makespan_ticks": 4,
            },
        )
        expected_events = simulate(self.servers, load_requests(self.requests_file))
        self.assertEqual(self.run_file_events(), expected_events)


class RunSimulationTwice(SimulationBaseTestCase):
    def test_rerun_writes_identical_run_jsonl(self):
        self.client.post("/api/simulations")
        first_run = self.run_file.read_bytes()
        self.client.post("/api/simulations")
        self.assertEqual(self.run_file.read_bytes(), first_run)


class RunSimulationWithConfig(SimulationBaseTestCase):
    def test_config_from_body_is_used(self):
        # With no queue, r3 (arrives at tick 1 while both servers are busy) is dropped
        response = self.client.post("/api/simulations", json={"strategy": "round_robin", "max_queue_length": 0})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["dropped"], 1)
        drops = [e for e in self.run_file_events() if e["event"] == "REQUEST_DROPPED"]
        self.assertEqual(drops, [{"t": 1, "event": "REQUEST_DROPPED", "request_id": "r3", "reason": "queue_full"}])


class RunSimulationUsesCurrentServers(SimulationBaseTestCase):
    def test_server_changes_affect_the_next_run(self):
        self.client.delete("/api/servers/s2")
        self.client.post("/api/simulations")
        used_servers = {e["server_id"] for e in self.run_file_events() if e["event"] == "REQUEST_STARTED"}
        self.assertEqual(used_servers, {"s1"})


class RunSimulationInvalidConfig(SimulationBaseTestCase):
    def test_returns_422_and_writes_nothing(self):
        response = self.client.post("/api/simulations", json={"strategy": "nope"})
        self.assertEqual(response.status_code, 422)
        self.assertFalse(self.run_file.exists())


class RunSimulationNoServers(SimulationBaseTestCase):
    servers = []

    def test_returns_400_and_writes_nothing(self):
        response = self.client.post("/api/simulations")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {"detail": "No servers configured: add a server or reset the servers first"})
        self.assertFalse(self.run_file.exists())


class GetLatestRun(SimulationBaseTestCase):
    def test_returns_the_run_jsonl_file(self):
        self.client.post("/api/simulations")
        response = self.client.get("/api/simulations/latest")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, self.run_file.read_bytes())
        self.assertTrue(response.headers["content-type"].startswith("application/x-ndjson"))
        self.assertIn('filename="run.jsonl"', response.headers["content-disposition"])


class GetLatestRunBeforeAnyRun(SimulationBaseTestCase):
    def test_returns_404(self):
        response = self.client.get("/api/simulations/latest")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(
            response.json(), {"detail": "No simulation has been run yet: call POST /api/simulations first"}
        )


if __name__ == "__main__":
    unittest.main()
