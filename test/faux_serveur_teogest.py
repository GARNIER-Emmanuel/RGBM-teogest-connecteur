#!/usr/bin/env python3
"""
Faux serveur TeoGest, pour tester le connecteur sans accès réel.
Il imite les ressources et l'authentification décrites dans la documentation :
  en-têtes CODEABONNE, TICKET (yyyyMMddHHmm), CLE = MD5(CODEABONNE + TICKET + clé privée).
Données : les FEC fictifs de « Le Fournil d'Exemple », déclinés en trois sociétés :
  FOURNIL    : dossier normal (avec à-nouveaux)
  CAISSENEG  : même dossier, avec une sortie de caisse de 5 000 € qui rend la caisse créditrice
  SANSAN     : même dossier, mais l'API ne renvoie pas les à-nouveaux
Usage : python faux_serveur_teogest.py <fec_n.txt> <fec_n1.txt> [port]
"""
import hashlib
import json
import sys
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlparse

CODE_ABONNE, CLE_PRIVEE = "TESTABO", "cle-de-test-123"
BASE = "/Services/MonCompteService.svc"


def lire_fec(chemin):
    brut = Path(chemin).read_bytes()
    try:
        txt = brut.decode("utf-8-sig")
    except UnicodeDecodeError:
        txt = brut.decode("iso-8859-15")
    lignes = txt.splitlines()
    entete = lignes[0].split("\t")
    out = []
    for i, l in enumerate(lignes[1:], 1):
        c = dict(zip(entete, l.split("\t")))
        iso = lambda d: f"{d[:4]}-{d[4:6]}-{d[6:8]}T00:00:00" if d else None
        num = lambda v: float(v.replace(",", ".")) if v and float(v.replace(",", ".")) != 0 else None
        out.append({
            "IdEcriture": i, "JournalCode": c["JournalCode"], "JournalLib": c["JournalLib"],
            "EcritureNum": c["EcritureNum"], "EcritureDate": iso(c["EcritureDate"]),
            "CompteNum": c["CompteNum"], "CompteLib": c["CompteLib"],
            "CompAuxNum": c["CompAuxNum"] or None, "CompAuxLib": c["CompAuxLib"] or None,
            "PieceRef": c["PieceRef"], "PieceDate": iso(c["PieceDate"]), "EcritureLib": c["EcritureLib"],
            "Debit": num(c["Debit"]), "Credit": num(c["Credit"]),
            "EcritureLet": c["EcritureLet"] or None, "DateLet": iso(c["DateLet"]) if c["DateLet"] else None,
            "ValidDate": iso(c["ValidDate"]), "Montantdevise": None, "Idevise": c["Idevise"] or "EUR",
            "TypeMouvement": 18 if c["JournalCode"] == "AN" else 3,
        })
    return out


def construire(fec_n, fec_n1):
    n, n1 = lire_fec(fec_n), lire_fec(fec_n1)
    neg = [dict(e) for e in n] + [
        {"IdEcriture": 99001, "JournalCode": "CA", "JournalLib": "Caisse", "EcritureNum": "CA9999",
         "EcritureDate": "2026-06-15T00:00:00", "CompteNum": "53110000", "CompteLib": "Caisse",
         "PieceRef": "X1", "EcritureLib": "Retrait non justifié", "Debit": None, "Credit": 5000.0, "TypeMouvement": 2},
        {"IdEcriture": 99002, "JournalCode": "CA", "JournalLib": "Caisse", "EcritureNum": "CA9999",
         "EcritureDate": "2026-06-15T00:00:00", "CompteNum": "47100000", "CompteLib": "Compte d'attente",
         "PieceRef": "X1", "EcritureLib": "Retrait non justifié", "Debit": 5000.0, "Credit": None, "TypeMouvement": 2},
    ]
    sans_an = [e for e in n if e["JournalCode"] != "AN"]
    dossiers = lambda code: [
        {"IdDossierAnnuel": 101, "CodeClient": code, "Libelle": "2024-2025", "DateDebut": "2024-07-01T00:00:00",
         "DateFin": "2025-06-30T00:00:00", "EnCours": "False", "IdDossierPrecedent": None},
        {"IdDossierAnnuel": 102, "CodeClient": code, "Libelle": "2025-2026", "DateDebut": "2025-07-01T00:00:00",
         "DateFin": "2026-06-30T00:00:00", "EnCours": "True", "IdDossierPrecedent": 101},
    ]
    return {
        "societes": [
            {"CodeClient": "FOURNIL", "RaisonSociale": "Le Fournil d'Exemple", "TypeSociete": "BIC"},
            {"CodeClient": "CAISSENEG", "RaisonSociale": "Caisse Négative SARL", "TypeSociete": "BIC"},
            {"CodeClient": "SANSAN", "RaisonSociale": "Sans À-Nouveaux SAS", "TypeSociete": "BIC"},
            {"CodeClient": "ARCHIVE", "RaisonSociale": "Ancien client", "DateArchivageAppliquee": "2024-01-01T00:00:00"},
        ],
        "dossiers": {c: dossiers(c) for c in ("FOURNIL", "CAISSENEG", "SANSAN")},
        "ecritures": {("FOURNIL", "101"): n1, ("FOURNIL", "102"): n,
                      ("CAISSENEG", "101"): n1, ("CAISSENEG", "102"): neg,
                      ("SANSAN", "101"): [e for e in n1 if e["JournalCode"] != "AN"], ("SANSAN", "102"): sans_an},
    }


class Gestionnaire(BaseHTTPRequestHandler):
    DONNEES = None

    def log_message(self, *a):
        pass

    def _repondre(self, code, obj):
        corps = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)

    def _auth(self):
        abo, ticket, cle = (self.headers.get(h) for h in ("CODEABONNE", "TICKET", "CLE"))
        if abo != CODE_ABONNE or not ticket or not cle:
            return False
        try:
            t = datetime.strptime(ticket, "%Y%m%d%H%M")
        except ValueError:
            return False
        if abs(datetime.now() - t) > timedelta(minutes=5):
            return False
        return cle.lower() == hashlib.md5((abo + ticket + CLE_PRIVEE).encode()).hexdigest()

    def do_GET(self):
        if not self._auth():
            return self._repondre(401, {"Message": "Authentification refusée"})
        chemin = urlparse(self.path).path
        if not chemin.startswith(BASE):
            return self._repondre(404, {"Message": "Inconnu"})
        p = chemin[len(BASE):].strip("/").split("/")
        D = self.DONNEES
        if p == ["Societes"]:
            return self._repondre(200, D["societes"])
        if len(p) == 3 and p[0] == "Societes" and p[2] == "DossiersAnnuels":
            return self._repondre(200, D["dossiers"].get(p[1], []))
        if len(p) == 6 and p[0] == "Societes" and p[2] == "DossiersAnnuels" and p[4:] == ["Compta", "Ecritures"]:
            code, id_ = p[1], p[3]
            if id_ == "Encours":
                id_ = next(str(d["IdDossierAnnuel"]) for d in D["dossiers"][code] if d["EnCours"] == "True")
            return self._repondre(200, D["ecritures"].get((code, id_), []))
        return self._repondre(404, {"Message": "Ressource inconnue"})

    def _refuser(self):
        self._repondre(405, {"Message": "Clé en lecture seule : seules les requêtes GET sont acceptées"})

    do_POST = do_PUT = do_DELETE = _refuser


if __name__ == "__main__":
    Gestionnaire.DONNEES = construire(sys.argv[1], sys.argv[2])
    port = int(sys.argv[3]) if len(sys.argv) > 3 else 8765
    print(f"Faux serveur TeoGest sur http://127.0.0.1:{port}{BASE}")
    HTTPServer(("127.0.0.1", port), Gestionnaire).serve_forever()
