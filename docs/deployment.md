# Déploiement

Compose démarre MySQL 8.4 avec volume et healthcheck, puis l’API attend la santé de la base et applique Alembic. Avant toute mise en production, fournir des secrets forts via l’environnement, activer HTTPS et définir `COOKIE_SECURE=true` si l’authentification par cookie est activée.

Aucun hébergeur, domaine, serveur ni secret de déploiement n’est configuré. Le workflow GHCR publie sur tag `vX.Y.Z`; aucun déploiement automatique n’est activé. Avant un déploiement sénégalais réel, faire vérifier les obligations applicables par un conseil compétent en protection des données; cette base technique ne constitue pas une attestation de conformité.
