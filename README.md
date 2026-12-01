# AquaMind

A Django application to track the water use of a site (school, factory, public building), spot problems (leaks, breakdowns) and choose water-saving actions. Context: Tunisia, configurable SONEDE / ONAS tariffs, data entered by hand or imported (no IoT sensors).

A school project by 4 students: one Django app per student, in a single project (modular monolith).

| App | Module | Owner | Status |
| --- | --- | --- | --- |
| `accounts` | Shared profiles: `UserProfile` (abstract User), `NetworkTechnician`, `AuditManager`; login and sign-up | Whole team | Done |
| `infrastructure` | Sites, zones, pipes, pumps, maintenance, meter balance, 3D view, failure risk (Random Forest) | Student 1 | Done |
| `consumption` | Meters, readings (manual entry, CSV import), leak detection (Isolation Forest), forecasts, SONEDE/ONAS tariffs, bills | Student 2 | Done |
| `quality_leaks` | Water tests, alert rules, leak incidents opened automatically | Student 3 | Done |
| `sustainability` | Conservation targets, savings projects, measured benefits, budget optimization (PuLP), PDF audits and executive BI | Student 4 | Done |

Each module has its own models, migrations, views, tests and admin pages.

## Quick start

Requirements: Python 3.12 and Git. PostgreSQL 16 is optional in development (SQLite by default).

```bash
git clone https://github.com/<your-account>/aquamind.git
cd aquamind
python -m venv .venv
# Windows: .venv\Scripts\activate    ·    macOS / Linux: source .venv/bin/activate
pip install -r requirements-ml.txt   # app + AI models (or requirements.txt without AI)
cp .env.example .env          # Windows: copy .env.example .env
python manage.py migrate
python manage.py createsuperuser
python manage.py seed_demo    # demo site "Ennour Primary School"
python manage.py seed_tekup   # site "El Ghazala Technopark" (estimated data)
python manage.py train_models # trains the AI models and recalculates the predictions
python manage.py check_ml     # checks each model on known cases (5 passed expected)
python manage.py runserver
```

Open http://127.0.0.1:8000, log in, then try the modules from the menu. An account created with "Create an account" is **read-only**: an administrator gives it rights in *Administration › Users* (the create buttons only appear with the matching rights).

After logging in, the **Home** page presents the project like the guide: the Record → Investigate → Repair → Measure scenario, and the four modules (one per student), numbered as in the menu: 1 Network & equipment, 2 Consumption, 3 Quality & leaks, 4 Savings & audits.

On top of the modules:

- **Artificial intelligence** (menu *AI models*, `/infrastructure/ai/dashboard/`, every logged-in user): the results as charts (Chart.js). Failure risk by age and the variables the Random Forest uses most; measured and expected consumption of a meter with its possible leaks; LightGBM forecasts on months it has never seen and the error by meter against the simple average; water saved by budget, PuLP vs a simple ranking. Each chart has a table view; without Internet access (chart library unavailable), the tables are shown instead. An administrator also sees **Check the models** (same as `check_ml`); a superuser, in addition, **Train the models** (same as `train_models`). The **Model details** button (`/infrastructure/ai/`) gives, for each model, what it does, its fallback rule, its test figures and the details of the last check.
- **Overview** (menu *Team*, `/infrastructure/overview/`, `is_staff` administrators only): every site, piece of equipment (specifications, age, status, failure risk, last work order, replacement cost), meter (last reading, forecast, leaks, incident) and open work order, with filters, sorting and CSV export (opens in Excel).

To give administrator rights to an existing account:

```bash
python manage.py shell -c "from django.contrib.auth.models import User; User.objects.filter(username='NAME').update(is_staff=True, is_superuser=True)"
```

### Demo path (the scenario of the project file: a leak)

1. **Record**: *Consumption › Meters › MTR-GHZ-06*. The readings, the consumption of each period, the forecast and leak detection are shown; "Import" accepts a `recorded_at,index_m3` CSV (a file already imported can be imported again without duplicates).
2. **Investigate**: the latest reading is flagged (about 3,000 m³ in October against 2,000 in previous years) and incident LEAK-GHZ-001 is under investigation (*Quality & leaks › Incidents*). A new unusual reading on a meter with no open incident opens the incident automatically, with the evidence copied: see the guide [`docs/DEMO_AI.md`](docs/DEMO_AI.md). "Complete" assigns a technician and the suspected pipe. A water test that breaks a **critical** rule also opens an incident.
3. **Repair**: from the incident, "Schedule the repair" creates the corrective work order on the suspected equipment; closing it puts the equipment back in service. The site's 3D view shows the leak.
4. **Measure**: the site page shows the consumption measured by zone (last 90 days); *Savings & audits* compares targets, projects (PuLP budget optimization) and **measured** benefits, and produces the PDF audit for the chosen period.

### With PostgreSQL 16

```sql
CREATE DATABASE aquamind;
CREATE USER aquamind WITH PASSWORD 'password';
GRANT ALL PRIVILEGES ON DATABASE aquamind TO aquamind;
ALTER DATABASE aquamind OWNER TO aquamind;
```

Then set `POSTGRES_DB=aquamind` and `POSTGRES_PASSWORD` in `.env`, and run `python manage.py migrate` again.

## Infrastructure module (Student 1)

Models (file `infrastructure/models.py`):

- `Site`: `validate_structure()` checks that there is at least one zone.
- `WaterZone`: composition with `Site` (deleting the site deletes its zones); `validate_meter_coverage()`.
- `HydraulicEquipment` (abstract) → `WaterPipe`, `WaterPump`: `predict_failure_30d()`, and `estimate_replacement_cost()` overridden in each subclass (polymorphism).
- `MaintenanceWork`: database constraint "exactly one target" (pipe **or** pump); `close_work()`.

Pages: site, zone, equipment and work order lists and pages (create, edit, close), Django admin, and the **3D view** of each site.

### 3D view

Page `sites/<id>/3d/`, fed by `sites/<id>/3d.json` (Three.js, no build step). It shows the zones, the underground pipes, the pumps, the equipment status, the failure risk, the open work orders, a timeline and a "Move the zones" mode that saves `pos_x` / `pos_y`.

Meters and leaks appear in the 3D view automatically through the contract described in [`docs/CONTRAT_JSON.md`](docs/CONTRAT_JSON.md).

A standalone version with complete made-up data (meters, leak, scenario) is in `docs/maquette-demo-standalone.html`: just open it in a browser.

## Artificial intelligence

```bash
pip install -r requirements-ml.txt
python manage.py train_models                # trains, then recalculates everything (run again when the data changes)
python manage.py train_models --predict-only # recalculates without retraining
```

Or, logged in as a superuser: **AI models** page › "Train the models" (a few seconds on the demo data). The page then shows the result of the last training.

Step-by-step demo guide (final presentation): [`docs/DEMO_AI.md`](docs/DEMO_AI.md).

### Check that the models work

```bash
python manage.py check_ml                     # controlled cases on the real installation, without changing anything
python manage.py test infrastructure.tests.test_ml   # model tests on built data
```

`check_ml` (or the **Check the models** button) tests each model on cases whose right answer is known: a worn pipe must be more at risk than a new one, a +60% rise must open an incident but not a drop nor a seasonal peak, a meter closed every summer must be forecast low, PuLP must find the optimum where the simple ranking gets it wrong, cloudy water must fail one threshold. The test meters are created in a transaction that is rolled back. Result: OK, FAILED (with the reason) or SKIPPED (package missing, the rule is used); exit code 1 on failure.

The models are saved in `media/ml/` (not versioned, set with `AQUAMIND_ML_DIR`), with the report of the last training (`last_training.json`) and of the last check (`last_check.json`). Without a model, or without `requirements-ml.txt`, each function uses a **simple rule**: the app always works. Each page shows where the result comes from: green badge **AI model**, orange **AI model · demo**, grey **Rule** (`{% ml_badge %}` tag).

| Function | Model | Fallback rule | Code |
| --- | --- | --- | --- |
| 30-day failure risk | **Random Forest** (scikit-learn) | `baseline-0.1` (age, breakdowns, status) | `infrastructure/services/risk.py`, `risk_training.py` |
| Possible leaks in the readings | **Isolation Forest** (unsupervised) | `rolling-ratio-1` (> 1.4 × average) | `consumption/services/anomaly.py` |
| Consumption forecast | **LightGBM** (one model for all meters) | `average-daily-1` (daily average) | `consumption/services/forecasting.py` |
| Choosing projects within budget | **PuLP** (linear programming, optimal) | `greedy-fallback` (best ratio first) | `sustainability/services/optimization.py` |
| Drinking-water quality | — | `rules-v1` (pH, turbidity, chlorine, conductivity limits) | `quality_leaks/models.py` |

Key choices, to know for the presentation:

- **Random Forest**: learns from monthly "snapshots" of the last 24 months. Label = "a corrective work order took place within 30 days". Variables: age, breakdowns in the last 2 years, days since the last breakdown, preventive maintenance, pump or pipe, metal pipe (corrosion). Each snapshot only uses **earlier** work orders (no cheating). The current status is not a variable: its history is not recorded. **Common-sense constraints**: being older, having more breakdowns or a more recent breakdown never lowers the risk. **Evaluation**: a first model learns on 18 months and is tested on the last 6 (never seen), compared with the rule using the AUC; it is not activated if it does clearly worse (gap > 0.1). With fewer than 30 breakdowns, it is marked **demo**.
- **Demo data**: `seed_tekup` creates three years of **simulated** work orders (`infrastructure/management/commands/_maintenance_history.py`: breakdowns more frequent on old and metal equipment, in series after a repair, less frequent on maintained pumps) and three years of seasonal monthly readings. On this data, the Random Forest learns from about forty breakdowns and is on par with the expert rule (AUC ≈ 0.7 for both, within ± 0.1): it finds on its own what the rule hard-codes, and also learns the material and the effect of maintenance.
- **Isolation Forest**: needs no example of a leak. Each reading is compared with the **expected** consumption for **its** meter at that time: the same month in other years (the meter's overall median counting as one vote), otherwise its median. It is flagged only if it is unusual **and** at least 30% above the expected level: a drop is not a leak, nor is a shorter February, nor summer watering if it comes back every year. It runs automatically on every reading entered or imported. The score is not a probability. If the **latest** reading of a meter is flagged, an incident is opened (`quality_leaks/services.py`), with no duplicate while an incident is under investigation; older flagged readings stay visible but do not open an incident.
- **LightGBM**: learns a seasonal multiplier ("in August × 0.3") relative to the meter's usual level, from the month actually consumed (a reading on 1 November covers October), the customer category, the trend and the same month last year. It is tested on the last 3 months of each meter and **only activated if it beats the simple average**. On the three demo years: 2.8 m³/day of error against 7.7 for the average. At least one year of history is needed.
- **PuLP**: finds the best combination of projects, where the greedy ranking can get it wrong. After each optimization, the page says what the simple ranking would have chosen. TEK-UP example, budget 50,000 TND: 15,300 m³/yr with PuLP against 12,000 with the simple ranking.

The tests (`infrastructure/tests/test_ml.py`) check each model on built data where the right answer is known, and use an empty model folder (`config/test_runner.py`): a model trained locally never changes the test results.

### Replacement costs

The unit prices in `AQUAMIND_REPLACEMENT_COSTS` (`config/settings.py`) are **example values**, to be replaced with validated prices.

## Class diagram

The diagram of the project file (`validation_dossier.html`, outside the repository) is **generated from the Django models**: classes, fields, types, links and methods always match the code. After a model change:

```bash
python docs/generate_class_diagram.py ../validation_dossier.html
```

## Tests

```bash
python manage.py test
```

GitHub Actions runs the tests on every push and pull request (`.github/workflows/tests.yml`).

- `infrastructure/tests/test_workflows.py` replays the full scenario (reading → incident → repair → measure) and **crawls every page** of the app, as an administrator then as a read-only user, with both demo sites: a page in error, an unknown field in a template, or a visible link to a forbidden page makes the test fail.
- `infrastructure/tests/test_admin_pages.py` checks the AI page (training reserved for superusers, report of the last run) and the overview (administrators only, filters, CSV export).
- `infrastructure/tests/test_ml_dashboard.py` checks the AI dashboard: empty database, data without a trained model (rules), every chart fed after training, choosing a meter.
- `infrastructure/tests/test_ml.py` checks each model (common-sense constraints, refusing a model worse than the rule, seasonal peaks, month consumed, PuLP vs simple ranking) and `check_ml`: 5 passed on the demo data, without changing anything.
- `config/test_runner.py` isolates the tests: empty AI model folder and fast password hashing (tests only).

## Working as four with Git

1. Never work directly on `main`.
2. One branch per task: `git checkout -b feature/consumption-models`.
3. Commit often, then `git push -u origin feature/...` and open a pull request.
4. Another member reviews before merging; the tests must pass.
5. The shared models (`accounts`) and the JSON contract only change after the team agrees.
6. Only one person creates the migrations of an app; on a migration conflict, `python manage.py makemigrations --merge`.

## Structure

```
aquamind/
├── config/              project settings and URLs
├── accounts/            shared profiles
├── infrastructure/      Student 1 (models, services, views, templates, static, tests)
├── consumption/         meters, readings, tariffs and bills
├── quality_leaks/       water quality, rules and incidents
├── sustainability/      targets, projects, optimization and PDF audits
├── templates/           base.html, login
├── static/              shared CSS
└── docs/                JSON contract, standalone 3D view
```
