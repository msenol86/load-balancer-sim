"""API tests. Run with:  python -m unittest discover -s tests -v"""

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from api.main import DEFAULT_SERVERS_FILE, app, get_servers_file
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


class UpdateServer(ServersBaseTestCase):
    NEW_SETTINGS = {"cpu_units_per_tick": 20, "mem_mb": 4096, "rate_limit_per_sec": 0}

    def test_updates_server_and_keeps_its_position(self):
        response = self.client.put("/servers/s1", json=self.NEW_SETTINGS)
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
        response = self.client.put("/servers/s9", json=settings)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"detail": "Server 's9' not found"})
        self.assertEqual(self.servers_file.read_text(encoding="utf-8"), file_before)


class UpdateServerIgnoresIdInBody(ServersBaseTestCase):
    def test_id_always_comes_from_the_url(self):
        # An "id" field in the body is not part of UpdateSimServer, so Pydantic ignores it
        settings_with_id = {"id": "s9", "cpu_units_per_tick": 1, "mem_mb": 1, "rate_limit_per_sec": 1}
        response = self.client.put("/servers/s1", json=settings_with_id)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], "s1")
        self.assertEqual([server.id for server in load_servers(self.servers_file)], ["s1", "s2"])


class UpdateServerInvalid(ServersBaseTestCase):
    def test_returns_422_and_leaves_file_unchanged(self):
        file_before = self.servers_file.read_text(encoding="utf-8")
        invalid = {"cpu_units_per_tick": 0, "mem_mb": 512, "rate_limit_per_sec": 1}
        response = self.client.put("/servers/s1", json=invalid)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.servers_file.read_text(encoding="utf-8"), file_before)


class DeleteServer(ServersBaseTestCase):
    def test_deletes_server_and_keeps_the_others(self):
        response = self.client.delete("/servers/s1")
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")
        self.assertEqual(load_servers(self.servers_file), [self.servers[1]])


class DeleteLastServer(ServersBaseTestCase):
    def test_deleting_every_server_leaves_an_empty_list(self):
        self.client.delete("/servers/s1")
        self.client.delete("/servers/s2")
        self.assertEqual(self.client.get("/servers").json(), [])


class DeleteServerNotFound(ServersBaseTestCase):
    def test_returns_404_and_leaves_file_unchanged(self):
        file_before = self.servers_file.read_text(encoding="utf-8")
        response = self.client.delete("/servers/s9")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"detail": "Server 's9' not found"})
        self.assertEqual(self.servers_file.read_text(encoding="utf-8"), file_before)


class ResetServers(ServersBaseTestCase):
    NEW_SERVER = {"id": "s3", "cpu_units_per_tick": 8, "mem_mb": 2048, "rate_limit_per_sec": 3}

    def test_creates_and_resets_default_servers(self):
        # Add a server first, so the file differs from the defaults
        response = self.client.post("/servers", json=self.NEW_SERVER)
        self.assertEqual(response.status_code, 201)
        saved_ids = [server.id for server in load_servers(self.servers_file)]
        self.assertEqual(saved_ids, ["s1", "s2", "s3"])

        # Reset: the file must contain exactly the default servers again
        response = self.client.post("/servers/reset")
        self.assertEqual(response.status_code, 200)
        default_servers = load_servers(DEFAULT_SERVERS_FILE)
        self.assertEqual(response.json(), [server.model_dump() for server in default_servers])
        self.assertEqual(load_servers(self.servers_file), default_servers)


if __name__ == "__main__":
    unittest.main()
