# Permissions

| Action | Public | Citoyen | Technicien attribué | Administrateur |
|---|---:|---:|---:|---:|
| Lister démarches publiées et guides actifs | oui | oui | oui | oui |
| Créer une demande | non | oui | non | non |
| Consulter demandes | non | propriétaire | attribuées | toutes |
| Créer un devis | non | non | attribuées | oui |
| Décider un devis | non | propriétaire | non | non |
| Administrer démarches, utilisateurs, guides | non | non | non | oui |
| Confirmer un rendez-vous | non | non | technicien associé | oui |

Les contrôles sont appliqués dans les routes côté serveur. Les rôles publics sont toujours `citizen`.
