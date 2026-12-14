# Strava Forme v3 — données COROS et planning prévisionnel

**Date :** 2026-12-14
**Statut :** proposition, en attente de validation
**Auteur :** Jonathan Guhring + agent

## Intention

La v2 affiche la charge passée et projette trois scénarios génériques. Deux
manques restent :

1. **Le sommeil et la récupération** sont saisis à la main, alors que la
   montre COROS les mesure déjà. La saisie est incomplète et tardive.
2. **Les séances prévues** (calendrier COROS ou envies personnelles) sont
   invisibles : impossible de voir si la semaine à venir est cohérente avec la
   forme du moment, ni de comparer prévu et réalisé.

La v3 importe les données COROS utiles, les combine au questionnaire
bien-être existant, et ajoute un planning de séances futures qui alimente la
projection de charge.

## Demandes explicites

- Prendre les données COROS : **sommeil détaillé, HRV et FC de repos, stress et
  récupération, charge d'entraînement COROS, tout ce que l'API expose**.
- COROS **en complément** du questionnaire : le Hooper reste prioritaire,
  COROS pré-remplit sommeil et FC de repos quand la saisie manque.
- Planning composé de **séances du calendrier COROS et de séances manuelles**.
- Afficher le planning en **liste ET en calendrier semaine**.

## Décisions

### 1. Architecture d'intégration COROS

`coros-mcp` (CLI officielle COROS, Node ≥ 18) est appelée **en sous-processus**
par un module Python. Ce choix évite un serveur MCP supplémentaire et garde le
dashboard autonome : après import, tout est lisible hors ligne dans SQLite.

- Binaire par défaut : `~/.local/node/bin/coros-mcp`, surchargeable par
  `COROS_MCP_BIN`.
- Trois commandes utilisées : `list-tools` (découverte), `describe-tool`
  (schéma), `call-tool --tool … --arguments-json …` (lecture).
- Aucune écriture vers COROS : l'import est strictement en lecture.
- La session COROS vit dans `~/.coros-mcp-skill-gateway-ts/<région>/`, hors du
  dépôt. Aucun identifiant n'est stocké par l'application.

### 2. Découverte des outils COROS

Les noms et schémas des outils sont propres au compte et à la région. Une
première étape, exécutée à la main après connexion, enregistre le catalogue :

```bash
coros-mcp list-tools --refresh
coros-mcp describe-tool --tool <outil>
coros-mcp call-tool --tool <outil> --arguments-json '{"...": "..."}'
```

Le catalogue obtenu est résumé dans `strava_forme/coros_tools.py` (nom d'outil,
arguments, champs extraits). Si un outil attendu manque, l'import ignore la
donnée correspondante et journalise un avertissement : le dashboard continue de
fonctionner avec les champs disponibles.

### 3. Stockage

Deux tables ajoutées, migrées automatiquement comme `summary_polyline` :

```sql
CREATE TABLE IF NOT EXISTS coros_daily (
  day TEXT PRIMARY KEY,
  sleep_total_s INTEGER,
  sleep_score INTEGER,
  sleep_deep_s INTEGER,
  sleep_rem_s INTEGER,
  sleep_light_s INTEGER,
  sleep_awake_s INTEGER,
  hrv REAL,
  resting_hr REAL,
  stress REAL,
  recovery_s INTEGER,
  training_load REAL,
  vo2max REAL,
  raw_json TEXT,
  fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS planned_sessions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source TEXT NOT NULL,              -- 'manual' | 'coros'
  external_id TEXT,                  -- id COROS, NULL pour manuel
  day TEXT NOT NULL,
  start_time TEXT,
  sport TEXT NOT NULL,
  name TEXT,
  duration_s INTEGER,
  distance_m REAL,
  elevation_m REAL,
  target_rpe INTEGER,
  planned_load REAL,
  note TEXT,
  raw_json TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  edited INTEGER NOT NULL DEFAULT 0,   -- 1 = modifiée localement
  deleted INTEGER NOT NULL DEFAULT 0,  -- 1 = supprimée localement (COROS)
  UNIQUE(source, external_id)
);
CREATE INDEX IF NOT EXISTS idx_planned_day ON planned_sessions(day);
```

Les séances COROS sont **éditables localement**. Une modification pose
`edited = 1` ; une suppression pose `deleted = 1` (suppression logique, la
ligne reste comme pierre tombale). L'import COROS ne réécrit jamais une ligne
`edited = 1` ou `deleted = 1` : les choix locaux sont conservés. Une séance
manuelle se modifie et se supprime normalement (suppression physique).

### 4. Fusion bien-être

Ordre de priorité, champ par champ :

| Champ | Source prioritaire | Repli |
|---|---|---|
| sommeil | saisie Hooper du jour | `coros_daily.sleep_*` |
| FC de repos | saisie Hooper | `coros_daily.resting_hr` |
| fatigue, courbatures, stress, humeur | saisie Hooper | aucune |

L'interface indique la provenance (`COROS` ou `saisie`) à côté de chaque valeur.
Le calcul de l'indice bien-être existant ne change pas : il continue d'utiliser
les valeurs Hooper, complétées par COROS quand elles manquent.

### 5. Charge prévue

Une séance planifiée produit une charge prévue :

1. `planned_load` fourni par COROS s'il existe ;
2. sinon `target_rpe × durée_min` (sRPE), si le RPE cible est connu ;
3. sinon `durée_min × RPE_PAR_DÉFAUT[sport]`, avec un barème documenté
   (course/trail 5, vélo 5, natation 6, renfo 6, autres 4).

La charge prévue d'un jour est la somme de ses séances. Les jours sans séance
valent zéro. Le planning n'écrase jamais la charge réalisée : pour un jour
passé, la charge réelle reste la référence ; pour un jour futur, la charge
prévue alimente la projection.

### 6. Projection avec le planning

Nouvelle fonction pure dans `load.py` :

```python
def project_with_plan(
    by_day: Mapping[str, float],
    planned_by_day: Mapping[str, float],
    days: int,
    today: date,
) -> list[LoadPoint]:
    """CTL/ATL/TSB en appliquant la charge prévue aux jours futurs."""
```

- historique réel jusqu'à aujourd'hui ;
- charge prévue de demain au dernier jour de l'horizon ;
- horizon = `max(28, dernier jour planifié - aujourd'hui + 14)`, plafonné à 90
  jours pour garder le graphique lisible.

Le graphique de charge garde les scénarios existants et ajoute une ligne
**« prévu »** en pointillé, visible quand le planning contient au moins une
séance future. Une carte résume : charge prévue sur 7 jours, charge réalisée
sur 7 jours, écart en %, et TSB prévu à J+7.

### 7. Alertes planning

Une seule règle nouvelle, pour rester lisible : si la charge prévue des 7
prochains jours dépasse de plus de 30 % la moyenne des 28 derniers jours
réalisés, une alerte « semaine prévue trop chargée » apparaît, avec le chiffre.
Les alertes de surcharge existantes ne changent pas.

### 8. Interface

Nouvelle section « Planning », sous les graphiques de volume, avec deux vues :

- **Liste** : prochaines séances triées par date ; badge `COROS` ou `Manuel` ;
  formulaire d'ajout rapide (date, sport, nom, durée ou distance, D+, RPE
  prévu, note) ; modification et suppression pour toutes les séances, avec un
  marqueur « modifiée localement » sur les séances COROS ajustées.
- **Semaine** : grille lundi–dimanche, navigation semaine précédente/suivante,
  une pastille par séance (sport, durée, charge prévue). Le jour courant est
  mis en évidence.

Un bouton « Resynchroniser COROS » appelle l'import à la demande et affiche
l'état (`OK`, `session expirée`, `outil indisponible`). En cas de session
expirée, un bandeau renvoie vers `coros-mcp login-start`.

Les données du jour (sommeil, HRV, FC de repos, stress, récupération) sont
affichées dans une carte « Récupération COROS » au-dessus du questionnaire
bien-être.

### 9. Synchronisation

L'import COROS rejoint la boucle de fond existante, après la synchro Strava :

- une tentative par 24 h, ou à la demande via l'API ;
- échec COROS ⇒ Strava et le dashboard ne sont pas affectés, erreur
  journalisée, état exposé dans `/api/state` ;
- curseur `coros_last_sync` dans `sync_state` ;
- import idempotent : `UPSERT` par `day` et par `(source, external_id)` ;
- une séance COROS `edited = 1` ou `deleted = 1` n'est jamais réécrite.

Fenêtres d'import : 30 derniers jours pour les métriques quotidiennes, 60 jours
passés + 90 jours futurs pour le calendrier.

### 10. API

| Méthode | Route | Rôle |
|---|---|---|
| `GET` | `/api/planning` | séances de la fenêtre + résumé de charge |
| `POST` | `/api/planning` | créer une séance manuelle |
| `PUT` | `/api/planning/{id}` | modifier une séance (COROS : pose `edited`) |
| `DELETE` | `/api/planning/{id}` | supprimer (COROS : pose `deleted`) |
| `POST` | `/api/coros/sync` | import COROS à la demande |
| `GET` | `/api/state` | ajoute `planning`, `coros`, `recovery` |

Une séance supprimée n'apparaît plus dans `GET /api/planning` ni dans l'état,
mais sa ligne subsiste pour empêcher l'import de la recréer.

### 11. Tests et vérification

- Tests unitaires : mapping des réponses COROS, fusion bien-être, charge prévue,
  projection avec plan, CRUD planning, édition locale d'une séance COROS
  conservée après réimport, suppression locale non ressuscitée, endpoints.
- Tests statiques : présence des deux vues, du formulaire et des badges.
- Vérification réelle : `list-tools`, un `call-tool` par famille de données,
  import dans une base jetable, puis dans la base live ; contrôle headless des
  deux vues et du graphique « prévu ».
- Aucun test ne dépend du réseau : la CLI est injectée (`call=fake_call`).

### 12. Déploiement et documentation

- Nouvelle branche `feat/coros-planning`, empilée sur `feat/strava-forme`
  (la v2 n'est pas encore fusionnée).
- README : installation de Node dans `~/.local/node`, installation de
  `coros-mcp`, connexion, variables `COROS_MCP_BIN` et
  `STRAVA_FORME_COROS_SYNC`, procédure de réimport.
- Le service launchd n'a pas besoin de Node : l'application appelle le binaire
  par chemin absolu.

## Hors périmètre

- Écriture de séances vers le calendrier COROS.
- Génération automatique d'un plan d'entraînement.
- Import d'un plan externe (fichier, ICS).
- Analyse des phases de sommeil au-delà de l'affichage brut.
- Multi-utilisateurs.

## Risques

| Risque | Réponse |
|---|---|
| Outils COROS non documentés ou instables | Découverte guidée, mapping tolérant, données brutes conservées |
| Session COROS expirée | État visible + bandeau de reconnexion, pas de crash |
| Import long ou bloquant | Sous-processus avec timeout, exécuté dans la boucle de fond |
| Séance COROS éditée puis mise à jour dans COROS | L'édition locale gagne et reste marquée « modifiée localement » |
| Suppression locale ressuscitée par un import | Suppression logique conservée, l'import ignore les pierres tombales |
| Données de sommeil contradictoires | Hooper prioritaire, provenance affichée |
