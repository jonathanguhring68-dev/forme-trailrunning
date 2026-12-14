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

## Tests

```bash
.venv/bin/python -m pytest -q
```

Si pytest échoue avec `ModuleNotFoundError: strava_mcp`, relance d'abord
`chflags -R nohidden .venv`.
