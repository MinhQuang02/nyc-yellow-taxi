"""Download NYC TLC Yellow Taxi parquet files into data/raw/yellow_tripdata/.

Environment helper only (no transformation). Reads the year range and URL
template from config.toml, skips files already downloaded with the right size.

Run inside the project container:
    docker compose run --rm shell -c "python scripts/download_tlc_data.py"
    docker compose run --rm shell -c "python scripts/download_tlc_data.py --months 2024-01 2024-02"
"""

from __future__ import annotations

import argparse
import os
import sys
import tomllib
from pathlib import Path

import requests

REPO_ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = Path(os.environ.get("NYC_TAXI_CONFIG", REPO_ROOT / "config.toml"))
CHUNK = 8 * 1024 * 1024


def months_in_range(start_year: int, end_year: int) -> list[tuple[int, int]]:
    return [(y, m) for y in range(start_year, end_year + 1) for m in range(1, 13)]


def download(url: str, dest: Path) -> str:
    head = requests.head(url, timeout=30, allow_redirects=True)
    if head.status_code != 200:
        return f"MISSING ({head.status_code})"
    remote_size = int(head.headers.get("Content-Length", 0))
    if dest.exists() and dest.stat().st_size == remote_size:
        return "skip (already downloaded)"

    tmp = dest.with_suffix(dest.suffix + ".part")
    with requests.get(url, stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(CHUNK):
                f.write(chunk)
    if remote_size and tmp.stat().st_size != remote_size:
        tmp.unlink()
        raise RuntimeError(f"size mismatch for {url}")
    tmp.replace(dest)
    return f"ok ({remote_size / 1e6:.1f} MB)"


def main() -> int:
    cfg = tomllib.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    src = cfg["sources"]["yellow_trips"]

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--start-year", type=int, default=src["start_year"])
    parser.add_argument("--end-year", type=int, default=src["end_year"])
    parser.add_argument("--months", nargs="*", help="explicit YYYY-MM list (overrides the year range)")
    args = parser.parse_args()

    if args.months:
        months = [(int(s[:4]), int(s[5:7])) for s in args.months]
    else:
        months = months_in_range(args.start_year, args.end_year)

    out_dir = REPO_ROOT / Path(src["path_pattern"]).parent
    out_dir.mkdir(parents=True, exist_ok=True)

    failed = 0
    for year, month in months:
        name = src["file_template"].format(year=year, month=month)
        url = src["download_url"].format(file=name)
        try:
            status = download(url, out_dir / name)
        except Exception as exc:  # keep going, report at the end
            status, failed = f"ERROR {exc}", failed + 1
        print(f"{name:40s} {status}", flush=True)

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
