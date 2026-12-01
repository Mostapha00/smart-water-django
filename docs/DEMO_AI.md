# Artificial intelligence demo: step-by-step guide

This guide is for the final presentation: how to **prove** that each model works, then a complete **use case**
to run live (about 10 minutes). The figures quoted are those of freshly loaded demo data; they can vary
slightly with the date.

> The TEK-UP site data are **estimates** (consumption, network) and the work order history is **simulated**
> over three years (`infrastructure/management/commands/_maintenance_history.py`). Tell the jury: the goal is
> to show the method, not real SONEDE figures.

## 0. Prepare (before the presentation)

From the `smart-water-django` folder, with the project's Python (on Windows: `.\.venv\Scripts\python.exe`
instead of `python`, or after `.\.venv\Scripts\Activate.ps1`):

```bash
pip install -r requirements-ml.txt
python manage.py migrate
python manage.py seed_demo --reset    # reloads Ennour Primary School
python manage.py seed_tekup --reset   # reloads TEK-UP: 3 years of readings and work orders
python manage.py train_models         # trains, then recalculates everything (about 5 s)
python manage.py check_ml             # expected: "5 passed, 0 failed, 0 skipped"
python manage.py runserver
```

**After a rehearsal**, run both `--reset` commands again, then `train_models`: the reading entered, the incident
opened automatically, the work order scheduled and the optimization run on either site during the rehearsal are
removed, and the demo starts again from the same figures. User accounts are not touched.

Log in with a **superuser** account (the training buttons are reserved for it).
To give these rights to an existing account, see the README.

Open the *AI models* page once before the presentation: the first time after the server starts, loading the AI
libraries takes about ten seconds; after that, less than a second.

## 1. Prove that the models work

### a. Automated tests (built data, known right answer)

```bash
python manage.py test infrastructure.tests.test_ml
```

Each model is tested on built data where we know what it must answer: a sudden rise is flagged but not a drop
nor a peak that comes back every summer, LightGBM beats the average on seasonal consumption, a Random Forest
worse than the rule is not activated, PuLP finds the optimum where the simple ranking gets it wrong, etc.
The full suite: `python manage.py test` (112 tests).

### b. Check on the real installation

`python manage.py check_ml`, or the **Check the models** button on the *AI models* page.
Nothing is changed: the test meters are created in a transaction that is rolled back. Expected result:

| Model | What is checked |
| --- | --- |
| Random Forest | active; tested on the last 6 months, never seen (AUC ≈ 0.7, like the rule, within ± 0.1); a 28-year-old cast-iron pipe repaired 25 days ago (≈ 80%) is more at risk than a 3-year-old HDPE pipe (≈ 10%); getting older never lowers the risk |
| Isolation Forest | a +60% rise is flagged **and** opens an incident; a −60% drop and a peak that comes back every year are not flagged; no false alarm on the 90 other readings |
| LightGBM | error on the test months 2.8 m³/day against 7.7 for the average; a meter closed every year in that month is forecast low (≈ 344 m³ for 300 expected; the average forecasts ≈ 1,140) |
| PuLP | budget 100: chooses B + C = 90 m³ (optimum); the simple ranking would have taken A = 61 m³ |
| Drinking water (rule) | compliant water 100%, cloudy water 75%, pH and chlorine outside limits 50% |

## 2. Use case: "a leak at the student residence, from detection to decision"

Role: technical manager of the El Ghazala Technopark. Goal: know what to watch, detect a leak, get it repaired
and choose the year's investments.

### Step 0: the home page (30 s)

After logging in, the **Home** page sums up the project like the guide: the four-step scenario
(Record, Investigate, Repair, Measure) and the four modules, one per student, numbered as in the menu.
Each card leads to its page.

### Step 1: artificial intelligence (3 min)

Menu *Artificial intelligence › AI models*.

- At the top: **4 active models**, the forecast error, the current leaks, the PuLP gain.
- Click **Check the models** → "5 passed": each model has just been tested on cases whose right answer is known.
  The details of the five checks are on **Model details**.

To say: *"Every result shown in the app carries a badge: AI model, or Rule when the model is not available.
The app always works, even without the AI packages."*

Then the charts, each with its table view (**See the table**):

- **Risk by age**: the old cast-iron and steel pipes are at the top right;
  **what the model looks at most**: age first, then the date of the last breakdown and the material.
- **MTR-GHZ-06**: the measured consumption follows the expected consumption for three years, except in
  October 2026, marked by a red triangle *Possible leak: +49%*.
- **Forecast on months it has never seen**: in August, LightGBM forecasts the summer closure (≈ 15 m³/day,
  actual ≈ 17); the simple average does not (≈ 58). In October, it forecasts normal consumption: the gap with
  reality is precisely the leak. On the right, the error by meter: LightGBM makes smaller errors on all 13 meters.
- **PuLP vs simple ranking**: the blue area shows the water gained for the same budget (up to +3,300 m³/yr).

### Step 2: which equipment to watch? Random Forest (2 min)

Menu *Team › Overview* (administrators), equipment section, sorted by highest risk first.

- At the top: **GHZ-PIP-07** (galvanized steel, 2001) ≈ 91% and **GHZ-PIP-00** (cast-iron main supply, 2001)
  ≈ 88%, then the other old cast-iron or steel pipes and the pump under watch at the incubator (GHZ-PMP-06).
  At the bottom: the HDPE pipes and the recent pumps (≈ 10%).
- Open **GHZ-PIP-07**: its work order history shows repeated breakdowns over the last two years.
- Back on the Random Forest card (*Model details*): *Test on unseen months*.

To say: *"The model learns from 24 monthly snapshots: for each piece of equipment, its age, its past breakdowns,
its material, and whether it broke down in the following month. We tested it on the last 6 months, which it had
never seen: it is on par with our expert rule, having learned it on its own, and it also finds out that cast iron
and steel break more often and that preventive maintenance protects the pumps. We impose common-sense rules on it:
older equipment, or equipment that breaks down more often, can never be judged less at risk."*

### Step 3: a leak detected, Isolation Forest (2 min)

Menu *Consumption › Meters › MTR-GHZ-06* (student residence).

- The latest reading (1 November, October's consumption) is marked **Possible leak**: about **3,000 m³**
  in October, against about 2,000 m³ in previous Octobers (the 1 November 2025 and 2024 rows of the table).
  Incident **LEAK-GHZ-001** is under investigation (*Quality & leaks › Incidents*).
- Then open **MTR-GHZ-10** (Olympico sports fields): watering multiplies consumption by six every summer
  (about 1,750 m³ in July against 270 in January), yet **no** reading is flagged.

To say: *"The model needs no example of a leak. It compares each reading with what this meter usually uses at
that time of year: summer watering is not a leak, a rise of almost 50% in October is one."*

### Step 4: live detection (2 min)

*Consumption › Meters › MTR-GHZ-01* (TEK-UP), **New reading** button:

- Date: today;
- Cumulative index: **last index shown + 2,000** (64,957 with fresh data: the last index is 62,957
  on 1 November 2026);
- Save.

Result: *"Unusual consumption on this reading: possible leak, to be checked."* and *"A leak incident was opened
automatically (Quality & leaks)."* In *Quality & leaks › Incidents*, the new incident holds the evidence: the
measured daily consumption and the usual consumption.

(The reading must be entered within six weeks of the last one: + 2,000 m³ is then at least twice TEK-UP's usual
consumption, about 21 m³/day.)

### Step 5: repair (1 min)

From the incident: **Complete** (technician, suspected pipe), then **Schedule the repair** →
a corrective work order is created on the equipment. Closing it puts the equipment back in service.
Then, on the AI page: **Train the models** → the Random Forest also learns from this new breakdown.

### Step 6: forecast consumption, LightGBM (1 min)

On a meter page, the *30-day forecast* box (AI model badge). On the AI page, LightGBM card:
**2.8 m³/day** of error on the test months, against **7.7** for the simple average.

To say: *"A single model for all meters: it learns a seasonal multiplier, for example 'in August, a campus uses
20% of its usual level'. It is only activated if it beats the simple average on months it has never seen."*

### Step 7: choose the year's projects, PuLP (1 min)

*Savings & audits › Optimize the budget*: site **El Ghazala Technopark — TEK-UP sector**, budget **50,000** TND →
*Run the optimization*.

- PuLP picks 3 projects for exactly 50,000 TND: **15,300 m³/yr** saved.
- The message says that a simple ranking ("best m³ per TND first") would only have saved
  **12,000 m³**: **+3,300 m³** for the same budget.

### Step 8: drinking water, a deliberate rule (30 s)

*Quality & leaks › Water tests*: the student residence test meets 3 thresholds out of 4 (chlorine 0.18 mg/L < 0.2).

To say: *"No AI model here: without labeled tests to train it, a transparent regulatory rule is safer."*

## 3. Likely questions from the jury

- **Why doesn't the Random Forest clearly beat the rule?** The rule was written with the right variables
  (age, breakdowns). The model finds it on its own from the data and also learns the material and the effect of
  maintenance. With about ten test breakdowns, the AUC is only known within ± 0.1: it would not be honest to
  announce a winner. The model is refused automatically if it does clearly worse.
- **Is the 91% risk a probability?** It is a risk score from a model that balances breakdowns (rare) and months
  without breakdowns: it is used to rank the equipment, not to announce an exact probability.
- **Why an unsupervised model for leaks?** We have no history of labeled leaks.
  The Isolation Forest isolates what is unusual, without examples.
- **What happens without the AI packages?** Each function has a fallback rule; the badge becomes
  "Rule" and `check_ml` shows "SKIPPED" instead of "FAILED".
- **How do you avoid cheating in the data?** Each Random Forest snapshot only uses earlier work orders;
  the models are always tested on months they have never seen.
