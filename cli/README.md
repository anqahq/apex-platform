# apex-cli

Thin command line client over the Apex API (`/api/v1`). See [`docs/ci.md`](../docs/ci.md).

```bash
pip install ./cli
export APEX_URL=https://apex.example.com      # base URL, without /api/v1
export APEX_API_KEY=apex_...                  # org API key
apex push [dir]      # knowledge/<kb>/ files + apex.yaml as the agent's draft
apex test [dir]      # check the draft against live; exit 1 on regression
apex ship [dir]      # ship the draft
apex export [agent]  # write an agent as apex.yaml
apex pack install <folder | git-url>   # install a pack (agent, documents, tests); a git URL is cloned locally
```
