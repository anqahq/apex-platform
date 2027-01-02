# CI for agents: the `apex` CLI and the GitHub Action

Keep your agent in git as an `apex.yaml` (schema: [`manifest.schema.json`](manifest.schema.json)) and
let every pull request test it. The CLI and the Action are thin clients over the Apex API; nothing
runs in your repository except the calls.

## How a check works

1. `apex push` syncs `knowledge/<kb>/*.md|*.txt` and applies `apex.yaml` as the agent's **draft**. Live chats keep using the live config.
2. `apex test` replays each suite against the draft and against a fresh run of the live agent with the same judge, then compares with the judge named by `--judge`, else by `judge:` in apex.yaml, else the suite's last judge (a suite that never ran needs one of the first two). It exits 1 when a suite fails its gate (`--max-drop`, default 0.3 on the 1-5 scale, plus optional `--min-score` and `--max-regressed-items`).
3. `apex ship` (manual, or from a workflow on `main`) makes the draft live.

`apex test` starts its own checks; saving a draft also queues the suites that have `run_on_change`
(see the run-on-change note in [`PROJECT_STATE.md`](PROJECT_STATE.md)), so a pushed draft may be
checked twice. The CLI's check is the one that gates.

## CLI

```bash
pip install --require-hashes -r cli/requirements.lock && pip install --no-deps --no-build-isolation ./cli
                             # from a checkout of this repository (a venv is wise); plain `pip install ./cli` also works
export APEX_URL=https://apex.example.com     # base URL, without /api/v1; https required (http only for localhost)
export APEX_API_KEY=apex_...                 # an org API key (Settings, API keys; created by an org admin)

apex push [dir]              # default dir: .
apex test [dir] [--suite NAME ...] [--target draft|version:N] [--max-drop 0.3] \
          [--min-score N] [--max-regressed-items N] [--markdown FILE] [--timeout SECONDS]
apex ship [dir] [--note TEXT]
apex export [AGENT] [--draft] [--judge NAME] [--output FILE]   # the judge is included when named or when the org has exactly one
```

Exit codes: `0` pass, `1` a check failed, `2` error (configuration, rejected request, timeout).
The CLI strips whitespace from the key, refuses keys with unusual characters, and never prints the key in
an error. It does not follow redirects and does not follow symlinks in `knowledge/` or `apex.yaml`.
The API key needs the scopes `agents:write`, `knowledge:write` and `evaluation:write` (or `*`).
A key is created by an org admin (`org:manage`) and never does more than its creator's current role allows; if the creator is removed or deactivated, the key stops working (401).

## GitHub Action

`actions/check` installs the CLI from the same ref as the action, runs `push` and `test`, writes the
result to the job summary, posts or updates **one** comment on the pull request (found by a hidden
marker) and fails the job on regression.

```yaml
name: Agent check
on:
  pull_request:

permissions:
  contents: read
  pull-requests: write   # lets the action post its comment; without it the comment is skipped with a warning

# One check at a time per agent: two pull requests share the agent's single draft (see below).
concurrency:
  group: apex-agent-helper
  cancel-in-progress: false

jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: anqahq/apex-platform/actions/check@<full commit SHA>
        with:
          apex-url: ${{ vars.APEX_URL }}
          api-key: ${{ secrets.APEX_API_KEY }}
          max-drop: "0.3"
```

Inputs: `apex-url`, `api-key` (required), `directory`, `suites` (comma-separated), `max-drop`,
`min-score`, `max-regressed-items`, `timeout`, `comment` (`"false"` to skip the comment),
`github-token` (default: the workflow's `GITHUB_TOKEN`, used only for the comment).

Notes:

- **`permissions: pull-requests: write`** is needed in the *caller's* workflow (or job). The action
  never asks for more; it uses the caller's `GITHUB_TOKEN` and no other secret of ours.
- Pin the action to a full commit SHA, as for any third-party action. It installs the CLI from its own
  checkout with `--require-hashes` (`cli/requirements.lock`) into a private venv.
- **Never use `pull_request_target` with a checkout of the pull request head** for this action: the
  workflow would hand your API key to code from the pull request. Use `pull_request`.
- The comment is posted by the token's own user and only a comment of that user carrying the action's
  hidden marker is edited. If `push` or `test` errors (exit 2), the comment is updated to say "error".
- **Agent answers appear in the PR comment and the job summary** (regressed items show the live and the
  draft answer). On a public repository they are public: do not use it with private knowledge, or set
  `comment: "false"` and keep the job log private.
- Pull requests from forks get no secrets and a read-only token, so `push` cannot authenticate there.
  Run the workflow on `pull_request` for branches of the same repository.
- The API key is a secret of your repository. Use a key of a dedicated user and scopes as above.

## Known limits

- **One draft per agent.** Two pull requests that `push` to the same agent overwrite each other's draft,
  and a check of one can run against the other's config. Serialise with a `concurrency:` group per agent
  (example above), or give each pull request its own agent name. A new agent named in `apex.yaml` is
  created live with the same config as its draft (the CLI says so), so its first check compares like with like.
- **Knowledge sync changes the live knowledge base.** Only prompt and config changes are isolated in the
  draft; a document pushed from a pull request is live (and queues `live` runs of suites with
  `run_on_change`) before anyone merges. Draft knowledge is out of scope.
- Only `.md` and `.txt` files are synced (others are skipped with a message). The CLI marks what it uploads
  (`managed_by: apex-cli` and a sha256 in the document metadata); a file is re-uploaded when its hash
  changes, and only marked documents are ever deleted. Documents added in the portal stay, files removed
  from the folder are not deleted from the knowledge base, and a same-named portal document is not replaced.
- Judge and model variance: one run per item, so a delta of a few tenths can be noise; read the per-item
  table in the comment before acting on a borderline failure.
- A check costs (turns x items) agent calls plus judge calls, twice (live and draft), and counts against quota.
