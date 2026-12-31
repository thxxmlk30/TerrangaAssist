# Authentification

L’inscription publique crée toujours un citoyen. Les mots de passe sont hashés avec Argon2 via `pwdlib`. L’API émet un JWT d’accès à courte durée et un jeton opaque de renouvellement stocké uniquement sous forme d’empreinte SHA-256.

Le jeton de renouvellement est transporté dans un cookie HttpOnly, SameSite=Lax; en production `COOKIE_SECURE=true` impose HTTPS. Chaque renouvellement révoque l’ancien jeton et le remplace. La déconnexion révoque la session associée.

Cinq échecs de connexion pour un même identifiant ouvrent un verrouillage de quinze minutes. Le compteur est conservé en base sous un hash de l’identifiant.

Pour créer le tout premier administrateur après configuration de `DATABASE_URL` : `python scripts/create_admin.py` depuis `backend/`. Le mot de passe est demandé sans affichage et n’est jamais journalisé.
