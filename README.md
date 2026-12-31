# TERANGA ASSIST — backend MVP

TERANGA ASSIST aide les citoyens à consulter des informations administratives et à suivre des prestations d’assistance informatique. Ce service ne représente pas une administration et ne délivre aucun document officiel. Aucune information de démarche n’est préchargée sans source vérifiée.

## Stack et démarrage local

Python 3.12+, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic et MySQL 8.4. Depuis `backend/` :

```powershell
Copy-Item .env.example .env
uv sync --extra dev
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

Pour un démarrage SQLite local rapide, la configuration par défaut crée les tables en développement. Swagger : `http://127.0.0.1:8000/docs`; santé : `/health`.

## Docker Compose

À la racine, copiez `.env.example` en `.env`, remplacez chaque valeur `replace-...` par une valeur aléatoire privée, puis lancez `docker compose up --build`. L’API attend le healthcheck MySQL, applique les migrations et écoute sur `127.0.0.1:8000`. Le volume `mysql_data` conserve les données.

Créer le premier administrateur après démarrage :

```powershell
docker compose exec api python scripts/create_admin.py
```

Le mot de passe est saisi sans affichage et n’est jamais journalisé. Les inscriptions publiques reçoivent toujours le rôle citoyen.

## Modules livrés

- Inscription, connexion, JWT d’accès, cookie HttpOnly de renouvellement rotatif et déconnexion.
- Verrouillage temporaire après cinq échecs de connexion dans une fenêtre de quinze minutes.
- Profil citoyen et gestion administrative des rôles avec protection du dernier administrateur.
- Démarches administratives publiables avec source et date de vérification obligatoires.
- Demandes d’assistance, attribution, historique et transitions de statut.
- Devis en XOF avec décision citoyenne, rendez-vous distants ou sur site et contrôle des chevauchements connus.
- Métadonnées des guides vocaux, sans moteur IA ni reconnaissance vocale.

Les tests locaux utilisent SQLite. La CI définie utilise MySQL 8.4. Exécution locale : `uv run pytest --cov=app`, `uv run ruff check app tests migrations` et `uv run ruff format --check app tests migrations`.

## Configuration et sécurité

Les variables sont décrites dans `.env.example` et `backend/.env.example`. En production, un secret JWT fort et `COOKIE_SECURE=true` sont requis. Ne commitez jamais `.env`. Les tests de validation technique ne constituent pas une attestation de conformité à la réglementation sénégalaise; les obligations applicables doivent être vérifiées avant déploiement réel.

Voir [`docs/architecture.md`](docs/architecture.md), [`docs/database.md`](docs/database.md), [`docs/authentication.md`](docs/authentication.md), [`docs/permissions.md`](docs/permissions.md) et [`docs/deployment.md`](docs/deployment.md). L’image GHCR est prévue sur tags stables `vX.Y.Z`; aucune cible de déploiement n’est configurée.
