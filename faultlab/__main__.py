"""Command line: python -m faultlab <list|status|inject NAME|clear|verify [NAME...]>."""

import argparse

from faultlab import control
from faultlab.scenarios import SCENARIOS


def main() -> int:
    parser = argparse.ArgumentParser(prog="faultlab", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="show the available scenarios")
    commands.add_parser("status", help="show which faults are on")
    commands.add_parser("clear", help="switch every fault off")
    inject = commands.add_parser("inject", help="stage an incident")
    inject.add_argument("scenario", choices=sorted(SCENARIOS))
    verify = commands.add_parser("verify", help="check each scenario shows up in telemetry")
    verify.add_argument("scenarios", nargs="*", metavar="scenario")
    args = parser.parse_args()

    if args.command == "list":
        for scenario in SCENARIOS.values():
            print(f"{scenario.name:26} {scenario.service:10} {scenario.root_cause}")
    elif args.command == "status":
        for service, faults in control.status().items():
            print(f"{service:10} {faults or 'healthy'}")
    elif args.command == "clear":
        control.clear()
        print("All faults cleared.")
    elif args.command == "inject":
        scenario = control.inject(args.scenario)
        print(f"Injected {scenario.name}. Run 'python -m faultlab clear' to recover.")
    else:
        from faultlab.verify import run

        unknown = set(args.scenarios) - set(SCENARIOS)
        if unknown:
            parser.error(f"unknown scenario: {', '.join(sorted(unknown))}")
        return run(args.scenarios or list(SCENARIOS))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
