# Base de données

Tables : `users` (comptes et rôles), `refresh_sessions` (empreintes SHA-256 et révocation), `login_attempts` (compteurs de limitation), `procedures` (contenu administratif rédigé/vérifié par l’équipe), `support_requests` (demandes et attribution), `request_events` (historique), `quotes` (montant entier XOF et décision), `appointments` (créneaux), `appointment_events` (historique des rendez-vous), `voice_guides` (métadonnées audio).

```mermaid
erDiagram
  USER ||--o{ REFRESH_SESSION : owns
  USER ||--o{ SUPPORT_REQUEST : creates
  USER o|--o{ SUPPORT_REQUEST : assigned
  SUPPORT_REQUEST ||--o{ REQUEST_EVENT : records
  SUPPORT_REQUEST ||--o{ QUOTE : has
  SUPPORT_REQUEST ||--o{ APPOINTMENT : schedules
```

Toutes les clés primaires sont entières et les liens métier sont des clés étrangères. Les index couvrent téléphones, e-mails, propriétaires et identifiants de demandes. Les montants sont stockés en unités XOF entières; aucun tarif automatique n’est appliqué.
