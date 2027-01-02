---
description: Upgrade cstl, its skill, commands and installed agents to the latest release
---
1. Run `cstl upgrade --check`. When `newer` is false, say the version and stop.
2. Tell the user `current` and `latest`, and what the release says:
   `https://github.com/i-am-pluto/constellation/releases/tag/v<latest>`. Ask before upgrading.
3. After a yes, run `cstl upgrade`. It downloads that release's installer and runs it.
4. Relay what the installer lists under "To fix". For an agent it kept because the user edited it, replace it only
   if they say so. For an outdated loop, show what `--dry-run` answers and schedule it again only after a yes.
5. A new session is needed to see new commands and agents.
