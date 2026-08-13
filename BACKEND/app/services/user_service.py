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
    def create(db: Session, *, email: str, password: str, name: str, role: str = "Engineer") -> User:
        user = User(email=email, hashed_password=hash_password(password), name=name, role=role)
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
