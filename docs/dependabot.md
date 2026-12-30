# Dependabot auto-fix

Reads the open Dependabot alerts of a repository and opens one pull request per vulnerable package and file. The code is in `tools/dependabot`, the schedule in `.github/workflows/dependabot-auto-fix.yml`.

## See what it would do

A dry run reads the alerts and prints the planned pull requests as JSON. It changes nothing.

```bash
GITHUB_TOKEN="$(gh auth token)" uv run poe dependabot --repository wong80/FYP-Project
```

```powershell
$env:GITHUB_TOKEN = gh auth token
uv run poe dependabot --repository wong80/FYP-Project
```

On GitHub, start the workflow by hand and tick **dry-run**. The rehearsal workflow does the same after every change to the tool.

## Turn it on

1. **Settings > Advanced Security**: turn on Dependabot alerts.
2. **Settings > Actions > General > Workflow permissions**: allow GitHub Actions to create and approve pull requests.
3. **Actions > Dependabot auto-fix**: enable the workflow. GitHub turns scheduled workflows off after 60 days without a commit, so repeat this after a long pause.

It needs no secret. The reason is in [decision 10](decisions/0010-dependabot-uses-the-built-in-token.md).

## What it can change

| Files | How |
|---|---|
| `uv.lock` and the `pyproject.toml` files of its workspace | Raises the range if needed, then `uv lock --upgrade-package` |
| `requirements*.txt`, `constraints.txt`, `setup.cfg`, `setup.py`, `pyproject.toml` | Raises the version and keeps the operator, extras and markers |
| `package-lock.json`, `npm-shrinkwrap.json` and `package.json` | Raises the range if needed, then `npm update --package-lock-only` |
| `go.mod` and `go.sum` | `go get`, then `go mod tidy` |
| `*.csproj` and `Directory.Packages.props` | Raises the version, then `dotnet restore` if there is a lock file. Other projects that share a central version keep their old lock file, so restore them by hand |
| GitHub workflow files | Plans the change. GitHub refuses the push, so make it by hand |

Python packages rise to the lowest version that fixes all alerts of their release line. So with one pin per Python version, each pin stays usable for its Python.

After running a package manager it looks at the files again and opens a pull request only if the vulnerable version is gone.

The job may write to the repository, so it never runs code from packages: npm skips install scripts, and uv builds nothing except the projects of the repository itself. A Python package without a wheel tells uv what it needs only while it is built. If the log says "Wheels are required", write its needs under `[[tool.uv.dependency-metadata]]` in `pyproject.toml` and run `uv lock`, as this repository does for `mljar-scikit-plot`. The auto-fix then keeps that package at its locked version.

## What the log says

| Word | Meaning | Your move |
|---|---|---|
| `opened` | A new pull request | Review it. Select **Approve workflows to run** to start its checks |
| `planned` | Dry run only | None |
| `skipped` | Fixed already, or a pull request exists | None. If that pull request was closed, dismiss the alert or delete the branch |
| `needs attention` | The tool cannot change this file, or both branches for this package are in use | Fix it by hand or dismiss the alert. Or merge a pull request first |
| `failed` | Something went wrong, the reason follows | Read the reason. The run ends with an error |

Alerts below the chosen severities, alerts without a patched version and indirect dependencies that are in no lock file are counted and left alone.

## Use it in another repository

```yaml
name: Dependabot auto-fix
on:
  schedule:
    - cron: "41 */6 * * *"
  workflow_dispatch:
jobs:
  auto-fix:
    uses: wong80/FYP-Project/.github/workflows/dependabot-auto-fix.yml@main
    permissions:
      contents: write
      pull-requests: write
      vulnerability-alerts: read
    with:
      severity-filter: critical,high
```

The caller has to grant all three permissions. A called workflow can never have more than its caller.
