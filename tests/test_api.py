"""API tests. Run with:  python -m unittest discover -s tests -v"""

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from api.main import app, get_servers_file
from engine import SimServer
from engine.loader import load_servers, save_servers


class HealthEndpointTest(unittest.TestCase):
    def test_health_returns_ok(self):
        client = TestClient(app)
        response = client.get("/health")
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
        response = self.client.get("/servers")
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
        response = self.client.get("/servers")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])


class CreateServer(ServersBaseTestCase):
    NEW_SERVER = {"id": "s3", "cpu_units_per_tick": 8, "mem_mb": 2048, "rate_limit_per_sec": 3}

    def test_creates_server_and_saves_it(self):
        response = self.client.post("/servers", json=self.NEW_SERVER)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json(), self.NEW_SERVER)
        saved_ids = [server.id for server in load_servers(self.servers_file)]
        self.assertEqual(saved_ids, ["s1", "s2", "s3"])


class CreateServerDraining(ServersBaseTestCase):
    def test_accepts_rate_limit_zero(self):
        draining = {"id": "s3", "cpu_units_per_tick": 8, "mem_mb": 2048, "rate_limit_per_sec": 0}
        response = self.client.post("/servers", json=draining)
        self.assertEqual(response.status_code, 201)


class CreateServerDuplicateId(ServersBaseTestCase):
    def test_returns_409_and_leaves_file_unchanged(self):
        file_before = self.servers_file.read_text(encoding="utf-8")
        duplicate = {"id": "s1", "cpu_units_per_tick": 1, "mem_mb": 1, "rate_limit_per_sec": 1}
        response = self.client.post("/servers", json=duplicate)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), {"detail": "Server 's1' already exists"})
        self.assertEqual(self.servers_file.read_text(encoding="utf-8"), file_before)


class CreateServerInvalid(ServersBaseTestCase):
    def test_returns_422_for_each_broken_rule_and_leaves_file_unchanged(self):
        file_before = self.servers_file.read_text(encoding="utf-8")
        invalid = {"id": "", "cpu_units_per_tick": 0, "mem_mb": 512, "rate_limit_per_sec": -1}
        response = self.client.post("/servers", json=invalid)
        self.assertEqual(response.status_code, 422)
        broken_fields = sorted(error["loc"][-1] for error in response.json()["detail"])
        self.assertEqual(broken_fields, ["cpu_units_per_tick", "id", "rate_limit_per_sec"])
        self.assertEqual(self.servers_file.read_text(encoding="utf-8"), file_before)


if __name__ == "__main__":
    unittest.main()
