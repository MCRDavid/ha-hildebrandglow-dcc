# Plan: offering fork work upstream, and running the fork on its own

Written 4 December 2026, fork `main` at `822c346` (v1.5.0 plus PRs #13, #14 and #16). Upstream `main` is still `a195538` (9 October 2025).

## Short answers

- **Is one huge pull request acceptable?** No. Home Assistant core and most custom integration maintainers ask for one topic per pull request, because a small PR can be reviewed, tested and reverted on its own, and a reviewer can say yes to part of the work without saying no to all of it. Fork `main` can carry many changes; what goes upstream is cut into small single-purpose PRs. Nothing in this plan sends fork `main` upstream as one PR.
- **Can we keep improving the fork?** Yes. Fork `main` is the integration David runs and other people can install from HACS. Upstream PRs are a separate output, cut from upstream `main`, so fork work never waits on upstream.
- **Is the fork a good integration if upstream never merges anything?** Yes, once the small items in "Running standalone" are done (most are done on this branch). The one step left is publishing the v1.7.0 release, which David does.

## Rules for every upstream PR

1. Cut the branch from `upstream/main` (or from upstream's merged state of a PR it depends on), never from fork `main`.
2. One topic per PR. Code, tests and the README lines for that topic travel together.
3. Leave out fork-only material: `docs/fork/`, `PROGRESS.md`, `.github/workflows/sync-upstream.yml`, release notes, the README "About this fork" block, and the fork's `manifest.json` changes (version number, documentation and issue tracker URLs).
4. Gate: the same change must have run on David's Home Assistant from fork `main` (see the test list in `audit-2026-12-04.md`, section 6) before the upstream PR is opened.
5. Fill in upstream's PR template. Opening a PR or posting a comment upstream is public, so David approves each one before it is sent.
6. Run `pytest`, `black`, `isort` and `pylint` on the upstream branch itself, not only on fork `main`, because the code around it differs.

## What goes upstream, and in what order

### Stage 0: before anything is sent

- David's live test of fork `main` passes.
- Fork PR #14 (Cost (today) with the standing charge once per local day, merged 4 December) is tested too, since it changes #89's behaviour.
- No introductory issue: David decided on 11 December 2026 to send PRs directly, as other contributors do. Each PR description explains the change on its own.

### Stage 1: support the PRs others already opened upstream

Most of what fork `main` carries is other people's open upstream PRs, adopted unchanged with their commits intact. These are not resubmitted. Instead, after David's live test, each gets a short comment upstream with the test result (David approves each comment):

| Order | Upstream PR | Why this position |
| --- | --- | --- |
| 1 | #93 brand images, #88 README typo | Trivial, no conflicts. |
| 2 | #67 Rate and Standing charge statistics | Tiny, independent. |
| 3 | #89 accurate Energy dashboard | Largest user value; several later items build on it. |
| 4 | #91 HandyHat migration | Conflicts with #89 only on `__init__.py` imports; offer the resolution (keep both `ConfigFlow` and `DEFAULT_OPTIONS, DOMAIN` imports) in the comment. |
| 5 | Dependabot #53, #64, #66, #70 | Housekeeping, any time. |

### Stage 2: the fork's own changes, one PR each

| Order | PR | Base | Size | Notes |
| --- | --- | --- | --- | --- |
| A | Throttle DCC catch-up to once per 30 minutes per resource | `upstream/main` | Small | Rewrite of part of fork commit `c13e085` against upstream's `sensor.py` (it does not cherry-pick cleanly). Includes the README "API usage" lines on catch-up. |
| B | Renew the Glowmarkt token daily | `upstream/main` | Small | Rest of `c13e085` (`__init__.py`), plus its test. Independent of A. |
| C | Options error as a translation key | `upstream/main` | Tiny | Upstream still puts an English sentence in `errors["base"]`. |
| D | Rate as `MEASUREMENT` with no device class | After #67 | Tiny | Better as a review suggestion on #67 if it is still open; a follow-up PR only if #67 merges unchanged. |
| E1 | Export and reactive energy sensors | `upstream/main` or the maintainer's `Export-and-lifetime-sensors-testing` branch | Medium | The maintainer's own work, so say in the PR that it is their branch rebased, and offer to adjust. Keep the 1.6.0 beta unique IDs. |
| E2 | Lifetime sensors | After E1 | Medium | Mention the API cost and the "share readings" proposal. |
| E3 | Export in hourly statistics (Return to grid) | After #89 and E1 | Small | Needs #89's importer. |
| F | Cost (today) includes the standing charge once per local day (fork PR #14) | After #89 | Small | Behaviour change on top of #89, so raise it in an issue or on #89 first. |
| G | Correct the "about 10 days" PT1H comment | After #89 | Tiny | Or a review comment on #89. |
| H | Sign-in errors told apart from outages (fork PR #16), then the rest of the quality scale series (reauth, unique config entry, `runtime_data`, translated names) | After #91 | Small each | One upstream PR per fork PR; the quality scale thread already cuts them that way. |
| I | Later work: shared readings, 30 minute default | Each from `upstream/main` | Small each | One PR per item, in the order their fork threads finish and are tested. |

A, B and C can go as soon as the live test passes, because they do not depend on any upstream PR. Everything else waits for the PR it builds on; there is no point stacking PRs on unmerged upstream work.

### If upstream merges in a different shape

If upstream squashes or edits a PR the fork adopted, the daily sync will hit conflicts. Resolve by taking upstream's version of that topic and re-applying only fork-only edits on top, then rerun the tests. Record it in `PROGRESS.md`.

### If upstream stays silent

Wait about a month after the first PRs and the Stage 1 comments. If there is no response, stop opening new upstream PRs (the open ones stay available) and carry on with the fork alone. Upstream's last change to `main` was October 2025, so this is a realistic outcome.

## Running standalone

Checked on 4 December 2026:

| Item | State | Action |
| --- | --- | --- |
| HACS custom repository install | Works: `hacs.json` valid, HACS and hassfest validation pass on `main`, brand images present. | None. |
| Releases | None published yet. Without a release HACS shows the latest commit hash as the version and offers every push to `main` as an update. With releases it uses the latest release tag. | David publishes `v1.7.0` (notes ready in the project files). After that, each release is a manual GitHub release from `main`. |
| Version numbers | `1.7.0`: above upstream's released 1.4.1 and its 1.6.0 beta tags, whose features the fork includes. | Policy: semantic versioning; never reuse a version upstream has published (including its `v1.6.0-beta*` tags); bump the minor for new features, the patch for fixes; tag `vX.Y.Z` to match `manifest.json`. If upstream releases a higher version and the fork syncs it, the next fork release goes above it. |
| `manifest.json` documentation and issue tracker | Pointed at upstream, so fork users' bug reports and the "Documentation" link in HA went to upstream, which does not have the fork's features. | Changed on this branch to the fork. Excluded from upstream PRs (rule 3). |
| README install button | The HACS button opens upstream's repository, so it installs upstream, not the fork. | The fork block now has its own button. Upstream's button stays where it is so the rest of the README still matches upstream. |
| Issues, topics, Dependabot, CodeQL | Enabled. | None. |
| HACS default list | Not suitable while upstream is listed: same domain and name, so users would see two entries that replace each other. HACS lists no rule against forks, but submission needs owner approval and can take months. | Revisit only if upstream is archived or abandoned. |
| Sync from upstream | Daily workflow merges upstream `main`; fails loudly on conflicts. | Resolve as described above. |

## Sources

- HACS, "Include default repositories": https://hacs.xyz/docs/publish/include
- HACS, "General" publishing requirements and versions: https://hacs.xyz/docs/publish/start
- Upstream state: `git ls-remote` and `git log` against `jonandel/ha-hildebrandglow-dcc`, 4 December 2026. Cherry-picks of `c13e085` and `febb6ba` onto `upstream/main` both conflict, which sets the "Base" column above.
- Audit and proposals: `docs/fork/audit-2026-12-04.md`. Upstream PR review: `docs/fork/upstream-review.md`.
