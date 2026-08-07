"""Generate the synthetic health export used by the README demo and the docs.

**Nothing here is real.** Every number is drawn from a seeded pseudo-random
generator, so the file is reproducible and contains no one's health record.
That matters more than usual for this project: a demo dataset for a personal
health agent is exactly the kind of asset that ends up in a public README, and
the only safe way to do that is to make sure it never contained a real person's
measurements in the first place.

The dates are written relative to the run date so that ``hygeia today`` has
something to say. Re-run it whenever the committed snapshot goes stale::

    python examples/generate_sample_data.py

The generated series encodes a deliberate, legible story — the last five days
carry a mild illness/overreaching signature (resting heart rate up, HRV down,
sleep short, steps down) on top of an otherwise unremarkable baseline. That
gives ``hygeia ask "why is my resting heart rate up?"`` a real signal to find
rather than noise to over-read.
"""

from __future__ import annotations

import argparse
import csv
import random
from datetime import date, timedelta
from pathlib import Path

SEED = 20260806
DAYS = 90
PERTURBATION_DAYS = 5
"""Length of the tail in which the "something is off" signature appears."""

COLUMNS = [
    "date",
    "steps",
    "resting_heart_rate",
    "hrv",
    "sleep_duration",
    "weight",
    "spo2",
    "dietary_energy",
    "protein",
]


def _round(value: float, places: int) -> float:
    return round(value, places)


def generate(days: int = DAYS, end: date | None = None, seed: int = SEED) -> list[dict[str, float]]:
    """Build ``days`` rows of synthetic daily data ending on ``end``."""
    rng = random.Random(seed)
    end = end or date.today()
    rows: list[dict[str, float]] = []

    for offset in range(days - 1, -1, -1):
        day = end - timedelta(days=offset)
        weekend = day.weekday() >= 5
        # How far into the perturbed tail we are: 0.0 before it, ramping to 1.0.
        into_tail = max(0, PERTURBATION_DAYS - offset) / PERTURBATION_DAYS

        rhr = 54 + rng.gauss(0, 1.4) + 7.0 * into_tail
        hrv = 62 + rng.gauss(0, 5.0) - 16.0 * into_tail
        sleep = 7.4 + rng.gauss(0, 0.45) - 1.6 * into_tail
        steps = (7200 if weekend else 9400) + rng.gauss(0, 1500) - 3200 * into_tail
        # A slow, real downward drift plus day-to-day water weight.
        weight = 78.5 - 0.02 * (days - 1 - offset) + rng.gauss(0, 0.35)
        spo2 = 97.5 + rng.gauss(0, 0.6) - 1.0 * into_tail
        kcal = 2350 + rng.gauss(0, 260) - 300 * into_tail
        protein = 118 + rng.gauss(0, 18) - 15 * into_tail

        rows.append(
            {
                "date": day.isoformat(),
                "steps": max(400, round(steps)),
                "resting_heart_rate": round(rhr),
                "hrv": round(max(15, hrv)),
                "sleep_duration": _round(max(3.0, sleep), 2),
                "weight": _round(weight, 2),
                "spo2": round(min(100, spo2)),
                "dietary_energy": max(800, round(kcal)),
                "protein": _round(max(30, protein), 1),
            }
        )
    return rows


def write(path: Path, rows: list[dict[str, float]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=DAYS)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument(
        "--out",
        type=Path,
        default=Path(__file__).parent / "sample_health_data.csv",
    )
    args = parser.parse_args()

    rows = generate(days=args.days, seed=args.seed)
    write(args.out, rows)
    print(f"wrote {len(rows)} synthetic days to {args.out}")


if __name__ == "__main__":
    main()
