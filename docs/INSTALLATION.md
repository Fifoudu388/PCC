# Installation

## Application Windows (utilisateur final)

1. Récupérer `PCC-Ligne-H-Setup-1.0.1.exe` (produit par `npm run dist:win`, voir
   [COMPILATION.md](COMPILATION.md)).
2. Double-cliquer sur l'installateur, choisir le dossier si nécessaire, terminer.
3. Lancer **PCC Ligne H** depuis le raccourci créé sur le bureau ou le menu Démarrer.

Aucun terminal, aucune installation de Python ou de Node.js, aucun Docker, aucune connexion
Internet n'est nécessaire. Le moteur Python est embarqué dans l'application
(`resources/engine/pcc-engine.exe`).

### Données

| Élément | Emplacement |
|---|---|
| Base SQLite (sessions, bilans) | `%APPDATA%\PCC Ligne H\data\pcc.db` |
| Sauvegarde automatique | même base, entrée « Sauvegarde automatique » |
| Journaux moteur | console interne (masquée), non persistés |

Désinstaller l'application ne supprime pas les données (les parties restent disponibles si
l'application est réinstallée). Supprimer le dossier `%APPDATA%\PCC Ligne H` efface tout.

### Premier lancement

Le moteur crée la base et une **sauvegarde de démonstration** si elle est vide. Le PCC
s'ouvre sur le mode **Exploitation libre**, à 08:00. Utiliser **SESSION** pour choisir un
autre mode, **SAUVEGARDES** pour charger la démonstration, **?** pour l'aide.

### Résolution

L'interface est conçue pour 1920 × 1080. La fenêtre est redimensionnable ; en dessous de
1280 px de large, certaines zones se replient. Le zoom du synoptique se fait à la molette,
le déplacement au glisser-déposer.

## Mode développement (source)

Prérequis :

- Python 3.11 ou plus récent (3.12 recommandé), **sans dépendance externe** ;
- Node.js 20 ou plus récent (22/24 conseillés).

```bash
git clone <dépôt>
cd pcc-ligne-h
npm run dev
```

Ouvrir `http://127.0.0.1:4173/` (`PCC_DEV_PORT=3000` pour utiliser le port 3000). Le serveur de développement :

1. démarre `python -m engine --port 0 --data-dir data` ;
2. attend la ligne JSON `{"event":"ready",...}` du moteur ;
3. sert `renderer/` et relaie `/ws` vers le moteur en ajoutant `X-PCC-Token`.

Variables utiles :

| Variable | Défaut | Rôle |
|---|---|---|
| `PCC_DEV_PORT` | `4173` (3000 en aperçu cloud) | port HTTP de l'interface |
| `PCC_DEV_HOST` | `0.0.0.0` | adresse d'écoute |
| `PCC_PYTHON` | `python3` / `python` | interpréteur du moteur |
| `PCC_MODE` | `free` | mode initial (`free`, `incident`, `training`…) |

Le mode développement ne nécessite pas `npm install`. Pour lancer la fenêtre Electron en
source :

```bash
npm install
npm start
```

`npm start` utilise Python s'il n'existe pas de binaire `dist-engine` (mode développeur).
