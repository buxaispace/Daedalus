# Uptime checks and error alerts

The web app exposes `GET /health` and `HEAD /health` with no login. A healthy process answers **HTTP 200** and JSON like:

```json
{"status":"ok","version":"1.2","build":"<commit>","database":"ok"}
```

`database` is `ok` when `DATABASE_URL` is set and `SELECT 1` succeeds. If that check fails, the route answers **HTTP 503** and `"status":"down"`. Point the monitor at the status code: alert when it is not 200.

Production URL: `https://astrovect.online/health`

## Free uptime monitor

Any service that can request a URL on a timer works. [UptimeRobot](https://uptimerobot.com) has a free plan:

1. Create a free account and add a monitor.
2. Type: HTTP(s). Method: GET (HEAD is fine too).
3. URL: `https://astrovect.online/health`
4. Interval: 5 minutes.
5. Alert contacts: your email.
6. Optional keyword: `ok`. Treat any status other than 200 as down.

The route does not need an API key or a signed-in user. Do not point the monitor at `/` if you only want to know that the process and the database are up; `/` is the full page.

Other free checkers (Freshping, Better Stack's free tier, or a GitHub Actions scheduled curl) use the same URL and the same 200 rule.

## Error log

User-facing failures print one JSON line to stdout, prefixed with `[user-error]`. The line has the time, route, error type, and model when there is one. It does not include the person's message.

Unhandled server errors use the same line and also print a traceback on stderr.

## Optional alert

Both of these are off when unset. Nothing is sent.

| Variable | What it does |
| --- | --- |
| `ERROR_ALERT_WEBHOOK` | POST the same JSON record to this URL |
| `ERROR_ALERT_EMAIL` | Email the record via Resend. Also needs `RESEND_API_KEY` and `FROM_EMAIL`, which verification email already uses. |

The same route and error type sends at most one alert every five minutes.

Sign-up and sign-in limits, and the optional signup check, are in `docs/backups.md` under the same operator notes so the new settings live in one place. The backup file format is documented there too.
