# Profile presets

A preset is a ready-made set of commands for a kind of software. For example, the Django preset knows
how to start a Django app. During [code project setup](run.md), sk8r looks at the files and suggests a preset.
Ask your chat to show you what it would use if the choice is unclear.

`sk8r init --preset <name>` copies it into the repository's `sk8r.toml`. Ask your AI to adjust that local copy
and show you the changes. sk8r uses the local copy from then on. Presets are data only: no code, no hooks, no network.

```text
sk8r presets list                              names, descriptions, tags and parameters
sk8r presets detect                            presets whose marker files exist here (read-only)
sk8r presets show django-vite --set port=8001  the exact TOML that would be added
sk8r init --preset django-vite --dry-run       the target file and the exact text, nothing written
sk8r init --preset django-vite                 create sk8r.toml, or append to it
sk8r init --preset node-next --rename dev=web  add a profile under another name
sk8r start dev --dry-run                       check the result; reports missing folders
```

`sk8r presets show python-server --rename serve=web` previews the preset with the profile named `web`.
`--rename OLD=NEW` can be repeated for a preset with several profiles.

## A project's own presets

A repository can keep presets of its own in `.sk8r/presets/<name>.toml`, in the same format as
sk8r's (see [contributing presets](contributing-presets.md)). sk8r looks there first:
`--preset <name>`, `sk8r presets list|show|detect` and `sk8r run`'s detection all include them,
and one of the same name replaces sk8r's. When a project preset and shipped ones both match fully,
`sk8r run` picks the project's own.

Here the preset stays the source of truth. Each profile `sk8r init --preset <name>` added carries
a `# Added by sk8r init --preset <name> ...` line; doctor re-renders the project preset with those
choices and warns with `preset-drift` when the profile no longer matches, naming the keys that
differ (`preset-invalid` when the preset cannot be rendered). To update the profile from the
preset: `sk8r init --preset <name> --replace <profile> --dry-run` shows the diff, `--yes` writes
it. Shipped presets are never compared, since they change with sk8r itself.

## How `init` writes

- No `sk8r.toml`: one is created with `schema_version = 1`, `[project] name` from the repository
  folder, and the profiles.
- An existing `sk8r.toml` must already be valid. The profiles are appended after a blank line
  and a `# Added by sk8r init --preset ...` comment that records the `--set` and `--rename`
  values. Existing text, its newline style (LF or CRLF) and its encoding are left as they are.
- A profile name that already exists stops the command and lists every conflict; use
  `--rename old=new`.
- The whole resulting file is validated before anything is written. The write goes through a
  temporary file beside `sk8r.toml` and one atomic replace. A `sk8r.toml` that is a link, a
  junction or not a regular file is refused.

## Parameters

`--set name=value` changes a parameter; values are checked by kind.

| Kind | Accepts |
| --- | --- |
| `path` | A repository-relative folder or file with forward slashes: no absolute paths, drives, backslashes or `..` |
| `port` | A whole number from 1 to 65535 |
| `text` | Any non-empty text without control characters |
| `prefix` | One of the listed choices; each stands for zero or more leading arguments of a command |

Shared prefix parameters:

- `python`: `uv` (`uv run ...`), `poetry` (`poetry run ...`) or `plain` (nothing in front; the
  tools must be on `PATH`, for example in an activated virtual environment).
- `python=venv`: create `.venv` with `python -m venv .venv`, then install `requirements`
  (default `requirements.txt`, relative to the Python folder) with its own Python.
  Commands use the reserved program token `{venv_python}`. Plans and the shared resolver
  expand it to `.venv/Scripts/python.exe` on Windows or `.venv/bin/python` on Linux,
  relative to each command folder. No activation or shell syntax is needed.
- `node`: `pnpm` (`pnpm <script>`), `npm` (`npm run <script>`) or `yarn` (`yarn <script>`).

## Catalogue

| Preset | Profiles | Parameters (default) | Detected by |
| --- | --- | --- | --- |
| `django` | `dev` (tab server) | `dir` (.), `port` (8000), `python` (plain), `requirements` (requirements.txt) | `manage.py` |
| `django-expo` | `dev` (tabs backend, worker, app; variant `phone`) | `backend_dir` (backend), `frontend_dir` (frontend), `port` (8000), `python` (poetry), `node` (pnpm) | `backend/manage.py`, `frontend/package.json`, `frontend/app.*` or `frontend/apps/*/app.*` |
| `django-vite` | `dev` (tabs backend, frontend; variant `lan`) | `backend_dir` (backend), `frontend_dir` (frontend), `port` (8000), `python` (uv), `node` (pnpm) | `backend/manage.py`, `frontend/package.json`, `frontend/vite.config.*` |
| `fastapi-vite` | `dev` (tabs backend, frontend) | `backend_dir` (backend), `frontend_dir` (frontend), `app` (app.main:app), `port` (8000), `python` (uv), `node` (pnpm) | `backend/pyproject.toml`, `frontend/package.json`, `frontend/vite.config.*` |
| `node-next` | `dev` (tab app; variant `prod`: build, then start) | `dir` (.), `node` (pnpm) | `package.json`, `next.config.*` |
| `powershell-gui` | `dev` (tab app); `check` (tabs test, lint) | `dir` (.), `script` (App.ps1), `modules` (none; `file` inferred from `RequiredResources.psd1`) | `App.ps1` |
| `python-server` | `serve` (tab server) | `dir` (.), `port` (8000), `python` (plain) | `index.html` |
| `vite` | `dev` (tab app) | `dir` (.), `port` (5173), `node` (pnpm) | `package.json`, `vite.config.*` |

Notes:

- `django-expo` runs `manage.py runserver_plus` and `manage.py run_worker`. The first needs
  django-extensions; the second is a management command the project provides. Its scripts are
  `web` and, for the `phone` variant, `app`. In a pnpm or yarn workspace with the app in
  `frontend/apps/<name>/`, those are scripts in `frontend/package.json` that reach into the app.
- `django-vite` passes `--host` to the `dev` script in its `lan` variant. npm only forwards
  script arguments when `--` comes before the script name, so this preset's `npm` choice is
  `npm run --` (`npm run -- dev --host`); pnpm and yarn forward them as written. Checked with
  npm 11.16 and pnpm 12.3 using a script that prints its arguments; yarn was not checked.
- `vite` runs the app's `dev` script on `127.0.0.1`. It passes `--strictPort` so Vite exits
  if the selected port is busy, and checks HTTP on the same port. Set `--set port=4301` to
  choose another port. The preset infers the package manager from the app's lockfile unless
  you choose one with `--set node=...`.
- `python-server` with `python=plain` needs a `python` command. If only `python3` exists, ask your AI to use
  `--set python=uv` or adjust the command in the local copy and show you the change.
- `powershell-gui` is for a PowerShell 7 desktop app whose script builds its window with
  WinForms or WPF. Both ship with PowerShell 7 on Windows and load with `Add-Type`, and `pwsh`
  starts in the single-threaded apartment WPF needs, so `pwsh -NoProfile -File <script>`
  launches either. It needs `pwsh` on `PATH` (`winget install Microsoft.PowerShell`) and runs
  without `-ExecutionPolicy Bypass`: PowerShell 7's default policy on Windows runs local
  scripts. The `check` profile runs `Invoke-Pester` and `Invoke-ScriptAnalyzer -Path . -Recurse`
  in the app's folder. The start check needs an HTTP answer, so `sk8r verify` cannot confirm
  that the window opened.
- `sk8r presets detect` looks in each preset's default folders. A project laid out differently
  can still use a preset with `--set backend_dir=...` and so on.
- A frontend that calls the backend keeps its own
  setting for the backend address.

## Verification status

Every preset in the catalogue is **plan-tested**, and none is launch-tested.

- **Plan-tested:** the preset passes the preset and `sk8r.toml` validators, renders for every
  combination of its prefix choices, and each result builds a launch plan from a sample project
  tree in the test suite. The suite does not start the commands.
- **Launch-tested:** the profile was started with `sk8r start` against a real project of that
  stack, and the launch was recorded. No preset has such a record yet.

| Presets | Recorded plan testing |
| --- | --- |
| `django`, `django-expo`, `django-vite`, `fastapi-vite`, `node-next`, `powershell-gui`, `python-server` | Windows 11 and WSL Ubuntu, Python 3.11 and 3.14 |
| `vite` | Linux x86_64, Python 3.12 |
sk8r supports Windows and Linux. macOS testing is limited to GitHub Actions. sk8r has yet to be tested on a real Mac.
See [where sk8r works](../README.md#where-it-works).

`written_for` in each preset names the tool versions its commands were written for. It is not a
test record. `django-expo` follows a real Django + Expo project's development setup; the preset itself has not
been launched.

## Declared setup

Presets can include `[[run.<profile>.setup]]` entries. `presets show` and `init` select
entries using the chosen parameter values, substitute placeholders and drop the preset-only
`when` table. Entries without `when` always remain; multiple keys in `when` mean AND.
A choice with no matching entry adds no setup. The resulting `sk8r.toml` contains only ordinary
setup entries, never `when`. Neither showing nor initializing a preset runs installers.
Use `sk8r setup <profile> --dry-run` to inspect the commands and `sk8r setup <profile>`
to run them after confirmation.

The three backend/frontend presets use `uv sync` or `poetry install` in `backend_dir`,
and `pnpm install`, `npm install` or `yarn install` in `frontend_dir`. `node-next` and `vite` use those
Node install commands in `dir`. `python-server` uses `uv sync` or `poetry install` in `dir`
when selected; plain Python needs no setup. The `powershell-gui` preset installs Pester and PSScriptAnalyzer for the `check` profile.
If `RequiredResources.psd1` exists, it also installs the app's modules for `dev`. Both use
`Install-PSResource` from PowerShell 7.4 or later, install for the current user, and trust the
PowerShell Gallery for that install. Those modules
go into the user's module folder, outside the project, so `sk8r undo` does not remove them. These Python install commands require a project
manifest in that folder, including when serving static files through a project environment.
Plain Python adds no Python setup in any preset.

`ready` paths are repository-relative evidence: uv uses `<folder>/.venv`, pnpm and npm use
`<folder>/node_modules`. Poetry can put its environment outside the project, and Yarn can use
Plug'n'Play, so their entries omit `ready`. Evidence checks do not verify installed versions
or dependency freshness.

`sk8r run` proposes a preset only when exactly one detection fully matches. Partial
matches list their missing markers and are never selected automatically. A full match
is proposed even when partial matches also exist. `django` detects root `manage.py`;
`django-vite` detects the separate backend/frontend layout. All Python presets offer
`venv` and the `requirements` parameter; FastAPI uses the venv Python with `-m uvicorn`.

A missing venv produces `program-missing` with `sk8r setup <profile>` as its fix,
and missing `.venv` evidence produces `setup-needed`. `run` can register setup scripts
while only these setup-fixable programs block; `start` still blocks until setup succeeds.


### Local application settings

See the [run reference](run-reference.md#local-application-settings) for environment files, required keys
and the values that a preset can fill.

The `django` preset listens on localhost by default. Use `sk8r start dev lan` to make it reachable from the local network; its check URL remains on 127.0.0.1.
