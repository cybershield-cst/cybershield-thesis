# CyberShield

CyberShield is a secure photo vault and transfer platform. Encryption happens on the server, not in the browser. It encrypts high-resolution images at rest with split-secret envelope encryption (each file has its own key; unlocking it needs a server secret plus the owner's password or recovery key, or the recipient's link; while the owner is signed in, the server keeps their unlocked key for the session in Redis, encrypted with a server-held key, so it is not zero-knowledge), delivers watermarked proof copies to recipients, and logs provenance using C2PA credentials so leaked images can be traced back to their source.

---

## Quick Start (Docker)

The fastest way to get the entire stack running is using Docker Compose.

### 1. Configure Environment Files

1. **Root environment** (database, message broker, and object storage credentials):
   ```bash
   cp .env.example .env
   ```

2. **Backend environment** (cryptographic secrets and settings):
   ```bash
   cp backend/.env.example backend/.env
   ```

3. **Generate cryptographic secrets**:
   Run the following Python snippet to generate 32-byte hex tokens for `SERVER_SECRET_A`, `KEYSTORE_KEK`, and `JWT_SECRET`:
   ```bash
   python -c "import secrets; print('Secret:', secrets.token_hex(32))"
   ```
   Paste the generated values into `backend/.env`.

4. **Generate C2PA signing keys**:
   Generate local development keys used for image provenance signing:
   ```bash
   python scripts/generate_c2pa.py
   ```
   This generates `.c2pa/signer.key` and `.c2pa/chain.pem` inside `backend/`.

### 2. Start the Stack

Start all services (Database, Redis, RabbitMQ, RustFS object storage, Jaeger, Backend API, Worker, and Web frontend):

```bash
docker compose -f docker-compose.dev.yml up --build -d
```

### 3. Open Services in Your Browser

- **Web Application**: [http://localhost:8080](http://localhost:8080)
- **RustFS Storage Console**: [http://localhost:9001](http://localhost:9001)
- **RabbitMQ Management**: [http://localhost:15672](http://localhost:15672) (User/pass from `.env`)
- **Jaeger Tracing**: [http://localhost:16686](http://localhost:16686)

---

## Creating an Administrator Account

Because each account's private key is generated on the server at sign-up and wrapped with split-secret keys (a server secret plus Argon2id of the password), and sign-in requires TOTP MFA, an administrator must first register an account via the web application (`/register`) so their cryptographic key pair is generated and wrapped properly.

Once registered, promote the account with `scripts/promote_admin.py`. It checks the account exists, matches the email the way sign-up stores it (lower case), and does nothing if the account is already an administrator.

Run it inside the backend container (from the repo root; `DATABASE_URL` is already set there):
```bash
docker compose -f docker-compose.dev.yml exec -T backend python - admin@example.com < scripts/promote_admin.py
```

Or from your host (needs `sqlalchemy` and `psycopg` installed). It reads `DATABASE_URL` from the environment or `.env`, or takes it as a second argument:
```bash
python scripts/promote_admin.py admin@example.com
python scripts/promote_admin.py admin@example.com "postgresql+psycopg://user:password@host:5432/dbname"
```

The equivalent SQL, if you prefer to run it yourself:
```sql
UPDATE users SET is_admin = TRUE WHERE email = 'admin@example.com';
```

To verify the administrator status:
```sql
SELECT user_id, email, is_admin, deactivated_at FROM users WHERE email = 'admin@example.com';
```

---

## Local Development (Without Docker for App Code)

If you are developing backend or frontend code directly on your host machine:

### 1. Start Supporting Services

Run only the backing infrastructure in Docker:

```bash
docker compose -f docker-compose.dev.yml up postgres redis rabbitmq rustfs -d
```

Database migrations run automatically on the first start of the Postgres container. You can also manually apply them anytime:
```bash
python scripts/apply_migrations.py
```

### 2. Start the Backend API & Worker

In a terminal:
```bash
cd backend
python -m venv .venv

# On Windows:
.venv\Scripts\activate
# On Linux / macOS:
# source .venv/bin/activate

pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000
```

In a separate terminal, run the background worker (responsible for image watermarking, resizing, and C2PA signing):
```bash
cd backend
# Activate virtual environment
python -m app.worker
```

### 3. Start the Frontend

In a separate terminal:
```bash
cd frontend
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000) to view the development frontend.

---

## Running Tests

### Backend Tests & Quality
From the `backend/` directory:

- **Unit tests**:
  ```bash
  python -m pytest tests/unit -v
  ```
- **Integration tests** (requires Docker running):
  ```bash
  python -m pytest tests/integration -v
  ```
- **Code style & linting**:
  ```bash
  ruff check .
  ```

### Frontend Tests & Type Checking
From the `frontend/` directory:

- **Type check**:
  ```bash
  npx tsc --noEmit
  ```
- **Unit and component tests**:
  ```bash
  npm test -- --run
  ```

---

## Remote Management & SSH Tunneling (Staged / Production)

In staging (`docker-compose.staged.yml`) and production (`docker-compose.prod.yml`), administrative management interfaces are bound exclusively to `127.0.0.1` on the server host to prevent public exposure:

- **RabbitMQ Management Dashboard**: `127.0.0.1:15672`
- **RustFS Storage Console**: `127.0.0.1:9001`

To access these dashboards securely from your local PC, use SSH local port forwarding:

### 1. Tunnel Both Dashboards (Recommended)

Run the following command in your local terminal (PowerShell, Command Prompt, or Terminal):

```bash
ssh -L 15672:127.0.0.1:15672 -L 9001:127.0.0.1:9001 user@your-server-ip
```

Then open your local web browser:
- **RabbitMQ Management UI**: [http://localhost:15672](http://localhost:15672) (credentials from `RABBITMQ_USER` / `RABBITMQ_PASSWORD` in `.env`)
- **RustFS Storage Console**: [http://localhost:9001](http://localhost:9001) (credentials from `RUSTFS_ACCESS_KEY` / `RUSTFS_SECRET_KEY` in `.env`)

### 2. Tunnel Individual Services

- **RabbitMQ only**:
  ```bash
  ssh -L 15672:127.0.0.1:15672 user@your-server-ip
  ```
- **RustFS Console only**:
  ```bash
  ssh -L 9001:127.0.0.1:9001 user@your-server-ip
  ```

> [!TIP]
> Add the `-N` flag (for example `ssh -N -L 15672:127.0.0.1:15672 user@your-server-ip`) if you only need the tunnel open without executing an interactive shell session. Press `Ctrl + C` in the terminal when you are done to close the tunnel.

---

## Queue Depth Management & Tuning (RabbitMQ)

CyberShield queues image processing, proof delivery, and forensic tracing tasks via RabbitMQ with backpressure protection (`x-max-length` and `x-overflow: reject-publish` configured in [`backend/app/queue.py`](backend/app/queue.py)):

- `cst.ingest`: Capacity 10,000 tasks
- `cst.prepare`: Capacity 5,000 tasks
- `cst.delivery`: Capacity 200 tasks
- `cst.forensics`: Capacity 200 tasks (expanded from 50 to accommodate high concurrency load spikes)

### Worker Concurrency (`WORKER_CONCURRENCY`)

`WORKER_CONCURRENCY` is the most jobs one worker runs at once. The worker splits it into two thread pools ([`backend/app/worker.py`](backend/app/worker.py), `pool_sizes`): one thread is kept for interactive jobs (`cst.delivery`, `cst.forensics`, where someone is waiting on a download or a trace), and the rest run bulk jobs (`cst.ingest`, `cst.prepare`). A large upload batch therefore never queues in front of a download or a trace, and peak memory stays bounded by `WORKER_CONCURRENCY`.

- Production runs on a 2 vCPU / 4 GB VM shared with every other service, with `WORKER_CONCURRENCY=3` (2 uploads + 1 download/trace) and the worker capped at 2560 MB in `docker-compose.prod.yml`. Measured with the worker on 2 CPUs: about 35 uploads per minute, a trace during an upload burst in about 4 s, and a first proof download in about 0.05 s (proofs are prepared when the share is created).
- Each job can need 1-3 GB for very large images, so raise `WORKER_CONCURRENCY` only with memory to match. To use more CPUs, add worker replicas (`docker compose up --scale worker=N`).

### Important: RabbitMQ Queue Argument Immutability

In RabbitMQ, queue declaration arguments (`x-max-length`, `x-overflow`, `x-queue-type`) are **immutable**. If [`backend/app/queue.py`](backend/app/queue.py) modifies a queue length (such as increasing `cst.forensics` from 50 to 200), RabbitMQ will reject redeclaration with a `406 PRECONDITION_FAILED` error until the existing queue is updated.

### How to Update Queue Depth

You have two supported ways to update queue limits:

#### Option 1: RabbitMQ Policies (Recommended — Dynamic, Zero Downtime)
RabbitMQ Policies dynamically override queue arguments without deleting the queue or disconnecting consumers:

```bash
docker compose exec rabbitmq rabbitmqctl set_policy forensics-depth "^cst\.forensics$" '{"max-length":200}' --apply-to queues
```

To verify the policy is active:
```bash
docker compose exec rabbitmq rabbitmqctl list_policies
```

#### Option 2: Delete and Recreate Queue (CLI or Web UI)
If the queue is idle or messages can be cleared, delete the queue so the application can redeclare it with the new arguments:

1. **Via `rabbitmqctl` CLI**:
   ```bash
   docker compose exec rabbitmq rabbitmqctl delete_queue cst.forensics
   ```
2. **Via RabbitMQ Management UI**:
   - Access the dashboard (`http://localhost:15672` via SSH tunnel).
   - Go to the **Queues** tab and click `cst.forensics`.
   - Scroll down to the **Delete** panel and click **Delete Queue**.

Once deleted, the backend API or background worker will automatically recreate the queue with the new `x-max-length` on the next restart or task publish.


