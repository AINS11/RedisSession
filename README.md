# FastAPI Shared Sessions with Redis

A minimal **FastAPI** application demonstrating **shared server-side session storage using Redis** and **PostgreSQL** user lookup. Multiple FastAPI instances (e.g., behind an Nginx load balancer) share the same Redis store so a user who logs in on one instance stays authenticated across all others.

## How It Works

1. `POST /login` validates the user's email against PostgreSQL (`employee` table).
2. A random token is generated with `secrets.token_urlsafe(24)` and stored in Redis under `session:<session_id>` as JSON with a TTL (`SESSION_TTL = 900` seconds / 15 minutes).
3. The server sets an `HttpOnly` cookie named `session_id`.
4. `GET /me` reads the cookie, loads the session from Redis, increments `visits`, and refreshes the TTL (sliding expiration).
5. `POST /logout` removes the key from Redis and clears the cookie.

Each response includes `handled_by` (`server` and `pid`) so you can verify which backend instance served the request.

## Configuration

Configured via environment variables (with defaults in [main.py](main.py)):

| Variable | Default | Description |
| --- | --- | --- |
| `DATABASE_URL` | `postgresql://postgres:postgres@127.0.0.1:5432/test_db` | PostgreSQL connection string |
| `REDIS_URL` | `redis://127.0.0.1:6379/0` | Redis connection URL |
| `SERVER_NAME` | `port-<port>` | Label returned in `handled_by.server` |

Session TTL is set by `SESSION_TTL` in [main.py](main.py) (`900` seconds / 15 minutes).

## Prerequisites

- Python 3.10+ (this repo's virtual environment uses Python 3.14)
- Running **Redis** instance on `127.0.0.1:6379` (or set `REDIS_URL`)
- Running **PostgreSQL** instance with an `employee` table:

```sql
CREATE TABLE employee (
    emp_id SERIAL PRIMARY KEY,
    first_name TEXT NOT NULL,
    last_name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL
);

INSERT INTO employee (first_name, last_name, email)
VALUES ('Alice', 'Smith', 'alice@example.com');
```

## Setup & Run

Activate the virtual environment:

```powershell
# Windows (PowerShell)
.\venv\Scripts\Activate.ps1
```

If setting up a fresh environment, install the packages used by [main.py](main.py):

```bash
pip install fastapi uvicorn pydantic redis psycopg[binary] psycopg_pool
```

Start one instance:

```bash
uvicorn main:app --host 127.0.0.1 --port 8000
```

To test **shared sessions across multiple instances** (for example, behind Nginx), run two terminals with different ports and `SERVER_NAME` values:

```powershell
# Terminal 1
$env:SERVER_NAME="app-1"; uvicorn main:app --host 127.0.0.1 --port 8001

# Terminal 2
$env:SERVER_NAME="app-2"; uvicorn main:app --host 127.0.0.1 --port 8002
```

## API Endpoints

### `POST /login`
Authenticates an employee by email, creates a session in Redis, and sets the `session_id` cookie (`HttpOnly`).

- **Request body:**
  ```json
  { "email": "alice@example.com" }
  ```
- **200 OK:**
  ```json
  {
    "message": "Logged in (stored in shared Redis)",
    "handled_by": { "server": "app-1", "pid": 12345 }
  }
  ```
- **401 Unauthorized:** `Invalid email`

### `GET /me`
Looks up the session using the `session_id` cookie, increments `visits`, and refreshes the TTL in Redis.

- **200 OK:**
  ```json
  {
    "handled_by": { "server": "app-2", "pid": 67890 },
    "session_data": {
      "emp_id": 1,
      "email": "alice@example.com",
      "name": "Alice Smith",
      "visits": 1
    }
  }
  ```
- **401 Unauthorized:** `Missing session_id cookie` or `Session expired or invalid`

### `POST /logout`
Deletes `session:<session_id>` from Redis (if present) and clears the `session_id` cookie.

- **200 OK:**
  ```json
  {
    "message": "Logged out (deleted from Redis)",
    "handled_by": { "server": "app-1", "pid": 12345 }
  }
  ```

## Quick Test with `curl`

```bash
# 1. Login on instance 1 and save the cookie
curl -i -c cookies.txt -X POST http://127.0.0.1:8001/login \
  -H "Content-Type: application/json" \
  -d '{"email": "alice@example.com"}'

# 2. Fetch session from instance 2 using the same cookie
curl -b cookies.txt http://127.0.0.1:8002/me

# 3. Call instance 1 again — visits increments to 2
curl -b cookies.txt http://127.0.0.1:8001/me

# 4. Logout
curl -b cookies.txt -X POST http://127.0.0.1:8001/logout
```

## Inspecting Sessions in Redis

```bash
redis-cli KEYS "session:*"
redis-cli GET "session:<session_id>"
redis-cli TTL "session:<session_id>"
```

Each session value is stored as JSON:

```json
{"emp_id": 1, "email": "alice@example.com", "name": "Alice Smith", "visits": 2}
```
