#!/usr/bin/env python3
"""
Branche le connecteur TeoGest dans l'application Claude pour ordinateur (Windows ou Mac).

Ce que fait ce script :
  1. vérifie que config.ini est rempli et teste la connexion à TeoGest ;
  2. sauvegarde le fichier de réglages de l'application Claude (copie .sauvegarde-AAAAMMJJ-HHMMSS) ;
  3. y ajoute le connecteur « teogest », sans toucher aux autres connecteurs déjà présents.

Ensuite : quitter complètement l'application Claude (aussi depuis la barre des tâches) et la relancer.
Pour retirer le connecteur : python installer_dans_claude.py --retirer
"""
import json
import os
import platform
import shutil
import sys
from datetime import datetime
from pathlib import Path

ICI = Path(__file__).resolve().parent
NOM = "teogest"


def fichier_reglages_claude():
    systeme = platform.system()
    if systeme == "Windows":
        return Path(os.environ["APPDATA"]) / "Claude" / "claude_desktop_config.json"
    if systeme == "Darwin":
        return Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    return Path.home() / ".config" / "Claude" / "claude_desktop_config.json"


def lire_reglages(chemin):
    if not chemin.exists():
        return {}
    texte = chemin.read_text(encoding="utf-8").strip()
    if not texte:
        return {}
    try:
        return json.loads(texte)
    except json.JSONDecodeError:
        sys.exit(f"Le fichier {chemin} n'est pas lisible (JSON invalide). Rien n'a été modifié.")


def sauvegarder(chemin):
    if chemin.exists():
        copie = chemin.with_name(chemin.name + f".sauvegarde-{datetime.now():%Y%m%d-%H%M%S}")
        shutil.copy2(chemin, copie)
        print(f"Sauvegarde des réglages actuels : {copie}")


def main():
    chemin = fichier_reglages_claude()
    reglages = lire_reglages(chemin)
    serveurs = reglages.setdefault("mcpServers", {})

    if "--retirer" in sys.argv:
        if NOM in serveurs:
            sauvegarder(chemin)
            del serveurs[NOM]
            chemin.write_text(json.dumps(reglages, indent=2, ensure_ascii=False), encoding="utf-8")
            print("Connecteur TeoGest retiré. Relancez l'application Claude.")
        else:
            print("Le connecteur TeoGest n'était pas installé.")
        return

    # 1. Vérifier la configuration et la connexion avant de toucher à quoi que ce soit
    sys.path.insert(0, str(ICI))
    import teogest
    conf = teogest.lire_config(ICI / "config.ini")
    try:
        print(teogest.traitement_test(teogest.ClientTeoGest(conf), conf))
    except teogest.ErreurAPI as e:
        sys.exit(f"La connexion à TeoGest ne marche pas encore, le connecteur n'est pas installé.\n{e}")

    # 2 et 3. Sauvegarder puis ajouter le connecteur
    sauvegarder(chemin)
    serveurs[NOM] = {
        "command": sys.executable,                         # le Python avec lequel ce script est lancé
        "args": [str(ICI / "serveur_mcp.py")],
    }
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(json.dumps(reglages, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nConnecteur TeoGest ajouté dans : {chemin}")
    print("Quittez complètement l'application Claude (y compris l'icône près de l'horloge), puis relancez-la.")
    print("Dans une nouvelle conversation, essayez : « Teste la connexion à TeoGest ».")


if __name__ == "__main__":
    main()
