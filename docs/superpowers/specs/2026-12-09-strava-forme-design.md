# Strava Forme — tableau de bord anti-surmenage

**Date :** 2026-12-09
**Statut :** validé le 2026-12-09
**Auteur :** Jonathan Guhring + agent

## Intention, et pourquoi

Jonathan est traileur/coureur (~1 650 activités depuis 2020, 90 000 m de D+
par an). Le but n'est pas de battre des records, mais d'**éviter le surmenage et
la blessure** : arriver à doser la charge, repérer les signaux faibles, et
savoir quand lever le pied avant que le corps ne le fasse à sa place.

L'outil croise deux sources que rien ne relie aujourd'hui :

1. **La charge objective** venue de Strava (distance, durée, D+, effort relatif,
   et bientôt sRPE).
2. **Le ressenti subjectif** (RPE et sensations après chaque sortie), qui est
   le meilleur signal précoce de fatigue, et que Strava ne capture pas.

Un dashboard existant (`strava/dashboard.html`) produit déjà de belles stats
figées ; ce projet le remplace par une version vivante, interactive, et centrée
sur la décision « je continue ou je lève le pied ».

## Objectifs

- Voir d'un coup d'œil **km et temps de sortie** : aujourd'hui, cette semaine,
  ce mois, et le détail par sortie.
- Une courbe **Forme (CTL) / Fatigue (ATL) / Fraîcheur (TSB)** et sa projection
  à 7–14 jours.
- Une **charge sRPE** calculée depuis le RPE saisi, avec repli sur l'effort
  relatif Strava quand le RPE manque (pour ne jamais avoir de trou).
- **Monotonie et strain** (Foster) en complément de la charge.
- Une **carte de saisie** RPE + sensations qui apparaît pour chaque nouvelle
  sortie non notée, avec notification.
- Des **alertes lisibles** et rares : surmenage, semaine trop uniforme,
  reprise brutale après un trou, ressenti qui se dégrade.
- **Rafraîchissement automatique toutes les 24 h + bouton manuel.**

## Non-objectifs

- Générer des plans d'entraînement (hors périmètre).
- Multi-utilisateurs, OAuth public, hébergement en ligne : plus tard.
- Analyse fine des capteurs (streams, FC, splits, zones) : pas en v1.
- Prédire une blessure. On signale une vigilance, on ne promet pas un pronostic.

## Anti-objectifs (le projet échoue même s'il fonctionne)

- Un dashboard joli qu'on n'ouvre jamais et dont on ignore les alertes.
- Une saisie RPE pénible : si ça prend plus de 15 secondes, c'est abandonné en
  deux semaines.
- Des alertes qui crient au loup sur une fatigue normale : on finit par les
  ignorer, et elles ne valent plus rien.
- Recalculer ce que `strava-mcp` et `training_math.py` font déjà bien.

## Contraintes

- **Tokens déjà présents** dans `~/.strava-mcp.env` ; réutiliser le client
  Strava et `strava_mcp/training_math.py` plutôt que réécrire.
- **API Strava** : 100 requêtes / 15 min, 1 000 / jour. Cache local et synchro
  incrémentale obligatoires.
- **Exécution sur le Mac**, consultation depuis le téléphone sur le réseau
  local. Une vraie notification push sur téléphone exige HTTPS et un service
  worker : hors périmètre v1.
- **Environnement** : Python 3.14 disponible ; `uv` et `node` absents du PATH
  (node est dans `.tools/node`). L'app ne doit dépendre ni de l'un ni de l'autre
  pour tourner.
- Les données subjectives sont la **source de vérité locale** et doivent
  survivre à un resync Strava.

## Approches considérées

1. **Serveur local Python (FastAPI) + page web + SQLite.** *Retenue.* Réutilise
   le client et les formules existants, la persistance est réelle, le job 24 h
   et le bouton manuel sont naturels, et le code pourra être hébergé plus tard
   sans réécriture.
2. **PWA statique + cron externe** régénérant un JSON. Rejetée : la saisie
   RPE/SRPE devient un formulaire tiers, et c'est justement la saisie qui fait
   vivre le produit.
3. **App auto-hébergée complète (OAuth, multi-utilisateurs).** Rejetée pour
   l'instant : trois fois le travail pour un usage solo, à reprendre une fois
   que l'outil a prouvé qu'il est utilisé.

## Décisions (mes appels, à corriger)

- **Emplacement :** nouveau dossier `strava-forme/`, à côté de `strava/`.
  Le dashboard statique reste intact tant que le nouveau n'a pas prouvé qu'il
  le remplace.
- **Stack :** Python 3.14, FastAPI, SQLite, page HTML/JS servie localement.
  Graphiques SVG générés côté page, dans l'esthétique du dashboard existant
  (orange Strava, cartes, typographie système), avec survol et infobulles en
  JS léger. Aucune dépendance front chargée depuis un CDN : l'app doit
  fonctionner hors ligne.
- **Charge retenue :** sRPE = RPE (0–10) × durée (min). Repli sur l'effort
  relatif Strava quand le RPE manque, avec la source indiquée visuellement.
- **CTL/ATL/TSB :** mêmes constantes que `training_math.py` (τ ≈ 42 j et 7 j).
- **Ressenti :** RPE 0–10 + 5 items 1–5 (sommeil, fatigue, courbatures, stress,
  humeur) formant un **index de Hooper**, + une note libre. Formulaire unique,
  une seule fois par activité.
- **La saisie RPE est une fenêtre modale**, pas une carte noyée dans la page :
  dès qu'une nouvelle sortie est détectée et n'est pas notée, la fenêtre
  s'ouvre par-dessus le tableau de bord. Elle demande le RPE (0–10), les 5
  items de ressenti, et une note libre ; elle peut être reportée (« plus tard »)
  mais revient à la prochaine ouverture tant que la sortie n'est pas notée.
  Une seule fenêtre à la fois, même si plusieurs sorties sont en attente : elles
  sont traitées l'une après l'autre.
- **Notification :** carte persistante dans l'app + notification système sur le
  Mac, émise par le serveur (`osascript`) pour fonctionner même quand la page
  est fermée. Cliquer dessus ouvre l'app directement sur la fenêtre RPE de la
  sortie concernée (`/?rpe=<id>`). Un webhook **ntfy** optionnel (documenté,
  désactivé par défaut) permet la même chose sur le téléphone sans hébergement.
  On n'ouvre pas de fenêtre système par sortie : trop intrusif, et impossible
  depuis un téléphone.
- **Exécution permanente :** agent `launchd` (démarrage à l'ouverture de
  session, relance en cas d'arrêt, port fixe, journaux) pour que le
  rafraîchissement 24 h et les notifications tiennent leurs promesses.
- **`strava-mcp` est modifiable** : on y ajoute `suffer_score` aux modèles
  d'activité et une fonction de lissage acceptant une série de charge
  arbitraire (pas seulement le TRIMP). Les tests existants doivent rester
  verts, et les ajouts sont rétrocompatibles.
- **Alertes** (proposition, à calibrer sur les données réelles) :
  TSB < −30, monotonie hebdo > 2, ACWR hors 0,8–1,3 affiché en « vigilance »
  avec sa limite méthodologique explicitée, ressenti dégradé 2 jours de suite,
  reprise > 30 % après un trou de 7 jours.
- **Synchronisation :** au démarrage, puis toutes les 24 h, plus bouton manuel ;
  incrémentale via `after=` du dernier horodatage connu.
- **Périmètre v1 :** mono-athlète, lecture seule côté Strava, saisie locale.
- **Périmètre sportif :** tous les sports comptent dans la charge et dans les
  compteurs km/temps — le vélo et la muscu font partie de la réalité d'un
  traileur et les ignorer sous-estime la fatigue. Un filtre par sport recentre
  la vue. La carte RPE s'applique à toute activité de plus de 20 minutes.
- **Unité de charge :** l'unité de référence est le sRPE (RPE × minutes).
  L'effort relatif Strava sert de repli via un facteur de conversion fixe,
  calibré une fois sur les jours où les deux existent et documenté dans le
  code. La source de chaque point est visible dans l'infobulle.
- **Ressenti :** le RPE est rattaché à l'activité ; les 5 items Hooper sont
  rattachés à la journée (une fiche par jour, modifiable). La carte de saisie
  propose les deux d'un coup. L'alerte « ressenti dégradé » lit la série
  journalière, en reportant la dernière valeur connue les jours sans saisie.
- **Premier lancement :** aucune avalanche. Les cartes ne concernent que les
  sorties des 7 derniers jours ; l'historique ancien est consultable dans une
  liste « à noter » mais ne notifie jamais. Il sert de repli pour la courbe.
- **Projection :** un scénario explicite, par défaut « tu maintiens la moyenne
  des 7 derniers jours », avec bascule « repos » et « +10 % par semaine ».
  Le scénario utilisé est toujours nommé à l'écran.

## Ce qui reste au builder

- Calibrer les seuils d'alerte sur l'historique réel et vérifier qu'ils ne
  déclenchent pas en boucle.
- La mise en page fine et les choix de visualisation secondaires.
- Le détail du déclenchement de la fenêtre (à l'ouverture de la page, et en
  cours d'utilisation quand la synchro détecte du nouveau).
- Le facteur de conversion exact sRPE ↔ effort relatif, et une fonction de
  lissage qui accepte une série de charge arbitraire au lieu du seul TRIMP.

## Taille

Un projet, pas un petit changement : compter environ une semaine de travail
itératif, avec un premier jet utilisable (sync + km/temps + charge) avant la
couche ressenti et alertes.

## Limite assumée

Les données viennent du journal Strava et de la saisie manuelle. Pas de FC,
pas de variabilité cardiaque, pas de sommeil mesuré : l'outil est un
garde-fou, pas un diagnostic médical.
