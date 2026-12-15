# Strava Forme

Tableau de bord local (FastAPI + HTML/JS vanilla) qui lit les activités Strava,
calcule charge, forme (CTL), fatigue (ATL) et fraîcheur (TSB), affiche des
alertes de surcharge, et demande une note RPE après chaque sortie.

Tout tourne sur `127.0.0.1:8765` : aucune donnée ne quitte la machine, aucun
CDN, aucune dépendance front-end, pas d'étape de build.

## Prérequis

- macOS (les notifications utilisent `terminal-notifier` s'il est présent,
  sinon `osascript`).
- **Python 3.14**, par exemple :
  `/Library/Frameworks/Python.framework/Versions/3.14/bin/python3.14`.
- Le dépôt voisin `strava-mcp` installé en **editable** dans le venv du projet
  (c'est lui qui parle à l'API Strava).
- Les identifiants Strava dans `~/.strava-mcp.env`
  (`STRAVA_CLIENT_ID`, `STRAVA_CLIENT_SECRET`, `STRAVA_ACCESS_TOKEN`,
  `STRAVA_REFRESH_TOKEN`).

### Créer le venv et installer

```bash
cd "/Users/jonathanguhring/Documents/Projet par défaut/strava-forme"

PYTHON=/Library/Frameworks/Python.framework/Versions/3.14/bin/python3.14
$PYTHON -m venv .venv

# Le paquet s'appelle mcp-strava, le module strava_mcp.
.venv/bin/python -m pip install -e ../strava-mcp
.venv/bin/python -m pip install fastapi uvicorn
```

macOS peut marquer les fichiers de l'installation editable comme « hidden »,
ce qui empêche Python de lire le `.pth` et casse `import strava_mcp`. Si
`ModuleNotFoundError: No module named 'strava_mcp'` apparaît :

```bash
chflags -R nohidden .venv
```

(`scripts/install-service.sh` le fait automatiquement avant d'installer le
service.)

### Authentification Strava

```bash
.venv/bin/strava-mcp auth
```

La commande écrit `~/.strava-mcp.env`. Le rafraîchissement des tokens met ce
fichier à jour tout seul.

## Démarrage manuel

```bash
cd "/Users/jonathanguhring/Documents/Projet par défaut/strava-forme"
.venv/bin/python -m uvicorn strava_forme.app:app --host 127.0.0.1 --port 8765
```

Ouvre <http://127.0.0.1:8765/>, puis clique sur **Mettre à jour** pour la
première synchronisation (l'import initial peut prendre un moment).

À chaque chargement, si des sorties récentes n'ont pas encore de RPE, la
fenêtre de notation s'ouvre sur la plus récente. Le lien
`http://localhost:8765/?rpe=<id>` ouvre directement la sortie demandée.
« Plus tard » ferme la fenêtre ; elle revient au prochain chargement tant que
la sortie reste à noter.

## Service launchd (démarrage automatique)

```bash
scripts/install-service.sh
```

Le script :

1. résout le dossier du projet et nettoie le drapeau `hidden` du venv ;
2. remplit `launchd/com.jonathanguhring.stravaforme.plist` (placeholders
   `__PROJECT_DIR__` et `__HOME__`) ;
3. installe le plist dans `~/Library/LaunchAgents/` ;
4. démarre le service avec `launchctl bootstrap gui/$(id -u)`.

Le service s'appelle `com.jonathanguhring.stravaforme`, démarre au login
(`RunAtLoad`) et est relancé s'il s'arrête (`KeepAlive`). Journaux :

- `~/Library/Logs/strava-forme.log`
- `~/Library/Logs/strava-forme.err.log`

Pour l'arrêter et le retirer :

```bash
scripts/install-service.sh uninstall
```

État du service :

```bash
launchctl print gui/$(id -u)/com.jonathanguhring.stravaforme
```

## Remplir les tracés des activités existantes

La v2 stocke le tracé GPS (`summary_polyline`) de chaque sortie. Les activités
importées avant cette version n'en ont pas : un réimport complet les remplit.

```bash
launchctl bootout "gui/$(id -u)/com.jonathanguhring.stravaforme" 2>/dev/null || true
.venv/bin/python scripts/backfill.py
scripts/install-service.sh
```

Le script supprime le curseur `last_sync`, relance un import complet puis
réinstalle le service. Un import complet reste une vingtaine de requêtes,
compatible avec le quota Strava.

## Où vivent les données

Par défaut, la base SQLite est dans :

```
~/.local/share/strava-forme/strava_forme.sqlite
```

Pour utiliser un autre dossier (une base par dossier) :

```bash
export STRAVA_FORME_DATA="/chemin/vers/mes-donnees"
```

La base contient les activités mises en cache, les feedbacks RPE et le suivi
quotidien (sommeil, fatigue, courbatures, stress, humeur). Elle est créée au
premier démarrage ; le schéma est aussi initialisé au lancement du service,
donc un dossier de données vide fonctionne.

Pour le service launchd, passe une variable d'environnement via un bloc
`EnvironmentVariables` dans le plist (le template est
`launchd/com.jonathanguhring.stravaforme.plist`), puis réinstalle le service.
Exemple :

```xml
<key>EnvironmentVariables</key>
<dict>
  <key>STRAVA_FORME_DATA</key>
  <string>/chemin/vers/mes-donnees</string>
</dict>
```

## Régler `FALLBACK_FACTOR`

Quand une sortie n'a pas encore de RPE, la charge est estimée à partir du
« relative effort » Strava (suffer score) :

```
charge estimée = relative effort × FALLBACK_FACTOR
```

La valeur par défaut est `6.0`, définie dans `strava_forme/config.py` :

```python
FALLBACK_FACTOR = 6.0
```

Modifie-la, puis redémarre l'app (ou le service) pour recalculer les charges.
Dès qu'une sortie est notée, c'est le sRPE (`RPE × minutes`) qui prime.

## Notification de nouvelle sortie

Après une synchronisation qui ajoute au moins une activité, l'app envoie une
notification locale « Nouvelle sortie — <nom> — note ton RPE » avec un lien
vers `/?rpe=<id>`. C'est la sortie la plus récente par `start_date_local` qui
est annoncée. Une notification qui échoue n'a aucun effet sur la synchro.

**Limite assumée :** il n'y a pas de push natif vers le téléphone (pas
d'application mobile, pas de APNs/FCM). Le dashboard est local. Pour recevoir
quand même une alerte sur ton téléphone, active [ntfy](https://ntfy.sh) :

```bash
export STRAVA_FORME_NTFY_URL="https://ntfy.sh/ton-sujet-prive"
```

L'app envoie alors aussi le titre, le message et le lien cliquable à ce topic.
Pour le service launchd, ajoute la variable dans le plist (voir plus haut),
puis réinstalle le service.

## Tous les sports sont comptés

Distance, temps, charge et alertes incluent **toutes** les activités Strava
(course, vélo, natation, randonnée, musculation, yoga, ski…), pas seulement la
course à pied. Les sports connus ont un libellé français ; les autres affichent
leur type Strava brut.

## Planning prévisionnel

La section **Planning** permet d'anticiper les séances à venir. Clique sur
**Ajouter une séance**, puis renseigne au minimum la date et le sport ; le nom,
la durée (minutes), la distance (km), le D+, le RPE prévu (0-10) et une note
sont optionnels. Une séance peut ensuite être modifiée ou supprimée.

Deux vues sont disponibles : **Liste** (les séances des 60 jours précédents
aux 90 jours suivants, par date croissante) et **Semaine** (grille de 7 jours,
navigable avec ‹ ›). Le résumé compare la charge prévue de la semaine en cours (lundi -
dimanche) à la charge déjà réalisée et affiche l'écart en pourcentage ainsi
que le TSB projeté à J+7 si le plan était suivi.

La charge prévue d'une séance (en sRPE) vaut **RPE cible × durée en minutes**.
Si la séance ne précise pas de RPE cible, un RPE par défaut propre au sport
s'applique (5 pour la course et le vélo, 6 pour la natation, la musculation et
les autres entraînements, 4 sinon) ; une charge stockée explicitement, quand
elle existe, prime sur ce calcul. Sans durée, la charge comptée est de 0.

Quand au moins une séance future a une charge prévue, le graphique de forme
affiche en plus la série **« CTL prévu (planning) »**, projetée à partir du
plan sur au moins 28 jours (horizon prolongé jusqu'à deux semaines après la
dernière séance prévue, sans dépasser 90 jours). Sans séance future, cette
série n'apparaît pas.

Si la charge prévue de la semaine dépasse 130 % de la moyenne des quatre
dernières semaines (28 jours précédant aujourd'hui, divisée par 4), une
alerte « Semaine prévue trop chargée » est affichée.

Les séances peuvent aussi venir du calendrier COROS : voir la section
suivante. Elles sont distinguées des séances créées à la main, qui portent
le badge « Manuel ».

## COROS : récupération et planning

L'app importe (en lecture seule) les métriques quotidiennes COROS — sommeil,
VFC (HRV), fréquence cardiaque de repos, stress, charge d'entraînement,
récupération, VO2max, pas et calories — et les séances du calendrier
COROS (60 jours en arrière, 30 jours en avant). Ces séances apparaissent
dans les vues Liste et Semaine du planning, avec leur charge prévue COROS
(charge TL), qui alimente aussi la série « CTL prévu (planning) ».

### Installation et connexion

```bash
scripts/install-coros.sh
```

Le script installe Node.js 22 et le CLI `coros-mcp` sous
`~/.local/node/bin` (sans toucher à la configuration du shell), puis
affiche les commandes de connexion :

```bash
~/.local/node/bin/coros-mcp login-start
~/.local/node/bin/coros-mcp login-finish <code>
```

Par défaut, l'app appelle `~/.local/node/bin/coros-mcp`. Pour utiliser un
autre binaire, définis `COROS_MCP_BIN` (chemin absolu recommandé, car le
service launchd démarre avec un PATH minimal) — le dossier du binaire est
ajouté au PATH lors de l'appel, car `coros-mcp` démarre via
`#!/usr/bin/env node` et doit trouver `node` même sous launchd. Pour le
service, passe la variable via `EnvironmentVariables` dans le plist puis
réinstalle le service (voir « Où vivent les données »).

### Synchronisation

- **Automatique, toutes les 24 h** par défaut (intervalle
  `STRAVA_FORME_SYNC_INTERVAL_S`, partagé avec la synchro Strava), au
  démarrage si aucun import COROS récent n'est enregistré.
- **Manuelle** avec le bouton **Synchroniser** de la carte COROS
  (`POST /api/coros/sync`).
- `STRAVA_FORME_COROS_SYNC=0` désactive uniquement la tâche de fond ;
  le bouton et le script d'import initial continuent de fonctionner.

### Import initial

```bash
launchctl bootout "gui/$(id -u)/com.jonathanguhring.stravaforme" 2>/dev/null || true
chflags -R nohidden .venv
.venv/bin/python scripts/coros-backfill.py --days 30
scripts/install-service.sh
```

`--days` (30 par défaut) fixe le nombre de jours de métriques quotidiennes
importés ; le script ignore `STRAVA_FORME_COROS_SYNC` (c'est une demande
manuelle explicite) et affiche les compteurs importés.

### Carte « Récupération COROS »

La carte affiche les métriques du jour : **Sommeil** (durée totale et score
/100), **HRV** (ms), **FC de repos** (bpm), **Stress**, **Charge courte**
et **Charge longue** (charges TL), **Récupération** (% et niveau) et
**VO2max**. Une métrique absente s'affiche « — » plutôt que 0. La ligne de
statut au-dessus de la carte indique la date de la dernière synchro
réussie, ou l'erreur en cours.

### Provenance du sommeil

Dans le questionnaire Hooper, une note de sommeil saisie à la main prime
toujours. À défaut, si COROS a un score de sommeil pour le jour, une note
estimée 1-5 est proposée (score < 50 → 1, < 65 → 2, < 75 → 3, < 85 → 4,
≥ 85 → 5) et signalée « Sommeil estimé depuis COROS » ; elle ne remplit
jamais un champ déjà renseigné. Sans note manuelle ni score COROS, le
champ reste vide (« — »). La fusion se fait en mémoire : la base n'est
jamais réécrite par les données COROS.

### Éditions locales des séances COROS

Modifier ou supprimer une séance importée de COROS est **définitivement
local** : une séance éditée ou supprimée à la main n'est jamais écrasée ni
réaffichée par les resynchronisations suivantes. En revanche, une séance
non éditée qui disparaît du calendrier COROS est masquée localement.

### Limites assumées

- **Lecture seule** : l'app ne fait qu'appeler les outils `query*` de
  `coros-mcp` ; rien n'est jamais écrit dans COROS (ni séance, ni
  métrique).
- **Parsing textuel** : les outils COROS répondent en texte formaté,
  parsé par expressions régulières. Si COROS change son format, un import
  peut échouer : l'erreur s'affiche dans la carte (bandeau) et les
  journaux, sans bloquer Strava ni le reste du tableau de bord.
- **Session à renouveler** : si la connexion COROS expire, la carte
  affiche « Session COROS expirée : relance `coros-mcp login-start` ».
  Relance `login-start` puis `login-finish <code>`, puis resynchronise
  (bouton, tâche de fond 24 h ou script d'import initial).

## Tests

```bash
.venv/bin/python -m pytest -q
```

Si pytest échoue avec `ModuleNotFoundError: strava_mcp`, relance d'abord
`chflags -R nohidden .venv`.
