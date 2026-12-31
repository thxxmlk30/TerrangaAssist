# CI/CD

`.github/workflows/ci.yml` vérifie les dépendances verrouillées, Ruff, les migrations et les tests sur un service MySQL 8.4, lance pip-audit et construit l’image Docker. Il se déclenche sur `main`, les branches de travail nommées et les pull requests vers `main`.

`.github/workflows/publish.yml` relance les tests sur MySQL avant toute construction et publication GHCR sur tag `vX.Y.Z`. `latest` est réservé aux tags de version stables. Les permissions du job de publication se limitent à lire le dépôt et écrire les packages.

Aucun serveur de déploiement n’est configuré; aucun job de mise en production ne s’exécute.
