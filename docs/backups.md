# Database backups and restore

The web app keeps accounts, conversations, messages, usage counters, connected-app records, contact messages, and the first-party counts in **`DATABASE_URL`**. In production that is a Neon Postgres database. It is not a file in this repo, and the desktop app is not part of this backup.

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

Sign-up burst limits that were already in place (`SIGNUP_IP_PER_10MIN`, `SIGNUP_IP_PER_HOUR`, `SIGNUP_IP_PER_DAY`, and the global windows) are unchanged.

First-party counts (signups, returning accounts, upgrades) need no key. The operator account opens `/admin/analytics` while signed in on this site. The data URL is `/admin/analytics/data` and answers only for that account. Counts do not include message text and are not sent to a third party.

Cash App plan unlock is unchanged.
