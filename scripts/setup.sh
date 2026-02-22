#!/bin/bash
# Momentum OS — Setup Script
# Run once to initialize the output directory structure and tracking files.

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SKILL_DIR="$(dirname "$SCRIPT_DIR")"
OUTPUT_DIR="$SKILL_DIR/output"

echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "  MOMENTUM OS — Setup"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

# Create output directory structure
mkdir -p "$OUTPUT_DIR/daily"
mkdir -p "$OUTPUT_DIR/weekly"
mkdir -p "$OUTPUT_DIR/assets"
mkdir -p "$OUTPUT_DIR/tracking"

# Initialize momentum tracking CSV if it doesn't exist
TRACKING_FILE="$OUTPUT_DIR/tracking/momentum-log.csv"
if [ ! -f "$TRACKING_FILE" ]; then
    echo "date,energy,momentum_score,primary_outcome,primary_completed,secondaries_completed,secondaries_total,domain_career,domain_health,domain_skill,domain_other,avoidance_flag,notes" > "$TRACKING_FILE"
    echo "✓ Created momentum tracking log"
else
    echo "✓ Momentum tracking log already exists"
fi

# Initialize weekly tracking CSV if it doesn't exist
WEEKLY_FILE="$OUTPUT_DIR/tracking/weekly-log.csv"
if [ ! -f "$WEEKLY_FILE" ]; then
    echo "week_start,days_active,outcomes_completed,outcomes_total,avg_momentum,avg_energy,trend,bottleneck,theme" > "$WEEKLY_FILE"
    echo "✓ Created weekly tracking log"
else
    echo "✓ Weekly tracking log already exists"
fi

echo ""
echo "✓ Setup complete."
echo "  Output directory: $OUTPUT_DIR"
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "  Ready. Use /morning to start."
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
