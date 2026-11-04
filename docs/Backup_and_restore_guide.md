# PostgreSQL 18 Upgrade & Service Backup Guide

This guide details the procedure for upgrading PostgreSQL from **17-alpine** to **18.6** on Dokploy VPS environments (Staging and Production), solutions to common migration errors, and backup recommendations for other stack services (RustFS, RabbitMQ).

---

## 1. Quick Answer: Should You Backup RabbitMQ and RustFS?

| Service | Backup Required? | Why? |
| :--- | :--- | :--- |
| **RustFS** (`rustfs-data`) | **YES (Critical)** | Holds all actual uploaded files, watermarked assets, and vault payloads. PostgreSQL only stores metadata; without RustFS data, all file links will 404. |
| **RabbitMQ** (`rabbitmq-data`) | **NO (Transient)** | Only stores temporary, in-flight background worker tasks. It holds no persistent user data. CyberShield automatically re-creates queues on startup. |
| **Redis** (`redis-data`) | **NO (Cache)** | Only stores transient cache and session state. Re-populates automatically. |

### How to Back Up RustFS (Simple)
Back up the `rustfs-data` volume directly to `/etc/dokploy/volume-backups/`:

```bash
# Staging RustFS:
docker run --rm -v cybershield-app-staged-l2wbgb_rustfs-data:/data:ro -v /etc/dokploy/volume-backups:/backup alpine tar -czf /backup/rustfs_staged_$(date +%F).tar.gz -C /data .

# Production RustFS:
docker run --rm -v cybershield-app-czjbdu_rustfs-data:/data:ro -v /etc/dokploy/volume-backups:/backup alpine tar -czf /backup/rustfs_prod_$(date +%F).tar.gz -C /data .
```

---

## 2. Directory & Environment Reference

| Environment | Dokploy Compose Directory | Compose File | Volume Name | Database Name |
| :--- | :--- | :--- | :--- | :--- |
| **Staging** | `/etc/dokploy/compose/cybershield-app-staged-l2wbgb/code` | `docker-compose.staged.yml` | `cybershield-app-staged-l2wbgb_pg-data` | `cybershield-db` |
| **Production** | `/etc/dokploy/compose/cybershield-app-czjbdu/code` | `docker-compose.prod.yml` | `cybershield-app-czjbdu_pg-data` | `cybershield-db` |

**Backup Storage Location:**
- Staging: `/etc/dokploy/volume-backups/postgres/staged/`
- Production: `/etc/dokploy/volume-backups/postgres/prod/`

---

## 3. Step-by-Step PostgreSQL 18.6 Upgrade

### Step 1: Export Database Dump (While Old Container is Running)

Always compress the dump with `gzip` to save disk space on the VM:

```bash
# Create backup directory:
mkdir -p /etc/dokploy/volume-backups/postgres/staged
mkdir -p /etc/dokploy/volume-backups/postgres/prod

# Staging:
cd /etc/dokploy/compose/cybershield-app-staged-l2wbgb/code
docker compose -f docker-compose.staged.yml exec -T postgres sh -c 'pg_dumpall -U "$POSTGRES_USER"' | gzip > /etc/dokploy/volume-backups/postgres/staged/backup_pg17_$(date +%F).sql.gz

# Production:
cd /etc/dokploy/compose/cybershield-app-czjbdu/code
docker compose -f docker-compose.prod.yml exec -T postgres sh -c 'pg_dumpall -U "$POSTGRES_USER"' | gzip > /etc/dokploy/volume-backups/postgres/prod/backup_pg17_$(date +%F).sql.gz
```

### Step 2: Stop Old Containers and Release Volume

```bash
# Staging:
cd /etc/dokploy/compose/cybershield-app-staged-l2wbgb/code
docker compose -f docker-compose.staged.yml down

# If a container still locks the volume, force-remove it:
docker rm -f <CONTAINER_ID>
```

### Step 3: Remove the Old Volume

Delete only the target volume by exact name (never use wildcards):

```bash
# Staging:
docker volume rm cybershield-app-staged-l2wbgb_pg-data

# Production:
docker volume rm cybershield-app-czjbdu_pg-data
```

### Step 4: Start PostgreSQL 18.6 (Fresh Cluster)

Make sure Compose file uses `image: postgres:18.6`, `user: postgres`, and `- pg-data:/var/lib/postgresql`.

```bash
# Start ONLY postgres:
docker compose -f docker-compose.staged.yml up -d postgres
```

Wait 5-10 seconds for the clean cluster to initialize.

### Step 5: Prevent Table Collisions Before Restoring

Stop backend and worker so they don't run auto-migrations before your restore finishes, and clear any empty default tables:

```bash
# 1. Stop backend/worker:
docker compose -f docker-compose.staged.yml stop backend worker

# 2. Reset the public schema (Staging):
docker compose -f docker-compose.staged.yml exec -T postgres psql -U postgres-cybershield-user -d cybershield-db -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public; GRANT ALL ON SCHEMA public TO \"postgres-cybershield-user\";"

# (For Production, replace docker-compose.staged.yml with docker-compose.prod.yml)
```

### Step 6: Restore Your Data

Decompress and pipe the `.sql.gz` dump directly into `psql`:

```bash
# Staging:
zcat /etc/dokploy/volume-backups/postgres/staged/backup_pg17_*.sql.gz | docker compose -f docker-compose.staged.yml exec -T postgres psql -U postgres-cybershield-user -d cybershield-db

# Production:
zcat /etc/dokploy/volume-backups/postgres/prod/backup_pg17_*.sql.gz | docker compose -f docker-compose.prod.yml exec -T postgres psql -U postgres-cybershield-user -d cybershield-db
```
*(Note: If `zcat` is not available, use `gunzip -c` instead).*

### Step 7: Verify and Start Everything

```bash
# Check version:
docker compose -f docker-compose.staged.yml exec postgres psql -U postgres-cybershield-user -d cybershield-db -c "SELECT version();"

# Check table row counts:
docker compose -f docker-compose.staged.yml exec postgres psql -U postgres-cybershield-user -d cybershield-db -c "SELECT count(*) FROM users;"

# Start all services:
docker compose -f docker-compose.staged.yml up -d
```

---

## 4. Common Errors & Quick Fixes

- **`FATAL: role "postgres" does not exist`**  
  *Cause:* The container was initialized with the username from `.env`.  
  *Fix:* Use `"$POSTGRES_USER"` or `-U postgres-cybershield-user`.

- **`FATAL: database "postgres-cybershield-user" does not exist`**  
  *Cause:* `psql` defaults the database name to the username when `-d` is missing.  
  *Fix:* Always pass `-d cybershield-db`.

- **`volume is in use - [container_id]`**  
  *Cause:* A stopped or active container is still attached to the volume.  
  *Fix:* Run `docker rm -f <container_id>`, then retry `docker volume rm`.

- **`relation "folders" already exists` or foreign key violation during restore**  
  *Cause:* Backend started and ran migrations before the restore finished.  
  *Fix:* Run Step 5: `docker compose stop backend worker`, wipe empty schema with `DROP SCHEMA public CASCADE; CREATE SCHEMA public;`, then restore.

---

## 5. Simple Daily Backup (Cron)

To take daily backups automatically, add this directly to `crontab -e`:

```cron
# Staging database backup every night at 02:00 UTC:
0 2 * * * docker compose -f /etc/dokploy/compose/cybershield-app-staged-l2wbgb/code/docker-compose.staged.yml exec -T postgres sh -c 'pg_dumpall -U "$POSTGRES_USER"' | gzip > /etc/dokploy/volume-backups/postgres/staged/backup_$(date +\%F).sql.gz

# Production database backup every night at 02:30 UTC:
30 2 * * * docker compose -f /etc/dokploy/compose/cybershield-app-czjbdu/code/docker-compose.prod.yml exec -T postgres sh -c 'pg_dumpall -U "$POSTGRES_USER"' | gzip > /etc/dokploy/volume-backups/postgres/prod/backup_$(date +\%F).sql.gz

# Prune backups older than 7 days daily at 03:00 UTC:
0 3 * * * find /etc/dokploy/volume-backups/ -type f -name "*.gz" -mtime +7 -delete
```
