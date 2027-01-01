import sys
from getpass import getpass
from pathlib import Path

from pwdlib import PasswordHash
from sqlalchemy import func, select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import SessionLocal
from app.models import Role, User


def main() -> None:
    full_name = input("Nom complet : ").strip()
    phone = input("Téléphone : ").strip()
    email = input("E-mail (facultatif) : ").strip() or None
    password = getpass("Mot de passe : ")
    confirmation = getpass("Confirmer le mot de passe : ")
    if password != confirmation or len(password) < 12:
        raise SystemExit(
            "Les mots de passe doivent correspondre et contenir au moins 12 caractères."
        )

    with SessionLocal.begin() as db:
        count = db.scalar(
            select(func.count())
            .select_from(User)
            .where(User.role == Role.admin, User.is_active.is_(True))
        )
        if count:
            raise SystemExit("Un administrateur actif existe déjà; création initiale refusée.")
        if db.scalar(select(User.id).where(User.phone == phone)):
            raise SystemExit("Ce téléphone est déjà utilisé.")
        user = User(
            full_name=full_name,
            phone=phone,
            email=email,
            password_hash=PasswordHash.recommended().hash(password),
            role=Role.admin,
        )
        db.add(user)
    print("Compte administrateur initial créé.")


if __name__ == "__main__":
    main()
