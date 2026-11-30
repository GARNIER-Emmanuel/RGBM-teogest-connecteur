#!/usr/bin/env python3
"""
Connecteur TeoGest (lecture seule) pour le cabinet.

Ce programme interroge l'API TeoGest et :
  - vérifie que la connexion fonctionne           : python teogest.py test
  - liste les dossiers et leurs exercices         : python teogest.py dossiers
  - fabrique les FEC N et N-1 d'un dossier        : python teogest.py fec CODECLIENT
  - contrôle la caisse (531) de tous les dossiers : python teogest.py caisse

Il ne fait QUE des lectures (GET). Toute autre requête est refusée par le programme lui-même,
et la clé API doit en plus être créée en lecture seule dans TeoGest.

Aucune installation nécessaire : uniquement la bibliothèque standard de Python 3.9 ou plus.
Les réglages (adresse du serveur, code abonné, clé privée) sont lus dans config.ini.
"""
import argparse
import configparser
import csv
import hashlib
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

ICI = Path(__file__).resolve().parent
COLONNES_FEC = ["JournalCode", "JournalLib", "EcritureNum", "EcritureDate", "CompteNum", "CompteLib",
                "CompAuxNum", "CompAuxLib", "PieceRef", "PieceDate", "EcritureLib", "Debit", "Credit",
                "EcritureLet", "DateLet", "ValidDate", "Montantdevise", "Idevise"]
TYPE_MOUVEMENT_CLOTURE_REOUVERTURE = 18   # doc TeoGest : « Administration : Clôture/Réouverture »


# =============================================================================== configuration
def environnement(url):
    """« test » si l'adresse est celle du serveur de test, sinon « production »."""
    hote = urllib.parse.urlparse(url).hostname or ""
    return "test" if hote.startswith("test.") or hote in ("127.0.0.1", "localhost") else "production"


def lire_config(chemin, exiger_cle=True):
    """Lit config.ini. La clé est cherchée, dans l'ordre : variable d'environnement TEOGEST_CLE_PRIVEE,
    coffre-fort du système (Gestionnaire d'identification Windows / Trousseau Mac), puis config.ini."""
    if not chemin.exists():
        sys.exit(f"Fichier de configuration introuvable : {chemin}\n"
                 f"Copiez config.exemple.ini en config.ini et remplissez-le.")
    cp = configparser.ConfigParser()
    cp.read(chemin, encoding="utf-8")
    s = cp["teogest"]
    conf = {
        "url": s.get("url", "").strip().rstrip("/"),
        "code_abonne": s.get("code_abonne", "").strip(),
        "heure": s.get("heure_ticket", "paris").strip().lower(),
        "md5_majuscules": s.getboolean("md5_majuscules", fallback=False),
        "sortie": Path(s.get("dossier_sortie", "fec_extraits").strip()),
        "delai": s.getfloat("delai_secondes", fallback=120),
    }
    manquants = [k for k in ("url", "code_abonne") if not conf[k] or conf[k].startswith("A_REMPLIR")]
    if manquants:
        sys.exit("À remplir dans config.ini : " + ", ".join(manquants))
    conf["environnement"] = environnement(conf["url"])

    cle, source = os.environ.get("TEOGEST_CLE_PRIVEE", "").strip(), "variable d'environnement"
    if not cle:
        try:
            import coffre
            cle, source = (coffre.lire(conf["environnement"]) or "").strip(), "coffre-fort du système"
        except Exception as e:          # coffre illisible : on le signale sans bloquer les autres sources
            print(f"Coffre-fort du système illisible : {e}", file=sys.stderr)
            cle = ""
    if not cle:
        valeur = s.get("cle_privee", "").strip()
        if valeur and not valeur.startswith("A_REMPLIR"):
            cle, source = valeur, "config.ini (déconseillé)"
    if not cle and exiger_cle:
        sys.exit(f"Aucune clé API trouvée pour l'environnement « {conf['environnement']} ».\n"
                 f"Enregistrez-la avec : python enregistrer_cle.py")
    conf["cle_privee"], conf["source_cle"] = cle, source
    if not conf["sortie"].is_absolute():
        conf["sortie"] = ICI / conf["sortie"]
    return conf


# =============================================================================== client API
def heure_paris():
    """Heure légale française calculée depuis l'heure UTC (heure d'été du dernier dimanche de mars
    au dernier dimanche d'octobre, à 1 h UTC). Ne dépend ni du réglage du PC ni d'une bibliothèque."""
    from datetime import timedelta
    u = datetime.now(timezone.utc).replace(tzinfo=None)

    def dernier_dimanche(annee, mois):
        d = datetime(annee, mois + 1, 1) - timedelta(days=1) if mois < 12 else datetime(annee, 12, 31)
        return d - timedelta(days=(d.weekday() + 1) % 7)

    debut_ete = dernier_dimanche(u.year, 3).replace(hour=1)
    fin_ete = dernier_dimanche(u.year, 10).replace(hour=1)
    return u + timedelta(hours=2 if debut_ete <= u < fin_ete else 1)


class ErreurAPI(Exception):
    pass


class ClientTeoGest:
    """Client minimal de l'API TeoGest. Seules les requêtes GET sont possibles."""

    def __init__(self, conf):
        self.c = conf
        # La documentation ne précise ni le fuseau de l'heure du ticket ni la casse du MD5.
        # Le réglage de config.ini est essayé en premier ; en cas de refus, les autres combinaisons
        # sont essayées une fois, et celle qui marche est gardée pour la suite.
        prefere = (self.c["heure"], self.c["md5_majuscules"])
        autres = [(h, m) for h in ("paris", "locale", "utc") for m in (False, True) if (h, m) != prefere]
        self.variantes = [prefere] + autres
        self.variante_validee = None

    def _entetes(self, variante):
        heure, majuscules = variante
        if heure == "utc":
            maintenant = datetime.now(timezone.utc)
        elif heure == "paris":
            maintenant = heure_paris()
        else:
            maintenant = datetime.now()
        ticket = maintenant.strftime("%Y%m%d%H%M")
        cle = hashlib.md5((self.c["code_abonne"] + ticket + self.c["cle_privee"]).encode("utf-8")).hexdigest()
        if majuscules:
            cle = cle.upper()
        return {"CODEABONNE": self.c["code_abonne"], "TICKET": ticket, "CLE": cle,
                "Accept": "application/json"}

    def get(self, chemin, params=None):
        url = self.c["url"] + chemin
        if params:
            url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        essais = [self.variante_validee] if self.variante_validee else self.variantes
        derniere = None
        for variante in essais:
            req = urllib.request.Request(url, headers=self._entetes(variante), method="GET")
            try:
                with urllib.request.urlopen(req, timeout=self.c["delai"]) as r:
                    brut = r.read()
                self.variante_validee = variante
                break
            except urllib.error.HTTPError as e:
                corps = e.read()[:400].decode("utf-8", "replace")
                derniere = (e.code, corps)
                if e.code in (401, 403) and not self.variante_validee:
                    continue                     # essayer la combinaison suivante
                raise ErreurAPI(f"Erreur {e.code} sur {chemin} : {corps}") from None
            except urllib.error.URLError as e:
                raise ErreurAPI(f"Serveur injoignable ({self.c['url']}) : {e.reason}") from None
        else:
            code, corps = derniere
            raise ErreurAPI(f"Erreur {code} sur {chemin} : {corps}\n"
                            f"  -> Accès refusé. Vérifiez le code abonné, la clé privée et l'environnement "
                            f"(une clé de test ne marche pas en production, et inversement).") from None
        texte = brut.decode("utf-8-sig") if brut else "null"
        try:
            donnees = json.loads(texte)
        except json.JSONDecodeError:
            raise ErreurAPI(f"Réponse non JSON sur {chemin} : {texte[:200]}") from None
        if isinstance(donnees, dict) and set(donnees) == {"d"}:   # enveloppe WCF éventuelle
            donnees = donnees["d"]
        if isinstance(donnees, str):                              # JSON renvoyé sous forme de chaîne
            try:
                donnees = json.loads(donnees)
            except json.JSONDecodeError:
                pass
        return donnees

    # Ressources utilisées (voir « Documentation des API Teogest », mise à jour du 21/05/2026)
    def societes(self):
        return self.get("/Societes") or []

    def dossiers_annuels(self, code_client):
        return self.get(f"/Societes/{urllib.parse.quote(code_client)}/DossiersAnnuels") or []

    def ecritures_compta(self, code_client, id_dossier):
        return self.get(f"/Societes/{urllib.parse.quote(code_client)}/DossiersAnnuels/{id_dossier}/Compta/Ecritures") or []


# =============================================================================== outils
def jour(valeur):
    """'2026-06-30T00:00:00' -> date(2026, 6, 30). Accepte aussi jj/mm/aaaa et aaaammjj."""
    if not valeur:
        return None
    v = str(valeur).strip()
    for fmt, n in (("%Y-%m-%d", 10), ("%d/%m/%Y", 10), ("%Y%m%d", 8)):
        try:
            return datetime.strptime(v[:n], fmt).date()
        except ValueError:
            continue
    return None


def montant(v):
    if v in (None, ""):
        return 0.0
    return float(str(v).replace(",", "."))


def fec_date(v):
    d = jour(v)
    return d.strftime("%Y%m%d") if d else ""


def fec_montant(x):
    return f"{x:.2f}".replace(".", ",")


def est_a_nouveau(e):
    """Repère une ligne d'à-nouveaux : journal AN/RAN, libellé « nouveau », ou mouvement de réouverture."""
    code = (e.get("JournalCode") or "").strip().upper()
    lib = (e.get("JournalLib") or "").lower()
    return (code in ("AN", "RAN", "ANO") or "nouveau" in lib
            or e.get("TypeMouvement") == TYPE_MOUVEMENT_CLOTURE_REOUVERTURE)


def societe_active(s):
    return not (s.get("DateArchivageAppliquee") or s.get("DateArchivage"))


def choisir_exercice(dossiers, id_force=None, fin_force=None):
    if id_force:
        for d in dossiers:
            if str(d.get("IdDossierAnnuel")) == str(id_force):
                return d
        raise ErreurAPI(f"Exercice {id_force} introuvable pour ce dossier.")
    if fin_force:
        cible = jour(fin_force)
        for d in dossiers:
            if jour(d.get("DateFin")) == cible:
                return d
        raise ErreurAPI(f"Aucun exercice ne se termine le {fin_force}.")
    # Par défaut : le dernier exercice terminé (c'est celui dont on fait le bilan).
    termines = [d for d in dossiers if jour(d.get("DateFin")) and jour(d.get("DateFin")) < date.today()]
    if not termines:
        raise ErreurAPI("Aucun exercice terminé. Précisez --exercice ou --fin.")
    return max(termines, key=lambda d: jour(d.get("DateFin")))


def ecrire_fec(lignes, chemin):
    chemin.parent.mkdir(parents=True, exist_ok=True)
    with open(chemin, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\r\n", quoting=csv.QUOTE_NONE, escapechar="\\")
        w.writerow(COLONNES_FEC)
        for e in lignes:
            date_e = fec_date(e.get("EcritureDate"))
            w.writerow([
                (e.get("JournalCode") or "").strip(),
                (e.get("JournalLib") or "").strip(),
                e.get("EcritureNum") or "",
                date_e,
                (e.get("CompteNum") or "").strip(),
                (e.get("CompteLib") or "").strip(),
                (e.get("CompAuxNum") or "").strip(),
                (e.get("CompAuxLib") or "").strip(),
                (e.get("PieceRef") or "").strip(),
                fec_date(e.get("PieceDate")) or date_e,
                (e.get("EcritureLib") or "").replace("\t", " ").replace("\n", " ").strip(),
                fec_montant(montant(e.get("Debit"))),
                fec_montant(montant(e.get("Credit"))),
                (e.get("EcritureLet") or "").strip(),
                fec_date(e.get("DateLet")),
                fec_date(e.get("ValidDate")) or date_e,
                "" if e.get("Montantdevise") in (None, "") else fec_montant(montant(e.get("Montantdevise"))),
                (e.get("Idevise") or "").strip(),
            ])


def soldes_bilan(lignes, sans_a_nouveaux=False):
    """Soldes (débit - crédit) des comptes de bilan (classes 1 à 5)."""
    s = defaultdict(float)
    for e in lignes:
        compte = (e.get("CompteNum") or "").strip()
        if compte[:1] in "12345" and compte and not (sans_a_nouveaux and est_a_nouveau(e)):
            s[compte] += montant(e.get("Debit")) - montant(e.get("Credit"))
    return s


def verifier_lot(lignes, libelle):
    """Contrôles simples sur un lot d'écritures : équilibre et présence des à-nouveaux."""
    deb = sum(montant(e.get("Debit")) for e in lignes)
    cre = sum(montant(e.get("Credit")) for e in lignes)
    n_an = sum(est_a_nouveau(e) for e in lignes)
    msgs = []
    statut = "OK"
    if not lignes:
        return "ERREUR", [f"{libelle} : aucune écriture renvoyée."]
    if abs(deb - cre) > 0.05:
        statut = "ERREUR"
        msgs.append(f"{libelle} : débits {fmt(deb)} ≠ crédits {fmt(cre)} (écart {fmt(deb - cre)}).")
    if n_an == 0:
        statut = "ERREUR" if statut == "ERREUR" else "ALERTE"
        msgs.append(f"{libelle} : aucune écriture d'à-nouveaux détectée. Les soldes de bilan (caisse, banque…) "
                    f"risquent d'être faux.")
    msgs.insert(0, f"{libelle} : {len(lignes)} lignes, dont {n_an} d'à-nouveaux ; "
                   f"débits {fmt(deb)}, crédits {fmt(cre)}.")
    return statut, msgs


# =============================================================================== traitements
# Chaque traitement renvoie un texte. Il n'écrit jamais sur la sortie standard, car le connecteur
# Claude (serveur_mcp.py) utilise cette sortie pour dialoguer avec l'application.

def fmt(x):
    return f"{x:,.2f}".replace(",", " ").replace(".", ",") + " €"


def traitement_test(api, conf):
    socs = api.societes()
    actives = [s for s in socs if societe_active(s)]
    return (f"Connexion réussie à {conf['url']} (environnement {conf['environnement']}, "
            f"clé lue depuis : {conf['source_cle']}).\n"
            f"{len(socs)} sociétés gérées, dont {len(actives)} non archivées.")


def traitement_dossiers(api, conf, filtre=None, exercices=False):
    socs = sorted([s for s in api.societes() if societe_active(s)], key=lambda s: str(s.get("CodeClient")))
    if filtre:
        f = filtre.lower()
        socs = [s for s in socs if f in str(s.get("CodeClient", "")).lower() or f in str(s.get("RaisonSociale", "")).lower()]
    if not socs:
        return "Aucun dossier ne correspond."
    out = [f"{len(socs)} dossier(s) :"]
    for s in socs:
        out.append(f"- {s.get('CodeClient')} : {s.get('RaisonSociale') or ''} ({s.get('TypeSociete') or 'type non renseigné'})")
        if exercices:
            for d in sorted(api.dossiers_annuels(s["CodeClient"]), key=lambda d: str(d.get("DateFin"))):
                encours = " (en cours)" if str(d.get("EnCours")).lower() == "true" else ""
                out.append(f"    exercice {d.get('IdDossierAnnuel')} « {d.get('Libelle')} » : "
                           f"du {jour(d.get('DateDebut')):%d/%m/%Y} au {jour(d.get('DateFin')):%d/%m/%Y}{encours}")
    return "\n".join(out)


def traitement_fec(api, conf, code, exercice=None, fin=None):
    """Crée les FEC N et N-1 d'un dossier. Renvoie (statut, rapport)."""
    dossiers = api.dossiers_annuels(code)
    if not dossiers:
        raise ErreurAPI(f"Dossier {code} introuvable ou sans exercice.")
    n = choisir_exercice(dossiers, exercice, fin)
    precedent = next((d for d in dossiers if str(d.get("IdDossierAnnuel")) == str(n.get("IdDossierPrecedent"))), None)

    sortie = conf["sortie"] / code
    rapport = [f"Extraction TeoGest du {datetime.now():%d/%m/%Y %H:%M} — dossier {code}", ""]
    statut_global = "OK"
    lots = {}
    for etiquette, d in (("N", n), ("N-1", precedent)):
        if d is None:
            rapport.append(f"{etiquette} : pas d'exercice précédent dans TeoGest.")
            statut_global = "ALERTE" if statut_global == "OK" else statut_global
            continue
        lignes = api.ecritures_compta(code, d["IdDossierAnnuel"])
        lignes.sort(key=lambda e: (fec_date(e.get("EcritureDate")), str(e.get("JournalCode")), str(e.get("EcritureNum"))))
        lots[etiquette] = (d, lignes)
        fin_ex = jour(d.get("DateFin"))
        fichier = sortie / f"{code}FEC{fin_ex:%Y%m%d}.txt"
        ecrire_fec(lignes, fichier)
        st, msgs = verifier_lot(lignes, f"{etiquette} (du {jour(d.get('DateDebut')):%d/%m/%Y} au {fin_ex:%d/%m/%Y})")
        rapport += msgs + [f"  -> fichier : {fichier}", ""]
        if st == "ERREUR" or (st == "ALERTE" and statut_global == "OK"):
            statut_global = st

    # Contrôle clé : les à-nouveaux de N reprennent-ils la clôture de N-1 ?
    if "N" in lots and "N-1" in lots:
        an_n = defaultdict(float)
        for e in lots["N"][1]:
            if est_a_nouveau(e):
                an_n[(e.get("CompteNum") or "").strip()] += montant(e.get("Debit")) - montant(e.get("Credit"))
        cloture_n1 = soldes_bilan(lots["N-1"][1])
        ecarts = []
        for compte in set(an_n) | set(cloture_n1):
            if compte.startswith("12") or compte.startswith("11"):   # résultat et report : affectés à l'AG
                continue
            if abs(an_n.get(compte, 0) - cloture_n1.get(compte, 0)) > 0.05:
                ecarts.append((compte, cloture_n1.get(compte, 0), an_n.get(compte, 0)))
        if ecarts:
            statut_global = "ERREUR"
            rapport.append(f"ERREUR : {len(ecarts)} compte(s) dont l'ouverture de N ne reprend pas la clôture de N-1 :")
            for c, a, b in sorted(ecarts)[:15]:
                rapport.append(f"  {c} : clôture N-1 {fmt(a)} / ouverture N {fmt(b)}")
        else:
            rapport.append("OK : les à-nouveaux de N reprennent bien la clôture de N-1.")

    rapport += ["", f"STATUT : {statut_global}"]
    if statut_global == "ERREUR":
        rapport.append("Ne pas utiliser ces fichiers pour le diaporama avant d'avoir compris l'écart.")
    sortie.mkdir(parents=True, exist_ok=True)
    (sortie / "rapport_extraction.txt").write_text("\n".join(rapport) + "\n", encoding="utf-8")
    rapport.append(f"Fichiers enregistrés dans : {sortie}")
    return statut_global, "\n".join(rapport)


def traitement_caisse(api, conf, codes=None, progression=None):
    """Solde des comptes 531 de l'exercice en cours, pour tous les dossiers. Renvoie un texte."""
    socs = sorted([s for s in api.societes() if societe_active(s)], key=lambda s: str(s.get("CodeClient")))
    if codes:
        voulus = {c.strip() for c in (codes.split(",") if isinstance(codes, str) else codes)}
        socs = [s for s in socs if s.get("CodeClient") in voulus]
    resultats = []
    for i, s in enumerate(socs, 1):
        code = s["CodeClient"]
        if progression:
            progression(i, len(socs), code)
        try:
            lignes = api.ecritures_compta(code, "Encours")
        except ErreurAPI as e:
            resultats.append({"code": code, "nom": s.get("RaisonSociale"), "compte": "", "solde": "",
                              "statut": "ERREUR LECTURE", "detail": str(e)[:200]})
            continue
        caisse = [e for e in lignes if (e.get("CompteNum") or "").strip().startswith("531")]
        if not caisse:
            continue
        a_nouveaux = any(est_a_nouveau(e) for e in lignes)
        par_compte = defaultdict(lambda: [0.0, 0.0])
        for e in caisse:
            par_compte[e["CompteNum"].strip()][0] += montant(e.get("Debit"))
            par_compte[e["CompteNum"].strip()][1] += montant(e.get("Credit"))
        for compte, (d, c) in sorted(par_compte.items()):
            solde = d - c
            if solde < -0.005:
                statut = "CRÉDITEUR" if a_nouveaux else "CRÉDITEUR ? (à-nouveaux absents)"
            else:
                statut = "OK" if a_nouveaux else "OK ? (à-nouveaux absents)"
            resultats.append({"code": code, "nom": s.get("RaisonSociale"), "compte": compte,
                              "solde": round(solde, 2), "statut": statut,
                              "detail": f"débits {d:.2f} / crédits {c:.2f}"})

    conf["sortie"].mkdir(parents=True, exist_ok=True)
    fichier = conf["sortie"] / f"controle_caisse_{datetime.now():%Y%m%d_%H%M}.csv"
    with open(fichier, "w", encoding="utf-8-sig", newline="") as f:     # utf-8-sig : s'ouvre bien dans Excel
        w = csv.DictWriter(f, fieldnames=["code", "nom", "compte", "solde", "statut", "detail"], delimiter=";")
        w.writeheader()
        for r in resultats:
            r = dict(r)
            if isinstance(r["solde"], float):
                r["solde"] = f"{r['solde']:.2f}".replace(".", ",")
            w.writerow(r)
    avec_caisse = {r["code"] for r in resultats if r["compte"]}
    alertes = [r for r in resultats if r["statut"].startswith("CRÉDITEUR")]
    erreurs = [r for r in resultats if r["statut"] == "ERREUR LECTURE"]
    out = [f"Contrôle de caisse (exercice en cours) sur {len(socs)} dossier(s), dont {len(avec_caisse)} avec un compte 531.",
           f"{len(alertes)} caisse(s) créditrice(s) :"]
    for r in alertes:
        out.append(f"- {r['code']} {r['nom'] or ''}, compte {r['compte']} : {fmt(r['solde'])} [{r['statut']}]")
    if erreurs:
        out.append(f"{len(erreurs)} dossier(s) illisible(s) : " + ", ".join(r["code"] for r in erreurs))
    if any("absents" in r["statut"] for r in resultats):
        out.append("Attention : pour certains dossiers, aucun à-nouveau n'a été trouvé ; leurs soldes sont à confirmer.")
    out.append(f"Tableau complet : {fichier}")
    return "\n".join(out)


def traitement_soldes(api, conf, code, racine, exercice=None, fin=None):
    """Soldes des comptes commençant par « racine » pour un dossier (par défaut : exercice en cours)."""
    racine = str(racine).strip()
    if not racine.isdigit():
        raise ErreurAPI("La racine de compte doit être un nombre, par exemple 531 ou 411.")
    if exercice or fin:
        d = choisir_exercice(api.dossiers_annuels(code), exercice, fin)
        id_dossier, libelle = d["IdDossierAnnuel"], f"exercice du {jour(d.get('DateDebut')):%d/%m/%Y} au {jour(d.get('DateFin')):%d/%m/%Y}"
    else:
        id_dossier, libelle = "Encours", "exercice en cours"
    lignes = api.ecritures_compta(code, id_dossier)
    a_nouveaux = any(est_a_nouveau(e) for e in lignes)
    par_compte = defaultdict(lambda: [0.0, 0.0, ""])
    for e in lignes:
        c = (e.get("CompteNum") or "").strip()
        if c.startswith(racine):
            par_compte[c][0] += montant(e.get("Debit"))
            par_compte[c][1] += montant(e.get("Credit"))
            par_compte[c][2] = (e.get("CompteLib") or "").strip()
    if not par_compte:
        return f"Dossier {code}, {libelle} : aucun compte commençant par {racine}."
    out = [f"Dossier {code}, {libelle}, comptes {racine}* (solde = débits − crédits) :"]
    total = 0.0
    for c, (d, cr, lib) in sorted(par_compte.items()):
        solde = d - cr
        total += solde
        sens = "débiteur" if solde > 0.005 else ("créditeur" if solde < -0.005 else "soldé")
        out.append(f"- {c} {lib} : {fmt(solde)} ({sens})")
    out.append(f"Total : {fmt(total)}")
    if not a_nouveaux:
        out.append("Attention : aucun à-nouveau trouvé dans cet exercice ; pour un compte de bilan, le solde est à confirmer.")
    return "\n".join(out)


# =============================================================================== ligne de commande
def main():
    p = argparse.ArgumentParser(description="Connecteur TeoGest en lecture seule.")
    p.add_argument("--config", default=str(ICI / "config.ini"), help="chemin du fichier de configuration")
    sp = p.add_subparsers(dest="commande", required=True)
    sp.add_parser("test", help="vérifier la connexion")
    pd = sp.add_parser("dossiers", help="lister les dossiers")
    pd.add_argument("--exercices", action="store_true", help="afficher aussi les exercices de chaque dossier")
    pd.add_argument("--filtre", help="ne garder que les dossiers dont le code ou le nom contient ce texte")
    pf = sp.add_parser("fec", help="fabriquer les FEC N et N-1 d'un dossier")
    pf.add_argument("code_client")
    pf.add_argument("--exercice", help="identifiant de l'exercice N (sinon : le dernier exercice terminé)")
    pf.add_argument("--fin", help="date de fin de l'exercice N, ex. 2026-12-31")
    pc = sp.add_parser("caisse", help="contrôler les comptes 531 de tous les dossiers (exercice en cours)")
    pc.add_argument("--codes", help="limiter à certains dossiers, séparés par des virgules")
    ps = sp.add_parser("soldes", help="soldes des comptes d'une racine pour un dossier")
    ps.add_argument("code_client")
    ps.add_argument("racine", help="par exemple 531, 512, 411")
    ps.add_argument("--fin", help="date de fin d'exercice (sinon : exercice en cours)")
    args = p.parse_args()

    conf = lire_config(Path(args.config))
    api = ClientTeoGest(conf)
    try:
        if args.commande == "test":
            print(traitement_test(api, conf))
        elif args.commande == "dossiers":
            print(traitement_dossiers(api, conf, args.filtre, args.exercices))
        elif args.commande == "fec":
            statut, texte = traitement_fec(api, conf, args.code_client, args.exercice, args.fin)
            print(texte)
            if statut == "ERREUR":
                sys.exit(2)
        elif args.commande == "caisse":
            print(traitement_caisse(api, conf, args.codes,
                                    progression=lambda i, n, c: print(f"[{i}/{n}] {c}", file=sys.stderr)))
        elif args.commande == "soldes":
            print(traitement_soldes(api, conf, args.code_client, args.racine, fin=args.fin))
    except ErreurAPI as e:
        sys.exit(f"\n{e}")


if __name__ == "__main__":
    main()
