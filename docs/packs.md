# Packs

A pack is a plain-file folder that installs a ready-made agent: its configuration, its documents, a judge
and test suites. Data only, no code. Ours live in [`packs/`](../packs/README.md) (an HR policy assistant and
an IT helpdesk); you can install your own from a folder, a git URL or a zip. There is no hosted marketplace.

## Layout

```
<pack>/
  apex.yaml                 # the agent manifest
  README.md                 # first paragraph = description shown in the pack list
  knowledge/<kb name>/...   # the documents of one knowledge base per subfolder
```

- `knowledge/` holds exactly one level of subfolders, one per knowledge base: `knowledge/<kb>/<file>`. A file
  directly in `knowledge/`, or nested deeper, is refused. Symlinks are refused.
- Allowed document types: `.pdf`, `.txt`, `.md`, `.docx` (and `.doc`). Any other file type under `knowledge/` refuses the pack.
- Every knowledge base named in `agent.knowledge` must come from a folder of the pack or already exist in
  the organization; an unknown name fails the install before anything is written.

## `apex.yaml`

The same format as `apex.yaml` in CI ([`docs/ci.md`](ci.md)); the JSON Schema is
[`manifest.schema.json`](manifest.schema.json). Unknown fields are errors. Omitted fields mean "leave as is".

```yaml
version: 1                     # required, must be 1

agent:
  name: HR Policy Assistant    # required, 1-255 characters
  instructions: |              # the system prompt
    Answer only from the documents ...
  model: gpt-4o                # model-ref name; omitted on install: the org's default agent's model
  temperature: 0.1             # 0 - 2
  max_tokens: 1024             # >= 1
  tools: [order-lookup]        # names of tools that already exist in the org; [] detaches all
  knowledge: [brightfield-policies]   # knowledge base names; [] detaches all
  guardrails: {}               # as the agent's guardrail_config

judge:                         # optional
  name: HR policy judge
  rubric:                      # criterion: description
    groundedness: "1-5. Every claim is supported by the documents."
  prompt_template: null        # omitted: the default judge prompt

suites:                        # optional
  - name: HR policy questions
    run_on_change: true        # default false: run and check automatically when the draft changes
    cases:
      - name: PTO accrual year one    # unique within the suite
        turns: ["How many vacation days do I get in my first year?"]   # user messages, replayed in order; at least one
        reference: "18 days per year, accrued monthly."               # optional expected answer
```

Names must be unique within their list (suites, cases per suite, tools, knowledge bases). A pack never
creates tools or model refs: `tools` and `model` name things your organization already has.

## Limits

- `apex.yaml`: at most **64 KB** in a pack.
- **No YAML anchors (`&x`), aliases (`*x`) or merge keys (`<<:`)**, and no deeply nested documents: write the values out.
- Zip upload (portal **Import pack (.zip)**, `POST /api/v1/packs/install`, `apex pack install`):
  - at most **200 entries**, **20 MB** expanded in total, and each file at most the upload limit (`MAX_UPLOAD_SIZE_MB`, default 50 MB); the zip itself also must fit the upload limit;
  - the zip's central directory is capped at 256 KB; **ZIP64**, encrypted entries, symlinks and other special files are refused;
  - names must be plain relative paths: no absolute paths, `..`, backslashes or drive letters, at most 255 characters and 8 levels deep; names that differ only by case count as duplicates;
  - the pack may sit at the top of the zip or in a single folder inside it.
- Installing is rate limited per organization (20 per minute).

## Install a pack

An install creates one knowledge base per `knowledge/<kb>/` folder, ingests and embeds the documents in the
background, then creates the agent, the judge and the suites. If an install fails, the knowledge bases it
created are removed again. It fails with a conflict when a knowledge base, the agent or the judge of the same name already exists,
so installing the same pack twice needs the first copy renamed or removed. It needs the permissions
`agents:create` and `knowledge:create`.

- **Portal**: **Agents**, create a new agent, **Start from a pack**: press **Install `<pack name>`** for a built-in pack, or **Import pack (.zip)** for your own. The first-run wizard offers the same.
- **CLI**: `apex pack install packs/hr-policy-assistant` (a folder), or `apex pack install https://github.com/you/your-pack.git` (a git URL: the CLI clones it locally with `git`, zips it and uploads it; the server fetches nothing). Setup of the CLI and API key: [`docs/ci.md`](ci.md).
- **API**: `GET /api/v1/packs` lists the built-in packs; `POST /api/v1/packs/{name}/install` installs one; `POST /api/v1/packs/install` takes a multipart `file` (the zip).

## Write your own

1. Make a folder with `apex.yaml` (start from `apex export` of a working agent, or copy a pack from [`packs/`](../packs/README.md)).
2. Put the documents in `knowledge/<kb name>/` and name that knowledge base in `agent.knowledge`.
3. Add a judge and a suite of real questions with the answers you expect. Include questions the documents do not cover: a good agent says so.
4. Write a `README.md`; its first paragraph is the description in the pack list.
5. Install it on a test organization, run the suite, then iterate. Share it as a git repository or a zip.
