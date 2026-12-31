# Architecture backend

Monolithe FastAPI avec routes dans `backend/app/routes.py`, modèles SQLAlchemy dans `models.py`, configuration Pydantic Settings et accès SQLAlchemy dans `db.py`. Alembic gère les migrations; MySQL 8.4 est la cible Compose/CI. SQLite sert uniquement au démarrage et aux tests locaux rapides.

```mermaid
flowchart LR
  Frontend --> API[FastAPI /api/v1]
  API --> Auth[JWT + sessions refresh]
  API --> Services[Routes métier]
  Services --> ORM[SQLAlchemy]
  ORM --> DB[(MySQL 8.4)]
  DB --> Migrations[Alembic]
```

L’API n’intègre pas de moteur vocal IA. Les guides audio exposent une référence et des métadonnées.

Chaque réponse inclut `X-Request-ID`; le middleware journalise méthode, chemin, statut et identifiant sans contenu de formulaire, cookie, jeton ni données de demande.
