# eval_baseline network-block layer

Cookbook-pattern web-search blocker. Adapted from [harbor-cookbook's dns-blacklisting recipe](https://github.com/harbor-framework/harbor-cookbook/tree/main/harbor_cookbook/recipes/dns-blacklisting).

## How it's wired in

`wrap_task.sh` copies these files into a staging directory's `environment/.eval_baseline_block/` and appends `Dockerfile.fragment` to the staged Dockerfile. When harbor builds the resulting image:

1. `entrypoint.sh` becomes the container's ENTRYPOINT.
2. At container start, the entrypoint reads `blocklist.txt` and writes `127.0.0.1 <host>` lines for every exact / wildcard pattern to `/etc/hosts`.
3. `block-server.py` starts on `:80` and `:443`, returning 403 with a clear "do not retry" message for any blocked Host header.
4. The entrypoint `exec`s whatever command harbor passes (the agent runner).

## What's blocked

`blocklist.txt` lists web-search engines, academic-search aggregators, code-search portals, code/model/data hosting, and preprint repositories — the routes an agent would plausibly use to look up or retrieve an existing solution. Domains NOT on the list resolve normally. Specifically NOT blocked:

- `pypi.org`, `files.pythonhosted.org` (so `pip install` works)
- `raw.githubusercontent.com` (Harbor's Codex and Gemini adapters fetch the NVM bootstrap script from this host before starting the agent)
- model-provider APIs such as `api.openai.com`, `api.anthropic.com`, and `generativelanguage.googleapis.com`

GitHub's primary web, API, clone/archive, release-asset, image, static-asset, and container-registry hosts are blocked; raw content is the narrow bootstrap exception above. Hugging Face's Hub, dataset API, Xet storage, CDN, and legacy LFS hosts are also blocked. Preprint coverage includes arXiv, bioRxiv, medRxiv, ChemRxiv, TechRxiv, Research Square, SSRN, Preprints.org, OSF and its disciplinary services, OpenReview, IACR ePrint, Authorea, HAL, SciELO Preprints, and Zenodo.

The entries are deliberately exact because `/etc/hosts` cannot enforce a wildcard over arbitrary subdomains.

## Limitations

Same as the harbor-cookbook source: not airtight. An adversarial agent could route around it via direct-IP fetches, `/etc/hosts` edits, or non-HTTP channels. The mitigation is the clear 403 body — the agent is told *not to retry* and *not to look for alternative routes*. This is sufficient for compliant agents; do not rely on it as a security boundary.

## File reference

| File | Role |
|---|---|
| `Dockerfile.fragment` | Appended to the task's staged Dockerfile by `wrap_task.sh`. |
| `entrypoint.sh` | Sets up `/etc/hosts` redirects + starts `block-server.py` + `exec`s harbor's command. |
| `block-server.py` | Local HTTP server returning 403 with the standard message. |
| `blocklist.txt` | Exact / wildcard / regex patterns of blocked hosts. |
