# Leverage Decision Algorithm

The core logic that determines the Primary Leverage Outcome each morning.

## Decision Hierarchy

Evaluate in order. The first criterion that produces a clear winner wins.

### 1. Deadline Pressure
Is anything time-sensitive today or tomorrow? If yes, it likely wins unless it's low-impact busywork.

**Test:** "If I don't do this today, will I miss a real deadline or lose an opportunity?"
- Yes → Strong candidate for primary outcome
- No → Move to next criterion

### 2. Unfinished High-Value Loops
Is there something 60-80% complete that, if finished today, would unlock disproportionate value?

**Principle:** Completing > Starting. A finished deliverable is worth more than two half-started ones.

**Test:** "What's closest to done that would create real value when shipped?"

### 3. Avoidance-Weighted Items
Has the user been avoiding something important for 2+ days?

**Avoidance is a signal of:**
- **Fear** → Push through. The discomfort is the signal that it matters.
- **Misalignment** → Address directly. Maybe it should be dropped or delegated.

**Action:** Surface the avoided item explicitly. "You've avoided [X] for [N] days. Is this fear or misalignment?"

### 4. Highest Expected Value
Among remaining options: `Expected Value = (Potential Impact × Probability of Completion) / Effort Required`

**Favor:**
- Actions with asymmetric upside (small effort, large potential payoff)
- Actions that unblock other actions downstream
- Actions with compounding returns (learning, relationship-building)

### 5. Energy Match
Does the winning action match today's energy level?

| Energy | Recommendation |
|--------|---------------|
| 1-3 | Admin tasks, organizing, light communication |
| 4-5 | Moderate tasks, follow-ups, structured work |
| 6-7 | Deep work, creative tasks, strategic thinking |
| 8-10 | Hardest problems, cold outreach, high-stakes deliverables |

**Exception:** If energy is low but the highest-leverage action is urgent, flag it as a risk and suggest a compressed version.

## Decision Principle

> What creates disproportionate forward progress today?

"Disproportionate" = the ratio of [outcome impact] to [effort invested] is unusually high.

## Domain Allocation

Track effort distribution across:
- **Career** — Job search, networking, applications, interviews, skill-building for employment
- **Health** — Exercise, sleep, nutrition, mental health
- **Skill-building** — Learning, projects, practice unrelated to immediate career needs
- **Other** — Admin, errands, social, rest

No prescribed split — but flag imbalances. If career has been 90% for 2+ weeks with 0% health, surface it.
