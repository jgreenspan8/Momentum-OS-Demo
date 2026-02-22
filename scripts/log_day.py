#!/usr/bin/env python3
"""
Momentum OS — Day Logger
Appends a day's summary data to the momentum tracking CSV.

Usage:
    python log_day.py --date 2026-02-12 --energy 7 --momentum 8 \
        --primary "Complete Ramp interview prep" --primary-completed true \
        --secondaries-completed 2 --secondaries-total 3 \
        --career 60 --health 20 --skill 10 --other 10 \
        --notes "Strong day, breakthrough on prep materials"

    python log_day.py --date 2026-02-12 --energy 4 --momentum 3 \
        --primary "Cold outreach to 5 companies" --primary-completed false \
        --secondaries-completed 1 --secondaries-total 3 \
        --avoidance true \
        --notes "Avoided outreach again, third day running"
"""

import argparse
import csv
import os
from datetime import date

def main():
    parser = argparse.ArgumentParser(description="Log daily momentum data")
    parser.add_argument("--date", default=str(date.today()), help="Date (YYYY-MM-DD)")
    parser.add_argument("--energy", type=int, required=True, help="Energy score 1-10")
    parser.add_argument("--momentum", type=int, required=True, help="Momentum score 1-10")
    parser.add_argument("--primary", required=True, help="Primary leverage outcome description")
    parser.add_argument("--primary-completed", choices=["true", "false"], required=True)
    parser.add_argument("--secondaries-completed", type=int, default=0)
    parser.add_argument("--secondaries-total", type=int, default=0)
    parser.add_argument("--career", type=int, default=0, help="Career domain %")
    parser.add_argument("--health", type=int, default=0, help="Health domain %")
    parser.add_argument("--skill", type=int, default=0, help="Skill-building domain %")
    parser.add_argument("--other", type=int, default=0, help="Other domain %")
    parser.add_argument("--avoidance", choices=["true", "false"], default="false")
    parser.add_argument("--notes", default="", help="Free-text notes")

    args = parser.parse_args()

    # Find the tracking file
    script_dir = os.path.dirname(os.path.abspath(__file__))
    skill_dir = os.path.dirname(script_dir)
    tracking_file = os.path.join(skill_dir, "output", "tracking", "momentum-log.csv")

    if not os.path.exists(tracking_file):
        print(f"Error: Tracking file not found at {tracking_file}")
        print("Run 'bash scripts/setup.sh' first.")
        return

    row = [
        args.date,
        args.energy,
        args.momentum,
        args.primary,
        args.primary_completed,
        args.secondaries_completed,
        args.secondaries_total,
        args.career,
        args.health,
        args.skill,
        args.other,
        args.avoidance,
        args.notes,
    ]

    with open(tracking_file, "a", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(row)

    print(f"✓ Logged {args.date} — Momentum: {args.momentum}/10 | Energy: {args.energy}/10")

if __name__ == "__main__":
    main()
