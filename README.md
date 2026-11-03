# CyberShield

CyberShield is a secure photo vault and transfer platform. It protects high-resolution images with client-side encryption, delivers watermarked proof copies to recipients, and logs provenance using C2PA credentials so leaked images can be traced back to their source.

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
docker compose -f docker-compose.local.yml up --build -d
```

### 3. Open Services in Your Browser

- **Web Application**: [http://localhost:8080](http://localhost:8080)
- **RustFS Storage Console**: [http://localhost:9001](http://localhost:9001)
- **RabbitMQ Management**: [http://localhost:15672](http://localhost:15672) (User/pass from `.env`)
- **Jaeger Tracing**: [http://localhost:16686](http://localhost:16686)

---

## Creating an Administrator Account

Because CyberShield uses client-side encryption with split-secret Argon2id key wrapping and TOTP MFA, an administrator must first register an account via the web application (`/register`) so their cryptographic key pair is generated and wrapped properly.

Once registered, promote the account to Administrator using SQL:

```sql
UPDATE users SET is_admin = TRUE WHERE email = 'admin@example.com';
```

Or execute it directly via Docker:
```bash
docker compose -f docker-compose.local.yml exec postgres psql -U cst -d cst -c "UPDATE users SET is_admin = TRUE WHERE email = 'admin@example.com';"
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
docker compose -f docker-compose.local.yml up postgres redis rabbitmq rustfs -d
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

