#!/usr/bin/env python3
"""
Connecteur TeoGest pour l'application Claude pour ordinateur (serveur MCP local, lecture seule).

L'application Claude lance ce programme en arrière-plan et dialogue avec lui (protocole MCP,
messages JSON ligne par ligne sur l'entrée et la sortie standard). Il expose cinq outils qui
réutilisent les traitements de teogest.py : les chiffres sont calculés ici, par le programme,
Claude ne fait que choisir l'outil et lire le résultat.

Aucune bibliothèque à installer : Python 3.9 ou plus suffit. Réglages : config.ini (même dossier).
Journal des appels : connecteur.log (même dossier), sans la clé.
"""
import io
import json
import sys
import traceback
from datetime import datetime
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))
import teogest  # noqa: E402

NOM, VERSION = "teogest-cabinet", "1.1.0"
JOURNAL = ICI / "connecteur.log"

CONSIGNE = (
    "Connecteur en lecture seule vers TeoGest, le logiciel comptable du cabinet. "
    "Les montants renvoyés par ces outils sont calculés par programme : les recopier exactement, "
    "sans les arrondir ni les recalculer. Les fichiers indiqués (FEC, tableaux CSV) font foi. "
    "Si un résultat signale « à-nouveaux absents » ou un STATUT ERREUR, le dire clairement et ne pas conclure."
)

OUTILS = [
    {
        "name": "teogest_tester_connexion",
        "description": "Vérifie que la connexion à TeoGest fonctionne et donne le nombre de dossiers clients.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "teogest_lister_dossiers",
        "description": ("Liste les dossiers clients (code client, raison sociale, type) et, si demandé, leurs exercices. "
                        "À utiliser pour retrouver le code client d'une société avant les autres outils."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "filtre": {"type": "string", "description": "Texte à chercher dans le code ou le nom (facultatif)."},
                "avec_exercices": {"type": "boolean", "description": "Afficher aussi les exercices de chaque dossier.",
                                   "default": False},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "teogest_extraire_fec",
        "description": ("Crée sur le disque les FEC de l'exercice N et de l'exercice N-1 d'un dossier, avec un rapport de "
                        "contrôle (débits = crédits, présence des à-nouveaux, reprise N-1 vers N). Par défaut, N est le "
                        "dernier exercice terminé. Les fichiers servent ensuite au compte rendu de bilan."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "code_client": {"type": "string", "description": "Code client TeoGest du dossier."},
                "fin_exercice": {"type": "string", "description": "Date de fin de l'exercice N, format AAAA-MM-JJ (facultatif)."},
            },
            "required": ["code_client"],
            "additionalProperties": False,
        },
    },
    {
        "name": "teogest_controle_caisse",
        "description": ("Contrôle le solde des comptes de caisse (531) sur l'exercice en cours de tous les dossiers, "
                        "ou de certains, et liste les caisses créditrices. Enregistre un tableau CSV complet. "
                        "Peut prendre du temps sur beaucoup de dossiers : préférer une liste de codes pour un essai."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "codes_clients": {"type": "array", "items": {"type": "string"},
                                  "description": "Limiter à ces codes clients (facultatif ; sinon tous les dossiers)."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "teogest_soldes_comptes",
        "description": ("Donne le solde (débits − crédits) des comptes d'un dossier commençant par une racine "
                        "(par exemple 531 caisse, 512 banque, 411 clients, 401 fournisseurs, 471 attente). "
                        "Par défaut sur l'exercice en cours."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "code_client": {"type": "string", "description": "Code client TeoGest du dossier."},
                "racine": {"type": "string", "description": "Début du numéro de compte, par exemple 531."},
                "fin_exercice": {"type": "string", "description": "Date de fin d'un exercice précis, AAAA-MM-JJ (facultatif)."},
            },
            "required": ["code_client", "racine"],
            "additionalProperties": False,
        },
    },
]
for o in OUTILS:
    o["annotations"] = {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": True}


def journaliser(texte):
    try:
        with open(JOURNAL, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {texte}\n")
    except OSError:
        pass


class Connecteur:
    def __init__(self, chemin_config):
        self.chemin_config = chemin_config
        self.api = self.conf = None

    def _preparer(self):
        if self.api is None:
            try:
                self.conf = teogest.lire_config(self.chemin_config)
            except SystemExit as e:          # lire_config arrête le programme en ligne de commande
                raise teogest.ErreurAPI(f"Configuration incomplète : {e}") from None
            self.api = teogest.ClientTeoGest(self.conf)

    def appeler(self, nom, a):
        self._preparer()
        api, conf = self.api, self.conf
        if nom == "teogest_tester_connexion":
            return teogest.traitement_test(api, conf)
        if nom == "teogest_lister_dossiers":
            return teogest.traitement_dossiers(api, conf, a.get("filtre"), bool(a.get("avec_exercices")))
        if nom == "teogest_extraire_fec":
            _, texte = teogest.traitement_fec(api, conf, a["code_client"], fin=a.get("fin_exercice"))
            return texte
        if nom == "teogest_controle_caisse":
            return teogest.traitement_caisse(api, conf, a.get("codes_clients"),
                                             progression=lambda i, n, c: print(f"[{i}/{n}] {c}", file=sys.stderr))
        if nom == "teogest_soldes_comptes":
            return teogest.traitement_soldes(api, conf, a["code_client"], a["racine"], fin=a.get("fin_exercice"))
        raise KeyError(nom)


def traiter(message, connecteur):
    """Traite un message JSON-RPC et renvoie la réponse (ou None pour une notification)."""
    methode, ident = message.get("method"), message.get("id")
    params = message.get("params") or {}
    if ident is None:                    # notification (ex. notifications/initialized) : pas de réponse
        return None
    if methode == "initialize":
        return {"jsonrpc": "2.0", "id": ident, "result": {
            "protocolVersion": params.get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": NOM, "version": VERSION},
            "instructions": CONSIGNE,
        }}
    if methode == "ping":
        return {"jsonrpc": "2.0", "id": ident, "result": {}}
    if methode == "tools/list":
        return {"jsonrpc": "2.0", "id": ident, "result": {"tools": OUTILS}}
    if methode == "tools/call":
        nom, args = params.get("name"), params.get("arguments") or {}
        if nom not in {o["name"] for o in OUTILS}:
            return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32602, "message": f"Outil inconnu : {nom}"}}
        journaliser(f"appel {nom} {json.dumps(args, ensure_ascii=False)}")
        try:
            texte, erreur = connecteur.appeler(nom, args), False
        except teogest.ErreurAPI as e:
            texte, erreur = f"Échec : {e}", True
        except Exception as e:           # une erreur imprévue ne doit pas arrêter le connecteur
            journaliser(traceback.format_exc())
            texte, erreur = f"Erreur interne du connecteur : {type(e).__name__} : {e}", True
        journaliser(f"fin {nom} ({'erreur' if erreur else 'ok'})")
        return {"jsonrpc": "2.0", "id": ident,
                "result": {"content": [{"type": "text", "text": texte}], "isError": erreur}}
    if methode in ("resources/list", "prompts/list"):
        cle = methode.split("/")[0]
        return {"jsonrpc": "2.0", "id": ident, "result": {cle: []}}
    return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": f"Méthode non prise en charge : {methode}"}}


def main():
    chemin = Path(sys.argv[sys.argv.index("--config") + 1]) if "--config" in sys.argv else ICI / "config.ini"
    connecteur = Connecteur(chemin)
    entree = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8")
    sortie = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", newline="\n")
    journaliser(f"démarrage du connecteur (config : {chemin})")
    for ligne in entree:
        ligne = ligne.strip()
        if not ligne:
            continue
        try:
            message = json.loads(ligne)
        except json.JSONDecodeError:
            reponse = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "JSON invalide"}}
        else:
            lot = message if isinstance(message, list) else [message]
            reponses = [r for r in (traiter(m, connecteur) for m in lot) if r is not None]
            reponse = (reponses if isinstance(message, list) else (reponses[0] if reponses else None))
        if reponse:
            sortie.write(json.dumps(reponse, ensure_ascii=False) + "\n")
            sortie.flush()
    journaliser("arrêt du connecteur")


if __name__ == "__main__":
    main()
