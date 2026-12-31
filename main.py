from contextlib import asynccontextmanager
import json
import os
import secrets
import redis

from fastapi import Cookie, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql://postgres:postgres@127.0.0.1:5432/test_db"
)

REDIS_URL = os.getenv(
    "REDIS_URL", "redis://127.0.0.1:6379/0"
)

SESSION_TTL = 900

pg_pool: ConnectionPool | None = None
rds: redis.Redis | None = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    global pg_pool, rds
    pg_pool = ConnectionPool(conninfo=DATABASE_URL, min_size=1, max_size=5, open=True)
    rds = redis.Redis.from_url(REDIS_URL, decode_responses=True)
    rds.ping()
    yield
    rds.close()
    pg_pool.close()


app = FastAPI(lifespan=lifespan)

class LoginRequest(BaseModel):
    email: str


def _who_am_i(request: Request) -> dict:
    port = request.scope.get("server", ("?", "?"))[1]
    return {
        "server": os.getenv("SERVER_NAME", f"port-{port}"),
        "pid": os.getpid(),
    }


def _key(session_id: str) -> str:
    return f"session:{session_id}"


@app.post("/login")
def login(payload: LoginRequest, response: Response, request: Request):
    assert pg_pool is not None and rds is not None
    with pg_pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            emp = cur.execute(
                "SELECT emp_id, first_name, last_name, email FROM employee WHERE email = %s;",
                (payload.email,),
            ).fetchone()

    if not emp:
        raise HTTPException(status_code=401, detail="Invalid email")

    # Save session in SHARED Redis (with automatic 30-min expiry)
    session_id = secrets.token_urlsafe(24)
    session_data = {
        "emp_id": emp["emp_id"],
        "email": emp["email"],
        "name": f"{emp['first_name']} {emp['last_name']}",
        "visits": 0,
    }
    rds.setex(_key(session_id), SESSION_TTL, json.dumps(session_data))

    response.set_cookie(key="session_id", value=session_id, httponly=True)
    return {
        "message": "Logged in (stored in shared Redis)",
        "handled_by": _who_am_i(request),
    }


@app.get("/me")
def me(request: Request, session_id: str | None = Cookie(default=None)):
    assert rds is not None
    if not session_id:
        raise HTTPException(status_code=401, detail="Missing session_id cookie")

    raw = rds.get(_key(session_id))
    if not raw:
        raise HTTPException(status_code=401, detail="Session expired or invalid")

    # Update shared counter in Redis & refresh TTL
    data = json.loads(raw)
    data["visits"] += 1
    rds.setex(_key(session_id), SESSION_TTL, json.dumps(data))

    return {
        "handled_by": _who_am_i(request),
        "session_data": data,
    }


@app.post("/logout")
def logout(
    response: Response,
    request: Request,
    session_id: str | None = Cookie(default=None),
):
    assert rds is not None
    if session_id:
        rds.delete(_key(session_id))
    response.delete_cookie("session_id")
    return {"message": "Logged out (deleted from Redis)", "handled_by": _who_am_i(request)}