# Architecture technique

## Vue d'ensemble

```
┌──────────────────────────────────────────────────────────────┐
│ Electron (Windows)                                           │
│  main.js  ── démarre le moteur, héberge renderer + passerelle │
│  preload.cjs ── pont WebSocket sécurisé (window.pcc)          │
│  Chromium ── interface PCC (HTML/CSS/JS, SVG, canvas)         │
└───────────────▲───────────────────────────────┬──────────────┘
                │ WebSocket local (127.0.0.1)    │ HTTP local
                │ + X-PCC-Token                  │
┌───────────────┴───────────────────────────────▼──────────────┐
│ Python — moteur de simulation                                 │
│  engine/server.py : boucle 25 Hz, snapshots 5 Hz, commandes   │
│  engine/simulation.py : temps, service, régulation, KPI       │
│  engine/operations.py : centre d'exploitation et rôles        │
│  engine/network.py · fleet.py · incidents.py · alarms.py      │
│  engine/comms.py · stats.py · persistence.py (SQLite)         │
│  engine/ws.py : WebSocket RFC 6455 sans dépendance             │
└──────────────────────────────────────────────────────────────┘
```

### Pourquoi une passerelle locale ?

Le moteur n'écoute que sur `127.0.0.1` et exige un jeton aléatoire par lancement. L'interface
ne connaît jamais ce jeton : elle se connecte à `/ws` sur l'origine locale servie par Electron
ou par le serveur de développement, qui ajoute `X-PCC-Token` en relayant la connexion TCP.
Cela évite d'exposer le jeton dans le DOM, dans `localStorage` ou dans une URL.

En développement navigateur, `tools/devserver.mjs` fait la même chose : il démarre
`python -m engine`, lit la ligne JSON `ready`, sert `renderer/` et relaie `/ws`. Le fichier
`/dev-config.js` injecte uniquement l'URL WebSocket de l'origine courante.

## Modèle de temps

- `SimServer._tick_loop` appelle `sim.tick(dt)` toutes les ~40 ms réelles.
- `Simulation.tick(real_dt)` calcule `total = real_dt × vitesse` et le découpe en pas
  maximaux de 0,25 s simulée. Une accélération ×10 reste donc stable.
- L'heure simulée est indépendante de l'heure réelle : `sim_seconds` part de zéro au début de
  la journée, `start_dt` fixe la date et l'heure de prise de service, `clock` en dérive.
- Un snapshot complet est diffusé toutes les 200 ms ; les événements sont vidés à chaque
  diffusion (`drain_events`) et horodatés par un numéro de séquence croissant.

## Réseau

`engine/network.py` construit la ligne à partir de 25 stations maîtresses ; les variantes
20/22/24 en prennent un préfixe. Chaque station possède un index, un code, une position
kilométrique, un temps d'arrêt, un type (terminus, correspondance, événement), un poids
d'affluence et une liste d'équipements.

- **Segments** : un par interstation, avec limite de vitesse, temps de parcours théorique et
  restriction éventuelle. `single_track` réserve la section à un seul sens (limite 40 km/h,
  alternance par `single_dir`) ; `closed` interdit toute nouvelle entrée. Chaque segment
  expose aussi une caméra de tunnel dans le snapshot.
- **Cantons** : blocs par direction, avec occupation et signal (GREEN/YELLOW/RED).
- **Aiguillages** : A01–A06, état NORMAL/DEFECT, pénalité de retournement.
- **Dépôt** : cinq voies (G01–G04, MA1) avec rame affectée.
- **Terminus** : retournement par courbe, pénalité selon l'aiguillage.

Convention de direction : `dir` vaut 1 (voie 1, nord) ou 2 (voie 2, sud) ; le signe de
progression est `+1` pour `dir == 1`, `-1` pour `dir == 2`. Le retournement se fait avec
`dir = 3 - dir`.

## Rames

`engine/fleet.py` modélise chaque rame :

- état (`DWELL`, `RUNNING`, `TURNBACK`, `STOPPED`, `IMMOBILIZED`, `GARAGE`, `MAINTENANCE`,
  `WITHDRAWN`) et état technique (traction, portes, liaison, freinage, CVC) ;
- mission, destination, plan d'arrêts (arrivée/départ théoriques), retard, départ réel ;
- service (`COMMERCIAL`, `EMPTY`, `TEST`), parcours sur mesure `service_from` → `service_to`,
  fin de service à quai (`service_complete`) et évacuation tunnel (`evacuation`) ;
- cinématique : accélération/freinage limités, vitesse commerciale, adhérence, facteur de
  vitesse lié à l'état technique, ordre de marche PCC (`speed_override`) ;
- arrêt à quai : temps de base + affluence + pénalité d'équipement + porte isolée ;
- charge et voyageurs, embarquement/débarquement, historique des événements.

Le plan est construit à l'insertion ; chaque arrêt consommé met à jour l'horaire. Le retard
est la différence entre l'heure réelle et l'horaire théorique ; il se propage aux arrêts
suivants et aux rames derrière via l'espacement au départ.

## Prise de service

Deux mécanismes garantissent un intervalle régulier dès l'ouverture :

- **Placement sur cycle** : `Simulation._cycle_timeline()` décrit un cycle complet en
  intervalles de marche, d'arrêt et de retournement ; `_place_train_at_phase()` répartit les
  rames sur ce cycle à `cycle / nombre de rames`. Une rame peut donc démarrer à quai, entre
  deux stations ou en retournement, avec un plan et une vitesse cohérents avec sa phase.
- **Plan aligné** : `begin_trip()` construit le plan à partir de la station courante
  (`next_idx - sign`) et non de la station suivante. Le premier départ théorique est aligné
  sur le `dwell_left` réel, ce qui supprime le décalage d'un arrêt et les faux retards.

En **journée complète**, `_setup_service()` programme les insertions en alternance nord/sud
à `headway / 2` : chaque sens reçoit une rame tous les `headway` et les deux directions
ouvrent en même temps. Les rames entrent avec un plan dont le premier départ correspond à
leur départ réel.

## Régulation

- **Espacement minimal** : un départ ne peut précéder le précédent départ du même quai de
  `0,88 × intervalle cible` ; sinon la rame attend (`waiting_schedule`).
- **ATO** : réduction d'arrêt progressive si la rame est en retard (jusqu'à 12 s), marge de
  5 % sur les temps de parcours pour absorber les aléas.
- **Intervalle cible** : `set_headway` recalcule le nombre de rames nécessaires
  (`cycle / intervalle`), sans modifier le parc.
- **Insertion** : une rame de réserve est placée au terminus nord ou sud prévu par le plan
  de mise en service, puis rejoint son plan.
- **Retrait** : la rame termine son trajet vers le terminus nord, puis est garée.
- **Restrictions** : une limitation de vitesse sur un segment augmente réellement le temps de
  parcours et peut décaler les missions suivantes.
- **Accès station** : `CLOSED` supprime la desserte et l'affluence ; `RESTRICTED` réduit
  l'affluence et allonge les arrêts.

### Télécommandes

Les télécommandes passent par les mêmes commandes WebSocket que la régulation et sont
journalisées avec leurs effets réels sur le moteur :

- `train_action` : `emergency_stop` / `resume` (arrêt PCC maintenu jusqu'à autorisation ;
  `reset_train` est refusé tant que l'arrêt est actif), `drive_mode` (AUTO, MANUAL, DEGRADED),
  `close_doors` / `open_doors`, `hold` / `release`, `skip_next` / `clear_skip` (refusé à
  moins de 60 m de la station), `slow_order` / `clear_slow_order`, `announce`, `reset_train`,
  `send_depot`, `tunnel_evacuation` / `end_tunnel_evacuation`, ainsi que les actions de
  maintenance (redémarrage, isolation de porte, réinitialisation de liaison).
- `train_service` programme un service commercial, vide ou d'essai d'une station à une autre ;
  `line_section` bascule une section en `NORMAL`, `SINGLE` ou `CLOSED`. L'évacuation tunnel
  immobilise la rame, vide ses voyageurs et bloque la section jusqu'à la fin explicite.
- `station_access`, `station_system` (PSD, escaliers, ascenseurs, éclairage, CVC, information),
  `station_announcement`, `station_emergency` / `station_clear_emergency` : l'accès fermé
  supprime la desserte, les PSD condamnées bloquent l'échange voyageurs, une alerte de
  sécurité ferme la station et condamne les PSD. La levée d'alerte rouvre la station mais
  laisse les PSD fermées : leur remise en AUTO est une commande distincte.
- `switch_control` (centrale / locale), `set_restriction` / `clear_restriction`,
  `set_headway`, `insert_reserve` : les aiguillages locaux allongent les retournements et
  les restrictions augmentent réellement les temps de parcours. Un aiguillage marqué
  `defect` refuse tout basculement central tant que l'incident n'est pas résolu ; le mode
  local d'exploitation reste piloté par l'action de l'incident.
- Une PSD en état `DEFECT` suspend l'échange voyageurs de sa voie exactement comme une PSD
  condamnée ; une intervention maintenance terminée remet le système en AUTO.
- La levée d'alerte restaure l'état d'accès antérieur (OPEN, RESTRICTED ou CLOSED), elle
  ne rouvre pas systématiquement la station.

Le non-arrêt est appliqué dans `_move_trains` : à l'approche de la station ciblée, l'étape
est retirée du plan, la rame traverse sans arrêt et l'événement est journalisé.

## Centre d'exploitation et postes

`engine/operations.py` regroupe les fonctions avancées dans un unique `OperationsCenter`,
instancié et tické par `Simulation`. Toutes les actions passent par la commande WebSocket
`ops` et sont donc journalisées, contrôlées par les rôles et incluses dans les sauvegardes.

- **Scénarios** : un catalogue intégré et des scénarios personnalisés. Le lancement applique
  l'intervalle, l'affluence et les objectifs, puis `_tick_scenario` injecte les événements
  relatifs au démarrage (incident, crise, restriction, information, accès). Le débriefing
  compare les KPI aux objectifs et pondère la note par la part de durée couverte.
- **Crises** : cinq procédures avec cible résolue automatiquement ou choisie. Chaque étape
  est un verrou ; `finish_crisis` refuse tant que la checklist n'est pas complète, puis
  restaure les mesures de sécurité et alimente l'historique.
- **Itinéraires** : huit routes de terminus, retournement, communication et dépôt, avec
  zones kilométriques, aiguillages, occupation, verrouillage et incompatibilités. Le moteur
  refuse l'enclenchement d'une route occupée ou incompatible, et le déverrouillage d'une
  route occupée.
- **Information voyageurs** : plan de transport (`NORMAL`, `DEGRADED`, `PARTIAL`,
  `SUSPENDED`), messages de ligne ou de station, publication et retrait ; chaque changement
  crée une communication d'exploitation.
- **Maintenance** : interventions préventive, réparation ou nettoyage sur une rame du dépôt,
  occupation d'une voie, progression simulée et remise en état à l'échéance.
- **Marey** : projection des 20 prochaines minutes à partir des plans de mission, calcul des
  conflits (écart inférieur à 52 % de l'intervalle cible) et des intervalles minimaux par
  quai et par sens.
- **Rôles** : cinq postes (`PCC`, `STATION`, `MAINTENANCE`, `INFO`, `INSTRUCTOR`).
  `ROLE_COMMANDS` et `OPS_ACTIONS` définissent les commandes et actions autorisées ;
  `Server._command` appelle `OperationsCenter.allowed()` avant d'exécuter la commande.
  Le rôle est attaché au client WebSocket, pas à la simulation. Ce filtrage est pédagogique
  et ne remplace pas une authentification.

L'interface (`renderer/js/operations.js`) rend les neuf onglets à partir de
`snapshot.ops` ; `renderer/js/palette.js` fournit la recherche globale, les commandes et les
dispositions. Le centre est un panneau plein écran indépendant des fiches et du synoptique.

## Incidents et alarmes

`engine/incidents.py` définit 15 types (`door_fault`, `traction_defect`, `comms_lost`,
`passenger_alarm`, `immobilization`, `flat_wheel`, `escalator_fault`, `lift_fault`,
`psd_fault`, `crowding`, `switch_failure`, `power_anomaly`, `signal_anomaly`,
`track_obstruction`, `access_incident`). Chaque type possède :

- une gravité, une catégorie, une description et un impact ;
- un générateur contextuel (rame en service, station, aiguillage, canton, équipement) ;
- des effets réversibles appliqués au moteur (état technique, blocage de canton, pénalité de
  retournement, affluence, facteur de vitesse) ;
- des actions PCC avec conditions et délais, une chronologie et une résolution.

Les alarmes sont un canal distinct : une alarme peut exister sans incident (équipement,
supervision) et possède ses états `ACTIVE → ACKED → RESOLVED → ARCHIVED`. Acquitter ne
résout pas l'incident ; la résolution peut être automatique (intervention, dégagement) ou
manuelle.

Les communications (`comms.py`) sont générées par les événements et peuvent proposer des
réponses dont l'effet est appliqué au moteur.

## Instantané et protocole

Messages JSON (texte WebSocket) :

```json
{"type":"hello","protocol":1,"server":{...},"modes":[...],"presets":{...},"config":{...}}
{"type":"client_state","client":3,"role":"PCC","roles":[...],"clients":[...]}
{"type":"snapshot","seq":123,"sim":{...},"line":{...},"trains":[...],"kpi":{...},
 "alarms":[...],"incidents":[...],"comms":[...],"journal":[...],"history":[...],
 "ops":{...},"clients":[...],"report":null,"events":[...]}
{"type":"command","id":7,"cmd":"set_headway","args":{"seconds":160}}
{"type":"command","id":8,"cmd":"ops","args":{"action":"start_scenario","scenario":"pointe"}}
{"type":"set_role","role":"INFO"}
{"type":"command_result","id":7,"ok":true,"headway":160,"required":23}
```

L'interface conserve le snapshot précédent pour interpoler les positions des rames entre deux
diffusions (230 ms), ce qui rend le mouvement fluide sans augmenter la fréquence moteur.

## Persistance

SQLite (`engine/persistence.py`), tables `sessions` et `reports` :

- `sessions` : nom, mode, dates, heure simulée, jour, charge utile JSON complète, indicateur
  de sauvegarde automatique ;
- `reports` : nom de session, jour, date de création, bilan JSON.

`Simulation.export_state` sérialise la configuration, les rames, les plans, les stations,
les équipements, les segments, les aiguillages, le dépôt, les alarmes, les communications,
les incidents, les statistiques, le centre d'exploitation (scénarios personnalisés, crises,
information, maintenance, itinéraires, rôles), les insertions/retraits planifiés et le
journal. `import_state` restaure l'ensemble et recalcule les index dérivés.

## Interface

- Modules ES natifs, aucune étape de build.
- `store.js` conserve le dernier snapshot et expose des sélecteurs.
- `transport.js` utilise `window.pcc` (Electron) ou `window.PCC_DEV.ws` (navigateur).
- `synoptic.js` construit le SVG une fois puis met à jour les attributs (rames, signaux,
  affluence, défauts) ; zoom/pan et sélection.
- `panels.js` rend le bandeau, les rails, le dock et la bande de sélection ; les listes
  conservent leur position de défilement.
- `dialogs.js` rend les fiches (avec leurs pupitres de télécommande), le pupitre central,
  le tableau de bord, les sauvegardes, les bilans et l'aide.
- `cameras.js` construit le mur de caméras à partir du snapshot ; `cameras.css` gère les
  flux, le détail et le responsive. Aucune image externe n'est chargée.
- `operations.js` / `operations.css` rendent le centre d'exploitation plein écran et le
graphique de marche sur canvas.
- `palette.js` / `palette.css` gèrent la palette `Ctrl+K`, la recherche globale et les quatre
dispositions mémorisées dans `localStorage`.
- `app.js` orchestre le rendu (environ 4 Hz pour les panneaux, 1 Hz pour le dock), les
  commandes, les toasts, les événements et les raccourcis.
- `charts.js` dessine les courbes sur canvas, sans dépendance.

## Sécurité et limites

- Le moteur ne se lie qu'à `127.0.0.1`, jeton aléatoire par lancement, en-tête injecté par la
  passerelle ; CSP `default-src 'self'`, aucune ressource distante.
- Aucune télémétrie, aucun accès réseau sortant à l'exécution.
- Le simulateur est **fictif et pédagogique** : les procédures de sécurité sont des
  abstractions, pas une reproduction d'un système réel.
- Les rôles sont déclarés par le client et contrôlés côté moteur pour les commandes ; ce
  sont des périmètres d'exercice, pas des comptes utilisateurs authentifiés.
- Le binaire Windows doit être compilé sur Windows ; voir [COMPILATION.md](COMPILATION.md).
