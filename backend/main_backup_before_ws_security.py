import os
from fastapi import (
    FastAPI, Depends, HTTPException, WebSocket,
    WebSocketDisconnect
)
from fastapi import (
    FastAPI, Depends, HTTPException, WebSocket,
    WebSocketDisconnect, Request
)
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from sqlalchemy import or_
from jose import jwt, JWTError
from typing import Dict

from .database import get_db, Base, engine
from .models import User, FriendRequest, Message
from .auth import (
    hash_password,
    verify_password,
    create_access_token,
    SECRET_KEY,
    ALGORITHM
)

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


# ---------- Request schemas ----------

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


# ---------- Authentication ----------

def get_current_user(
    token: str,
    db: Session
):
    try:
        payload = jwt.decode(
            token, SECRET_KEY, algorithms=[ALGORITHM]
        )
        user_id = int(payload.get("sub"))
    except (JWTError, TypeError, ValueError):
        raise HTTPException(
            status_code=401, detail="Invalid or expired token"
        )

    user = db.query(User).filter(User.id == user_id).first()

    if not user:
        raise HTTPException(status_code=401, detail="User not found")

    return user


def current_user(
    db: Session = Depends(get_db),
    token: str = None
):
    if not token:
        raise HTTPException(status_code=401, detail="Token required")
    return get_current_user(token, db)


# Use Bearer token from Authorization header
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

bearer_scheme = HTTPBearer()


def authenticated_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db)
):
    return get_current_user(credentials.credentials, db)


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


# ---------- Home ----------

@app.get("/")
def home():
    return {"message": "Welcome to MyChat API"}


# ---------- Register ----------

@app.post("/auth/register")
@limiter.limit("3/minute")
def register(
    request: Request,
    data: RegisterRequest,
    db: Session = Depends(get_db)
):
    if not data.name.strip():
        raise HTTPException(status_code=400, detail="Name cannot be empty")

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


# ---------- Login ----------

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
        data.password, user.password_hash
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


# ---------- Profile ----------

@app.get("/users/me")
def my_profile(user: User = Depends(authenticated_user)):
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
        raise HTTPException(status_code=400, detail="Name cannot be empty")

    user.name = data.name.strip()
    user.bio = data.bio.strip()[:250]
    db.commit()
    db.refresh(user)

    return {"message": "Profile updated", "name": user.name, "bio": user.bio}


# ---------- Search users ----------

@app.get("/users/search")
def search_users(
    q: str,
    user: User = Depends(authenticated_user),
    db: Session = Depends(get_db)
):
    if len(q.strip()) < 2:
        raise HTTPException(status_code=400, detail="Enter at least 2 characters")

    users = db.query(User).filter(
        User.id != user.id,
        or_(
            User.name.ilike(f"%{q.strip()}%"),
            User.email.ilike(f"%{q.strip()}%")
        )
    ).limit(20).all()

    return [
        {"id": u.id, "name": u.name, "email": u.email, "bio": u.bio}
        for u in users
    ]


# ---------- Friends ----------

@app.post("/friends/request/{target_user_id}")
def send_friend_request(
    target_user_id: int,
    user: User = Depends(authenticated_user),
    db: Session = Depends(get_db)
):
    if target_user_id == user.id:
        raise HTTPException(status_code=400, detail="Cannot add yourself")

    target = db.query(User).filter(User.id == target_user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="User not found")

    if are_friends(db, user.id, target_user_id):
        raise HTTPException(status_code=400, detail="Already friends")

    existing = db.query(FriendRequest).filter(
        or_(
            (FriendRequest.sender_id == user.id) &
            (FriendRequest.receiver_id == target_user_id),
            (FriendRequest.sender_id == target_user_id) &
            (FriendRequest.receiver_id == user.id)
        )
    ).first()

    if existing:
        if existing.status == "pending" and existing.receiver_id == user.id:
            existing.status = "accepted"
            db.commit()
            return {"message": "Friend request accepted"}
        raise HTTPException(status_code=400, detail="Request already exists")

    request = FriendRequest(
        sender_id=user.id,
        receiver_id=target_user_id
    )
    db.add(request)
    db.commit()

    return {"message": "Friend request sent"}


@app.get("/friends/requests")
def incoming_requests(
    user: User = Depends(authenticated_user),
    db: Session = Depends(get_db)
):
    requests = db.query(FriendRequest).filter(
        FriendRequest.receiver_id == user.id,
        FriendRequest.status == "pending"
    ).all()

    return [
        {
            "request_id": r.id,
            "user_id": r.sender_id,
            "name": db.query(User).filter(User.id == r.sender_id).first().name
        }
        for r in requests
    ]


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
        raise HTTPException(status_code=404, detail="Request not found")

    request.status = "accepted"
    db.commit()

    return {"message": "Friend request accepted"}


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

    friends = db.query(User).filter(User.id.in_(friend_ids)).all() if friend_ids else []

    return [
        {"id": f.id, "name": f.name, "email": f.email, "bio": f.bio}
        for f in friends
    ]


# ---------- Message history and sending ----------

@app.get("/messages/{friend_id}")
def get_messages(
    friend_id: int,
    user: User = Depends(authenticated_user),
    db: Session = Depends(get_db)
):
    if not are_friends(db, user.id, friend_id):
        raise HTTPException(status_code=403, detail="You are not friends")

    messages = db.query(Message).filter(
        or_(
            (Message.sender_id == user.id) & (Message.receiver_id == friend_id),
            (Message.sender_id == friend_id) & (Message.receiver_id == user.id)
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



# ---------- Real-time WebSocket + Voice/Video Calls ----------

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
        # Do not remove a newer connection accidentally.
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

# Maps each caller to their call partner.
active_calls: Dict[int, int] = {}


def end_active_call(user_id: int):
    peer_id = active_calls.pop(user_id, None)

    if peer_id is not None and active_calls.get(peer_id) == user_id:
        active_calls.pop(peer_id, None)

    return peer_id


@app.websocket("/ws")
async def websocket_chat(websocket: WebSocket, token: str):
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
                        receiver_id, signal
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

                # Other call signals require an active call.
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

# ---------- Real-time WebSocket + Voice Call Signaling ----------

class ConnectionManager:
    def __init__(self):
        self.active: Dict[int, WebSocket] = {}

    async def connect(self, user_id: int, websocket: WebSocket):
        await websocket.accept()
        self.active[user_id] = websocket

    def disconnect(self, user_id: int):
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

# Both users are mapped to each other while a call is active.
active_calls: Dict[int, int] = {}


@app.websocket("/ws")
async def websocket_chat(websocket: WebSocket, token: str):
    db = next(get_db())

    try:
        user = get_current_user(token, db)
        await manager.connect(user.id, websocket)

        while True:
            data = await websocket.receive_json()

            if not isinstance(data, dict):
                await websocket.send_json({"error": "Invalid message"})
                continue

            message_type = data.get("type")

            # ---------- VOICE CALL SIGNALING ----------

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
                    await websocket.send_json(
                        {"type": "call_error", "error": "Invalid receiver"}
                    )
                    continue

                if not are_friends(db, user.id, receiver_id):
                    await websocket.send_json({
                        "type": "call_error",
                        "error": "You are not friends"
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
                        receiver_id, signal
                    )

                    if not delivered:
                        active_calls.pop(user.id, None)
                        active_calls.pop(receiver_id, None)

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

                # All other call signals require an existing call.
                if active_calls.get(user.id) != receiver_id:
                    await websocket.send_json({
                        "type": "call_error",
                        "error": "No active call with this user"
                    })
                    continue

                signal = {
                    "type": message_type,
                    "from_user_id": user.id
                }

                if message_type in {"call_answer", "ice_candidate"}:
                    signal["sdp" if message_type == "call_answer"
                           else "candidate"] = data.get(
                               "sdp" if message_type == "call_answer"
                               else "candidate"
                           )

                if message_type in {"call_reject", "call_end"}:
                    signal["reason"] = data.get("reason", "")

                    active_calls.pop(user.id, None)
                    active_calls.pop(receiver_id, None)

                await manager.send_to_user(receiver_id, signal)
                continue

            # ---------- NORMAL TEXT CHAT ----------

            try:
                receiver_id = int(data.get("receiver_id", 0))
            except (TypeError, ValueError):
                await websocket.send_json({"error": "Invalid receiver"})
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

    except (JWTError, HTTPException, ValueError):
        await websocket.close(code=1008)

    finally:
        if "user" in locals():
            # Notify the other person if this user disconnects during a call.
            peer_id = active_calls.pop(user.id, None)

            if peer_id is not None:
                if active_calls.get(peer_id) == user.id:
                    active_calls.pop(peer_id, None)

                await manager.send_to_user(peer_id, {
                    "type": "call_end",
                    "from_user_id": user.id,
                    "reason": "User disconnected"
                })

            manager.disconnect(user.id)

        db.close()