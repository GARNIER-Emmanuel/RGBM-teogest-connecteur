# Connecteur TeoGest pour Claude (lecture seule)

Ce connecteur permet de demander directement dans l'application Claude pour ordinateur :
- « Teste la connexion à TeoGest »
- « Liste mes dossiers clients » / « Quel est le code client de la boulangerie Martin ? »
- « Prépare les FEC du dossier MARTIN » (puis : « fais le compte rendu de bilan »)
- « Quels dossiers ont une caisse créditrice ? »
- « Donne-moi le solde des comptes 411 du dossier MARTIN »

Les chiffres sont calculés par le programme, pas par Claude. Le connecteur ne fait que lire :
il refuse lui-même toute modification, et la clé API doit en plus être en lecture seule.

## Installation (une seule fois, environ 10 minutes)

1. **Installer Python 3** : https://www.python.org/downloads/
   Sous Windows, cocher **« Add Python to PATH »** sur le premier écran de l'installation.
2. **Copier ce dossier** sur le PC, par exemple dans `Documents\teogest_connecteur`.
   Ne plus le déplacer ensuite (l'application Claude le retrouve à cet endroit).
3. **Copier `config.exemple.ini` en `config.ini`**, l'ouvrir avec le Bloc-notes et remplir :
   - `url` : laisser le serveur de test pour commencer ;
   - `code_abonne` : le code abonné TeoGest.
   La clé ne va **pas** dans ce fichier.
4. **Ouvrir un terminal dans le dossier** (Windows : clic droit dans le dossier, « Ouvrir dans le terminal »).
5. **Ranger la clé dans le coffre-fort de Windows** :
   ```
   python enregistrer_cle.py
   ```
   Coller la clé API **de test** quand c'est demandé (elle ne s'affiche pas), deux fois. Le programme teste
   la connexion avant d'enregistrer : une clé fausse n'est jamais rangée.
6. **Brancher le connecteur dans Claude** :
   ```
   python installer_dans_claude.py
   ```
   Il teste à nouveau la connexion. Si elle échoue, il n'installe rien et explique pourquoi.
7. **Quitter complètement l'application Claude** (y compris l'icône près de l'horloge) et la relancer.
8. Dans une nouvelle conversation : « Teste la connexion à TeoGest ».
   Claude demande l'autorisation avant d'utiliser un outil : accepter.

## La clé API

- Elle est rangée dans le **Gestionnaire d'identification de Windows**, chiffrée et liée à la session de
  l'utilisateur, sous le nom `TeoGest-API-test` (ou `TeoGest-API-production`). Sur Mac : Trousseau d'accès.
- Elle n'est dans aucun fichier, et ne passe jamais par Claude : ne jamais la coller dans une conversation
  ni l'envoyer par mail.
- `python enregistrer_cle.py --verifier` : vérifier qu'elle est en place et que la connexion marche.
- `python enregistrer_cle.py --supprimer` : la retirer (par exemple avant de rendre un PC).
- En cas de doute (PC perdu, départ d'un collaborateur) : faire révoquer la clé par TeoGest et en
  enregistrer une nouvelle.

## Les cinq outils

| Outil | Ce qu'il fait |
|---|---|
| Tester la connexion | Vérifie l'accès et compte les dossiers |
| Lister les dossiers | Codes clients, noms, types et exercices |
| Extraire les FEC | Crée les FEC N et N-1 d'un dossier, avec un rapport de contrôle |
| Contrôle de caisse | Liste les caisses (531) créditrices et enregistre un tableau Excel complet |
| Soldes de comptes | Solde des comptes d'une racine (531, 512, 411, 401, 471…) pour un dossier |

Les fichiers sont enregistrés dans le sous-dossier `fec_extraits/` : ce sont eux qui font foi.

## Les contrôles faits automatiquement

- Débits = crédits sur chaque exercice.
- Présence des à-nouveaux (soldes repris de l'année précédente).
- Les soldes d'ouverture de N reprennent exactement la clôture de N-1.

Si un résultat indique **STATUT : ERREUR** ou « à-nouveaux absents », ne pas utiliser les chiffres avant
d'avoir compris pourquoi.

## Premier essai sur le serveur de test

1. « Teste la connexion à TeoGest »
2. « Liste mes dossiers avec leurs exercices »
3. « Extrais les FEC du dossier X », pour un dossier dont on connaît le solde de caisse et de banque à la
   clôture, puis « donne-moi le solde des comptes 531 et 512 » et comparer avec TeoGest.

Quand tout est validé, passer en production : mettre l'adresse de production dans `config.ini`, lancer
`python enregistrer_cle.py` avec la clé de production, puis relancer l'application Claude.

## En cas de problème

- **Le connecteur n'apparaît pas dans Claude** : dans l'application, menu Réglages, partie Développeur,
  vérifier que « teogest » est listé. Sinon, relancer `python installer_dans_claude.py`.
  (Si l'application a été installée depuis le Microsoft Store, le fichier de réglages peut être ailleurs :
  passer par « Modifier la configuration » dans la partie Développeur et y ajouter le connecteur.)
- **Aucune clé trouvée** : lancer `python enregistrer_cle.py` (la clé de test et celle de production sont
  rangées séparément).
- **Accès refusé** : vérifier le code abonné, la clé et l'environnement (test ou production).
  Le connecteur essaie de lui-même les différents formats d'heure et de clé prévus par la documentation.
- **Journal** : `connecteur.log` dans le dossier liste les appels (jamais la clé).
- **Retirer le connecteur** : `python installer_dans_claude.py --retirer`

## Utilisation sans Claude (ligne de commande)

```
python teogest.py test
python teogest.py dossiers --exercices
python teogest.py fec CODECLIENT [--fin 2026-12-31]
python teogest.py caisse [--codes CODE1,CODE2]
python teogest.py soldes CODECLIENT 531
```

## Limites connues

- Écrit d'après la documentation TeoGest du 21/05/2026. Testé avec le client MCP officiel contre un serveur
  TeoGest simulé, pas encore contre le vrai serveur.
- La documentation ne dit pas si l'API découpe les très gros dossiers en pages : le contrôle débits = crédits
  le signalerait si des lignes manquaient.
- Le contrôle de caisse sur des centaines de dossiers peut être long : commencer par quelques codes.
- Le dossier `test/` contient les tests automatiques et le faux serveur : inutile au quotidien.
  Pour les relancer : `python test/lancer_tests.py`.
