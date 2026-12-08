# Guide utilisateur

## Prendre son service

1. Ouvrir l'application : le moteur démarre et le PCC affiche l'exploitation en cours.
2. Vérifier le bandeau supérieur (état de ligne, rames, retards, incidents, alarmes).
3. Consulter les alarmes et l'onglet **ÉQUIPEMENTS**.
4. Choisir un mode via **SESSION** si l'on veut une autre situation :
   - **Exploitation libre** : service en cours, aucune consigne ;
   - **Journée complète** : 05:30 → fin de service, mise en service progressive et bilan ;
   - **Mode incidents** : rame immobilisée + aiguillage défaillant à traiter ;
   - **Entraînement** : consignes et explications des conséquences ;
   - **Horaires perturbés** : retards, rame dégradée, restriction de vitesse ;
   - **Personnalisation** : stations, parc, intervalle, affluence, incidents, horaires.

Le moteur démarre le service et fait circuler les rames sans intervention. L'agent PCC
surveille, régule et traite les anomalies ; il n'a pas à faire avancer les trains.

À la prise de service, les rames sont réparties sur un cycle complet (marche, arrêts,
retournements) pour que l'intervalle soit régulier dès les premières minutes. En **journée
complète**, une rame entre en service toutes les demi-intervalles en alternance aux terminus
nord et sud ; chaque sens reçoit donc une rame tous les intervalles cibles. Les deux sens
sont ouverts dès les premières minutes et l'intervalle est tenu sans attente artificielle au
terminus. Les modes qui démarrent en cours de service placent les
rames à quai ou entre deux stations, avec un plan d'arrêts cohérent.

## Les zones de l'écran

### Bandeau supérieur

Heure réelle, heure simulée, date et jour d'exploitation, phase (pointe, heure creuse…),
état général, mode, rames en ligne, retards, incidents, régularité, ponctualité, intervalle,
alarmes. Les boutons `❚❚ ×1 ×2 ×5 ×10` pilotent le temps ; **CENTRE OPS** ouvre le centre
d'exploitation, **⌘K** la palette de commandes ; **TABLEAU DE BORD**, **SAUVEGARDES**,
**SESSION** et **?** ouvrent les fenêtres correspondantes.

### Rail gauche

Indicateurs de synthèse (intervalle moyen, cible et rames requises, retard moyen,
disponibilité, régularité, voyageurs) puis la liste des rames. Le filtre cherche par
identifiant, mission, état ou prochaine station. Un clic ouvre la fiche de la rame.

### Synoptique central

Représentation schématique à double voie : stations, quais, signaux, cantons, aiguillages,
zones de retournement, dépôt et rames. Les rames sont colorées selon leur retard
(vert / jaune / rouge / immobilisée). Les barres verticales sous les stations indiquent
l'affluence ; un point rouge signale un équipement en défaut. Une section en voie unique
apparaît en pointillés jaunes, une section fermée ou une évacuation tunnel en rouge ; les
rames d'essai et sans voyageurs portent un liseré ou un gris spécifique.

- **Molette** : zoom centré sur le curseur.
- **Glisser** : déplacement.
- **Clic** sur une rame, une station ou un aiguillage : fiche détaillée.
- **SUIVI** ou touche `F` : la vue suit la rame sélectionnée.
- **SUD / CENTRE / NORD** : cadrages rapides ; **AJUSTER** : vue d'ensemble.
- **STATIONS / SIGNAUX / DÉTAILS / DÉPÔT** : calques d'affichage.

### Rail droit

Onglets **ALARMES** et **INCIDENTS**.

Une alarme possède un code, une priorité (INFO, ATTENTION, DÉFAUT, CRITIQUE), une origine,
une description et un état (`ACTIVE`, `ACKED`, `RESOLVED`, `ARCHIVED`). **ACQUITTER** prend
acte de l'alarme sans résoudre la cause ; **ARCHIVER** masque une alarme déjà résolue.
Le filtre affiche les alarmes actives, toutes, ou par priorité. **TOUT ACQUITTER** agit sur
toutes les alarmes actives.

Un incident possède un identifiant, une gravité, une catégorie, une origine, un impact, un
état et une chronologie. Cliquer sur une carte ouvre sa fiche.

### Dock inférieur

- **JOURNAL** : chronologie horodatée des événements (trafic, régulation, incidents,
  maintenance, communications).
- **COMMUNICATIONS** : messages des agents de station, de la maintenance, de l'exploitation
  et du système. Certains proposent des réponses à choix ; la réponse est enregistrée et
  peut déclencher une action réelle.
- **RÉGULATION** : intervalle cible, rames de réserve, restrictions de vitesse, accès aux
  stations, acquittement global, rappel des règles automatiques.
- **ÉQUIPEMENTS** : table de tous les équipements supervisés, filtre, état et intervention.

## Fiches et fenêtres

### Fiche rame

Synthèse (mission, sens, position, vitesse, prochaine station, retard, départs théorique et
réel, charge, retardement), horaires de la mission, état technique (traction, portes,
liaison, freinage, CVC), odomètre, dessertes, voyageurs transportés et historique.

Actions disponibles selon l'état :

- **RETARDER 60 s / 3 MIN** : retient le départ à quai (ou en retournement) ;
- **LEVER LE RETARDEMENT** ;
- **TENTER UN REDÉMARRAGE** : 55 % de réussite si la traction est en défaut ;
- **ISOLER LA PORTE** : poursuite du service avec arrêt allongé ;
- **RÉINITIALISER LA LIAISON** : rétablit une communication perdue ;
- **RETIRER DU SERVICE** : la rame rejoint le terminus nord puis le dépôt ;
- **METTRE EN SERVICE** pour une rame garée.

**Service sur mesure** — le bloc SERVICE de la fiche rame permet de choisir le type de course
et son parcours :

- **COMMERCIAL**, **SANS VOYAGEURS** ou **RAME D'ESSAI** ;
- station de départ et station d'arrivée ; la rame suit le plan jusqu'à l'arrivée, puis
  s'immobilise à quai avec le flag **SERVICE TERMINÉ À QUAI** ;
- **SERVICE NORMAL** rétablit la mission commerciale ;
- une rame vide ou d'essai ne prend aucun voyageur et ses portes restent fermées hors arrêt
  technique.

**Évacuation tunnel** — disponible lorsque la rame est en interstation, à plus de 100 m d'un
quai. La rame s'immobilise, les voyageurs sont évacués (charge ramenée à zéro), la section
est interdite aux autres rames et une alarme critique est levée. **FIN D'ÉVACUATION**
libère la section ; la rame repart ensuite en circulation.

### Fiche station

Code, position, affluence, allongement d'arrêt, arrêt théorique, accès, équipements en
défaut, rames à proximité, incidents et communications liées. Boutons **ACCÈS OUVERT /
RESTREINT / FERMER LA STATION** : une station fermée n'est plus desservie (les rames
traversent sans ouverture des portes).

### Pupitres de télécommande

Les fiches rame et station s'ouvrent sur un pupitre de télécommande. Le bouton
**TÉLÉCOMMANDES** du synoptique (raccourci `C`) ouvre le pupitre central de la ligne.

**Pupitre de conduite (rame)**

- **AUTO · ATO / MANUEL / DÉGRADÉ** : mode de conduite ; MANUEL et DÉGRADÉ allongent les
  arrêts et réduisent la vitesse commerciale.
- **ARRÊT D'URGENCE** : immobilise la rame (double clic de confirmation) ;
  **REPRISE DE CIRCULATION** l'autorise à repartir.
- **RÉARMEMENT** : réinitialise les automatismes et l'ordre de vitesse ; indisponible tant
  qu'un arrêt PCC est actif (utilisez **REPRISE DE CIRCULATION**).
- **+ 60 s / + 3 min / LEVER** : retarde le départ à quai ou en retournement.
- **FERMER PORTES / ROUVRIR** : agit sur les portes à quai, sous réserve de la desserte.
- **NON-ARRÊT SUIVANT / RÉTABLIR L'ARRÊT** : supprime la desserte de la prochaine station
  (jamais au terminus) ou l'annule.
- **40 / 60 / 80 / LIBÉRER** : ordre de vitesse temporaire, sans modifier la restriction de
  canton.
- **DIFFUSER** : annonce voyageurs à bord, reprise dans les communications.
- **RETIRER DU SERVICE** : la rame termine son trajet puis rejoint le dépôt.

**Pupitre de station**

- **OUVRIR / RESTREINDRE / FERMER** : état d'accès ; une station fermée n'est plus desservie
  et l'ouverture est interdite tant qu'une alerte de sécurité est active.
- **PSD V1 et V2 — AUTO / OUV. / FERM.** : portes palières par voie. Condamnées, elles
  suppriment l'échange voyageurs et imposent un arrêt technique de 3 s.
- **ESC. / ASC.** : escaliers mécaniques et ascenseurs (NORMAL / ARRÊT).
- **LUM. / CVC** : éclairage (NORMAL / ÉCO / NUIT) et climatisation (NORMAL / ÉCO / ARRÊT).
- **TRAFIC NORMAL / INCIDENT / FERMETURE / DIFFUSER** : annonces sonores et écrans.
- **ÉVACUATION / INCENDIE** : ferme la station, condamne les PSD, suspend la desserte et
  lève une alarme critique ; **LEVÉE D'ALERTE** rouvre la station, les PSD restant à
  remettre en AUTO depuis le pupitre.

**Pupitre central**

- **Régulation** : intervalle cible et nombre de rames nécessaires.
- **Restrictions** : pose et levée d'une limitation de vitesse par canton.
- **Aiguillages** : bascule entre commande centrale et locale (la commande locale allonge
  les retournements).
- **Dépôt** : mise en service d'une rame de réserve.
- **Sections** : passage en **VOIE UNIQUE** (alternance des sens, limite 40 km/h),
  **FERMER** une section à toute circulation, ou **RÉTABLIR** ; les sections perturbées
  sont listées avec leur commande de rétablissement.
- **Tables rames et stations** : arrêt/reprise, non-arrêt, ouverture/restriction/fermeture
  directement depuis la vue d'ensemble ; badges ESSAI, VIDE et ÉVAC.

Toute télécommande est journalisée. Les commandes sensibles demandent une confirmation en
deux clics ; le moteur refuse une commande incohérente (rame hors service, PSD verrouillées
en mode sécurité, station fermée, aiguillage en défaut, etc.). Un aiguillage en défaut ne
peut être basculé qu'après traitement de l'incident ; une PSD en défaut suspend l'échange
voyageurs sur sa voie, comme une PSD condamnée.

### Mur de caméras

Le bouton **CAMÉRAS** (raccourci `V`) ouvre un mur plein écran de 66 flux simulés : deux
caméras par quai, une par tunnel et une au dépôt. Les filtres **TOUTES / STATIONS /
TUNNELS / DÉPÔT** et la pagination permettent de parcourir les flux ; un clic ouvre la vue
détaillée avec les métadonnées de la zone et un filmstrip.

Les scènes sont dessinées en SVG à partir du snapshot : rames à quai ou en approche,
silhouettes de voyageurs, portes palières, affluence, voie unique, section fermée et
évacuation tunnel. Les badges signalent une rame à quai, une rame en approche, une
perturbation ou une alarme de sécurité. **PLEIN ÉCRAN** agrandit le mur ; `Échap` le ferme.

### Fiche équipement

Identification, type, station, état, incidents liés, impact. **ENGAGER UNE INTERVENTION**
programme une remise en état qui se termine automatiquement au bout de 90 s ; **RÉARMER**
remet l'équipement en service immédiatement.

### Fiche incident

Gravité, état, catégorie, origine, dates, description, impact et chronologie. Les boutons
correspondent aux actions définies pour ce type d'incident (acquitter, isoler une porte,
dégager une rame, restreindre l'accès, renforcer l'information, etc.). Une action peut
résoudre l'incident immédiatement ou programmer sa résolution. Les conséquences sont
réelles : blocage de canton, allongement des retournements, hausse de l'affluence,
ralentissement, etc.

### Tableau de bord

Douze indicateurs (rames, retards, ponctualité, régularité, intervalle, incidents, alarmes,
disponibilité, kilométrage, voyageurs, état de ligne) et quatre graphiques d'historique
(ponctualité, régularité, retard moyen, intervalle). Les derniers incidents sont listés.

### Sauvegardes et bilans

**SAUVEGARDER** enregistre la partie en cours avec un nom. La liste permet de **CHARGER**
(la simulation reprend, sans pause) ou de supprimer une partie. Les bilans de journée
enregistrés sont consultables ; un bilan est aussi généré automatiquement à la fin de la
journée et affiché à l'écran.

### Centre d'exploitation

**CENTRE OPS** (ou `O`) ouvre un poste plein écran organisé en neuf onglets. `Échap` le
referme. Le pied de page rappelle le poste actif, le scénario et la crise en cours.

- **SYNTHÈSE** : ponctualité, régularité, intervalle, rames en ligne, disponibilité du
dépôt, postes connectés et accès rapides vers les autres onglets.
- **SCÉNARIOS** : quatre situations intégrées (pointe sous tension, évacuation tunnel,
signalisation dégradée, sortie de stade) et les scénarios personnalisés. Un scénario
applique son intervalle et son affluence, injecte ses événements à des instants relatifs
et suit ses objectifs. **CLÔTURER ET ÉVALUER** produit un débriefing : note sur 100,
objectifs atteints ou non, indicateurs, décisions et conseils. Une clôture anticipée
pondère la note selon la part de durée réellement couverte.
- **CRISE** : cinq procédures (incendie en station, évacuation tunnel, obstacle sur la voie,
défaut d'alimentation, affluence de crise). Chaque procédure
impose une checklist ; toutes les étapes doivent être validées avant la clôture, qui
lève ensuite les mesures de sécurité et journalise l'intervention.
- **MAREY** : graphique de marche sur 20 minutes (temps en abscisse, position des
stations en ordonnée), rames colorées selon leur retard, interconnexions par sens,
conflits prévus et intervalles minimaux par quai.
- **SIGNALISATION** : huit itinéraires de terminus, de retournement, de communication et
d'accès au dépôt. Un itinéraire libre peut être enclenché ; un itinéraire occupé ne peut
ni être enclenché ni libéré. Les incompatibilités entre itinéraires et l'aspect des
signaux sont contrôlés par le moteur.
- **ÉDITEUR** : compose un scénario (nom, description, durée, intervalle, affluence,
objectifs, événements) et l'enregistre dans le catalogue personnalisé. Les scénarios
personnalisés sont conservés avec la session.
- **VOYAGEURS** : plan de transport **normal**, **dégradé**, **desserte partielle** ou
**trafic suspendu**, note de contexte et messages d'information par ligne ou par station.
Un message publié devient actif, crée une communication et peut être retiré.
- **DÉPÔT** : disponibilité des rames, voies de garage, intervention préventive, réparation
ou nettoyage sur une rame, progression et annulation. Une intervention terminée remet la
rame en état et libère la voie.
- **POSTES** : postes connectés, rôle courant et journal partagé des changements de poste.

Chaque navigateur ou fenêtre est un poste distinct. Le rôle choisi (**PCC**, **Chef de
station**, **Maintenance**, **Information voyageurs**, **Formateur**) limite les commandes
acceptées par le moteur ; le PCC conserve tous les droits. Ce filtrage est pédagogique et
ne constitue pas une authentification.

### Palette de commandes et dispositions

`Ctrl+K` (ou `⌘K`) ouvre la palette : elle recherche les commandes du centre, les rames,
stations, incidents et équipements en panne. Les flèches parcourent les résultats, `Entrée`
ouvre la sélection et `Échap` referme. Les commandes **Disposition** proposent quatre
aménagements — **Standard**, **Compacte**, **Analyse**, **Supervision** — mémorisés dans le
navigateur. Le bouton **⌘K** du bandeau joue le même rôle que le raccourci.

### Aide

Rappel des raccourcis et des principes de simulation.

## Réguler

1. **Surveiller l'intervalle** : la cible est affichée dans RÉGULATION et le rail gauche.
   Un intervalle trop court avec un parc insuffisant dégrade la régularité.
2. **Retarder un départ** pour reconstituer l'espacement (fiche rame).
3. **Modifier l'intervalle cible** : le moteur recalcule le nombre de rames nécessaires.
4. **Insérer une rame de réserve** depuis le dépôt.
5. **Retirer une rame** dégradée ou pour réduire le parc en fin de service.
6. **Restreindre une vitesse** sur un canton : les temps de parcours augmentent réellement.
7. **Fermer ou restreindre une station** en cas d'affluence ou d'incident d'accès.
8. **Ouvrir le pupitre central** (`C`) pour agir sur plusieurs rames ou stations sans
   changer de fiche.

Une régulation efficace consiste à agir tôt sur les départs et à préférer l'isolation d'une
porte au retrait d'une rame, coûteux en capacité.

## Alarmes, incidents et communications

- Acquitter une alarme ne fait que la prendre en compte : l'incident reste ouvert.
- Un incident non traité peut se résoudre seul (dégagement automatique, intervention) ou
  s'aggraver (retards en cascade, affluence).
- Les messages de communication sont contextualisés par les événements réels et certains
  attendent une réponse du PCC.

## Fin de journée

Le moteur clôture le service à l'heure prévue, retire progressivement les rames et génère un
**bilan** : ponctualité, régularité, retards, incidents, décisions, kilométrage, voyageurs,
disponibilité et stations les plus impactées. **SESSION** permet de repartir sur une nouvelle
journée ou un autre mode.

## Raccourcis

| Touche | Action |
|---|---|
| `Espace` | Pause / reprise |
| `1`, `2`, `5`, `0` | Vitesse ×1, ×2, ×5, ×10 |
| `F` | Suivre la rame sélectionnée |
| `C` | Ouvrir le pupitre central de télécommandes |
| `V` | Ouvrir le mur de caméras |
| `O` | Ouvrir le centre d'exploitation |
| `Ctrl+K` | Ouvrir la palette de commandes |
| `Échap` | Fermer une fenêtre / désélectionner |

## Limites assumées

Ce logiciel est un simulateur **fictif et pédagogique**. Il ne reproduit pas les systèmes
propriétaires, la signalisation réelle ni les procédures d'un exploitant. Les commandes de
sécurité sont des abstractions avec des états et des conditions explicites.
