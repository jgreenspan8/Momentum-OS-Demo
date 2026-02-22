#!/usr/bin/env python3
"""
Momentum OS — Weekly Summary Generator
Reads momentum-log.csv and produces summary statistics for the weekly review.

Usage:
    python weekly_summary.py                    # Last 7 days
    python weekly_summary.py --days 14          # Last 14 days
    python weekly_summary.py --start 2026-02-03 --end 2026-02-09  # Specific range
"""

import argparse
import csv
import os
import json
from datetime import date, timedelta, datetime


def main():
    parser = argparse.ArgumentParser(description="Generate weekly summary stats")
    parser.add_argument("--days", type=int, default=7, help="Number of days to look back")
    parser.add_argument("--start", help="Start date (YYYY-MM-DD)")
    parser.add_argument("--end", help="End date (YYYY-MM-DD)")
    args = parser.parse_args()

    # Find tracking file
    script_dir = os.path.dirname(os.path.abspath(__file__))
    skill_dir = os.path.dirname(script_dir)
    tracking_file = os.path.join(skill_dir, "output", "tracking", "momentum-log.csv")

    if not os.path.exists(tracking_file):
        print("Error: No tracking data found. Run setup.sh and log some days first.")
        return

    # Determine date range
    if args.start and args.end:
        start_date = datetime.strptime(args.start, "%Y-%m-%d").date()
        end_date = datetime.strptime(args.end, "%Y-%m-%d").date()
    else:
        end_date = date.today()
        start_date = end_date - timedelta(days=args.days)

    # Read and filter data
    rows = []
    with open(tracking_file, "r") as f:
        reader = csv.DictReader(f)
        for row in reader:
            row_date = datetime.strptime(row["date"], "%Y-%m-%d").date()
            if start_date <= row_date <= end_date:
                rows.append(row)

    if not rows:
        print(f"No data found between {start_date} and {end_date}")
        return

    # Compute summary
    days_active = len(rows)
    energies = [int(r["energy"]) for r in rows]
    momentums = [int(r["momentum_score"]) for r in rows]
    primaries_completed = sum(1 for r in rows if r["primary_completed"] == "true")
    avoidance_days = sum(1 for r in rows if r["avoidance_flag"] == "true")

    # Domain averages
    career_avg = sum(int(r["domain_career"]) for r in rows) / days_active
    health_avg = sum(int(r["domain_health"]) for r in rows) / days_active
    skill_avg = sum(int(r["domain_skill"]) for r in rows) / days_active
    other_avg = sum(int(r["domain_other"]) for r in rows) / days_active

    # Momentum trend (compare first half to second half)
    mid = len(momentums) // 2
    if mid > 0:
        first_half = sum(momentums[:mid]) / mid
        second_half = sum(momentums[mid:]) / len(momentums[mid:])
        if second_half > first_half + 0.5:
            trend = "accelerating"
        elif second_half < first_half - 0.5:
            trend = "decelerating"
        else:
            trend = "steady"
    else:
        trend = "insufficient data"

    summary = {
        "period": f"{start_date} to {end_date}",
        "days_active": days_active,
        "avg_energy": round(sum(energies) / days_active, 1),
        "avg_momentum": round(sum(momentums) / days_active, 1),
        "primaries_completed": primaries_completed,
        "primaries_total": days_active,
        "completion_rate": round(primaries_completed / days_active * 100, 1),
        "avoidance_days": avoidance_days,
        "momentum_trend": trend,
        "energy_trend": energies,
        "momentum_series": momentums,
        "domain_avg": {
            "career": round(career_avg, 1),
            "health": round(health_avg, 1),
            "skill_building": round(skill_avg, 1),
            "other": round(other_avg, 1),
        },
    }

    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
