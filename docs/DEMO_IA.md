# Démonstration de l'intelligence artificielle : guide pas à pas

Ce guide sert pour la soutenance : comment **prouver** que chaque modèle fonctionne, puis un **cas d'usage**
complet à dérouler en direct (environ 10 minutes). Les chiffres cités sont ceux des données de démonstration
fraîchement chargées ; ils peuvent varier légèrement selon la date.

> Les données du site TEK-UP sont des **estimations** (consommations, réseau) et l'historique d'interventions
> est **simulé** sur trois ans (`infrastructure/management/commands/_maintenance_history.py`). Le dire au jury :
> le but est de montrer la méthode, pas des chiffres SONEDE réels.

## 0. Préparer (avant la soutenance)

Depuis le dossier `smart-water-django`, avec le Python du projet (sous Windows : `.\.venv\Scripts\python.exe`
à la place de `python`, ou après `.\.venv\Scripts\Activate.ps1`) :

```bash
pip install -r requirements-ml.txt
python manage.py migrate
python manage.py seed_demo --reset    # recharge l'école Ennour
python manage.py seed_tekup --reset   # recharge TEK-UP : 3 ans de relevés et d'interventions
python manage.py train_models         # entraîne puis recalcule tout (environ 5 s)
python manage.py check_ml             # attendu : « 5 OK, 0 en échec, 0 ignoré(s) »
python manage.py runserver
```

**Après une répétition**, relancer les deux `--reset`, puis `train_models` : le relevé saisi, l'incident ouvert
automatiquement, l'intervention planifiée et l'optimisation lancée sur l'un des deux sites pendant la répétition sont effacés, et la
démonstration repart des mêmes chiffres. Les comptes utilisateurs ne sont pas touchés.

Se connecter avec un compte **superutilisateur** (les boutons d'entraînement lui sont réservés).
Pour donner ces droits à un compte existant, voir le README.

Ouvrir une première fois la page *Intelligence artificielle* avant la soutenance : au premier affichage après le
démarrage du serveur, le chargement des bibliothèques d'IA prend une dizaine de secondes ; ensuite, moins d'une seconde.

## 1. Prouver que les modèles fonctionnent

### a. Tests automatiques (données construites, bonne réponse connue)

```bash
python manage.py test infrastructure.tests.test_ml
```

Chaque modèle y est testé sur des données fabriquées où l'on sait ce qu'il doit répondre : une hausse
soudaine est signalée mais pas une baisse ni un pic qui revient chaque été, LightGBM bat la moyenne sur une
consommation saisonnière, un Random Forest moins bon que la règle n'est pas activé, PuLP trouve l'optimum là
où le tri simple se trompe, etc. La suite complète : `python manage.py test` (103 tests).

### b. Vérification sur l'installation réelle

`python manage.py check_ml`, ou le bouton **Vérifier les modèles** de la page *Intelligence artificielle*.
Rien n'est modifié : les compteurs de test sont créés dans une transaction annulée. Résultat attendu :

| Modèle | Ce qui est vérifié |
| --- | --- |
| Random Forest | actif ; testé sur les 6 derniers mois jamais vus (AUC ≈ 0,7, comme la règle, à ± 0,1 près) ; un tuyau en fonte de 28 ans réparé il y a 25 jours (≈ 80 %) est plus à risque qu'un PEHD de 3 ans (≈ 10 %) ; vieillir ne fait jamais baisser le risque |
| Isolation Forest | une hausse de +60 % est signalée **et** ouvre un incident ; une baisse de −60 % et un pic qui revient chaque année ne sont pas signalés ; aucune fausse alerte sur les 90 autres relevés |
| LightGBM | erreur sur les mois de test 2,8 m³/jour contre 7,7 pour la moyenne ; un compteur fermé chaque année ce mois-ci est prévu bas (≈ 350 m³ pour 300 attendus, la moyenne en prévoit ≈ 1 140) |
| PuLP | budget 100 : choisit B + C = 90 m³ (optimum), le tri simple aurait pris A = 61 m³ |
| Potabilité (règle) | eau conforme 100 %, eau trouble 75 %, pH et chlore hors seuils 50 % |

## 2. Cas d'usage : « une fuite à la cité universitaire, de la détection à la décision »

Rôle : responsable technique de la technopole El Ghazala. Objectif : savoir quoi surveiller, détecter
une fuite, la faire réparer et choisir les investissements de l'année.

### Étape 0 : l'accueil (30 s)

Après la connexion, l'**Accueil** résume le projet comme le guide : le scénario en quatre étapes
(Enregistrer, Enquêter, Réparer, Mesurer) et les quatre modules, un par étudiant, numérotés comme dans le menu.
Chaque carte mène à sa page.

### Étape 1 : l'intelligence artificielle (3 min)

Menu *Intelligence artificielle › Modèles d'IA*.

- En haut : **4 modèles actifs**, l'erreur de prévision, les fuites en cours, le gain de PuLP.
- Cliquer **Vérifier les modèles** → « 5 OK » : chaque modèle vient d'être testé sur des cas dont la bonne réponse
  est connue. Le détail des cinq vérifications est sur **Détail des modèles**.

À dire : *« Chaque résultat affiché dans l'application porte un badge : Modèle IA, ou Règle quand le modèle
n'est pas disponible. L'application fonctionne toujours, même sans les paquets d'IA. »*

Puis les graphiques, chacun avec sa vue tableau (**Voir le tableau**) :

- **Risque selon l'âge** : les canalisations anciennes en fonte ou en acier sont en haut à droite ;
  **ce que le modèle regarde le plus** : l'âge d'abord, puis la date de la dernière panne et la matière.
- **MTR-GHZ-06** : la consommation mesurée suit la consommation attendue pendant trois ans, sauf en octobre 2026,
  marqué par un triangle rouge *Fuite possible : +49 %*.
- **Prévision sur des mois jamais vus** : en août, LightGBM prévoit la fermeture d'été (≈ 15 m³/jour, réel ≈ 17),
  la moyenne simple non (≈ 58). En octobre, il prévoit une consommation normale : l'écart avec la réalité est
  justement la fuite. À droite, l'erreur par compteur : LightGBM se trompe moins sur les 13 compteurs.
- **PuLP contre tri simple** : la zone bleue montre l'eau gagnée à budget égal (jusqu'à +3 300 m³/an).

### Étape 2 : quels équipements surveiller ? Random Forest (2 min)

Menu *Équipe › Vue d'ensemble* (administrateurs), section équipements, triée par risque décroissant.

- En tête : **GHZ-CND-07** (acier galvanisé, 2001) ≈ 90 % et **GHZ-CND-00** (conduite d'arrivée en fonte, 2001)
  ≈ 85 %, puis la pompe en panne des foyers et les autres conduites anciennes en fonte ou en acier.
  En bas : les canalisations PEHD et les pompes récentes (≈ 10 %).
- Ouvrir **GHZ-CND-07** : son historique d'interventions montre des pannes répétées depuis deux ans.
- Retour sur la carte Random Forest : *Test sur des mois jamais vus*.

À dire : *« Le modèle apprend sur 24 photos mensuelles : pour chaque équipement, son âge, ses pannes passées,
sa matière, et s'il a cassé dans le mois suivant. On l'a testé sur les 6 derniers mois, qu'il n'avait jamais vus :
il fait jeu égal avec notre règle d'expert, en l'ayant appris seul, et il découvre en plus que la fonte et l'acier
cassent plus et que l'entretien préventif protège les pompes. On lui impose des règles de bon sens : un équipement
plus vieux ou plus souvent en panne ne peut jamais être jugé moins risqué. »*

### Étape 3 : une fuite détectée, Isolation Forest (2 min)

Menu *Consommation › Compteurs › MTR-GHZ-06* (cité universitaire).

- Le dernier relevé (1er novembre, consommation d'octobre) est marqué **Fuite possible** : environ **3 000 m³**
  en octobre, contre environ 2 000 m³ les octobres précédents (lignes du 1er novembre 2025 et 2024 du tableau).
  L'incident **FUI-GHZ-001** est en investigation (*Qualité & fuites › Incidents*).
- Ouvrir ensuite **MTR-GHZ-10** (terrains Olympico) : l'arrosage multiplie la consommation par six chaque été
  (environ 1 750 m³ en juillet contre 270 en janvier), mais **aucun** relevé n'est signalé.

À dire : *« Le modèle n'a besoin d'aucun exemple de fuite. Il compare chaque relevé à ce que ce compteur consomme
d'habitude à cette période de l'année : l'arrosage de l'été n'est pas une fuite, une hausse de près de 50 % en octobre en est une. »*

### Étape 4 : détection en direct (2 min)

*Consommation › Compteurs › MTR-GHZ-01* (TEK-UP), bouton **Nouveau relevé** :

- Date : aujourd'hui ;
- Index cumulé : **dernier index affiché + 2 000** (64 957 avec les données fraîches : le dernier index est 62 957
  au 1er novembre 2026) ;
- Enregistrer.

Résultat : *« Consommation inhabituelle sur ce relevé : fuite possible »* et *« Un incident de fuite a été ouvert
automatiquement »*. Dans *Qualité & fuites › Incidents*, le nouvel incident contient la preuve : la consommation
journalière mesurée et la consommation habituelle.

(Le relevé doit être saisi dans le mois et demi qui suit le dernier : + 2 000 m³ représentent alors au moins deux
fois la consommation habituelle de TEK-UP, environ 21 m³/jour.)

### Étape 5 : réparer (1 min)

Depuis l'incident : **Compléter** (technicien, canalisation suspectée), puis **Planifier la réparation** →
une intervention corrective est créée sur l'équipement. Sa clôture remet l'équipement en service.
Puis, sur la page IA : **Entraîner les modèles** → le Random Forest apprend aussi cette nouvelle panne.

### Étape 6 : prévoir la consommation, LightGBM (1 min)

Fiche d'un compteur, encadré *Prévision 30 jours* (badge Modèle IA). Sur la page IA, carte LightGBM :
**2,8 m³/jour** d'erreur sur les mois de test, contre **7,7** pour la moyenne simple.

À dire : *« Un seul modèle pour tous les compteurs : il apprend un multiplicateur saisonnier, par exemple
“en août, un campus consomme 20 % de son niveau habituel”. Il n'est activé que s'il bat la moyenne simple
sur des mois qu'il n'a jamais vus. »*

### Étape 7 : choisir les projets de l'année, PuLP (1 min)

*Économies & audits › Optimiser le budget* : site **Technopole El Ghazala**, budget **50 000** TND → *Lancer l'optimisation*.

- PuLP retient 3 projets pour exactement 50 000 TND : **15 300 m³/an** économisés.
- Le message indique qu'un tri simple (« meilleur rapport m³/TND d'abord ») n'aurait économisé que
  **12 000 m³** : **+3 300 m³** avec le même budget.

### Étape 8 : potabilité, une règle assumée (30 s)

*Qualité & fuites › Analyses* : l'analyse de la cité U respecte 3 seuils sur 4 (chlore 0,18 mg/L < 0,2).

À dire : *« Pas de modèle d'IA ici : sans analyses étiquetées pour l'entraîner, une règle réglementaire
transparente est plus sûre. »*

## 3. Questions probables du jury

- **Pourquoi le Random Forest ne bat-il pas nettement la règle ?** La règle a été écrite avec les bonnes variables
  (âge, pannes). Le modèle la retrouve seul à partir des données et apprend en plus la matière et l'effet de
  l'entretien. Avec une dizaine de pannes de test, l'AUC n'est connue qu'à ± 0,1 près : il ne serait pas honnête
  d'annoncer un gagnant. Le modèle est refusé automatiquement s'il fait nettement moins bien.
- **Le risque de 84 % est-il une probabilité ?** C'est un score de risque issu d'un modèle qui équilibre les
  pannes (rares) et les mois sans panne : il sert à classer les équipements, pas à annoncer une probabilité exacte.
- **Pourquoi un modèle non supervisé pour les fuites ?** On n'a aucun historique de fuites étiquetées.
  L'Isolation Forest isole ce qui est inhabituel, sans exemples.
- **Que se passe-t-il sans les paquets d'IA ?** Chaque fonction a une règle de secours ; le badge passe à
  « Règle » et `check_ml` affiche « IGNORÉ » au lieu de « ÉCHEC ».
- **Comment éviter la triche dans les données ?** Chaque photo du Random Forest n'utilise que les interventions
  antérieures ; les modèles sont toujours testés sur des mois qu'ils n'ont jamais vus.
