import getpass
from backend.database import SessionLocal
from backend.models import User
from backend.auth import hash_password

email = "friend@example.com"

password = getpass.getpass("Enter NEW password for User 2: ")
confirm = getpass.getpass("Confirm NEW password: ")

if len(password) < 8:
    print("ERROR: Password must contain at least 8 characters.")
    raise SystemExit(1)

if password != confirm:
    print("ERROR: Passwords do not match.")
    raise SystemExit(1)

db = SessionLocal()

try:
    user = db.query(User).filter(User.email == email).first()

    if not user:
        print("ERROR: User 2 account not found.")
        raise SystemExit(1)

    user.password_hash = hash_password(password)
    db.commit()

    print("SUCCESS: User 2 password reset completed.")

finally:
    db.close()
