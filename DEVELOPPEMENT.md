# Faire évoluer le connecteur

Ce fichier est pour la personne qui maintient le connecteur, pas pour l'utilisatrice.

## Règles du dépôt

- Jamais de clé, de `config.ini`, de journal ni de données clients dans le dépôt (voir `.gitignore`).
  Seules les données de `test/donnees/` sont autorisées : elles sont entièrement fictives.
- Dépôt **privé**.
- Chaque version livrée porte un numéro (`VERSION` dans `serveur_mcp.py`) et une ligne dans `CHANGELOG.md`.

## Organisation du code

| Fichier | Rôle |
|---|---|
| `teogest.py` | Client API (authentification, lectures) et traitements ; aussi utilisable en ligne de commande |
| `serveur_mcp.py` | Connecteur pour l'application Claude (protocole MCP, entrée et sortie standard) |
| `coffre.py` | Lecture et écriture de la clé dans le coffre-fort du système |
| `enregistrer_cle.py` | Saisie de la clé par l'utilisatrice |
| `installer_dans_claude.py` | Branche ou retire le connecteur dans les réglages de l'application Claude |
| `test/lancer_tests.py` | Tests automatiques |
| `test/faux_serveur_teogest.py` | Imitation du serveur TeoGest, d'après la documentation |

Règle importante : dans `serveur_mcp.py` et tout ce qu'il appelle, **ne jamais écrire sur la sortie
standard** (`print` sans `file=sys.stderr`) : elle sert au dialogue avec l'application Claude.

## Cycle d'une modification

1. Créer une branche : `git switch -c correction-xxx`
2. Modifier le code.
3. Lancer les tests : `python test/lancer_tests.py` (tous doivent passer). Ajouter un test pour le cas corrigé.
4. Tester sur l'environnement de test TeoGest : `python teogest.py test`, puis un dossier connu.
5. Mettre à jour `VERSION` et `CHANGELOG.md`, committer, fusionner dans `main`.
6. Livrer sur le PC (voir plus bas).

## Livrer une nouvelle version sur le PC du cabinet

Ne remplacer que les fichiers du programme ; `config.ini` et la clé (dans le coffre-fort) ne bougent pas.

- Avec Git installé sur le PC : `git pull` dans le dossier du connecteur.
- Sans Git : télécharger l'archive de la version depuis le dépôt et remplacer les fichiers `.py`.

Puis quitter et relancer l'application Claude, et demander « Teste la connexion à TeoGest ».
En cas de problème, revenir à la version précédente (`git checkout <version>` ou l'archive précédente).

## Surveiller les évolutions

- **API TeoGest** : à chaque nouvelle version de la documentation (les changements y sont surlignés),
  vérifier les ressources utilisées : `/Societes`, `/Societes/{code}/DossiersAnnuels`,
  `/Societes/{code}/DossiersAnnuels/{id}/Compta/Ecritures`, et l'authentification (en-têtes CODEABONNE,
  TICKET, CLE). Adapter le faux serveur si le format change, puis le code.
- **Application Claude** : après une mise à jour, si les outils TeoGest disparaissent, relancer
  `python installer_dans_claude.py`.

## Points encore à confirmer sur le vrai serveur

- Les à-nouveaux sont-ils renvoyés par `/Compta/Ecritures` ? (contrôle automatique à chaque extraction)
- Format exact du ticket (heure de Paris ou UTC) et de la clé MD5 : le connecteur essaie les variantes et
  garde celle qui marche ; noter ici celle retenue une fois connue.
- Découpage éventuel des réponses en pages pour les gros dossiers.
