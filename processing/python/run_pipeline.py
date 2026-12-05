"""
run_pipeline.py
Run the offline steps in order for one configuration.

Author: Oliver Fletcher-Burgess

Usage:  python run_pipeline.py --config config/sample.yaml [--pmtiles] [--skip-validate] [--slim-roads]
"""
import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--pmtiles", action="store_true")
    ap.add_argument("--skip-validate", action="store_true")
    ap.add_argument("--slim-roads", action="store_true")
    args = ap.parse_args()
    steps = [["01_susceptibility.py"], ["02_runout.py"], ["03_exposure.py"]]
    if not args.skip_validate:
        steps.append(["04_validate.py"])
    steps.append(["05_build_web_data.py"] + (["--pmtiles"] if args.pmtiles else []) + (["--slim-roads"] if args.slim_roads else []))
    for step in steps:
        cmd = [sys.executable, str(HERE / step[0]), "--config", args.config] + step[1:]
        print(">>", " ".join(cmd), flush=True)
        subprocess.run(cmd, check=True)
    print("Pipeline finished.")


if __name__ == "__main__":
    main()
