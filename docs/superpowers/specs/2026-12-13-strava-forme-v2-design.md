# Strava Forme v2 — notes par sortie et cartes

**Date :** 2026-12-13
**Statut :** validé le 2026-12-13
**Auteur :** Jonathan Guhring + agent

## Intention

La v1 fait le travail de fond : la charge, la forme, les alertes et la saisie
RPE existent. À l'usage, trois frictions restent :

1. La fenêtre RPE demande une note sans montrer **de quelle sortie on parle**
   (km, D+, durée, tracé). On note à l'aveugle.
2. Les graphiques de volume sont figés sur une vue hebdomadaire de deux ans :
   impossible de regarder **la semaine, le mois ou l'année**.
3. Une sortie non notée sort de la fenêtre de 7 jours sans moyen de la noter
   ensuite ; et le service ne se **resynchronise jamais tout seul**, malgré la
   promesse des 24 h.

La v2 corrige ces trois points, sans changer le modèle de charge ni les
alertes.

## Demandes explicites

- Afficher **km, D+ et durée** dans la fenêtre RPE.
- Choix de période **1 semaine / 1 mois / 1 an** pour les graphiques de volume.
- Pouvoir **cliquer n'importe quelle activité** pour saisir ou modifier son RPE.
- Plafonner les sorties proposées automatiquement à **7**.
- Afficher une **carte (tracé) pour chaque activité**.
- Prendre en compte les **sorties sur tapis**.
- Resynchroniser automatiquement toutes les 24 h.

## Décisions

### 1. Fenêtre RPE enrichie

La fenêtre affiche, sous le nom de la sortie :

- une ligne d'identité : jour, sport ;
- trois statistiques : **distance (km)**, **D+ (m)**, **durée** ;
- un **tracé SVG** de la sortie, ou un message clair s'il n'y a pas de GPS ;
- le RPE, les 5 items de ressenti et la note libre, comme aujourd'hui.

Quand l'activité est déjà notée, la fenêtre s'ouvre **préremplie** (RPE, note,
ressenti du jour) et le bouton enregistre une modification. Le titre devient
« Modifie ta note » ; sinon « Note ta sortie ».

Le tracé est **hors ligne** : pas de tuiles, pas de CDN. Un simple SVG déduit
des coordonnées GPS, avec un point de départ vert et un point d'arrivée orange.

### 2. Périodes des graphiques de volume

Un sélecteur unique, au-dessus des deux cartes km et temps, propose :

| Choix | Barres | Fenêtre |
|---|---|---|
| 1 semaine | 7 barres journalières | 7 derniers jours, aujourd'hui inclus |
| 1 mois | 30 barres journalières | 30 derniers jours glissants |
| 1 an | 12 barres mensuelles | mois courant + 11 mois précédents |

Le choix s'applique aux **deux** graphiques. Défaut : **1 mois**.
Les valeurs sont calculées côté page à partir de `state.activities` (qui
contient déjà km et durée sur 730 jours) : aucun nouvel appel réseau, aucun
changement de payload.

Le graphique temps garde des valeurs en heures pour l'échelle, mais les
infobulles affichent la durée lisible (« 1 h 05 », « 45 min »).

### 3. Noter n'importe quelle activité

- Chaque ligne du tableau est cliquable (souris + clavier via le bouton de la
  cellule RPE) et ouvre la fenêtre de note de cette sortie.
- Une activité déjà notée s'ouvre en modification ; une activité non notée
  s'ouvre vierge.
- Cela rend notable l'historique ancien, sans le reproposer automatiquement.

### 4. Plafond de 7 relances

`pending` ne contient plus que les **7 activités non notées les plus récentes**
(> 20 min, dans les 7 derniers jours). Les suivantes restent accessibles par le
tableau. Le deep link `?rpe=<id>` fonctionne pour **toute** activité, y compris
hors `pending` : il cherche d'abord dans `pending`, puis dans `activities`.

### 5. Carte par activité, sans GPS factice

- Nouvelle colonne `activities.summary_polyline` (TEXT, nullable), remplie
  depuis `SummaryActivity.map.summary_polyline`.
- Nouvel endpoint `GET /api/activities/{id}` qui renvoie le détail utile à la
  fenêtre : activité (avec note), ressenti du jour, et tracé décodé
  `[[lat, lon], …]` (ou `null`).
- Décodage **côté serveur** (`strava_forme/geo.py`, algorithme polyline
  standard), sous-échantillonné à **300 points** maximum en conservant départ
  et arrivée. Le tableau de bord (`/api/state`) ne porte jamais les tracés :
  payload inchangé.
- Côté page, le tracé est dessiné en SVG : `viewBox` calé sur la boîte
  englobante, proportions conservées, trait orange Strava, départ vert,
  arrivée orange foncé.

### 6. Tapis et absence de GPS

- Une sortie sur tapis **compte normalement** dans la charge et les volumes :
  c'est déjà le cas, tous les sports comptent.
- Sans polyline, aucune carte n'est inventée : la fenêtre affiche
  « Sortie sur tapis — pas de tracé GPS » pour `VirtualRun`, et
  « Pas de tracé GPS pour cette sortie » sinon.
- On ne stocke pas `trainer` : le drapeau Strava n'est pas fiable pour les
  sorties sur tapis (il apparaît surtout sur muscu/yoga), et l'absence de
  polyline suffit à décider.
- Un tracé dégénéré (points identiques) est traité comme absent.

### 7. Synchro automatique toutes les 24 h

- Une tâche de fond démarre avec l'application (`lifespan`).
- Au démarrage, elle calcule le délai restant depuis `last_sync` :
  - jamais synchronisé → synchro immédiate ;
  - `last_sync` vieux de plus de 24 h → synchro immédiate ;
  - sinon → attend le reste des 24 h.
- Elle réutilise `sync.sync` (verrou déjà en place), ouvre sa propre connexion
  SQLite, journalise les erreurs et **continue** la boucle ; une notification
  part si des activités ont été ajoutées.
- Réglages : `STRAVA_FORME_SYNC_INTERVAL_S` (défaut 86400) et
  `STRAVA_FORME_AUTO_SYNC=0` pour désactiver. Les tests désactivent la boucle.
- Le bouton manuel ne change pas ; une synchro manuelle et une synchro auto ne
  se chevauchent pas (même verrou).

## Hors périmètre

- Carte plein écran, zoom/pan, tuiles, fond de plan, profil altimétrique.
- Heatmap ou comparaison de parcours.
- Nouveau modèle de charge, nouveaux seuils d'alerte.
- Multi-utilisateurs, hébergement public, OAuth supplémentaire.
- Rafraîchissement automatique de la page ouverte (seule la synchro serveur
  est planifiée ; la page se met à jour à l'ouverture ou via le bouton).

## Contrats techniques

### Base de données

- `SCHEMA` : ajout de `summary_polyline TEXT` à `activities`.
- `init_db` : migration idempotente (`PRAGMA table_info` puis
  `ALTER TABLE activities ADD COLUMN summary_polyline TEXT`), pour les bases
  existantes.
- `_ACTIVITY_COLUMNS` et l'upsert incluent la colonne ; une resynchro complète
  remplit les lignes anciennes.

### `strava_source`

- `ActivityRow.summary_polyline: str | None = None` (en fin de dataclass, pour
  ne pas casser les constructions existantes).
- `to_row` lit `activity.map.summary_polyline` si `map` existe, sinon `None`.

### `geo.py`

- `decode_polyline(encoded: str) -> list[tuple[float, float]]` (lat, lon).
- `downsample(points, limit=300)` : garde le premier, le dernier, et un pas
  régulier ; renvoie `[]` si moins de 2 points distincts.
- `route_points(encoded: str | None, limit=300) -> list[list[float]] | None`.

### API

`GET /api/activities/{activity_id}` :

```json
{
  "activity": { "...": "même forme que state.activities + note" },
  "wellness": {"sleep": 4, "fatigue": 2, "soreness": 1, "stress": 2, "mood": 4, "note": "…"} ,
  "route": [[45.19, 5.72], [45.20, 5.73]]
}
```

- `wellness` vaut `null` si aucun ressenti ce jour-là.
- `route` vaut `null` sans polyline exploitable.
- 404 si l'activité n'existe pas.
- La note de l'activité (`feedback.note`) est exposée dans `activity.note`.

`state.pending` est tronqué à 7 après tri décroissant. `state.activities`
gagne `note` (nullable), sans autre changement.

### Page

- `index.html` : sélecteur de période (groupe de boutons), trois statistiques
  et zone de carte dans la modale.
- `app.js` : état de période, agrégation jour/mois, rendu des barres,
  ouverture au clic/lien, chargement du détail, préremplissage, dessin SVG du
  tracé, messages tapis/sans GPS.
- `styles.css` : contrôles de période, statistiques de la modale, carte SVG,
  lignes cliquables (survol/focus), bouton RPE.

## Migration et déploiement

1. Tests verts (`pytest`).
2. Redémarrage du service launchd : la migration ajoute la colonne.
3. `scripts/backfill.py` : supprime `last_sync` puis relance un import complet
   pour remplir les polylines des ~1 682 activités existantes.
4. Vérification réelle : un tracé non nul pour une sortie outdoor, `null` pour
   une sortie sans GPS, fenêtre préremplie pour une sortie déjà notée.

## Risques et parades

- **Taille des tracés** : quelques Ko par activité, quelques Mo au total ;
  jamais envoyés dans `/api/state`, seulement à la demande.
- **Quota Strava** : un import complet reste une vingtaine de requêtes,
  compatible avec 1 000/jour ; la synchro automatique est incrémentale.
- **Boucle auto en test** : désactivée par `STRAVA_FORME_AUTO_SYNC=0` et
  l'horloge n'est jamais attendue dans les tests.
- **Tapis** : jamais de carte inventée ; l'absence de polyline est le critère.
- **Clic sur ligne** : ne doit pas gêner la sélection de texte ; le bouton RPE
  reste la cible clavier.

## Taille

Un incrément moyen : migration + décodage GPS + endpoint de détail + refonte
des graphiques de volume + tâche de fond. Environ 6 tâches de plan, dont une
revue finale et une vérification sur les données réelles.
