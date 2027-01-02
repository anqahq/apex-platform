# apex-cli

Thin command line client over the Apex API (`/api/v1`). See [`docs/ci.md`](../docs/ci.md).

```bash
pip install ./cli
export APEX_URL=https://apex.example.com      # base URL, without /api/v1
export APEX_API_KEY=apex_...                  # org API key, created by an org admin (org:manage); it never does more than its creator's current role allows and stops working when the creator is removed or deactivated
apex push [dir]      # knowledge/<kb>/ files + apex.yaml as the agent's draft
apex test [dir]      # check the draft against live; exit 1 on regression
apex ship [dir]      # ship the draft
apex export [agent]  # write an agent as apex.yaml
apex pack install <folder | git-url>   # install a pack (agent, documents, tests); a git URL is cloned locally
```

`apex.yaml` is read with a restricted YAML loader: anchors (`&x`), aliases (`*x`) and merge keys (`<<:`) are refused, and the file may be at most 2 MB (a pack's `apex.yaml` at most 64 KB on the server). Write the values out instead.
