# Input Parsing Guide

## Kanban Snapshot

**Extract:**
- Items by status: To Do, In Progress, Blocked
- Flag anything blocked >2 days
- Flag anything in "In Progress" for >3 days without movement
- Count total items per column (overload detection: >7 To Do items = flag)

**If messy:** Accept any format — bullet lists, comma-separated, freeform. Map to the three columns.

## Notes Dump

**Extract:**
- Actionable ideas (convert to potential tasks)
- Anxiety threads (surface as risk flags or avoidance signals)
- Emerging patterns (recurring themes across days)
- Noise (acknowledge but deprioritize)

**Separation logic:**
- Contains a verb + outcome → Actionable idea
- Contains worry/fear language → Anxiety thread
- Appeared in notes 2+ times this week → Emerging pattern
- Everything else → Noise (don't ignore, but don't prioritize)

## Journal Entry

**Extract:**
- Yesterday's kaizen: What small improvement was made?
- Key learning: What insight emerged?
- Energy score (1-10): Critical for calibration
- Wins: Reinforce positive momentum
- Misses: Feed into pattern detection

**Energy trend tracking:**
- Log energy daily in momentum-log.csv
- Flag declining trends (3+ days of declining energy)
- Flag persistent low energy (<4 for 3+ days) → suggest health-domain allocation

## Calendar

**Extract:**
- Hard commitments: Non-negotiable, time-fixed events
- Open blocks: Available for deep work or execution
- Buffer time: Travel, transitions, meals

**Scheduling logic:**
- Map primary outcome to the largest open block
- Map secondary targets to remaining blocks
- Never schedule deep work in blocks <45 min
- Protect the first open block of the day for highest-leverage work
