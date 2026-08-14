from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.user import User
from app.schemas.user import UserOut


class UserService:
    @staticmethod
    def get_by_id(db: Session, user_id: str) -> User | None:
        return db.get(User, user_id)

    @staticmethod
    def get_by_email(db: Session, email: str) -> User | None:
        return db.query(User).filter(User.email == email).first()

    @staticmethod
    def get_by_google_id(db: Session, google_id: str) -> User | None:
        return db.query(User).filter(User.google_id == google_id).first()

    @staticmethod
    def create(db: Session, *, email: str, password: str, name: str, role: str = "Engineer") -> User:
        user = User(email=email, hashed_password=hash_password(password), name=name, role=role)
        db.add(user)
        db.commit()
        db.refresh(user)
        return user

    @staticmethod
    def get_or_create_google_user(db: Session, *, google_id: str, email: str, name: str) -> User:
        """Links an existing password-created account (matched by email)
        the first time it signs in with Google, or creates a new
        Google-only account (hashed_password=None) if none exists.
        Callers MUST have already confirmed the Google ID token's
        email_verified claim before reaching this — an unverified email
        is not proof of ownership and must never drive account linking."""
        user = UserService.get_by_google_id(db, google_id)
        if user is not None:
            return user

        user = UserService.get_by_email(db, email)
        if user is not None:
            user.google_id = google_id
            db.add(user)
            db.commit()
            db.refresh(user)
            return user

        user = User(email=email, hashed_password=None, google_id=google_id, name=name)
        db.add(user)
        db.commit()
        db.refresh(user)
        return user

    @staticmethod
    def initials(name: str) -> str:
        parts = [p for p in name.strip().split() if p]
        if not parts:
            return "?"
        if len(parts) == 1:
            return parts[0][:2].upper()
        return (parts[0][0] + parts[-1][0]).upper()

    @staticmethod
    def to_schema(user: User) -> UserOut:
        return UserOut(
            id=user.id,
            name=user.name,
            initials=UserService.initials(user.name),
            email=user.email,
            role=user.role,
        )
