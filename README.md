# AquaMind

Application Django pour suivre la consommation d'eau d'un site (école, usine, bâtiment public), repérer les problèmes (fuites, pannes) et choisir des actions d'économie. Contexte : Tunisie, tarifs SONEDE / ONAS paramétrables, données saisies ou importées (pas de capteurs IoT).

Projet d'école mené par 4 étudiants : une app Django par étudiant, dans un seul projet (monolithe modulaire).

| App | Module | Responsable | État |
| --- | --- | --- | --- |
| `accounts` | Profils partagés : `UserProfile` (User abstrait), `NetworkTechnician`, `AuditManager` ; connexion et création de compte | Toute l'équipe | Fait |
| `infrastructure` | Sites, zones, canalisations, pompes, maintenance, bilan des compteurs, maquette 3D, risque de panne (Random Forest) | Student 1 | Fait |
| `consumption` | Compteurs, relevés (saisie, import CSV), détection de fuites (Isolation Forest), prévisions, tarifs SONEDE/ONAS, factures | Student 2 | Fait |
| `quality_leaks` | Analyses d'eau, règles d'alerte, incidents de fuite ouverts automatiquement | Student 3 | Fait |
| `sustainability` | Cibles, projets d'économie, bénéfices mesurés, optimisation budgétaire (PuLP), audits PDF et BI exécutive | Student 4 | Fait |

Chaque module contient ses modèles, migrations, vues, tests et interfaces d'administration.

## Démarrage rapide

Prérequis : Python 3.12 et Git. PostgreSQL 16 est optionnel en développement (SQLite par défaut).

```bash
git clone https://github.com/<votre-compte>/aquamind.git
cd aquamind
python -m venv .venv
# Windows : .venv\Scripts\activate    ·    macOS / Linux : source .venv/bin/activate
pip install -r requirements-ml.txt   # application + modèles d'IA (ou requirements.txt sans l'IA)
cp .env.example .env          # Windows : copy .env.example .env
python manage.py migrate
python manage.py createsuperuser
python manage.py seed_demo    # site de démonstration « École primaire Ennour »
python manage.py seed_tekup   # site « Technopole El Ghazala » (données estimées)
python manage.py train_models # entraîne les modèles d'IA et recalcule les prédictions
python manage.py check_ml     # vérifie chaque modèle sur des cas connus (5 OK attendus)
python manage.py runserver
```

Ouvrir http://127.0.0.1:8000, se connecter, puis tester les modules depuis la navigation. Un compte créé par « Créer un compte » est en **lecture seule** : un administrateur lui donne des droits dans *Administration › Utilisateurs* (les boutons de création n'apparaissent qu'avec les droits correspondants).

Après la connexion, l'**Accueil** présente le projet comme le guide : le scénario Enregistrer → Enquêter → Réparer → Mesurer, et les quatre modules (un par étudiant), numérotés comme dans le menu : 1 Réseau & équipements, 2 Consommation, 3 Qualité & fuites, 4 Économies & audits.

En plus des modules :

- **Intelligence artificielle** (menu *Modèles d'IA*, `/infrastructure/ia/tableau-de-bord/`, tout utilisateur connecté) : les résultats en graphiques (Chart.js). Risque de panne selon l'âge et variables les plus utiles au Random Forest ; consommation mesurée et attendue d'un compteur avec ses fuites possibles ; prévisions de LightGBM sur des mois qu'il n'a jamais vus et erreur par compteur face à la moyenne simple ; eau économisée selon le budget, PuLP contre un tri simple. Chaque graphique a sa vue tableau ; sans accès à Internet (bibliothèque de graphiques indisponible), les tableaux s'affichent à la place. Un administrateur y trouve **Vérifier les modèles** (même traitement que `check_ml`) ; un superutilisateur, en plus, **Entraîner les modèles** (même traitement que `train_models`). Le bouton **Détail des modèles** (`/infrastructure/ia/`) donne, pour chaque modèle, ce qu'il fait, sa règle de secours, ses chiffres de test et le détail de la dernière vérification.
- **Vue d'ensemble** (menu *Équipe*, `/infrastructure/vue-ensemble/`, administrateurs `is_staff` uniquement) : tous les sites, équipements (caractéristiques, âge, statut, risque de panne, dernière intervention, coût de remplacement), compteurs (dernier relevé, prévision, fuites, incident) et interventions ouvertes, avec filtres, tri et export CSV (ouvrable dans Excel).

Pour donner les droits d'administrateur à un compte existant :

```bash
python manage.py shell -c "from django.contrib.auth.models import User; User.objects.filter(username='NOM').update(is_staff=True, is_superuser=True)"
```

### Parcours de démonstration (scénario du dossier : une fuite)

1. **Enregistrer** : *Consommation › Compteurs › MTR-GHZ-06*. Les relevés, la consommation de chaque période, la prévision et la détection de fuites sont affichés ; « Importer » accepte un CSV `recorded_at,index_m3` (un fichier déjà importé peut être réimporté sans doublon).
2. **Enquêter** : le dernier relevé est signalé (environ 3 000 m³ en octobre contre 2 000 les années précédentes) et l'incident FUI-GHZ-001 est en investigation (*Qualité & fuites › Incidents*). Un nouveau relevé anormal sur un compteur sans incident en cours ouvre l'incident automatiquement, avec la preuve copiée : voir le guide [`docs/DEMO_IA.md`](docs/DEMO_IA.md). « Compléter » assigne un technicien et la canalisation suspectée. Une analyse d'eau qui enfreint une règle **critique** ouvre aussi un incident.
3. **Réparer** : depuis l'incident, « Planifier la réparation » crée l'intervention corrective sur l'équipement suspecté ; sa clôture remet l'équipement en service. La maquette 3D du site montre la fuite.
4. **Mesurer** : la fiche du site affiche la consommation mesurée par zone (90 derniers jours) ; *Économies & audits* compare cibles, projets (optimisation PuLP sous budget) et bénéfices **mesurés**, et produit l'audit PDF de la période choisie.

### Avec PostgreSQL 16

```sql
CREATE DATABASE aquamind;
CREATE USER aquamind WITH PASSWORD 'motdepasse';
GRANT ALL PRIVILEGES ON DATABASE aquamind TO aquamind;
ALTER DATABASE aquamind OWNER TO aquamind;
```

Puis remplir `POSTGRES_DB=aquamind` et `POSTGRES_PASSWORD` dans `.env`, et relancer `python manage.py migrate`.

## Module infrastructure (Student 1)

Modèles (fichier `infrastructure/models.py`) :

- `Site` : `validate_structure()` vérifie qu'il y a au moins une zone.
- `WaterZone` : composition avec `Site` (supprimer le site supprime ses zones) ; `validate_meter_coverage()`.
- `HydraulicEquipment` (abstraite) → `WaterPipe`, `WaterPump` : `predict_failure_30d()` et `estimate_replacement_cost()` redéfinie dans chaque sous-classe (polymorphisme).
- `MaintenanceWork` : contrainte en base « exactement une cible » (canalisation **ou** pompe) ; `close_work()`.

Pages : liste et fiche des sites, zones, équipements, interventions (création, modification, clôture), admin Django, et **maquette 3D** de chaque site.

### Maquette 3D

Page `sites/<id>/maquette/`, alimentée par `sites/<id>/maquette.json` (Three.js, sans build). Elle affiche les zones, les canalisations souterraines, les pompes, l'état des équipements, le risque de panne, les interventions en cours, une chronologie et un mode « Déplacer les zones » qui enregistre `pos_x` / `pos_y`.

Les compteurs et les fuites apparaissent automatiquement dans la maquette via le contrat décrit dans [`docs/CONTRAT_JSON.md`](docs/CONTRAT_JSON.md).

Une version autonome avec des données fictives complètes (compteurs, fuite, scénario) est dans `docs/maquette-demo-standalone.html` : il suffit de l'ouvrir dans un navigateur.

## Intelligence artificielle

```bash
pip install -r requirements-ml.txt
python manage.py train_models                # entraîne puis recalcule tout (à relancer quand les données changent)
python manage.py train_models --predict-only # recalcule sans réentraîner
```

Ou, connecté en superutilisateur : page **Intelligence artificielle** › « Entraîner les modèles » (quelques secondes sur les données de démonstration). La page montre ensuite le résultat du dernier entraînement.

Guide de démonstration pas à pas (soutenance) : [`docs/DEMO_IA.md`](docs/DEMO_IA.md).

### Vérifier que les modèles fonctionnent

```bash
python manage.py check_ml                     # cas contrôlés sur l'installation réelle, sans rien modifier
python manage.py test infrastructure.tests.test_ml   # tests des modèles sur des données construites
```

`check_ml` (ou le bouton **Vérifier les modèles**) teste chaque modèle sur des cas dont la bonne réponse est connue : un tuyau usé doit être plus à risque qu'un neuf, une hausse de +60 % doit ouvrir un incident mais pas une baisse ni un pic saisonnier, un compteur fermé chaque été doit être prévu bas, PuLP doit trouver l'optimum là où le tri simple se trompe, une eau trouble doit perdre un seuil. Les compteurs de test sont créés dans une transaction annulée. Résultat : OK, ÉCHEC (avec la raison) ou IGNORÉ (paquet absent, la règle est utilisée) ; code de sortie 1 en cas d'échec.

Les modèles sont enregistrés dans `media/ml/` (non versionné, réglable par `AQUAMIND_ML_DIR`), avec le rapport du dernier entraînement (`last_training.json`) et de la dernière vérification (`last_check.json`). Sans modèle, ou sans `requirements-ml.txt`, chaque fonction utilise une **règle simple** : l'application fonctionne toujours. Chaque page affiche l'origine du résultat : badge vert **Modèle IA**, orange **Modèle IA · démo**, gris **Règle** (balise `{% ml_badge %}`).

| Fonction | Modèle | Règle de secours | Code |
| --- | --- | --- | --- |
| Risque de panne à 30 jours | **Random Forest** (scikit-learn) | `baseline-0.1` (âge, pannes, statut) | `infrastructure/services/risk.py`, `risk_training.py` |
| Fuites possibles sur les relevés | **Isolation Forest** (non supervisé) | `rolling-ratio-1` (> 1,4 × moyenne) | `consumption/services/anomaly.py` |
| Prévision de consommation | **LightGBM** (un modèle pour tous les compteurs) | `average-daily-1` (moyenne journalière) | `consumption/services/forecasting.py` |
| Choix des projets sous budget | **PuLP** (programmation linéaire, optimal) | `greedy-fallback` (meilleur ratio d'abord) | `sustainability/services/optimization.py` |
| Potabilité de l'eau | — | `rules-v1` (seuils pH, turbidité, chlore, conductivité) | `quality_leaks/models.py` |

Choix importants, à connaître pour la soutenance :

- **Random Forest** : apprend sur des « photos » mensuelles des 24 derniers mois. Étiquette = « une intervention corrective a eu lieu dans les 30 jours ». Variables : âge, pannes des 2 dernières années, jours depuis la dernière panne, entretiens préventifs, pompe ou canalisation, canalisation métallique (corrosion). Chaque photo n'utilise que les interventions **antérieures** (pas de triche). Le statut actuel n'est pas une variable : son historique n'est pas enregistré. **Contraintes de bon sens** : plus vieux, plus de pannes ou une panne plus récente ne fait jamais baisser le risque. **Évaluation** : un premier modèle apprend sur 18 mois et est testé sur les 6 derniers (jamais vus), comparé à la règle avec l'AUC ; il n'est pas activé s'il fait nettement moins bien (écart > 0,1). Avec moins de 30 pannes, il est marqué **démo**.
- **Données de démonstration** : `seed_tekup` crée trois ans d'interventions **simulées** (`infrastructure/management/commands/_maintenance_history.py` : pannes plus fréquentes sur le matériel ancien et métallique, en série après une réparation, moins fréquentes sur les pompes entretenues) et trois ans de relevés mensuels saisonniers. Sur ces données, le Random Forest apprend une quarantaine de pannes et fait jeu égal avec la règle experte (AUC ≈ 0,7 pour les deux, à ± 0,1 près) : il retrouve seul ce que la règle code à la main, et apprend en plus la matière et l'effet de l'entretien.
- **Isolation Forest** : ne demande aucun exemple de fuite. Chaque relevé est comparé à la consommation **attendue** pour **son** compteur à cette période : le même mois des autres années (la médiane générale du compteur comptant pour une voix), sinon sa médiane. Il est signalé seulement s'il est atypique **et** au moins 30 % au-dessus de l'attendu : une baisse n'est pas une fuite, un mois de février plus court non plus, l'arrosage de l'été non plus s'il revient chaque année. Lancé automatiquement à chaque relevé saisi ou importé. Le score n'est pas une probabilité. Si le **dernier** relevé d'un compteur est signalé, un incident est ouvert (`quality_leaks/services.py`), sans doublon tant qu'un incident est en investigation ; les anciens relevés signalés restent visibles mais n'ouvrent pas d'incident.
- **LightGBM** : apprend un multiplicateur saisonnier (« en août × 0,3 ») par rapport au niveau habituel du compteur, à partir du mois réellement consommé (un relevé du 1er novembre couvre octobre), de la catégorie d'abonné, de la tendance et du même mois l'an dernier. Il est testé sur les 3 derniers mois de chaque compteur et **activé seulement s'il fait mieux que la moyenne simple**. Sur les trois ans de démonstration : 2,8 m³/jour d'erreur contre 7,7 pour la moyenne. Il faut au moins un an d'historique.
- **PuLP** : trouve la meilleure combinaison de projets, là où le tri glouton peut se tromper. Après chaque optimisation, la page indique ce que le tri simple aurait retenu. Exemple TEK-UP, budget 50 000 TND : 15 300 m³/an avec PuLP contre 12 000 avec le tri simple.

Les tests (`infrastructure/tests/test_ml.py`) vérifient chaque modèle sur des données construites où la bonne réponse est connue, et utilisent un dossier de modèles vide (`config/test_runner.py`) : un modèle entraîné en local ne change jamais le résultat des tests.

### Coûts de remplacement

Les prix unitaires de `AQUAMIND_REPLACEMENT_COSTS` (`config/settings.py`) sont des **valeurs d'exemple**, à remplacer par des prix validés.

## Diagramme de classes

Le diagramme du dossier de validation (`validation_dossier.html`, hors dépôt) est **généré à partir des modèles Django** : classes, champs, types, liens et méthodes correspondent toujours au code. Après un changement de modèle :

```bash
python docs/generate_class_diagram.py ../validation_dossier.html
```

## Tests

```bash
python manage.py test
```

GitHub Actions lance les tests à chaque push et pull request (`.github/workflows/tests.yml`).

- `infrastructure/tests/test_workflows.py` rejoue le scénario complet (relevé → incident → réparation → mesure) et **parcourt toutes les pages** de l'application, en administrateur puis en lecture seule, avec les deux sites de démonstration : une page en erreur, un champ inexistant dans un gabarit, ou un lien visible vers une page interdite fait échouer le test.
- `infrastructure/tests/test_admin_pages.py` vérifie la page IA (entraînement réservé aux superutilisateurs, rapport du dernier passage) et la vue d'ensemble (réservée aux administrateurs, filtres, export CSV).
- `infrastructure/tests/test_ml_dashboard.py` vérifie le tableau de bord IA : base vide, données sans modèle entraîné (règles), chaque graphique alimenté après l'entraînement, choix du compteur.
- `infrastructure/tests/test_ml.py` vérifie chaque modèle (contraintes de bon sens, refus d'un modèle moins bon que la règle, pics saisonniers, mois consommé, comparaison PuLP / tri simple) et `check_ml` : 5 OK sur les données de démonstration, sans rien modifier.
- `config/test_runner.py` isole les tests : dossier de modèles d'IA vide et hachage de mot de passe rapide (tests uniquement).

## Travailler à quatre avec Git

1. Ne jamais travailler directement sur `main`.
2. Une branche par tâche : `git checkout -b feature/consumption-modeles`.
3. Committer souvent, puis `git push -u origin feature/...` et ouvrir une pull request.
4. Un autre membre relit avant la fusion ; les tests doivent passer.
5. Les modèles partagés (`accounts`) et le contrat JSON se modifient seulement après accord de l'équipe.
6. Une seule personne crée les migrations d'une app ; en cas de conflit de migrations, `python manage.py makemigrations --merge`.

## Structure

```
aquamind/
├── config/              paramètres et URL du projet
├── accounts/            profils partagés
├── infrastructure/      Student 1 (modèles, services, vues, templates, static, tests)
├── consumption/         compteurs, relevés, tarifs et factures
├── quality_leaks/       qualité de l'eau, règles et incidents
├── sustainability/      cibles, projets, optimisation et audits PDF
├── templates/           base.html, connexion
├── static/              CSS commun
└── docs/                contrat JSON, maquette 3D autonome
```
