"""Command line entry point.

Example:
  python -m engine --servers data/servers.json --requests data/requests.csv --out output/run.jsonl
"""

import argparse
import json
import logging
from pathlib import Path

from . import STRATEGIES, SimulationConfig, load_requests, load_servers, simulate, summarize, write_run_jsonl


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    ap = argparse.ArgumentParser(description="Run the load balancer simulation.")
    ap.add_argument("--servers", default="data/servers.json")
    ap.add_argument("--requests", default="data/requests.csv")
    ap.add_argument("--out", default="output/run.jsonl")
    ap.add_argument("--strategy", default="fastest", choices=STRATEGIES)
    ap.add_argument("--max-queue-length", type=int, default=None)
    ap.add_argument("--max-wait-ticks", type=int, default=None)
    args = ap.parse_args()

    servers = load_servers(Path(args.servers))
    requests = load_requests(Path(args.requests))
    config = SimulationConfig(
        strategy=args.strategy,
        max_queue_length=args.max_queue_length,
        max_wait_ticks=args.max_wait_ticks,
    )
    events = simulate(servers, requests, config)
    write_run_jsonl(Path(args.out), events)

    print(f"Wrote {len(events)} events to {args.out}")
    print(json.dumps(summarize(requests, events), indent=2))


if __name__ == "__main__":
    main()
