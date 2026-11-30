#!/usr/bin/env python3
"""
Tests automatiques du connecteur, à relancer après chaque modification :

    python test/lancer_tests.py

Ils démarrent le faux serveur TeoGest (données fictives) et vérifient, sans toucher au vrai TeoGest :
la ligne de commande, le connecteur Claude (protocole MCP), les contrôles et le coffre-fort.
Aucune bibliothèque à installer.
"""
import ctypes
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
DONNEES = Path(__file__).resolve().parent / "donnees"
sys.path.insert(0, str(RACINE))

resultats = []


def verifier(nom, condition, detail=""):
    resultats.append((nom, bool(condition)))
    print(f"  [{'OK ' if condition else 'ÉCHEC'}] {nom}" + (f" — {detail}" if detail and not condition else ""))


def port_libre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main():
    port = port_libre()
    serveur = subprocess.Popen([sys.executable, str(Path(__file__).parent / "faux_serveur_teogest.py"),
                                str(DONNEES / "FEC_N_fictif.txt"), str(DONNEES / "FEC_N-1_fictif.txt"), str(port)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    tmp = Path(tempfile.mkdtemp(prefix="teogest_tests_"))
    config = tmp / "config.ini"
    config.write_text(f"[teogest]\nurl = http://127.0.0.1:{port}/Services/MonCompteService.svc\n"
                      f"code_abonne = TESTABO\ndossier_sortie = {tmp / 'sortie'}\n", encoding="utf-8")
    env = dict(os.environ, TEOGEST_CLE_PRIVEE="cle-de-test-123")
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.1)

    def cli(*args, cle=True):
        e = env if cle else dict(env, TEOGEST_CLE_PRIVEE="mauvaise-cle")
        r = subprocess.run([sys.executable, str(RACINE / "teogest.py"), "--config", str(config), *args],
                           capture_output=True, text=True, encoding="utf-8", env=e)
        return r.returncode, r.stdout + r.stderr

    try:
        print("Ligne de commande")
        code, out = cli("test")
        verifier("connexion", code == 0 and "4 sociétés gérées" in out, out)
        code, out = cli("fec", "FOURNIL")
        verifier("extraction FEC d'un dossier sain : STATUT OK", code == 0 and "STATUT : OK" in out, out[-300:])
        verifier("reprise N-1 vers N contrôlée", "reprennent bien la clôture" in out)
        fec_n = tmp / "sortie" / "FOURNIL" / "FOURNILFEC20260630.txt"
        verifier("FEC N créé avec ses 18 colonnes", fec_n.exists()
                 and fec_n.read_text(encoding="utf-8").splitlines()[0].count("\t") == 17)
        code, out = cli("fec", "SANSAN")
        verifier("à-nouveaux absents : extraction en ERREUR (code 2)", code == 2 and "STATUT : ERREUR" in out, out[-300:])
        code, out = cli("caisse")
        verifier("caisse créditrice détectée (-4 700 €)", "CAISSENEG" in out and "-4 700,00 €" in out, out)
        verifier("dossier sain non signalé", "FOURNIL Le Fournil" not in out.split("créditrice(s) :")[1].split("Attention")[0])
        verifier("dossier archivé ignoré", "ARCHIVE" not in out)
        code, out = cli("soldes", "FOURNIL", "512", "--fin", "2025-06-30")
        verifier("solde banque à la clôture N-1", "23 671,09 €" in out, out)
        code, out = cli("test", cle=False)
        verifier("mauvaise clé refusée proprement", code == 1 and "Accès refusé" in out, out)

        print("\nChiffres : FEC extrait par l'API = FEC d'origine")
        def totaux(chemin):
            brut = Path(chemin).read_bytes()
            try:
                txt = brut.decode("utf-8-sig")
            except UnicodeDecodeError:
                txt = brut.decode("iso-8859-15")
            lignes = [l.split("\t") for l in txt.splitlines()[1:]]
            return (len(lignes), round(sum(float(c[11].replace(",", ".")) for c in lignes), 2),
                    round(sum(float(c[12].replace(",", ".")) for c in lignes), 2))
        a, b = totaux(DONNEES / "FEC_N_fictif.txt"), totaux(fec_n)
        verifier("même nombre de lignes et mêmes totaux débit/crédit", a == b, f"origine {a} / extrait {b}")

        print("\nConnecteur Claude (protocole MCP)")
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "tests", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "teogest_tester_connexion", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
             "params": {"name": "teogest_controle_caisse", "arguments": {"codes_clients": ["CAISSENEG", "FOURNIL"]}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
             "params": {"name": "teogest_soldes_comptes", "arguments": {"code_client": "FOURNIL", "racine": "abc"}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "outil_inexistant", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 7, "method": "ping"},
        ]
        r = subprocess.run([sys.executable, str(RACINE / "serveur_mcp.py"), "--config", str(config)],
                           input="".join(json.dumps(m) + "\n" for m in messages),
                           capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
        rep = {m["id"]: m for m in (json.loads(l) for l in r.stdout.splitlines() if l.strip())}
        verifier("une réponse par requête, rien d'autre sur la sortie", sorted(rep) == [1, 2, 3, 4, 5, 6, 7], r.stdout[:300])
        verifier("initialisation", rep.get(1, {}).get("result", {}).get("serverInfo", {}).get("name") == "teogest-cabinet")
        outils = [o["name"] for o in rep.get(2, {}).get("result", {}).get("tools", [])]
        verifier("5 outils, tous déclarés en lecture seule", len(outils) == 5 and all(
            o["annotations"]["readOnlyHint"] for o in rep[2]["result"]["tools"]), outils)
        verifier("outil connexion", not rep.get(3, {}).get("result", {}).get("isError"))
        texte4 = rep.get(4, {}).get("result", {}).get("content", [{}])[0].get("text", "")
        verifier("outil caisse : 1 caisse créditrice sur 2 dossiers", "1 caisse(s) créditrice(s)" in texte4, texte4)
        verifier("saisie invalide : erreur lisible, connecteur toujours en vie",
                 rep.get(5, {}).get("result", {}).get("isError") and 7 in rep)
        verifier("outil inexistant refusé", "error" in rep.get(6, {}))
        journal = (RACINE / "connecteur.log").read_text(encoding="utf-8") if (RACINE / "connecteur.log").exists() else ""
        verifier("la clé n'apparaît jamais dans le journal", "cle-de-test-123" not in journal)

        print("\nCoffre-fort")
        import coffre
        import teogest
        verifier("environnement détecté depuis l'adresse",
                 teogest.environnement("https://test.teogest.com/x") == "test"
                 and teogest.environnement("https://appli.teogest.com/x") == "production")
        verifier("une entrée distincte par environnement",
                 coffre.nom_entree("test") != coffre.nom_entree("production"))
        verifier("structure Windows à la bonne taille (80 octets en 64 bits)",
                 ctypes.sizeof(ctypes.c_void_p) != 8 or ctypes.sizeof(coffre._CREDENTIALW) == 80,
                 ctypes.sizeof(coffre._CREDENTIALW))
        # Logique Windows simulée : on remplace les fonctions de advapi32 par des imitations en Python,
        # pour vérifier l'encodage UTF-16 et la gestion des pointeurs (la vraie DLL n'existe que sous Windows).
        class FauxAdvapi:
            def __init__(self):
                self.stock = {}

            def CredWriteW(self, ref, flags):
                c = ref._obj
                octets = ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize)
                copie = coffre._CREDENTIALW()
                tampon = (ctypes.c_ubyte * len(octets)).from_buffer_copy(octets)
                copie.CredentialBlob = ctypes.cast(tampon, ctypes.POINTER(ctypes.c_ubyte))
                copie.CredentialBlobSize = len(octets)
                copie.UserName = c.UserName
                self.stock[c.TargetName] = (copie, tampon, c.Type, c.Persist)
                return 1

            def CredReadW(self, cible, type_, flags, ref):
                if cible not in self.stock:
                    return 0
                ref._obj.contents = self.stock[cible][0]
                return 1

            def CredDeleteW(self, cible, type_, flags):
                return 1 if self.stock.pop(cible, None) else 0

            def CredFree(self, p):
                pass

        faux = FauxAdvapi()
        vrai_advapi, vrai_erreur = coffre._advapi, getattr(ctypes, "get_last_error", None)
        coffre._advapi = lambda: faux
        ctypes.get_last_error = lambda: coffre.ERREUR_INTROUVABLE
        try:
            coffre._win_ecrire("TeoGest-API-test", "TESTABO", "clé-secrète-é-🔑")
            stock = faux.stock.get("TeoGest-API-test")
            verifier("Windows simulé : entrée générique, persistante, au nom du code abonné",
                     stock and stock[2] == coffre.CRED_TYPE_GENERIC and stock[3] == coffre.CRED_PERSIST_LOCAL_MACHINE
                     and stock[0].UserName == "TESTABO")
            verifier("Windows simulé : relecture identique (UTF-16, accents compris)",
                     coffre._win_lire("TeoGest-API-test") == "clé-secrète-é-🔑")
            verifier("Windows simulé : clé absente renvoie « rien » sans erreur", coffre._win_lire("absente") is None)
            verifier("Windows simulé : suppression", coffre._win_supprimer("TeoGest-API-test")
                     and coffre._win_lire("TeoGest-API-test") is None)
        finally:
            coffre._advapi = vrai_advapi
            if vrai_erreur is None:
                del ctypes.get_last_error
            else:
                ctypes.get_last_error = vrai_erreur

        if coffre.disponible():
            print("  (coffre-fort présent sur ce PC : test d'écriture/lecture/suppression sur une entrée de test)")
            coffre.enregistrer("essai-automatique", "TESTABO", "valeur-é-ü-🔑")
            lu = coffre.lire("essai-automatique")
            coffre.supprimer("essai-automatique")
            verifier("écriture puis relecture identique (accents compris)", lu == "valeur-é-ü-🔑", repr(lu))
            verifier("entrée de test bien supprimée", coffre.lire("essai-automatique") is None)
        else:
            print("  (pas de coffre-fort sur ce système : test d'écriture sauté, à faire sous Windows)")
    finally:
        serveur.terminate()

    echecs = [n for n, ok in resultats if not ok]
    print(f"\n{len(resultats) - len(echecs)}/{len(resultats)} tests réussis.")
    if echecs:
        print("Échecs : " + " ; ".join(echecs))
        sys.exit(1)


if __name__ == "__main__":
    main()
