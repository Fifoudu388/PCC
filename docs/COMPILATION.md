# Compilation et packaging Windows

## Résultat attendu

```
dist/PCC-Ligne-H-Setup-1.0.1.exe     installateur NSIS (raccourci bureau, menu Démarrer)
dist/win-unpacked/                    version non installée (test rapide)
dist-engine/pcc-engine.exe            moteur autonome embarqué
```

L'installateur installe l'application dans `%LOCALAPPDATA%\Programs\PCC Ligne H`, crée un
raccourci bureau et un raccourci menu Démarrer. Le moteur Python est copié dans
`resources/engine/pcc-engine.exe` et démarré automatiquement par Electron.

> **Important** : la compilation doit être faite **sur Windows 10/11 x64**. PyInstaller ne
> produit pas d'exécutable Windows depuis Linux, et NSIS cible Windows. Le dépôt a été
> développé et testé sur Linux (moteur + interface navigateur + application Electron
> empaquetée), mais l'installateur `.exe` doit être généré sur une machine Windows ou par le
> workflow GitHub Actions.

## Compilation automatique (GitHub Actions)

Le workflow `.github/workflows/windows-build.yml` produit l'installateur sur un runner
Windows, sans machine Windows locale :

1. ouvrir l'onglet **Actions** du dépôt GitHub ;
2. sélectionner **Windows — moteur et installateur** ;
3. cliquer sur **Run workflow** ;
4. télécharger l'artefact `pcc-ligne-h-windows` à la fin du job.

Le workflow se déclenche aussi à chaque push sur `main` et sur un tag `v*` :

```bash
git tag v1.0.1
git push origin v1.0.1
```

Étapes exécutées :

1. `npm ci`, installation de PyInstaller et tests unitaires du moteur ;
2. `npm run engine:build` ;
3. test de fumée du moteur empaqueté (`tools/smoke_engine.py`) : ready, WebSocket, hello,
   snapshot et commande ;
4. `electron-builder --win nsis` (installateur non signé) ;
5. test de fumée de l'application empaquetée (`PCC Ligne H.exe --smoke-test`) : moteur
   embarqué, preload, WebSocket, snapshot et commande ;
6. publication de l'installateur, du moteur et des rapports JSON.

Le workflow publie aussi une branche `ci/windows-current` contenant l'état du job, les logs,
les rapports de fumée et, si sa taille le permet, l'installateur. Pour les dépôts privés, un
état compact avec les logs est également ajouté dans `ci/` sur `main` afin de pouvoir
diagnostiquer le run sans jeton d'API. L'artefact Actions reste la source principale pour
télécharger l'installateur ; ces fichiers de diagnostic peuvent être supprimés après analyse.

Aucun secret n'est nécessaire tant que l'installateur n'est pas signé. Les rapports
disponibles (`build/engine-smoke.json`, `build/electron-smoke.json`) sont joints à
l'artefact même en cas d'échec.

## Prérequis

| Outil | Version | Remarque |
|---|---|---|
| Windows | 10 ou 11, x64 | 8 Go de RAM conseillés |
| Python | 3.11+ (3.12 recommandé), x64 | cocher « Add python.exe to PATH » |
| Node.js | 20 LTS ou plus | inclut npm |
| Internet | uniquement pour `npm ci` | aucune dépendance à l'exécution |

Le moteur n'utilise **aucune dépendance Python externe** : seul PyInstaller est nécessaire
pour le compiler.

## Procédure complète

```bat
cd pcc-ligne-h
npm ci
python -m pip install --upgrade pyinstaller
python -m unittest discover -s engine/tests -t . -v
npm run engine:build
python tools\smoke_engine.py dist-engine
npm run dist:win
```

### 1. `npm ci`

Installe Electron et electron-builder (environ 300 Mo dans `node_modules`) aux versions
exactes de `package-lock.json`. Cette étape nécessite Internet une seule fois. `npm install`
fonctionne aussi, mais `npm ci` garantit une compilation reproductible.

### 2. `npm run engine:build`

Exécute :

```bat
pyinstaller --clean --noconfirm --distpath dist-engine --workpath build/pyinstaller packaging/pcc-engine.spec
```

Vérifier que `dist-engine\pcc-engine.exe` existe. Tester le moteur seul :

```bat
dist-engine\pcc-engine.exe --port 0 --data-dir data-test --mode free
```

Il doit afficher une ligne JSON `{"event":"ready","port":...,"token":...}` puis rester actif.
`Ctrl+C` pour l'arrêter. Le mode `console=True` du binaire est volontaire : Electron le lance
avec `windowsHide: true`, donc aucune fenêtre noire n'apparaît pour l'utilisateur.

Test automatisé du binaire :

```bat
python tools\smoke_engine.py dist-engine --report build\engine-smoke.json
```

Le script lance l'exécutable, attend `ready`, ouvre une vraie liaison WebSocket, vérifie
`hello`, un snapshot de 24 rames et une commande `set_speed`, puis arrête le processus. Il
retourne 0 uniquement si tout est conforme.

### 3. `npm run dist:win`

Exécute `electron-builder --win nsis`. electron-builder :

1. copie `electron/`, `renderer/`, `tools/host.mjs`, `package.json` dans l'archive asar ;
2. copie `dist-engine/` dans `resources/engine/` ;
3. produit l'installateur NSIS dans `dist/`.

Pour un test sans installateur :

```bat
npm run dist:dir
dist\win-unpacked\PCC Ligne H.exe
```

Test de fumée de l'application de bureau (moteur embarqué, preload, WebSocket, interface) :

```bat
dist\win-unpacked\PCC Ligne H.exe --smoke-test --smoke-report=build\electron-smoke.json
```

L'application démarre en mode test, vérifie que le preload expose `window.pcc`, que le
moteur répond, qu'un snapshot contient des rames et qu'une commande revient avec succès,
puis quitte avec le code 0. Le rapport JSON est écrit à l'emplacement
indiqué. Le même mode est utilisé par le workflow Windows sur le paquet réel.

## Icône

`build/icon.png` est généré sans dépendance par :

```bat
python packaging\make_icon.py
```

electron-builder convertit ce PNG 512 × 512 en icône Windows. Pour utiliser un logo
personnalisé, remplacer `build/icon.png` (PNG carré, 256 px minimum) puis relancer
`npm run dist:win`.

## Signature de code

L'installateur n'est pas signé. Windows SmartScreen peut afficher un avertissement
« Éditeur inconnu » au premier lancement. Pour une diffusion professionnelle, signer
l'exécutable et l'installateur avec un certificat de signature de code :

```bat
set CSC_LINK=C:\chemin\certificat.pfx
set CSC_KEY_PASSWORD=********
npm run dist:win
```

Ne jamais versionner le certificat ni son mot de passe.

## Dépannage

| Symptôme | Cause probable | Solution |
|---|---|---|
| `pyinstaller` introuvable | PATH Python | `python -m pip install pyinstaller`, rouvrir le terminal |
| `electron-builder` échoue sur un lien symbolique | privilèges Windows | activer le mode développeur ou lancer le terminal en administrateur |
| L'application affiche « Moteur indisponible » | binaire absent ou antivirus | vérifier `resources\engine\pcc-engine.exe`, autoriser l'application |
| Le moteur s'arrête au démarrage | dossier de données inaccessible | vérifier `%APPDATA%\PCC Ligne H`, lancer une fois en administrateur |
| Écran blanc | archive asar incomplète | vérifier que `renderer/index.html` est dans l'asar (relancer `npm run dist:win`) |
| L'installateur ne crée pas le raccourci | installation par-machine | utiliser l'installation par utilisateur (par défaut) |

## Ce qui n'est pas fait ici

Le binaire `.exe` et l'installateur ne sont pas stockés dans ce dépôt. Le workflow GitHub
Actions les produit sur un runner Windows ; sur un poste Windows, `npm run dist:win` les
produit localement. L'environnement Linux de développement compile et teste le moteur Linux
ainsi que l'application Electron empaquetée, mais PyInstaller ne cross-compile pas vers
Windows. La configuration, la spécification PyInstaller, l'icône et les tests de fumée sont
fournis et validés.
