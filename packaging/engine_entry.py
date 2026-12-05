"""Point d'entrée PyInstaller du moteur PCC.

Ce module n'est utilisé que pour la compilation : l'exécutable produit se
comporte exactement comme `python -m engine`.
"""
from __future__ import annotations

import os
import sys

# En mode source, permet d'importer le paquet engine depuis la racine du projet.
if not getattr(sys, "frozen", False):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
