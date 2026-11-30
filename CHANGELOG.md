# Historique des versions

## 1.1.0 — 30/11/2026
- La clé API est rangée dans le coffre-fort du système (Gestionnaire d'identification Windows,
  Trousseau Mac) au lieu de `config.ini`. Nouveau script `enregistrer_cle.py`.
- Une clé distincte par environnement (test et production).
- Tests automatiques : `python test/lancer_tests.py`.
- Le test de connexion indique d'où vient la clé.

## 1.0.0 — 30/11/2026
- Connecteur pour l'application Claude (serveur MCP local), cinq outils en lecture seule :
  connexion, liste des dossiers, extraction des FEC N et N-1, contrôle de caisse, soldes de comptes.
- Contrôles : débits = crédits, présence des à-nouveaux, reprise de la clôture N-1 dans l'ouverture N.
- Heure de Paris calculée sans dépendre du réglage du PC ; essai automatique des variantes d'authentification.
- Installateur pour l'application Claude, avec sauvegarde des réglages et retrait.
- Écrit d'après la documentation TeoGest du 21/05/2026 ; non encore testé contre le vrai serveur.
