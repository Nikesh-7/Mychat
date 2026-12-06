
import os
import uuid
import re
from slowapi import Limiter
from supabase import create_client
from pathlib import PurePath
from typing import Dict

from dotenv import load_dotenv
load_dotenv(override=True)

from fastapi import (
    FastAPI,
    Depends,
    HTTPException,
    WebSocket,
    WebSocketDisconnect,
    Request,
    UploadFile,
    File
)
from fastapi.security import (
    HTTPBearer,
    HTTPAuthorizationCredentials
)
from fastapi.middleware.cors import CORSMiddleware

from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from sqlalchemy import or_

from jose import jwt, JWTError

from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from supabase import create_client

from .database import get_db, Base, engine
from .models import User, FriendRequest, Message, Attachment

from .auth import (
    hash_password,
    verify_password,
    create_access_token,
    SECRET_KEY,
    ALGORITHM
)


# =====================================================
# APP CONFIGURATION
# =====================================================

app = FastAPI(title="MyChat API")

limiter = Limiter(key_func=get_remote_address)

app.state.limiter = limiter

app.add_exception_handler(
    RateLimitExceeded,
    _rate_limit_exceeded_handler
)

allowed_origins = [
    origin.strip()
    for origin in os.getenv(
        "FRONTEND_ORIGINS",
        "http://localhost:5500,http://127.0.0.1:5500"
    ).split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.on_event("startup")
def create_tables():
    Base.metadata.create_all(bind=engine)


# =====================================================
# REQUEST SCHEMAS
# =====================================================

class RegisterRequest(BaseModel):
    name: str
    email: EmailStr
    password: str


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class ProfileUpdate(BaseModel):
    name: str
    bio: str = ""


class MessageCreate(BaseModel):
    content: str


# =====================================================
# AUTHENTICATION
# =====================================================

def get_current_user(token: str, db: Session):

    try:
        payload = jwt.decode(
            token,
            SECRET_KEY,
            algorithms=[ALGORITHM]
        )

        user_id = int(payload.get("sub"))

    except (JWTError, TypeError, ValueError):
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired token"
        )

    user = db.query(User).filter(
        User.id == user_id
    ).first()

    if not user:
        raise HTTPException(
            status_code=401,
            detail="User not found"
        )

    return user


bearer_scheme = HTTPBearer()


def authenticated_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db)
):
    return get_current_user(
        credentials.credentials,
        db
    )


def are_friends(db: Session, user1: int, user2: int):

    return db.query(FriendRequest).filter(
        FriendRequest.status == "accepted",
        or_(
            (FriendRequest.sender_id == user1) &
            (FriendRequest.receiver_id == user2),

            (FriendRequest.sender_id == user2) &
            (FriendRequest.receiver_id == user1)
        )
    ).first() is not None


# =====================================================
# HOME
# =====================================================

@app.get("/")
def home():
    return {
        "message": "Welcome to MyChat API"
    }


# =====================================================
# REGISTER
# =====================================================

@app.post("/auth/register")
@limiter.limit("3/minute")
def register(
    request: Request,
    data: RegisterRequest,
    db: Session = Depends(get_db)
):

    if not data.name.strip():
        raise HTTPException(
            status_code=400,
            detail="Name cannot be empty"
        )

    if len(data.password) < 8:
        raise HTTPException(
            status_code=400,
            detail="Password must contain at least 8 characters"
        )

    user = User(
        name=data.name.strip(),
        email=str(data.email).lower(),
        password_hash=hash_password(data.password)
    )

    db.add(user)

    try:
        db.commit()
        db.refresh(user)

    except IntegrityError:
        db.rollback()

        raise HTTPException(
            status_code=400,
            detail="Email already registered"
        )

    return {
        "message": "Registration successful",
        "user_id": user.id
    }


# =====================================================
# LOGIN
# =====================================================

@app.post("/auth/login")
@limiter.limit("5/minute")
def login(
    request: Request,
    data: LoginRequest,
    db: Session = Depends(get_db)
):

    user = db.query(User).filter(
        User.email == str(data.email).lower()
    ).first()

    if not user or not verify_password(
        data.password,
        user.password_hash
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password"
        )

    return {
        "message": "Login successful",
        "access_token": create_access_token(user.id),
        "token_type": "bearer"
    }


# =====================================================
# PROFILE
# =====================================================

@app.get("/users/me")
def my_profile(
    user: User = Depends(authenticated_user)
):

    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "bio": user.bio,
        "created_at": user.created_at
    }


@app.put("/users/me")
def update_profile(
    data: ProfileUpdate,
    user: User = Depends(authenticated_user),
    db: Session = Depends(get_db)
):

    if not data.name.strip():
        raise HTTPException(
            status_code=400,
            detail="Name cannot be empty"
        )

    user.name = data.name.strip()
    user.bio = data.bio.strip()[:250]

    db.commit()
    db.refresh(user)

    return {
        "message": "Profile updated",
        "name": user.name,
        "bio": user.bio
    }


# =====================================================
# SEARCH USERS
# =====================================================

@app.get("/users/search")
def search_users(
    q: str,
    user: User = Depends(authenticated_user),
    db: Session = Depends(get_db)
):

    if len(q.strip()) < 2:
        raise HTTPException(
            status_code=400,
            detail="Enter at least 2 characters"
        )

    users = db.query(User).filter(
        User.id != user.id,
        or_(
            User.name.ilike(f"%{q.strip()}%"),
            User.email.ilike(f"%{q.strip()}%")
        )
    ).limit(20).all()

    return [
        {
            "id": u.id,
            "name": u.name,
            "email": u.email,
            "bio": u.bio
        }
        for u in users
    ]


# =====================================================
# FRIEND REQUESTS
# =====================================================

@app.post("/friends/request/{target_user_id}")
def send_friend_request(
    target_user_id: int,
    user: User = Depends(authenticated_user),
    db: Session = Depends(get_db)
):

    if target_user_id == user.id:
        raise HTTPException(
            status_code=400,
            detail="Cannot add yourself"
        )

    target = db.query(User).filter(
        User.id == target_user_id
    ).first()

    if not target:
        raise HTTPException(
            status_code=404,
            detail="User not found"
        )

    if are_friends(db, user.id, target_user_id):
        raise HTTPException(
            status_code=400,
            detail="Already friends"
        )

    existing = db.query(FriendRequest).filter(
        or_(
            (FriendRequest.sender_id == user.id) &
            (FriendRequest.receiver_id == target_user_id),

            (FriendRequest.sender_id == target_user_id) &
            (FriendRequest.receiver_id == user.id)
        )
    ).first()

    if existing:

        if (
            existing.status == "pending"
            and existing.receiver_id == user.id
        ):
            existing.status = "accepted"
            db.commit()

            return {
                "message": "Friend request accepted"
            }

        raise HTTPException(
            status_code=400,
            detail="Request already exists"
        )

    request = FriendRequest(
        sender_id=user.id,
        receiver_id=target_user_id
    )

    db.add(request)
    db.commit()

    return {
        "message": "Friend request sent"
    }


@app.get("/friends/requests")
def incoming_requests(
    user: User = Depends(authenticated_user),
    db: Session = Depends(get_db)
):

    requests = db.query(FriendRequest).filter(
        FriendRequest.receiver_id == user.id,
        FriendRequest.status == "pending"
    ).all()

    result = []

    for r in requests:

        sender = db.query(User).filter(
            User.id == r.sender_id
        ).first()

        if sender:
            result.append({
                "request_id": r.id,
                "user_id": r.sender_id,
                "name": sender.name
            })

    return result


@app.post("/friends/requests/{request_id}/accept")
def accept_request(
    request_id: int,
    user: User = Depends(authenticated_user),
    db: Session = Depends(get_db)
):

    request = db.query(FriendRequest).filter(
        FriendRequest.id == request_id,
        FriendRequest.receiver_id == user.id,
        FriendRequest.status == "pending"
    ).first()

    if not request:
        raise HTTPException(
            status_code=404,
            detail="Request not found"
        )

    request.status = "accepted"
    db.commit()

    return {
        "message": "Friend request accepted"
    }


@app.get("/friends")
def list_friends(
    user: User = Depends(authenticated_user),
    db: Session = Depends(get_db)
):

    requests = db.query(FriendRequest).filter(
        FriendRequest.status == "accepted",
        or_(
            FriendRequest.sender_id == user.id,
            FriendRequest.receiver_id == user.id
        )
    ).all()

    friend_ids = [
        r.receiver_id if r.sender_id == user.id else r.sender_id
        for r in requests
    ]

    friends = (
        db.query(User).filter(User.id.in_(friend_ids)).all()
        if friend_ids else []
    )

    return [
        {
            "id": f.id,
            "name": f.name,
            "email": f.email,
            "bio": f.bio
        }
        for f in friends
    ]


# =====================================================
# MESSAGE HISTORY
# =====================================================

@app.get("/messages/{friend_id}")
def get_messages(
    friend_id: int,
    user: User = Depends(authenticated_user),
    db: Session = Depends(get_db)
):

    if not are_friends(db, user.id, friend_id):
        raise HTTPException(
            status_code=403,
            detail="You are not friends"
        )

    messages = db.query(Message).filter(
        or_(
            (Message.sender_id == user.id) &
            (Message.receiver_id == friend_id),

            (Message.sender_id == friend_id) &
            (Message.receiver_id == user.id)
        )
    ).order_by(Message.created_at.asc()).all()

    return [
        {
            "id": m.id,
            "sender_id": m.sender_id,
            "receiver_id": m.receiver_id,
            "content": m.content,
            "created_at": m.created_at
        }
        for m in messages
    ]


# =====================================================
# WEBSOCKET + VOICE / VIDEO CALLS
# =====================================================

class ConnectionManager:

    def __init__(self):
        self.active: Dict[int, WebSocket] = {}

    async def connect(self, user_id: int, websocket: WebSocket):

        await websocket.accept()

        old_connection = self.active.get(user_id)
        self.active[user_id] = websocket

        if old_connection and old_connection is not websocket:
            try:
                await old_connection.close(code=4001)
            except Exception:
                pass

    def disconnect(self, user_id: int, websocket: WebSocket):

        if self.active.get(user_id) is websocket:
            self.active.pop(user_id, None)

    async def send_to_user(self, user_id: int, data: dict):

        connection = self.active.get(user_id)

        if not connection:
            return False

        try:
            await connection.send_json(data)
            return True

        except Exception:
            return False


manager = ConnectionManager()

active_calls: Dict[int, int] = {}


def end_active_call(user_id: int):

    peer_id = active_calls.pop(user_id, None)

    if peer_id is not None and active_calls.get(peer_id) == user_id:
        active_calls.pop(peer_id, None)

    return peer_id


@app.websocket("/ws")
async def websocket_chat(
    websocket: WebSocket,
    token: str
):    
    origin = websocket.headers.get("origin")

    if origin not in allowed_origins:
        await websocket.close(code=1008)
        return
    db = next(get_db())
    user = None

    try:

        user = get_current_user(token, db)

        await manager.connect(user.id, websocket)

        while True:

            data = await websocket.receive_json()

            if not isinstance(data, dict):

                await websocket.send_json({
                    "error": "Invalid message"
                })

                continue

            message_type = data.get("type")

            # ---------- CALL SIGNALING ----------

            call_types = {
                "call_offer",
                "call_answer",
                "ice_candidate",
                "call_reject",
                "call_end"
            }

            if message_type in call_types:

                try:
                    receiver_id = int(data.get("receiver_id", 0))

                except (TypeError, ValueError):

                    await websocket.send_json({
                        "type": "call_error",
                        "error": "Invalid receiver"
                    })

                    continue

                if receiver_id == user.id or not are_friends(
                    db, user.id, receiver_id
                ):

                    await websocket.send_json({
                        "type": "call_error",
                        "error": "Invalid friend"
                    })

                    continue

                if message_type == "call_offer":

                    if user.id in active_calls or receiver_id in active_calls:

                        await websocket.send_json({
                            "type": "call_busy",
                            "message": "User is busy"
                        })

                        continue

                    if receiver_id not in manager.active:

                        await websocket.send_json({
                            "type": "call_unavailable",
                            "message": "Friend is offline"
                        })

                        continue

                    active_calls[user.id] = receiver_id
                    active_calls[receiver_id] = user.id

                    signal = {
                        "type": "call_offer",
                        "from_user_id": user.id,
                        "from_name": user.name,
                        "sdp": data.get("sdp")
                    }

                    delivered = await manager.send_to_user(
                        receiver_id,
                        signal
                    )

                    if not delivered:

                        end_active_call(user.id)

                        await websocket.send_json({
                            "type": "call_unavailable",
                            "message": "Could not reach friend"
                        })

                        continue

                    await websocket.send_json({
                        "type": "call_ringing",
                        "receiver_id": receiver_id
                    })

                    continue

                if active_calls.get(user.id) != receiver_id:

                    await websocket.send_json({
                        "type": "call_error",
                        "error": "No active call"
                    })

                    continue

                signal = {
                    "type": message_type,
                    "from_user_id": user.id
                }

                if message_type == "call_answer":
                    signal["sdp"] = data.get("sdp")

                elif message_type == "ice_candidate":
                    signal["candidate"] = data.get("candidate")

                elif message_type in {"call_reject", "call_end"}:

                    signal["reason"] = data.get("reason", "")

                    end_active_call(user.id)

                await manager.send_to_user(receiver_id, signal)

                continue

            # ---------- NORMAL TEXT CHAT ----------

            try:
                receiver_id = int(data.get("receiver_id", 0))

            except (TypeError, ValueError):

                await websocket.send_json({
                    "error": "Invalid receiver"
                })

                continue

            content = str(data.get("content", "")).strip()

            if not content or len(content) > 5000:

                await websocket.send_json({
                    "error": "Message must be 1-5000 characters"
                })

                continue

            if not are_friends(db, user.id, receiver_id):

                await websocket.send_json({
                    "error": "You are not friends"
                })

                continue

            message = Message(
                sender_id=user.id,
                receiver_id=receiver_id,
                content=content
            )

            db.add(message)
            db.commit()
            db.refresh(message)

            payload = {
                "id": message.id,
                "sender_id": user.id,
                "receiver_id": receiver_id,
                "content": content,
                "created_at": str(message.created_at)
            }

            await websocket.send_json(payload)

            await manager.send_to_user(receiver_id, payload)

    except WebSocketDisconnect:
        pass

    except (JWTError, HTTPException, ValueError) as error:

        print("WebSocket authentication/message error:", error)

        try:
            await websocket.close(code=1008)
        except Exception:
            pass

    except Exception as error:
        print("WebSocket error:", error)

    finally:

        if user is not None:

            peer_id = end_active_call(user.id)

            if peer_id is not None:

                await manager.send_to_user(peer_id, {
                    "type": "call_end",
                    "from_user_id": user.id,
                    "reason": "User disconnected"
                })

            manager.disconnect(user.id, websocket)

        db.close()


# =====================================================
# SECURE FILE SHARING
# =====================================================

MAX_FILE_SIZE = 10 * 1024 * 1024

ALLOWED_FILES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
}


def get_supabase_storage():

    url = os.getenv("SUPABASE_URL")
    key = os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    bucket = os.getenv("SUPABASE_BUCKET")

    if not url or not key or not bucket:

        raise HTTPException(
            status_code=503,
            detail="File storage is not configured"
        )

    return create_client(url, key), bucket


def is_utf8(data: bytes):

    try:
        data.decode("utf-8")
        return True

    except UnicodeDecodeError:
        return False


def validate_file_content(data: bytes, extension: str):

    signatures = {
        ".jpg": lambda b: b.startswith(b"\xff\xd8\xff"),
        ".jpeg": lambda b: b.startswith(b"\xff\xd8\xff"),
        ".png": lambda b: b.startswith(b"\x89PNG\r\n\x1a\n"),

        ".webp": lambda b: (
            len(b) >= 12
            and b[:4] == b"RIFF"
            and b[8:12] == b"WEBP"
        ),

        ".pdf": lambda b: b.startswith(b"%PDF-"),
        ".doc": lambda b: b.startswith(b"\xd0\xcf\x11\xe0"),
        ".docx": lambda b: b.startswith(b"PK\x03\x04"),

        ".txt": lambda b: (
            b"\x00" not in b and is_utf8(b)
        )
    }

    check = signatures.get(extension)

    if not check or not check(data):

        raise HTTPException(
            status_code=400,
            detail="File content does not match its extension"
        )


@app.post("/messages/{friend_id}/attachments")
async def upload_attachment(
    friend_id: int,
    file: UploadFile = File(...),
    user: User = Depends(authenticated_user),
    db: Session = Depends(get_db)
):

    if not are_friends(db, user.id, friend_id):

        raise HTTPException(
            status_code=403,
            detail="You are not friends"
        )

    original_name = PurePath(
        file.filename or "file"
    ).name

    extension = PurePath(original_name).suffix.lower()

    expected_type = ALLOWED_FILES.get(extension)

    if not expected_type or file.content_type != expected_type:

        raise HTTPException(
            status_code=400,
            detail="File type is not allowed"
        )

    content = await file.read(MAX_FILE_SIZE + 1)

    if not content:

        raise HTTPException(
            status_code=400,
            detail="Empty file"
        )

    if len(content) > MAX_FILE_SIZE:

        raise HTTPException(
            status_code=413,
            detail="Maximum file size is 10 MB"
        )

    validate_file_content(content, extension)

    safe_name = re.sub(
        r"[^a-zA-Z0-9._-]",
        "_",
        original_name
    )[:150]

    storage_path = (
        f"user_{user.id}/{uuid.uuid4().hex}_{safe_name}"
    )

    storage, bucket = get_supabase_storage()

    uploaded = False

    try:

        storage.storage.from_(bucket).upload(
            storage_path,
            content,
            file_options={
                "content-type": expected_type,
                "upsert": "false"
            }
        )

        uploaded = True

        attachment = Attachment(
            sender_id=user.id,
            receiver_id=friend_id,
            filename=safe_name,
            storage_path=storage_path,
            content_type=expected_type,
            size_bytes=len(content)
        )

        db.add(attachment)
        db.commit()
        db.refresh(attachment)

    except Exception as error:

        db.rollback()

        if uploaded:
            try:
                storage.storage.from_(bucket).remove([storage_path])
            except Exception:
                pass

        print("Attachment upload error:", error)

        raise HTTPException(
            status_code=502,
            detail="File upload failed"
        )

    payload = {
        "type": "attachment",
        "id": attachment.id,
        "sender_id": user.id,
        "receiver_id": friend_id,
        "filename": attachment.filename,
        "content_type": attachment.content_type,
        "size_bytes": attachment.size_bytes,
        "created_at": str(attachment.created_at)
    }

    await manager.send_to_user(friend_id, payload)

    return payload


@app.get("/messages/{friend_id}/attachments")
def list_attachments(
    friend_id: int,
    user: User = Depends(authenticated_user),
    db: Session = Depends(get_db)
):

    if not are_friends(db, user.id, friend_id):

        raise HTTPException(
            status_code=403,
            detail="You are not friends"
        )

    attachments = db.query(Attachment).filter(
        or_(
            (Attachment.sender_id == user.id) &
            (Attachment.receiver_id == friend_id),

            (Attachment.sender_id == friend_id) &
            (Attachment.receiver_id == user.id)
        )
    ).order_by(Attachment.created_at.asc()).all()

    return [
        {
            "id": item.id,
            "sender_id": item.sender_id,
            "receiver_id": item.receiver_id,
            "filename": item.filename,
            "content_type": item.content_type,
            "size_bytes": item.size_bytes,
            "created_at": item.created_at
        }
        for item in attachments
    ]


@app.get("/attachments/{attachment_id}/download")
def download_attachment(
    attachment_id: int,
    user: User = Depends(authenticated_user),
    db: Session = Depends(get_db)
):

    attachment = db.query(Attachment).filter(
        Attachment.id == attachment_id
    ).first()

    if not attachment:

        raise HTTPException(
            status_code=404,
            detail="File not found"
        )

    if user.id not in (
        attachment.sender_id,
        attachment.receiver_id
    ):

        raise HTTPException(
            status_code=403,
            detail="Access denied"
        )

    if not are_friends(
        db,
        attachment.sender_id,
        attachment.receiver_id
    ):

        raise HTTPException(
            status_code=403,
            detail="Access denied"
        )

    storage, bucket = get_supabase_storage()

    try:

        result = storage.storage.from_(bucket).create_signed_url(
            attachment.storage_path,
            60
        )

        signed_url = (
            result.get("signedURL")
            or result.get("signedUrl")
        )

        if not signed_url:
            raise ValueError("Signed URL missing")

        return {
            "filename": attachment.filename,
            "content_type": attachment.content_type,
            "download_url": signed_url,
            "expires_in": 60
        }

    except Exception as error:

        print("File download error:", error)

        raise HTTPException(
            status_code=502,
            detail="Could not generate download link"
        )
