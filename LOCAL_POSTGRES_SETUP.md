# Local PostgreSQL Setup

Use this if you want:

- server uses PostgreSQL
- your local machine uses PostgreSQL
- your friend's local machine uses PostgreSQL
- each machine keeps its own database

## Goal

Every developer runs the same code and the same database engine locally, but with a separate local database.

## 1. Install PostgreSQL

Install PostgreSQL 16 locally.

Choose:

- username: `postgres`
- password: `postgres`
- port: `5432`

If you choose a different password, update `PLATFORM_DSN` in `.env`.

## 2. Create local platform database

Open PowerShell and run:

```powershell
psql -U postgres -h 127.0.0.1 -p 5432 -d postgres -c "CREATE DATABASE aizone_platform_local;"
```

If the database already exists, skip this step.

## 3. Copy local env template

Copy the example file:

```powershell
Copy-Item .env.postgres-local.example .env -Force
```

## 4. Start the app once

Run:

```powershell
python web_panel.py
```

The app will create the required `platform_admins` schema automatically if the database is reachable.

## 5. Stop the app and bootstrap one platform admin

Run:

```powershell
@'
import sqlite3
import psycopg
from bot.security import hash_password

sqlite_con = sqlite3.connect('aizoneTest.db')
sqlite_cur = sqlite_con.cursor()
sqlite_cur.execute("SELECT name FROM bot_users WHERE role='admin' AND COALESCE(is_active, 1)=1 ORDER BY user_id ASC LIMIT 1")
row = sqlite_cur.fetchone()
username = (row[0] if row and row[0] else 'admin').strip() or 'admin'
sqlite_con.close()

dsn = 'postgresql://postgres:postgres@127.0.0.1:5432/aizone_platform_local'
with psycopg.connect(dsn) as con:
    with con.cursor() as cur:
        cur.execute(
            '''
            CREATE TABLE IF NOT EXISTS platform_admins (
                id BIGSERIAL PRIMARY KEY,
                username TEXT NOT NULL UNIQUE,
                display_name TEXT NOT NULL DEFAULT '',
                role TEXT NOT NULL DEFAULT 'super_admin',
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                last_login_at TIMESTAMPTZ NULL,
                password_hash TEXT NULL,
                failed_login_attempts INTEGER NOT NULL DEFAULT 0,
                locked_until TIMESTAMPTZ NULL,
                force_password_change BOOLEAN NOT NULL DEFAULT FALSE,
                last_login_ip TEXT NULL,
                password_changed_at TIMESTAMPTZ NULL,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            '''
        )
        cur.execute(
            '''
            INSERT INTO platform_admins (username, display_name, role, is_active, password_hash)
            VALUES (%s, %s, 'super_admin', TRUE, %s)
            ON CONFLICT (username) DO UPDATE
            SET password_hash = EXCLUDED.password_hash,
                is_active = TRUE,
                failed_login_attempts = 0,
                locked_until = NULL,
                force_password_change = FALSE,
                updated_at = NOW()
            ''',
            (username, 'مدير المنصة', hash_password('admin12345')),
        )
    con.commit()

print('platform admin username:', username)
print('platform admin password: admin12345')
'@ | python -
```

## 6. Start the app again

```powershell
python web_panel.py
```

Then open:

```text
http://127.0.0.1:8000/platform-admin/login
```

## 7. Repeat on your friend's machine

Your friend should do the same steps on his own laptop.

He should also copy:

```powershell
Copy-Item .env.postgres-local.example .env -Force
```

Then use his own local PostgreSQL instance.

## Notes

- Local platform data will be separate from server data.
- Code can still be shared through Git branches normally.
- This is safer than connecting local development directly to the server database.
