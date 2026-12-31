"""CacheLab command-line workbench. Run python cli.py --help."""
import argparse
import csv
from dataclasses import asdict
import json
from pathlib import Path
import sys

from cache_simulator import CacheConfig, CacheSimulator

ROOT = Path(__file__).resolve().parent
TRACE_DIR = ROOT / "traces"
ORGS = {"direct": "direct_mapped", "set": "set_associative", "full": "fully_associative"}
POLICIES = ("LRU", "FIFO", "Random")


def catalog():
    with (ROOT / "results/trace_inventory.csv").open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def trace_path(value):
    path = Path(value).expanduser()
    for candidate in (path, TRACE_DIR / value, ROOT / value):
        if candidate.is_file():
            return candidate
    raise ValueError(f"Trace not found: {value}. Use 'list' to see bundled traces.")


def make_config(args):
    config = CacheConfig(args.capacity, args.block, ORGS[args.org], args.ways, args.policy, args.seed)
    validate_config(config)
    return config


def validate_config(config):
    if config.capacity <= 0 or config.block_size <= 0:
        raise ValueError("Capacity and block size must be positive.")
    if config.capacity // config.block_size > 65536:
        raise ValueError("CLI limit is 65,536 cache lines.")
    CacheSimulator(config)


def events(path):
    with path.open(encoding="utf-8-sig") as f:
        for number, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                op, addr = line.split(",", 1)
                op, addr = op.strip().upper(), int(addr.strip(), 0)
                if op not in ("R", "W") or addr < 0:
                    raise ValueError()
            except ValueError as exc:
                raise ValueError(f"{path.name}, line {number}: expected R,0xADDRESS or W,0xADDRESS") from exc
            yield op, addr


def run_trace(path, config):
    validate_config(config)
    sim = CacheSimulator(config)
    for op, addr in events(path):
        sim.access(op, addr)
    return {"trace": path.name, **asdict(config), "sets": sim.num_sets,
            "effective_ways": sim.ways, **sim.statistics()}


def display(rows, output_format="table", export=None):
    if export:
        target = Path(export)
        with target.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else [])
            writer.writeheader()
            writer.writerows(rows)
        print(f"Saved CSV: {target}", file=sys.stderr)
    if output_format == "json":
        print(json.dumps(rows, indent=2))
        return
    if not rows:
        print("No rows.")
        return
    if "hit_rate" in rows[0]:
        print(f"{'Setting':<24} {'Accesses':>12} {'Hits':>12} {'Misses':>12} {'Hit %':>8} {'Miss %':>8}")
        print("-" * 80)
        for r in rows:
            label = r.get("setting", r["trace"])
            print(f"{label:<24.24} {r['total_accesses']:>12,} {r['hits']:>12,} "
                  f"{r['misses']:>12,} {100*r['hit_rate']:>8.2f} {100*r['miss_rate']:>8.2f}")
    else:
        for r in rows:
            print("  ".join(f"{k}={v}" for k, v in r.items()))


def add_config(parser):
    parser.add_argument("--capacity", type=int, default=16384, help="Capacity in bytes")
    parser.add_argument("--block", type=int, default=32, help="Block size in bytes")
    parser.add_argument("--org", choices=ORGS, default="set")
    parser.add_argument("--ways", type=int, default=4)
    parser.add_argument("--policy", choices=POLICIES, default="LRU")
    parser.add_argument("--seed", type=int, default=7)


def add_output(parser):
    parser.add_argument("--format", choices=("table", "json"), default="table")
    parser.add_argument("--csv", metavar="FILE", help="Write results to a CSV file")


def sweep_configs(base, factor):
    changes = {
        "capacity": [(str(v), {"capacity": v}) for v in (4096, 16384, 65536, 262144)],
        "block": [(str(v), {"block_size": v}) for v in (16, 32, 64, 128)],
        "ways": [(str(v), {"organization": "set_associative", "associativity": v}) for v in (1, 2, 4, 8)],
        "policy": [(v, {"replacement": v}) for v in POLICIES],
    }
    if factor == "ways":
        changes["ways"].append(("full", {"organization": "fully_associative"}))
    return [(label, CacheConfig(**{**asdict(base), **change})) for label, change in changes[factor]]


def execute(args):
    if args.command == "list":
        rows = catalog()
        if args.format == "json":
            print(json.dumps(rows, indent=2))
        else:
            for row in rows:
                print(f"{row['trace_file']:<30} {int(row['trace_length']):>10,} accesses  {row['scope']}")
        return
    path = trace_path(args.trace)
    config = make_config(args)
    if args.command == "run":
        rows = [run_trace(path, config)]
    elif args.command == "compare":
        choices = [
            ("direct", {"organization": "direct_mapped"}),
            ("2-way", {"organization": "set_associative", "associativity": 2}),
            ("4-way", {"organization": "set_associative", "associativity": 4}),
            ("8-way", {"organization": "set_associative", "associativity": 8}),
            ("full", {"organization": "fully_associative"}),
        ]
        if args.by == "policy":
            choices = [(p, {"replacement": p}) for p in POLICIES]
        rows = [dict(setting=label, **run_trace(path, CacheConfig(**{**asdict(config), **change})))
                for label, change in choices]
    elif args.command == "sweep":
        rows = [dict(setting=label, **run_trace(path, c)) for label, c in sweep_configs(config, args.factor)]
    elif args.command == "inspect":
        if not 1 <= args.limit <= 10000:
            raise ValueError("Inspection limit must be between 1 and 10,000.")
        sim = CacheSimulator(config)
        rows = []
        for op, addr in events(path):
            block = addr // config.block_size
            hit = sim.access(op, addr)
            rows.append(dict(step=len(rows) + 1, op=op, address=hex(addr), block=block,
                             set=block % sim.num_sets, tag=block // sim.num_sets,
                             outcome="HIT" if hit else "MISS"))
            if len(rows) >= args.limit:
                break
        if args.format == "json" or args.csv:
            display(rows, args.format, args.csv)
        else:
            print(f"{'Step':>5} {'Op':<3} {'Address':<18} {'Block':>12} {'Set':>7} {'Tag':>12} Outcome")
            for r in rows:
                print(f"{r['step']:>5} {r['op']:<3} {r['address']:<18} {r['block']:>12} "
                      f"{r['set']:>7} {r['tag']:>12} {r['outcome']}")
        return
    display(rows, args.format, args.csv)


def parser():
    p = argparse.ArgumentParser(description="CacheLab terminal workbench")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("shell", help="Open the interactive menu")
    ls = sub.add_parser("list", help="List bundled workload traces")
    ls.add_argument("--format", choices=("table", "json"), default="table")
    for name, help_text in (("run", "Run a cache simulation"), ("compare", "Compare organizations or policies"),
                           ("sweep", "Sweep a cache parameter"), ("inspect", "Inspect address mappings")):
        cmd = sub.add_parser(name, help=help_text)
        cmd.add_argument("trace", help="Bundled trace filename or path to a trace")
        add_config(cmd)
        add_output(cmd)
        if name == "compare":
            cmd.add_argument("--by", choices=("organization", "policy"), default="organization")
        elif name == "sweep":
            cmd.add_argument("--factor", choices=("capacity", "block", "ways", "policy"), required=True)
        elif name == "inspect":
            cmd.add_argument("--limit", type=int, default=20)
    return p


def ask(prompt, default):
    answer = input(f"{prompt} [{default}]: ").strip()
    return answer or str(default)


def shell():
    print("\nCacheLab CLI  |  Interactive workbench")
    while True:
        print("\n1 List traces\n2 Run simulation\n3 Compare configurations\n4 Parameter sweep\n5 Inspect trace\n0 Exit")
        choice = input("Choose: ").strip()
        if choice == "0":
            return
        if choice == "1":
            execute(argparse.Namespace(command="list", format="table"))
            continue
        if choice not in ("2", "3", "4", "5"):
            print("Choose a number from the menu.")
            continue
        try:
            trace = ask("Trace filename or path", "array_n50000.trace")
            options = [trace]
            for flag, prompt, default in (("--capacity", "Capacity bytes", 16384), ("--block", "Block bytes", 32),
                                          ("--org", "Organization direct/set/full", "set"),
                                          ("--ways", "Ways", 4), ("--policy", "LRU/FIFO/Random", "LRU"),
                                          ("--seed", "Random seed", 7)):
                options.extend([flag, ask(prompt, default)])
            command = {"2": "run", "3": "compare", "4": "sweep", "5": "inspect"}[choice]
            if choice == "3":
                options.extend(["--by", ask("Compare organization/policy", "organization")])
            if choice == "4":
                options.extend(["--factor", ask("Factor capacity/block/ways/policy", "capacity")])
            if choice == "5":
                options.extend(["--limit", ask("References to inspect", 20)])
            if choice != "5":
                target = input("CSV output path (Enter to skip): ").strip()
                if target:
                    options.extend(["--csv", target])
            # Parse errors should return to the menu.
            try:
                args = parser().parse_args([command, *options])
            except SystemExit:
                continue
            execute(args)
        except (OSError, ValueError) as exc:
            print(f"Error: {exc}", file=sys.stderr)


def main():
    p = parser()
    args = p.parse_args()
    try:
        if args.command == "shell":
            shell()
        else:
            execute(args)
    except (OSError, ValueError) as exc:
        p.exit(2, f"Error: {exc}\n")
    except (KeyboardInterrupt, EOFError):
        print("\nExiting CacheLab.", file=sys.stderr)
        sys.exit(130)


if __name__ == "__main__":
    main()
