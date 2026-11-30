"""
Rangement de la clé API TeoGest dans le coffre-fort du système, au lieu d'un fichier texte.

- Windows : « Gestionnaire d'identification » (Panneau de configuration > Comptes d'utilisateurs >
  Gestionnaire d'identification > Informations d'identification Windows > Informations génériques).
  La clé y est chiffrée par Windows et liée à la session de l'utilisateur.
- Mac : « Trousseau d'accès » (commande « security » fournie avec le système).

Aucune bibliothèque à installer. Une entrée par environnement : « TeoGest-API-test » et
« TeoGest-API-production », pour ne jamais mélanger les deux clés.
"""
import ctypes
import platform
import subprocess

SYSTEME = platform.system()


def nom_entree(environnement):
    return f"TeoGest-API-{environnement}"


def disponible():
    return SYSTEME in ("Windows", "Darwin")


# ------------------------------------------------------------------------------------------- Windows
CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2
ERREUR_INTROUVABLE = 1168          # ERROR_NOT_FOUND


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]


class _CREDENTIALW(ctypes.Structure):
    _fields_ = [
        ("Flags", ctypes.c_uint32),
        ("Type", ctypes.c_uint32),
        ("TargetName", ctypes.c_wchar_p),
        ("Comment", ctypes.c_wchar_p),
        ("LastWritten", _FILETIME),
        ("CredentialBlobSize", ctypes.c_uint32),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", ctypes.c_uint32),
        ("AttributeCount", ctypes.c_uint32),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", ctypes.c_wchar_p),
        ("UserName", ctypes.c_wchar_p),
    ]


def _advapi():
    a = ctypes.WinDLL("advapi32", use_last_error=True)
    a.CredReadW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
                            ctypes.POINTER(ctypes.POINTER(_CREDENTIALW))]
    a.CredReadW.restype = ctypes.c_int
    a.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIALW), ctypes.c_uint32]
    a.CredWriteW.restype = ctypes.c_int
    a.CredDeleteW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32]
    a.CredDeleteW.restype = ctypes.c_int
    a.CredFree.argtypes = [ctypes.c_void_p]
    a.CredFree.restype = None
    return a


def _win_lire(cible):
    a = _advapi()
    ptr = ctypes.POINTER(_CREDENTIALW)()
    if not a.CredReadW(cible, CRED_TYPE_GENERIC, 0, ctypes.byref(ptr)):
        err = ctypes.get_last_error()
        if err == ERREUR_INTROUVABLE:
            return None
        raise OSError(err, f"Lecture impossible dans le Gestionnaire d'identification (code {err})")
    try:
        c = ptr.contents
        octets = ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize)
        # Windows (et la commande cmdkey) stocke le mot de passe en UTF-16 ; repli UTF-8 au cas où.
        try:
            return octets.decode("utf-16-le")
        except UnicodeDecodeError:
            return octets.decode("utf-8")
    finally:
        a.CredFree(ptr)


def _win_ecrire(cible, utilisateur, secret):
    a = _advapi()
    octets = secret.encode("utf-16-le")
    tampon = (ctypes.c_ubyte * len(octets)).from_buffer_copy(octets)
    cred = _CREDENTIALW()
    cred.Type = CRED_TYPE_GENERIC
    cred.TargetName = cible
    cred.Comment = "Clé API TeoGest du connecteur Claude (lecture seule)"
    cred.CredentialBlobSize = len(octets)
    cred.CredentialBlob = ctypes.cast(tampon, ctypes.POINTER(ctypes.c_ubyte))
    cred.Persist = CRED_PERSIST_LOCAL_MACHINE
    cred.UserName = utilisateur
    if not a.CredWriteW(ctypes.byref(cred), 0):
        err = ctypes.get_last_error()
        raise OSError(err, f"Écriture impossible dans le Gestionnaire d'identification (code {err})")


def _win_supprimer(cible):
    a = _advapi()
    if not a.CredDeleteW(cible, CRED_TYPE_GENERIC, 0):
        err = ctypes.get_last_error()
        if err != ERREUR_INTROUVABLE:
            raise OSError(err, f"Suppression impossible (code {err})")
        return False
    return True


# ------------------------------------------------------------------------------------------- Mac
def _mac(args, entree=None):
    return subprocess.run(["security", *args], capture_output=True, text=True, input=entree)


def _mac_lire(cible):
    r = _mac(["find-generic-password", "-s", cible, "-w"])
    return r.stdout.rstrip("\n") if r.returncode == 0 else None


def _mac_ecrire(cible, utilisateur, secret):
    # -U : remplace l'entrée si elle existe déjà. Le secret passe brièvement en argument de la commande
    # système « security » (visible un instant dans la liste des processus de la session).
    r = _mac(["add-generic-password", "-U", "-s", cible, "-a", utilisateur, "-w", secret])
    if r.returncode != 0:
        raise OSError(r.returncode, f"Écriture impossible dans le Trousseau : {r.stderr.strip()}")


def _mac_supprimer(cible):
    return _mac(["delete-generic-password", "-s", cible]).returncode == 0


# ------------------------------------------------------------------------------------------- interface
def lire(environnement):
    cible = nom_entree(environnement)
    if SYSTEME == "Windows":
        return _win_lire(cible)
    if SYSTEME == "Darwin":
        return _mac_lire(cible)
    return None


def enregistrer(environnement, code_abonne, secret):
    cible = nom_entree(environnement)
    if SYSTEME == "Windows":
        return _win_ecrire(cible, code_abonne, secret)
    if SYSTEME == "Darwin":
        return _mac_ecrire(cible, code_abonne, secret)
    raise OSError(0, "Pas de coffre-fort géré sur ce système : utilisez la variable d'environnement TEOGEST_CLE_PRIVEE.")


def supprimer(environnement):
    cible = nom_entree(environnement)
    if SYSTEME == "Windows":
        return _win_supprimer(cible)
    if SYSTEME == "Darwin":
        return _mac_supprimer(cible)
    return False
