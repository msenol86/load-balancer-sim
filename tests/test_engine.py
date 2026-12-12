"""Engine tests. Run with:  python -m unittest discover -s tests -v"""

import json
import random
import tempfile
import unittest
from pathlib import Path

from engine import SimRequest, SimServer, SimulationConfig, load_requests, load_servers, simulate, write_run_jsonl
from engine.loader import parse_servers, save_servers
from tools import validate_run

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


def run_validator(servers, requests, events):
    """Write the inputs and output to disk and check them with the provided validator."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        save_servers(tmp / "servers.json", servers)
        with (tmp / "requests.csv").open("w", encoding="utf-8", newline="") as f:
            f.write("t,request_id,work_units,mem_mb\n")
            for r in requests:
                f.write(f"{r.t},{r.request_id},{r.work_units},{r.mem_mb}\n")
        write_run_jsonl(tmp / "run.jsonl", events)

        _, v_servers = validate_run.load_servers(tmp / "servers.json")
        v_requests = validate_run.load_requests(tmp / "requests.csv")
        v_events = validate_run.parse_run_jsonl(tmp / "run.jsonl")
        ok, issues, _ = validate_run.validate(v_servers, v_requests, v_events)
        return ok, [i.msg for i in issues if i.level == "ERROR"]


def req(rid: str, t: int, work: int, mem: int, seq: int) -> SimRequest:
    return SimRequest(request_id=rid, t=t, work_units=work, mem_mb=mem, seq=seq)


# --- Sample data ------------------------------------------------------------


class SampleDataBaseTestCase(unittest.TestCase):
    def setUp(self):
        # servers-default.json is the company's original file. The API never changes it,
        # unlike data/servers.json, so these tests always get the same input.
        self.servers = load_servers(DATA / "servers-default.json")
        self.requests = load_requests(DATA / "requests.csv")


class SampleDataMatchesProvidedSample(SampleDataBaseTestCase):
    def test_matches_provided_sample_run(self):
        events = simulate(self.servers, self.requests)
        sample = ROOT.parent / "load-balancer-test-data" / "run.jsonl"
        if not sample.exists():
            self.skipTest("provided sample run.jsonl not found")
        expected = [json.loads(line) for line in sample.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertCountEqual(events, expected)  # same events, order ignored


class SampleDataPassesValidator(SampleDataBaseTestCase):
    def test_passes_validator_with_every_strategy(self):
        for strategy in ("fastest", "best_fit", "round_robin"):
            with self.subTest(strategy=strategy):
                events = simulate(self.servers, self.requests, SimulationConfig(strategy=strategy))
                ok, errors = run_validator(self.servers, self.requests, events)
                self.assertTrue(ok, errors)


class SampleDataIsDeterministic(SampleDataBaseTestCase):
    def test_deterministic(self):
        first = simulate(self.servers, self.requests)
        for _ in range(5):
            self.assertEqual(simulate(self.servers, self.requests), first)


# --- Overload handling ------------------------------------------------------


class OverloadBaseTestCase(unittest.TestCase):
    def setUp(self):
        self.servers = [SimServer(id="s1", cpu_units_per_tick=10, mem_mb=512, rate_limit_per_sec=1)]

    @staticmethod
    def dropped(events) -> dict:
        """request_id -> drop reason, for every REQUEST_DROPPED event."""
        return {e["request_id"]: e["reason"] for e in events if e["event"] == "REQUEST_DROPPED"}


class OverloadDropsTooLargeRequest(OverloadBaseTestCase):
    def test_request_too_large_for_every_server_is_dropped(self):
        events = simulate(self.servers, [req("big", 0, 10, 4096, 0)])
        self.assertEqual(self.dropped(events), {"big": "no_server_fits"})


class OverloadDropsInvalidRequest(OverloadBaseTestCase):
    def test_invalid_request_is_dropped(self):
        events = simulate(self.servers, [req("zero", 0, 0, 100, 0)])
        self.assertEqual(self.dropped(events), {"zero": "invalid_request"})


class OverloadQueueFullDropsNewest(OverloadBaseTestCase):
    MAX_QUEUE_LENGTH = 1

    def test_queue_full_drops_newest(self):
        requests = [req(f"r{i}", 0, 10, 100, i) for i in range(4)]
        events = simulate(self.servers, requests, SimulationConfig(max_queue_length=self.MAX_QUEUE_LENGTH))
        # r0 starts, r1 waits, r2 and r3 don't fit in the queue
        self.assertEqual(self.dropped(events), {"r2": "queue_full", "r3": "queue_full"})


class OverloadZeroQueueDropsInsteadOfWaiting(OverloadBaseTestCase):
    MAX_QUEUE_LENGTH = 0

    def test_zero_queue_means_drop_instead_of_wait(self):
        requests = [req("a", 0, 10, 100, 0), req("b", 0, 10, 100, 1)]
        events = simulate(self.servers, requests, SimulationConfig(max_queue_length=self.MAX_QUEUE_LENGTH))
        self.assertEqual(self.dropped(events), {"b": "queue_full"})


class OverloadTimeout(OverloadBaseTestCase):
    MAX_WAIT_TICKS = 3
    # "waits" arrives at tick 0 and is dropped once it has waited MORE than MAX_WAIT_TICKS
    EXPECTED_DROP_TICK = MAX_WAIT_TICKS + 1

    def test_timeout(self):
        requests = [req("long", 0, 100, 100, 0), req("waits", 0, 10, 100, 1)]
        events = simulate(self.servers, requests, SimulationConfig(max_wait_ticks=self.MAX_WAIT_TICKS))
        # "long" holds s1 for 10 ticks, so "waits" can never start in time
        self.assertEqual(self.dropped(events), {"waits": "timeout"})
        drop = next(e for e in events if e["event"] == "REQUEST_DROPPED")
        self.assertEqual(drop["t"], self.EXPECTED_DROP_TICK)


class OverloadNoHeadOfLineBlocking(OverloadBaseTestCase):
    EXPECTED_START_TICK = 0  # "tiny" starts the moment it arrives

    def test_small_request_is_not_blocked_by_large_one_ahead(self):
        servers = [
            SimServer(id="big", cpu_units_per_tick=10, mem_mb=1024, rate_limit_per_sec=1),
            SimServer(id="small", cpu_units_per_tick=10, mem_mb=256, rate_limit_per_sec=1),
        ]
        requests = [
            req("first", 0, 50, 1000, 0),  # takes "big"
            req("large", 0, 10, 1000, 1),  # must wait for "big"
            req("tiny", 0, 10, 100, 2),  # can use "small" right away
        ]
        events = simulate(servers, requests)
        tiny_start = next(e for e in events if e["event"] == "REQUEST_STARTED" and e["request_id"] == "tiny")
        self.assertEqual(tiny_start["t"], self.EXPECTED_START_TICK)
        self.assertEqual(tiny_start["server_id"], "small")


# --- Draining servers (rate_limit_per_sec = 0) ------------------------------


class DrainingServerBaseTestCase(unittest.TestCase):
    def setUp(self):
        self.servers = [
            SimServer(id="active", cpu_units_per_tick=10, mem_mb=512, rate_limit_per_sec=1),
            SimServer(id="draining", cpu_units_per_tick=10, mem_mb=2048, rate_limit_per_sec=0),
        ]


class DrainingServerIsNeverUsed(DrainingServerBaseTestCase):
    def test_draining_server_starts_no_requests(self):
        requests = [req(f"r{i}", 0, 10, 100, i) for i in range(5)]
        events = simulate(self.servers, requests)
        used_servers = {e["server_id"] for e in events if e["event"] == "REQUEST_STARTED"}
        self.assertEqual(used_servers, {"active"})
        ok, errors = run_validator(self.servers, requests, events)
        self.assertTrue(ok, errors)


class DrainingServerOnlyFitIsDropped(DrainingServerBaseTestCase):
    def test_request_that_fits_only_draining_server_is_dropped(self):
        # 1024 MB fits only "draining"; without the drop it would wait forever
        events = simulate(self.servers, [req("big", 0, 10, 1024, 0)])
        drops = {e["request_id"]: e["reason"] for e in events if e["event"] == "REQUEST_DROPPED"}
        self.assertEqual(drops, {"big": "no_server_fits"})


class DrainingServerCanBeLoaded(DrainingServerBaseTestCase):
    def test_loader_accepts_rate_limit_zero(self):
        data = {"servers": [{"id": "d", "cpu_units_per_tick": 5, "mem_mb": 256, "rate_limit_per_sec": 0}]}
        self.assertEqual(parse_servers(data)[0].rate_limit_per_sec, 0)

    def test_loader_rejects_negative_rate_limit(self):
        data = {"servers": [{"id": "d", "cpu_units_per_tick": 5, "mem_mb": 256, "rate_limit_per_sec": -1}]}
        with self.assertRaises(ValueError):
            parse_servers(data)


# --- Randomized scenarios ---------------------------------------------------


class RandomizedValidatorTest(unittest.TestCase):
    """Generate many random scenarios and check every run with the provided validator."""

    def test_random_scenarios(self):
        rng = random.Random(42)  # fixed seed: the test itself is deterministic
        configs = [
            SimulationConfig(),
            SimulationConfig(strategy="best_fit"),
            SimulationConfig(strategy="round_robin"),
            SimulationConfig(max_queue_length=3),
            SimulationConfig(max_wait_ticks=5),
            SimulationConfig(strategy="round_robin", max_queue_length=0),
        ]
        for scenario in range(40):
            servers = [
                SimServer(
                    id=f"s{i}",
                    cpu_units_per_tick=rng.randint(1, 20),
                    mem_mb=rng.choice([256, 512, 1024, 2048]),
                    rate_limit_per_sec=rng.randint(1, 3),
                )
                for i in range(rng.randint(1, 5))
            ]
            requests = [
                req(f"r{i}", rng.randint(0, 30), rng.randint(1, 60), rng.choice([64, 128, 300, 700, 1500, 3000]), i)
                for i in range(rng.randint(1, 60))
            ]
            for config in configs:
                with self.subTest(scenario=scenario, config=config):
                    events = simulate(servers, requests, config)
                    ok, errors = run_validator(servers, requests, events)
                    self.assertTrue(ok, errors[:5])
                    self.assertEqual(simulate(servers, requests, config), events)


if __name__ == "__main__":
    unittest.main()
