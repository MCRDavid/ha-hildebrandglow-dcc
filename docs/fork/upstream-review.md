# Upstream review: jonandel/ha-hildebrandglow-dcc

Reviewed 4 December 2026. Upstream `main` is at `a195538` (9 October 2025), and this fork's `main` matches it exactly.

## Sources and gaps

- Open issues and open pull requests were read from the GitHub web pages.
- Pull request diffs were read with `git fetch upstream refs/pull/*/head`.
- **Not read:** closed issues and the 35 closed pull requests. GitHub's API was not available to this session and the closed list pages could not be fetched. They are history only, so nothing below depends on them.
- PR #93, #88 and #64 pages could not be loaded; their diffs were read from git instead.

## Release state upstream

- `manifest.json` says `1.4.1`. Upstream has never used 1.5.0.
- Upstream's 1.6.0 betas: `v1.6.0-beta` (7fc699c) and `v1.6.0-beta2` (009a67d) are commits on the `Export-and-lifetime-sensors-testing` branch. `v1.6.0-beta3` is the only GitHub prerelease (15 May 2026), but its tag points at `main` (a195538), so it installs 1.4.1 code. The branch's final commit (d0d3134) has no tag. All of the branch's features are in the fork via PR #6. Its stray copies of integration files at the repository root were not ported, as HA never loads them.
- Branch `Export-and-lifetime-sensors-testing` (last commit 15 May 2026) holds 4 unmerged commits: electricity export sensors and lifetime sensors. It has no open PR.

## Open pull requests

| PR | Author | What it does | Size | Notes |
|---|---|---|---|---|
| #93 | reedy | Adds `brand/` icon and logo images | 4 binary files | Needed for the new HA brand handling. Low risk. |
| #91 | ViktorBarzin | Migrates old HandyHat config entries and unique IDs so history survives | 7 files, +205/-27, adds tests | Says it conflicts with #89 on one import. |
| #90 | charliec-code | Sets `last_reset` on Cost (today) to stop negative Energy dashboard costs (fixes #71) | 1 file, +9/-1 | Untested live. Overlaps with #89. |
| #89 | henrysearle | Sums PT30M readings for daily totals, sets `last_reset` on cost, adds self-correcting hourly statistics for late DCC data, new options | 17 files, +1695/-58, adds tests | Breaking: Cost (today) drops the standing charge. Supersedes #85 and covers #90. |
| #88 | toneepayne-png | README typo fix ("a an") | 1 line | Trivial. |
| #85 | jameshoweee | Switches daily cost query from P1D to PT30M | 1 file, +15/-18 | Superseded by #89. |
| #70 | dependabot | black 25.9.0 to 26.1.0 | dev only | |
| #67 | DigitallyRefined | Adds device and state class to rate and standing charge sensors for long-term stats | 1 file, +3/-1 | Small, independent. |
| #66 | dependabot | pylint 3.3.8 to 4.0.4 | dev only | |
| #64 | dependabot | actions/checkout 5 to 6 | CI only | |
| #53 | dependabot | isort 6.0.1 to 7.0.0 | dev only | |

## Open issues

| Issue | Summary | Related PR |
|---|---|---|
| #84 | First reading after the daily reset is dropped by HA's utility meter helper | None. Partly helped by `last_reset` work in #89/#90. |
| #83 | Standing charge counted twice; "No tariff data received" in debug log | #89 removes standing charge from Cost (today). |
| #82 | Usage in Bright app does not match HA | Possibly #85/#89 (daily totals from PT30M). |
| #71 | Energy dashboard costs negative and mismatched | #90, #89 |

## Status in this fork (4 December 2026)

| Upstream | Fork PR | State |
|---|---|---|
| #93 branding, #88 typo | #3 | Merged |
| #89 (includes #85, #90) | #4 | Merged |
| #91 | #5 | Merged |
| #67 | #2 | Merged |
| Export-and-lifetime-sensors-testing branch | #6 | Open |
| Dependabot #53, #64, #66, #70 | #3, #7, #8, #9, #10 | Merged or open in fork |

## Suggested separate pieces of work

1. **Energy dashboard accuracy**: adopt #89 (which includes #85 and #90's fix). Biggest change, most user value, closes or helps #71, #82, #83, #84.
2. **HandyHat migration**: adopt #91, resolving its import conflict with #89.
3. **Long-term stats for rate sensors**: adopt #67.
4. **Export and lifetime sensors**: finish upstream's `Export-and-lifetime-sensors-testing` branch.
5. **Housekeeping**: #93 branding, #88 README typo, dependabot bumps #53, #64, #66, #70.
