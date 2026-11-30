> ⚠️ **ARCHIVED 2026-04-19 — documents the ORIGINAL MySQL design that was abandoned.**
> See `../ARCHITECTURE.md` + `../../README.md` for the current (PostgreSQL + n8n 95-node) system.

---

# MASTER PROMPT — MAIHOME PROJECT

**Use this prompt to give Claude AI full context on the project.**

---

## 1. Environment Overview

| Item | Value |
|------|-------|
| OS | Ubuntu Linux VM |
| Persistent Disk | `/data/maihomestorage` (250GB) |
| Project Root | `/data/maihomestorage/maihome` |
| Docker | Installed and working |

**Rule:** All data MUST live on `/data/maihomestorage`, never on root `/`.

---

## 2. Folder Structure

```
/data/maihomestorage/maihome/
├── compose/                 # docker-compose.yml + .env
├── volumes/
│   ├── mysql/               # MySQL database files (persistent)
│   └── n8n/                 # n8n workflows & credentials (persistent)
├── backups/
│   └── mysql/               # SQL dump backups
└── logs/
    └── guardrail/           # Guardrail event logs (file-based)
```

This structure is final. Do not change it.

---

## 3. Docker Services

**Location:** `/data/maihomestorage/maihome/compose/docker-compose.yml`

| Service | Container Name | Port | Purpose |
|---------|---------------|------|---------|
| MySQL 8.0 | maihome-mysql | 3306 | Database backend |
| n8n | maihome-n8n | 5678 | Workflow automation |
| Adminer | maihome-adminer | 8080 | Database web UI |

**Start/Stop:**
```bash
cd /data/maihomestorage/maihome/compose
docker compose up -d      # Start all
docker compose down       # Stop all
docker ps                 # Check status
```

---

## 4. Credentials (Development Only)

**File:** `/data/maihomestorage/maihome/compose/.env`

```env
TZ=Europe/Amsterdam

MYSQL_ROOT_PASSWORD=<redacted>
MYSQL_DATABASE=maihome
MYSQL_USER=maihome
MYSQL_PASSWORD=<redacted>

N8N_ENCRYPTION_KEY=<redacted>
```

| What | Value |
|------|-------|
| MySQL Database | `maihome` |
| MySQL User | `maihome` |
| MySQL Password | `<redacted>` |
| MySQL Root Password | `<redacted>` |
| n8n Encryption Key | `<redacted>` |

**These are temporary for development. Change before production.**

---

## 5. Database Schema

**Purpose:** Simple user profile storage + logs. Think "dictionary per user."

### Tables Overview

| Table | Purpose |
|-------|---------|
| `users` | Telegram users (identity, language, consent) |
| `questions` | 31 profile questions (static) |
| `answers` | User answers to the 31 questions |
| `chat_backup` | Message history per user |
| `guardrail_events` | Safety/policy event logs |

### SQL Schema

```sql
USE maihome;

-- Users: one row per telegram user
CREATE TABLE users (
  id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  telegram_id VARCHAR(64) NOT NULL UNIQUE,
  name VARCHAR(255) NULL,
  language VARCHAR(16) NULL,                    -- 'fa','en','nl'
  consent TINYINT(1) NOT NULL DEFAULT 0,        -- 0=no, 1=yes
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- Questions: 31 profile questions (fixed list)
CREATE TABLE questions (
  id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  q_num TINYINT UNSIGNED NOT NULL UNIQUE,       -- 1..31
  text TEXT NOT NULL
) ENGINE=InnoDB;

-- Answers: user's response to each question
CREATE TABLE answers (
  user_id BIGINT UNSIGNED NOT NULL,
  question_id INT UNSIGNED NOT NULL,
  answer LONGTEXT NULL,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (user_id, question_id),
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  FOREIGN KEY (question_id) REFERENCES questions(id) ON DELETE RESTRICT
) ENGINE=InnoDB;

-- Chat Backup: append-only message log
CREATE TABLE chat_backup (
  id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  user_id BIGINT UNSIGNED NOT NULL,
  direction ENUM('user','assistant','system') NOT NULL,
  text LONGTEXT NULL,
  meta JSON NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  INDEX (user_id, created_at),
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB;

-- Guardrail Events: safety/policy logs
CREATE TABLE guardrail_events (
  id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  user_id BIGINT UNSIGNED NULL,
  event_type VARCHAR(64) NOT NULL,
  severity ENUM('low','medium','high') DEFAULT 'low',
  details JSON NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  INDEX (user_id, created_at),
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL
) ENGINE=InnoDB;
```

---

## 6. The 31 Questions (User Profile)

These are profile-building questions assigned to each user. Simple key-value storage.

**How it works:**
- `questions` table holds the 31 questions (static, insert once)
- `answers` table links `user_id` + `question_id` → `answer`
- Each user can have 0-31 answers (nullable, filled over time)

**Example queries:**
```sql
-- Get all answers for a user
SELECT q.q_num, q.text, a.answer
FROM answers a
JOIN questions q ON a.question_id = q.id
WHERE a.user_id = 1
ORDER BY q.q_num;

-- Upsert an answer
INSERT INTO answers (user_id, question_id, answer)
VALUES (1, 5, 'User response here')
ON DUPLICATE KEY UPDATE answer = VALUES(answer);
```

---

## 7. Backup Command

```bash
docker exec maihome-mysql mysqldump -u root -p"$MYSQL_ROOT_PASSWORD" maihome \
  > /data/maihomestorage/maihome/backups/mysql/maihome_$(date +%F).sql
```

---

## 8. Guardrail Logs (File-Based)

**Location:** `/data/maihomestorage/maihome/logs/guardrail/`

Optional file-based logging alongside database:
- `policy_hits_YYYY-MM-DD.jsonl`
- `refusals_YYYY-MM-DD.jsonl`

Useful for audits and debugging.

---

## 9. Access Points

| Service | URL |
|---------|-----|
| n8n | `http://SERVER_IP:5678` |
| Adminer | `http://SERVER_IP:8080` |
| MySQL | `SERVER_IP:3306` |

**Adminer login:**
- System: MySQL
- Server: `mysql` (or `maihome-mysql`)
- User: `maihome`
- Password: `<redacted>`
- Database: `maihome`

---

## 10. What's Done ✓

- [x] Folder structure created
- [x] Docker Compose configured
- [x] MySQL container running
- [x] n8n container running
- [x] Adminer container running
- [x] Environment variables set
- [x] Database schema designed

---

## 11. Next Tasks (TODO)

- [ ] Run SQL schema to create tables
- [ ] Insert the 31 profile questions into `questions` table
- [ ] Build n8n workflow: Telegram → MySQL (save messages)
- [ ] Build n8n workflow: User consent flow
- [ ] Build n8n workflow: Question/answer collection
- [ ] Set up guardrail logging
- [ ] Test full flow end-to-end

---

## 12. Quick Reference Commands

```bash
# Navigate to project
cd /data/maihomestorage/maihome/compose

# Start services
docker compose up -d

# Stop services
docker compose down

# View logs
docker logs maihome-mysql
docker logs maihome-n8n

# Connect to MySQL directly
docker exec -it maihome-mysql mysql -u maihome -p"$MYSQL_ROOT_PASSWORD" maihome

# Backup database
docker exec maihome-mysql mysqldump -u root -p"$MYSQL_ROOT_PASSWORD" maihome > ../backups/mysql/backup.sql
```

---

## 13. Design Principles

1. **Simple first** — Get it working, then improve
2. **One user = one row** — Dictionary-style storage
3. **Append-only logs** — Never delete chat or guardrail history
4. **Persistent storage** — Everything on `/data/maihomestorage`
5. **No over-engineering** — 5 tables is enough

---

**END OF MASTER PROMPT**
