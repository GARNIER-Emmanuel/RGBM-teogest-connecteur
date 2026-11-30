#!/usr/bin/env python3
"""
Range la clé API TeoGest dans le coffre-fort du système (Gestionnaire d'identification Windows,
Trousseau Mac), puis teste la connexion.

La clé est tapée ici, dans le terminal, sans s'afficher. Elle n'est jamais écrite dans un fichier,
ni dans l'historique du terminal, ni envoyée à Claude.

    python enregistrer_cle.py              enregistrer ou remplacer la clé
    python enregistrer_cle.py --verifier   vérifier qu'une clé est enregistrée et que la connexion marche
    python enregistrer_cle.py --supprimer  retirer la clé du coffre-fort
"""
import getpass
import sys
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))
import coffre    # noqa: E402
import teogest   # noqa: E402


def main():
    conf = teogest.lire_config(ICI / "config.ini", exiger_cle=False)
    env = conf["environnement"]
    entree = coffre.nom_entree(env)
    print(f"Serveur : {conf['url']}  (environnement : {env})")
    print(f"Code abonné : {conf['code_abonne']}")

    if not coffre.disponible():
        sys.exit("Ce système n'a pas de coffre-fort géré par le connecteur. "
                 "Définissez plutôt la variable d'environnement TEOGEST_CLE_PRIVEE.")

    if "--supprimer" in sys.argv:
        ok = coffre.supprimer(env)
        print(f"Clé « {entree} » supprimée du coffre-fort." if ok else f"Aucune clé « {entree} » à supprimer.")
        return

    if "--verifier" in sys.argv:
        if not coffre.lire(env):
            sys.exit(f"Aucune clé « {entree} » dans le coffre-fort.")
        conf = teogest.lire_config(ICI / "config.ini")
        print(teogest.traitement_test(teogest.ClientTeoGest(conf), conf))
        return

    if coffre.lire(env):
        if input(f"Une clé « {entree} » existe déjà. La remplacer ? (o/n) ").strip().lower() not in ("o", "oui"):
            return
    cle = getpass.getpass(f"Collez la clé API {env} (elle ne s'affiche pas), puis Entrée : ").strip()
    if not cle:
        sys.exit("Aucune clé saisie, rien n'a été enregistré.")
    if getpass.getpass("Collez-la une seconde fois pour confirmer : ").strip() != cle:
        sys.exit("Les deux saisies sont différentes, rien n'a été enregistré.")

    # Tester AVANT d'enregistrer, pour ne pas ranger une clé fausse.
    conf["cle_privee"], conf["source_cle"] = cle, "saisie"
    try:
        print(teogest.traitement_test(teogest.ClientTeoGest(conf), conf))
    except teogest.ErreurAPI as e:
        sys.exit(f"La connexion échoue avec cette clé, elle n'a pas été enregistrée.\n{e}")
    coffre.enregistrer(env, conf["code_abonne"], cle)
    print(f"\nClé enregistrée dans le coffre-fort sous le nom « {entree} ».")
    if coffre.lire(env) != cle:
        sys.exit("Attention : la relecture de la clé ne correspond pas. Prévenez la personne qui a installé le connecteur.")
    print("Relecture vérifiée. Vous pouvez maintenant lancer : python installer_dans_claude.py")


if __name__ == "__main__":
    main()
