# API HTTP v1

Swagger/OpenAPI : `/docs`; OpenAPI JSON : `/openapi.json`. Toutes les routes métier sont préfixées par `/api/v1`.

| Méthode | Route | Accès | Fonction |
|---|---|---|---|
| POST | `/auth/register` | public | Créer un citoyen |
| POST | `/auth/login` | public | Ouvrir une session |
| POST | `/auth/refresh` | cookie refresh | Rotation de session |
| POST | `/auth/logout` | bearer | Révoquer et supprimer le cookie |
| GET/PATCH | `/users/me` | connecté | Lire/modifier le profil |
| GET/PATCH | `/admin/users` / `/admin/users/{id}/activation` | admin | Lister les utilisateurs et gérer l’activation |
| GET/POST/PUT | `/procedures` | public/admin | Lire les démarches publiées ou les administrer |
| GET/POST | `/requests` | connecté/citoyen | Suivre ou créer une demande |
| GET | `/requests/{id}/events` | propriétaire/technicien attribué/admin | Lire l’historique |
| PATCH | `/requests/{id}/status` | technicien attribué/admin | Transition de statut |
| POST | `/requests/{id}/quotes` | technicien attribué/admin | Créer un devis XOF |
| POST | `/quotes/{id}/decision` | citoyen propriétaire | Accepter ou refuser |
| POST | `/requests/{id}/appointments` | citoyen propriétaire | Proposer un créneau |
| PATCH | `/appointments/{id}/confirm` | technicien associé/admin | Confirmer avec contrôle de conflit |
| PATCH | `/appointments/{id}/reject` | technicien associé/admin | Refuser |
| PATCH | `/appointments/{id}/cancel` | citoyen concerné/technicien/admin | Annuler |
| GET | `/appointments/{id}/events` | participants/admin | Lire l’historique des changements |
| GET/POST/PUT | `/voice-guides` | public/admin | Lire les guides actifs ou les administrer |

Les erreurs suivent les codes HTTP usuels : `401` authentification, `403` permissions, `404` ressource masquée ou absente, `409` conflit métier, `422` validation, `429` limitation des tentatives.
