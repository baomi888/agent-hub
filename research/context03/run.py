"""Run offline in an empty project sandbox."""

import argparse
from pathlib import Path

from tools.run_isolated_tests import configure


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    configure(Path(__file__).resolve().parents[2])
    from .model import run

    run(args.binary, args.model, args.out)


if __name__ == "__main__":
    main()
