# Database backups and restore

The web app keeps accounts, conversations, messages, usage counters, hashed personal API keys, connected-app records, contact messages, and the first-party counts in **`DATABASE_URL`**. In production that is a Neon Postgres database. It is not a file in this repo, and the desktop app is not part of this backup.

Neon keeps its own point-in-time history in the Neon console. The script here is a second copy you can store somewhere else.

## Make a backup

From the app directory, with `DATABASE_URL` set to the same value the web app uses:

```bash
python scripts/backup_db.py --out /var/backups/daedalus
```

That writes `daedalus-YYYYMMDDTHHMMSSZ.daedalus-backup.json.gz`. The file contains password hashes and chat text. Keep it private. `backups/` is gitignored.

A daily job, 04:10 UTC:

```cron
10 4 * * * cd /path/to/daedalus && /usr/bin/python3 scripts/backup_db.py --out /var/backups/daedalus
```

`BACKUP_DIR` is the default output directory when `--out` is omitted (`backups`).

## Restore

The target database must already have the tables. Starting the web app once creates them. Restore **inserts rows whose primary key is missing**. It does not delete or overwrite anything.

```bash
python scripts/backup_db.py --restore /var/backups/daedalus/daedalus-YYYYMMDDTHHMMSSZ.daedalus-backup.json.gz --confirm
```

`--confirm` is required so a typo does not write into the database. You can pass `--target` with another database URL. Omit it to use `DATABASE_URL`.

Run the restore check any time, on temporary files only:

```bash
python scripts/backup_db.py --self-test
```

That creates two throwaway sqlite databases, copies a row across, checks the original is still there, checks a pre-existing row in the target is still there, restores a second time, and checks that nothing was duplicated or removed.

## Operator settings that are off until you set them

No new variable is required to boot. Set these only when you want the extra behavior.

| Variable | Default | Purpose |
| --- | --- | --- |
| `ERROR_ALERT_WEBHOOK` | unset | POST structured error records. See `docs/uptime.md`. |
| `ERROR_ALERT_EMAIL` | unset | Email those records. Needs `RESEND_API_KEY`. |
| `TURNSTILE_SITE_KEY` and `TURNSTILE_SECRET_KEY` | unset | Signup check. Both must be set or the check stays off. |
| `LOGIN_IP_PER_10MIN` | 20 | Sign-in attempts per IP per 10 minutes. |
| `LOGIN_IP_PER_HOUR` | 60 | Sign-in attempts per IP per hour. |
| `SIGNUP_IP_ACCOUNT_CAP` | 12 | Accounts one IP can create in the window below. |
| `SIGNUP_IP_ACCOUNT_DAYS` | 7 | Length of that window. |
| `SIGNUP_DEVICE_ACCOUNT_CAP` | 4 | Accounts one browser device id can create. |
| `BACKUP_DIR` | `backups` | Default folder for `scripts/backup_db.py`. |
| `API_KEY_PEPPER` | `SECRET_KEY` | Pepper for hashing personal API keys (`dk_…`). Only the hash is stored. |
| `API_KEY_CAP` | 5 | Active personal API keys per account. |
| `API_KEY_PER_MINUTE` | 20 | Per-key burst limit for `POST /api/v1/chat`. |

Personal API keys are created in Settings. The full key is shown once. Clients call `POST /api/v1/chat` with `Authorization: Bearer dk_…`. That request uses the account's plan, models, and usage limits. Example:

```bash
curl https://astrovect.online/api/v1/chat \
  -H "Authorization: Bearer dk_your_key" \
  -H "Content-Type: application/json" \
  -d '{"message":"Hello Daedalus"}'
```

Sign-up burst limits that were already in place (`SIGNUP_IP_PER_10MIN`, `SIGNUP_IP_PER_HOUR`, `SIGNUP_IP_PER_DAY`, and the global windows) are unchanged.

First-party counts (signups, returning accounts, upgrades) need no key. The operator account opens `/admin/analytics` while signed in on this site. The data URL is `/admin/analytics/data` and answers only for that account. Counts do not include message text and are not sent to a third party.

Cash App plan unlock is unchanged.

## Connect Apps sign-in (GitHub and Google)

GitHub and Google stay on Coming soon until both the client id and the client secret are set. Per-user tokens are encrypted in the existing database (`connect_tokens`). They are never stored in plaintext and the key is not the app `SECRET_KEY`.

Generate `CONNECT_TOKEN_KEY` once and keep it. Losing it makes stored tokens unreadable:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Set these on the production host. Do not commit them.

| Variable | Purpose |
| --- | --- |
| `GITHUB_OAUTH_CLIENT_ID` | GitHub OAuth App client id |
| `GITHUB_OAUTH_CLIENT_SECRET` | GitHub OAuth App client secret |
| `GOOGLE_OAUTH_CLIENT_ID` | Google OAuth client id |
| `GOOGLE_OAUTH_CLIENT_SECRET` | Google OAuth client secret |
| `CONNECT_TOKEN_KEY` | Fernet key from the command above. Encrypts GitHub and Google tokens at rest. |

Register these callback URLs on the OAuth apps. This site uses `APP_URL`, so production is:

- `https://astrovect.online/connect/github/callback`
- `https://astrovect.online/connect/google/callback`

GitHub is asked for `read:user` and `repo`. `repo` is so private repositories can be read and so confirmed writes can run with the user's token. Reads (repos, files, issues, pull requests) run automatically. Creates, commits, comments, and pull requests wait on a confirm card. Daedalus does not merge. Google is asked for `gmail.readonly`, `gmail.compose`, `calendar.readonly`, and `drive.readonly`. One Google sign-in covers Gmail, Calendar, and Drive. Send, reply, and forward stay blocked.

Google's OAuth app is in testing mode. Only Google accounts added as test users in the Google Cloud console can connect. The Gmail, Calendar, and Drive tiles say so.

## Code sandbox and deep research

No new apt packages or Render build steps. Python and JavaScript run in a subprocess with CPU, memory, and file-size limits, no network, a temp directory, and cleanup. Charts are PNG/SVG files written in that directory.

| Variable | Default | Purpose |
| --- | --- | --- |
| `TEXT_TOOL_MAX_STEPS` | 4 | Cap on parsing and executing tool-call JSON from model text |
| `SANDBOX_TIMEOUT_S` | 12 | Fallback sandbox wall-clock timeout in seconds |
| `SANDBOX_MEMORY_MB` | 256 | Fallback address-space cap in megabytes |
| `SANDBOX_TIMEOUT_BY_PLAN` | `free:6,plus:10,premium:18,dev:18,pilot:18,commander:18` | Per-plan timeouts |
| `SANDBOX_MEMORY_BY_PLAN` | `free:128,plus:256,premium:512,dev:512,pilot:512,commander:512` | Per-plan memory |
| `SANDBOX_DAILY_CAPS` | `free:3,plus:12,premium:40,dev:40,pilot:40,commander:40` | Sandbox runs per user per New York day |
| `SANDBOX_REPAIR_TRIES` | 2 | How many times the model may fix failing sandbox code |
| `DEEP_RESEARCH_DAILY_CAPS` | `free:1,plus:3,premium:8,dev:8,pilot:8,commander:8` | Deep research sends per user per New York day |
| `DEEP_RESEARCH_MAX_SEARCHES` | 4 | Sub-question searches per deep research run |
| `DEEP_RESEARCH_MAX_READS` | 4 | Pages fetched per deep research run |
| `DEEP_RESEARCH_MAX_CHARS` | 2800 | Max extracted text per page |

Deep research is a manual composer toggle (off by default) and is never auto-started. Search still falls through to DuckDuckGo when SearXNG and Brave are unset. Capabilities (search, GitHub, other apps, memory, sandbox, deep research) are computed on each request and are not stored on a chat.
