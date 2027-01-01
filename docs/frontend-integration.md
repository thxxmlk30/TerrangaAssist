# Intégration frontend

## URL et CORS

L’API expose ses routes sous `/api/v1`. En local, le backend Compose est joignable à `http://127.0.0.1:8000`; la documentation interactive est disponible à `/docs`. En déploiement, utiliser l’URL HTTPS fournie pour l’environnement.

Définir `CORS_ORIGINS` comme liste d’origines frontend exactes, séparées par des virgules, par exemple `https://app.example.sn`. L’API autorise les méthodes `GET`, `POST`, `PATCH`, `PUT`, `DELETE`, ainsi que `Authorization` et `Content-Type`. Les credentials sont activés pour le cookie de renouvellement. Ne pas utiliser `*` comme origine avec des credentials.

## Authentification et sessions

`POST /auth/register` crée toujours un citoyen. `POST /auth/login` retourne un access token Bearer de courte durée et place le refresh token opaque dans un cookie `HttpOnly` limité au chemin `/api/v1/auth`. Le frontend doit envoyer `credentials: "include"` pour login, refresh et logout. Ne pas lire ni recopier le cookie refresh en JavaScript. En production, `COOKIE_SECURE=true`; SameSite est `Lax` par défaut.

Exemple de connexion :

```http
POST /api/v1/auth/login
Content-Type: application/json

{"phone":"+221770000000","password":"mot-de-passe"}
```

```json
{"access_token":"<access-token>","token_type":"bearer","expires_in":900}
```

Joindre ensuite `Authorization: Bearer <access-token>` aux appels protégés. Quand il expire, envoyer `POST /api/v1/auth/refresh` avec les credentials; le serveur fait tourner le cookie. Envoyer `POST /api/v1/auth/logout` avec les credentials pour révoquer ce refresh token. Ces deux POST exigent un en-tête `Origin` correspondant à l’origine de l’API ou à une origine configurée dans `CORS_ORIGINS`.

Le serveur ne retourne jamais le hash du mot de passe. Les réponses de connexion ne contiennent pas le refresh token; celui-ci reste dans le cookie HttpOnly. Les sessions révoquées ou expirées sont refusées.

## Parcours principaux

1. Créer un compte, se connecter puis lire/modifier `/users/me`.
2. Créer une demande via `POST /requests`; consulter ses demandes via `GET /requests` et son historique via `GET /requests/{id}/events`.
3. Le personnel attribue et fait progresser une demande. Un technicien ne voit et ne modifie que les demandes qui lui sont affectées. Les citoyens ne voient que les événements marqués publics.
4. Le technicien attribué crée un devis avec `POST /requests/{id}/quotes`. Le citoyen propriétaire l’accepte ou le refuse via `POST /quotes/{id}/decision?decision=accepted` (ou `rejected`). Les devis expirés et décisions répétées sont refusés.
5. Le citoyen propose un créneau avec `POST /requests/{id}/appointments`. Le technicien affecté ou un administrateur le confirme/refuse; citoyen, technicien affecté ou admin peut annuler. Les dates doivent inclure un fuseau et être futures.
6. Les procédures publiées et guides vocaux actifs sont publics. Leur gestion est réservée à l’administration.

## Exemple de demande

```http
POST /api/v1/requests
Authorization: Bearer <access-token>
Content-Type: application/json

{"description":"Mon ordinateur ne démarre plus depuis hier.","equipment_type":"ordinateur","service_type":"diagnosis","intervention_mode":"remote"}
```

Réponse (201) :

```json
{"id":42,"citizen_id":7,"technician_id":null,"description":"Mon ordinateur ne démarre plus depuis hier.","equipment_type":"ordinateur","brand_model":null,"service_type":"diagnosis","intervention_mode":"remote","status":"submitted","created_at":"2027-01-01T12:00:00Z"}
```

Les montants des devis sont en XOF. Les dates sont ISO 8601 avec fuseau. Il n’y a pas encore de pagination ni de filtres sur ces collections; le frontend doit éviter de supposer qu’ils existent.

## Rôles et erreurs

| Rôle | Accès principal |
| --- | --- |
| Citoyen | Son profil, ses demandes, événements publics, devis et rendez-vous liés |
| Technicien | Demandes attribuées, devis pour ces demandes, rendez-vous affectés |
| Admin | Gestion des utilisateurs/rôles, affectations, procédures, guides vocaux et ressources nécessaires à l’administration |

Les erreurs utilisent les statuts HTTP : `401` session absente/invalide, `403` rôle insuffisant ou origine invalide, `404` ressource absente ou masquée par une règle de propriété, `409` transition/conflit métier, `422` validation des données, `429` limitation de connexion. Une réponse FastAPI utilise généralement `{"detail":"…"}`. Un identifiant `X-Request-ID` est renvoyé pour faciliter le diagnostic; ne pas transmettre de mots de passe ou de tokens dans les journaux frontend.

## Assistant vocal Whosper

Le raccordement futur doit appeler les endpoints d’API existants pour consulter les procédures publiées et suivre les demandes après authentification. Les enregistrements `voice-guides` exposent une référence audio HTTPS ou un chemin local validé; cette mission ne traite, ne stocke ni ne transcrit l’audio. Une intégration Whosper devra définir séparément l’upload, le consentement, la conservation et les contrôles d’accès avant d’ajouter un endpoint audio.

## Limites connues

L’API reste un MVP sans pagination. Le contrôle `Origin` protège les routes qui manipulent le cookie de session, mais l’authentification n’est pas une preuve de conformité réglementaire. Les appels cross-origin doivent utiliser une origine exacte configurée, jamais un joker.
