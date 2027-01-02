# Built-in packs

One folder per pack, installed with `POST /api/v1/packs/{name}/install` (or `apex pack install packs/<name>`):

```
<pack>/
  apex.yaml                 # the agent manifest (docs/manifest.schema.json)
  README.md                 # first paragraph = description shown in the list
  knowledge/<kb name>/...   # .md, .txt, .pdf, .docx documents
```

Data only: no code. Tools in `apex.yaml` are names of tools that already exist in the organization.
