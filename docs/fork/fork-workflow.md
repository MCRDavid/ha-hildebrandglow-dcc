# How this fork is kept mergeable with upstream

- `upstream` remote: `https://github.com/jonandel/ha-hildebrandglow-dcc` (branch `main`).
- `main` on this fork tracks upstream `main`. On top it carries adopted upstream PRs (merged with merge commits, so their original commits stay identical to upstream's) and fork-only files under `docs/fork/`, `PROGRESS.md` and the sync workflow.
- The integration keeps upstream's domain (`hildebrandglow_dcc`), folder layout, `manifest.json` codeowners and URLs, so any change can go upstream unchanged.

## Keeping main in sync

The `Sync upstream` workflow merges upstream `main` into this fork's `main` every day and can be run by hand from the Actions tab. If it reports a conflict, sync locally:

```sh
git fetch upstream
git checkout main
git merge upstream/main
git push origin main
```

## Feature work that may go upstream

Start each feature branch from **`upstream/main`**, not this fork's `main`, so the branch never carries fork-only files:

```sh
git fetch upstream
git checkout -b feature/my-change upstream/main
```

Open the PR into this fork's `main` first to test it in Home Assistant. When it is ready, open a second PR from the same branch into `jonandel/ha-hildebrandglow-dcc:main`.

## Installing in Home Assistant (HACS / Marketplace)

Upstream is in the default HACS catalogue under the same domain, so only one of the two can be installed at a time. Remove upstream first if it is installed.

1. In Home Assistant open **HACS** (called **Marketplace** from 2026.11).
2. Open the three dots menu, choose **Custom repositories**.
3. Repository: `https://github.com/MCRDavid/ha-hildebrandglow-dcc`, type **Integration**, then **Add**.
4. Open "Hildebrand Glow (DCC)" from `MCRDavid`, choose **Download**.
5. Restart Home Assistant.
6. **Settings > Devices & services > Add integration > Hildebrand Glow (DCC)**, and sign in with your Bright app credentials.

This fork has no GitHub releases, so HACS installs the latest commit on `main` and offers updates when `main` changes. If releases are added later, HACS switches to installing releases.
