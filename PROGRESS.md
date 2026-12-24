# Progress log

Fork-only file. See `docs/fork/fork-workflow.md` for how the fork is kept mergeable.

## 2026-12-04

- Added `upstream` remote (jonandel/ha-hildebrandglow-dcc). Fork `main` was already identical to upstream `main` (`a195538`).
- Reviewed upstream open issues and PRs: `docs/fork/upstream-review.md`.
- Added daily `Sync upstream` workflow and fork workflow / install notes.
- Checked Home Assistant (2026.12.0): integration not installed, no config entries, HACS (Marketplace) running with GitHub connected.
- David enabled Issues and topics on the fork. HACS validation now passes 10 of 10 once brand images are present.
- Merged into fork `main` (merge commits, so upstream commit SHAs are kept for upstreaming):
  - PR #3: brand images in `custom_components/hildebrandglow_dcc/brand/`, README typo (upstream #93, #88), dev dependency bumps.
  - PR #4: upstream #89, accurate Energy dashboard (PT30M daily totals, hourly statistics, `last_reset` on Cost today). Cost today excludes the standing charge, as upstream.
  - PR #5: upstream #91, HandyHat config entry migration.
  - PR #2: upstream #67, long-term statistics for Rate and Standing charge.
  - Dependabot #7, #8, #9 (actions/checkout 7, black 26.10.1, isort 9.0.2).
- Pending: PR #6 (export, reactive and lifetime sensors), dependabot #10 (pylint 4.1.5, fixes a security alert), first fork release.
- Merged PR #6 (export, reactive and lifetime sensors), dependabot #10 (pylint 4.1.5) and PR #1 (fork docs).
- Bumped manifest to 1.5.0 for the first fork release `v1.5.0`. Chosen to sit above upstream's released 1.4.x and below its 1.6.0 betas, so the fork never claims an upstream version number it does not match.
- Audited docs, Glow API use and merged changes: `docs/fork/audit-2026-12-04.md` (branch `claude/project-thread-7176fv`). Fixes: DCC catch-up at most every 30 minutes per resource, daily Glowmarkt token renewal, translated options error, README brought up to date for 1.5.0. 61 tests pass. Needs testing on David's install before anything goes upstream.
- Cost (today) now includes the standing charge once per local day (usage cost from half-hourly readings plus the tariff's standing charge), with `cost_without_standing_charge` attribute. Root cause of the old BST double count documented in the audit, section 3a. David chose this approach.
- Changed the first fork release from 1.5.0 to 1.7.0 (not yet published). Upstream never released 1.5.0, but its 1.6.0 betas carry the export and lifetime sensors this fork already includes, so the fork's version must sort above 1.6.0. 1.7.0 also leaves 1.6.0 free for upstream's own final release.
- Default daily refresh for new installs changed from 15 to 30 minutes (branch `claude/project-thread-0fzfoj`). Existing entries keep their saved interval. Catch-up throttle given 30 s tolerance, since HA can fire a coordinator refresh up to a second early, which would otherwise skip every other catch-up at a 30 minute interval. Default load falls from about 38 to about 26 requests an hour for electricity and gas.
- Lifetime sensors share the daily coordinator's PT30M readings request (one request per resource per refresh), cutting about 4 requests an hour for electricity and gas at the new 30 minute default (26 to 22; 8 at 15 minutes), and 2 more with export. Fixed the PT1H "about 10 days" comment. Branch `claude/project-thread-3xkofm`, tests pass after merging main. Needs testing on David's install.
- Glowmarkt failures reported as outages (branch `claude/project-thread-b2u1vb`, closed review section 3 items 2 and 3). pyglowmarkt's `RuntimeError("Request failed")` and network errors now raise a one-line `UpdateFailed` naming Glowmarkt and its forum (no traceback, no "open an issue"); sensors go unavailable instead of silently keeping the last value; real bugs still reach the coordinator with a traceback. Rate and Standing charge become unavailable instead of crashing when Glowmarkt omits a value (upstream #60). README troubleshooting section added. No repair issue for outages: HA repairs are for problems the user can fix, and an outage is not one.
- HA quality scale, Bronze and Silver gaps closed one PR each: sign-in errors told apart and config flow tests (#16), one entry per account (#17), `runtime_data` (#18), meters read during setup with retry (#19), reauth flow (#21), `PARALLEL_UPDATES` and pytest in CI (#24), coordinator error tests taking coverage from 91% to 98% (#25), README removal and password change docs (#27). Status per rule: `docs/fork/quality-scale.md`. common-modules left for upstream. All need testing on David's install before going upstream.
- Raised the option minimums (closed upstream review, item 4; Hildebrand objected to 5 minute polling in upstream #14): daily refresh at least 15 minutes, tariff at least 30. Entries saved lower are raised at load with a warning. Branch `claude/project-thread-0fzfoj`.
- Usage (today), lifetime sensors and hourly statistics now count each negative half-hour of energy as zero (export meters that report net usage), matching Hildebrand's overnight processing. Hourly statistics now read PT30M so each half-hour is floored on its own; same 10 day chunks, so no extra requests. Cost is not floored. Branch `claude/project-thread-3sem4p`. Needs a live test on David's install before going upstream.

## 2026-12-11

- Development resumed: readings reach Glow again. David installed the upstream integration; he cannot save a tariff in the Bright app.
- Missing tariff handled as a normal state (branch `claude/project-thread-2q0ah9`): pyglowmarkt's UnboundLocalError (empty tariff list) no longer fails the tariff update or logs an ERROR. Rate and Standing charge are unavailable, Cost (today) has no standing charge, and a non-fixable WARNING repair issue per meter explains how to add a tariff and clears itself once one appears (removed on unload too). README section "No tariff in the Bright app". Needs a live test on David's install.
- Wrote `docs/fork/upstream-plan.md`: upstream offered as small single-purpose PRs cut from `upstream/main`, in a set order, each tested on David's HA first; fork runs standalone if upstream never merges. Pointed `manifest.json` documentation and issue tracker at the fork and added a fork HACS button to the README fork block.
- 2026-12-11: David chose not to open an introductory upstream issue; upstream PRs go straight to jonandel as small single-topic PRs, each after the live test on David's HA. David authorised auto-merging fork PRs from now on.
- Fork installed on David's HA via HACS (custom repository, branch main) at 08:14. Repair issue shows for the electricity meter, no tariff errors logged, 30-day backfill wrote usage matching E.ON Next's figures exactly. Glowmarkt data currently ends 8 Dec 23:00.
- Confirmed on David's install that without a tariff Glowmarkt's electricity cost is zero for every half-hour. Cost (today) is now unavailable while the meter has no tariff, and cost statistics wait until a tariff is known, then backfill. Tariff coordinator tracks `has_tariff` (unknown until first good read, unchanged by outages).

## 2026-12-21

- Merged dependabot PR #38 (pylint 4.2.0).
- Release tidy-up for v1.7.0: README upgrade section renamed from 1.5.0 to 1.7.0, lifetime sensor API note corrected, the missing tariff repair now links to this fork's README (upstream's has no such section), and a tip for saving a time of use tariff in the Bright app.
- Off-peak electricity cost: hourly cost statistics are Glowmarkt's own `.cost` readings, only converted from pence. Glowmarkt prices every half-hour at the flat day rate, so the integration is not dropping the off-peak rate. David has now entered time of use rates in Bright. A forced re-read of 10 days at 22:42 still returned flat costs; to be checked again once new readings are priced.

## 2026-12-24

- Off-peak costs confirmed on David's install, with no code change: Glowmarkt prices 21 and 22 December at 6.5p from 00:00 to 06:00 and 34.49p otherwise, matching E.ON hour by hour. 13 to 20 December stayed at the flat rate when re-read, so past days were not repriced. The Rate sensor switched to 0.065 at 00:17 and back at 06:17. README section "Time of use (off-peak) tariffs" added.
- Glowmarkt answered readings requests with HTTP 500 overnight on 22 and 23 December until about 09:00. Statistics filled in afterwards.
