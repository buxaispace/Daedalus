# GitHub Actions remote compile (owner setup)

Daedalus on Render free (512 MB) cannot host .NET, Rust, Maven, or Windows builds. Remote compile runs on **GitHub Actions** in a dedicated **private** builder repository on the owner's GitHub account. Daedalus only returns the requested output file.

Do **not** put builder secrets in the Daedalus client, in chat, or in this application repo. Do **not** set production environment variables from this change; configure them in the Render dashboard after the builder repo exists.

## What you create

1. A **private** GitHub repository, for example `your-user/daedalus-builder`.
2. A fine-grained personal access token (or a classic PAT limited to that repo) stored only on the Daedalus server.

The token must be able to:

- dispatch workflows (`workflow` / Actions write)
- read workflow runs and download artifacts
- delete artifacts and (optionally) delete workflow runs after download

It does **not** need access to users' repositories. Private user repos are cloned on the runner with a **short-lived Connect GitHub token** passed as a workflow input, masked with `::add-mask::` in the first step, and never written to the builder repo.

## Copy these files

From this Daedalus checkout:

| Source in Daedalus | Destination in the private builder repo |
| --- | --- |
| `builder/compile.yml` | `.github/workflows/compile.yml` |
| `builder/run_build.py` | `.github/scripts/run_build.py` |

Commit on the default branch (`main` unless you set `DAEDALUS_BUILDER_REF`).

## Render environment (server-side only)

Set these on the Daedalus web service. Never expose them to the browser.

| Variable | Required | Meaning |
| --- | --- | --- |
| `DAEDALUS_BUILDER_TOKEN` | yes | PAT for the private builder repo |
| `DAEDALUS_BUILDER_REPO` | yes | `owner/name` of that private repo |
| `DAEDALUS_BUILDER_WORKFLOW` | no | Workflow file name (default `compile.yml`) |
| `DAEDALUS_BUILDER_REF` | no | Branch to dispatch (default `main`) |
| `DAEDALUS_BUILDER_DAILY_LIMIT` | no | Per-user builds per NY day (default `3`) |
| `DAEDALUS_BUILDER_GLOBAL_DAILY_LIMIT` | no | All users combined per NY day (default `20`) |
| `DAEDALUS_BUILDER_OUTPUT_MAX_BYTES` | no | Returned file cap (default `4000000`) |

When `DAEDALUS_BUILDER_TOKEN` or `DAEDALUS_BUILDER_REPO` is unset, Daedalus uses the existing **local** sandbox (git + gcc on Render, plus javac/dotnet only if those binaries exist). It does not pretend a missing toolchain succeeded.

## Minutes budget

GitHub's included **private** Actions minutes are limited (2,000/month on typical personal accounts). Windows minutes bill at 2×, macOS at 10×. Daedalus prefers `ubuntu-latest` and cross-compiles Windows Go / MinGW C / `dotnet -r win-x64` from Linux. Each job has `timeout-minutes: 10`. Per-user and global daily caps stop a single chat from burning the month.

## Policy

Harmful-repo policy (`repo_policy`) runs **before** any workflow dispatch, on every trigger path (chat and upload). The user's clone token is not sent if policy refuses.

## After a build

Daedalus downloads the artifact, attaches only the requested file, then deletes the artifact and attempts to delete the workflow run so logs and inputs do not pile up. Keep the builder repo **private** anyway: `workflow_dispatch` inputs are visible to anyone with repo access until the run is deleted.
