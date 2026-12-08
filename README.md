# PCC — Ligne H Horizon

Simulateur professionnel de **poste de commande centralisé** pour une ligne de métro
automatique entièrement fictive. L'application reproduit le travail d'un agent PCC :
supervision d'une ligne à double voie, régulation des intervalles, gestion des incidents,
acquittement des alarmes, communications et bilan de journée.

> **Simulateur indépendant et fictif.** Les stations, la topologie, les procédures et les
> incidents sont pédagogiques et ne reproduisent aucun système réel d'exploitation ferroviaire.

![Interface PCC](docs/captures/pcc-1920.png)

## Ce que fait réellement le simulateur

- **Réseau de 20 à 25 stations** (22 par défaut), deux terminus avec retournement, six
  aiguillages, un dépôt de cinq voies, des cantons, des signaux et des équipements supervisés.
- **24 rames autonomes** (22 en service) qui suivent une mission, respectent les temps de
  parcours et d'arrêt, se retournent aux terminus, s'insèrent depuis le dépôt et se retirent.
- **Moteur physique et horaire** : profil d'accélération/freinage par interstation, cantons de
  sécurité, régulation d'intervalle, propagation réelle des retards, affluence et allongement
  des arrêts, pannes de matériel et d'installations.
- **15 types d'incidents contextualisés** avec effets réversibles, actions PCC et résolution
  automatique ou manuelle ; les alarmes sont distinctes des incidents et l'acquittement ne
  résout jamais la cause.
- **Communications** générées par les événements (agents de station, maintenance, exploitation,
  système) avec réponses à choix et conséquences.
- **Modes** : exploitation libre, journée complète, incidents, entraînement, horaires perturbés,
  personnalisation.
- **Centre d'exploitation** plein écran : scénarios notés avec débriefing, cellules de crise
  à checklists, graphique de marche et conflits prévus, enclenchement d'itinéraires,
  éditeur de scénarios, plans de transport et information voyageurs, maintenance au dépôt
  et postes multi-rôles (PCC, station, maintenance, information, formateur).
- **Palette de commandes** `Ctrl+K` : accès aux fonctions, recherche de rames, stations,
  incidents et équipements, quatre dispositions de poste mémorisées.
- **Sauvegardes SQLite** automatiques et manuelles, bilans de journée, historique des incidents.
- **Interface industrielle** optimisée 1920 × 1080 : synoptique SVG interactif (zoom, déplacement,
  calques, suivi d'une rame), fiches rame/station/équipement/incident, tableau de bord, journal
  et communications.
- **Mur de caméras** : 66 flux de supervision simulés (quais, tunnels, dépôt), filtres,
  pagination, vue détaillée et plein écran ; les rames, voyageurs et perturbations y sont
  représentés en direct.
- **Pupitres de télécommande** : conduite de chaque rame (mode, arrêt d'urgence, portes,
  retardement, non-arrêt, vitesse, annonce, retrait), commande des systèmes de station
  (accès, portes palières, escaliers, ascenseurs, éclairage, CVC, information, sécurité) et
  pupitre central (intervalle, restrictions, aiguillages, dépôt, tables de commande), service
  sur mesure des rames (commercial, sans voyageurs, essai) et exploitation de la ligne
  (voie unique, fermeture de section, évacuation tunnel).

## Démarrage rapide (mode développement, navigateur)

Prérequis : **Python 3.11+** et **Node.js 20+**. Aucune dépendance Python externe.

```bash
npm run dev
# puis http://127.0.0.1:4173/ (PCC_DEV_PORT pour changer de port)
```

Le serveur de développement démarre le moteur Python, sert l'interface et ouvre une passerelle
WebSocket locale (le jeton du moteur est injecté côté serveur, jamais exposé au navigateur).
Aucun `npm install` n'est nécessaire pour ce mode : l'interface est en modules ES natifs.

## Application Windows

L'application de bureau utilise **Electron** et un **moteur Python compilé en exécutable
autonome** (PyInstaller). L'utilisateur final n'a ni Python ni Node.js à installer.

```bash
npm install          # Electron + electron-builder (à faire une fois)
npm run engine:build # produit dist-engine/pcc-engine(.exe)
npm run dist:win     # produit dist/PCC-Ligne-H-Setup-1.1.0.exe
```

La compilation Windows (installateur NSIS, raccourci bureau) peut être lancée localement sur
Windows avec `npm run dist:win`, ou **automatiquement par GitHub Actions** : le workflow
`.github/workflows/windows-build.yml` compile le moteur, exécute les tests de fumée puis
produit l'installateur sur un runner Windows.

1. Onglet **Actions** → **Windows — moteur et installateur** → **Run workflow** ;
2. ou pousser sur `main` ;
3. ou pousser un tag `v1.1.0` ;
4. télécharger l'artefact `pcc-ligne-h-windows` (installateur, moteur, rapports de test).

La procédure locale complète, les prérequis et les variables sont dans
[docs/COMPILATION.md](docs/COMPILATION.md).

> Le binaire Windows n'est pas stocké dans le dépôt : il est produit par le workflow ou par
> `npm run dist:win` sur une machine Windows. L'environnement Linux de développement ne
> peut pas générer directement un `.exe` Windows, mais il compile et teste le moteur ainsi
> que l'application Electron empaquetée.

## Documentation

- [Installation](docs/INSTALLATION.md)
- [Guide utilisateur](docs/GUIDE_UTILISATEUR.md)
- [Compilation et packaging](docs/COMPILATION.md)
- [Architecture technique](docs/ARCHITECTURE.md)

## Vérifications

```bash
npm run check                                   # syntaxe de tous les modules JS
python -m unittest discover -s engine/tests -t . -v   # 70 tests
python tools/smoke_engine.py dist-engine        # après npm run engine:build
npm run smoke:electron                          # moteur + preload + WebSocket + interface
```

Les tests couvrent la topologie, la circulation, les commandes de régulation, les
télécommandes rame/station, les effets d'incidents, le centre d'exploitation (scénarios,
crises, itinéraires, information, maintenance, rôles), l'export/import de sauvegarde, SQLite
et le transport WebSocket. Les tests de
fumée vérifient le binaire PyInstaller et l'application Electron empaquetée (moteur,
preload, WebSocket, snapshot et commande). `npm run smoke:electron` nécessite une session
graphique ; le workflow Windows l'exécute sur le paquet réel.

## Organisation

```
engine/       moteur Python (réseau, rames, incidents, alarmes, comms, stats, SQLite, WS)
renderer/     interface PCC (HTML/CSS/JS, synoptique SVG, fiches, tableaux de bord)
electron/     processus principal et preload Electron
tools/        serveur de développement et passerelle WebSocket
packaging/    PyInstaller, icône, point d'entrée du binaire
docs/         documentation et captures
data/         base SQLite locale et sauvegardes (créée au premier lancement)
```

## Données et confidentialité

Tout est local : aucune connexion Internet, aucun serveur externe, aucune télémétrie.
La base SQLite et les sauvegardes restent sur le poste (`data/` en développement,
`%APPDATA%/PCC Ligne H/data` pour l'application installée).
