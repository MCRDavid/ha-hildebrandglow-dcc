# Raw notes: closed upstream items (working file)

Source: api.github.com/repos/jonandel/ha-hildebrandglow-dcc/issues?state=closed (page 1, newest first), fetched 2026-12-04.

- #86 issue Gas usage 0 kWh, RuntimeError "Request failed" in glowmarkt get_readings. Closed completed 2026-10-31. 1 comment.
- #78 PR AndrewTapp: export & reactive daily sensors; Usage (today) to TOTAL; v1.5.0. Closed unmerged 2026-11-23. 6 comments.
- #77 issue "Request failed" sensor.py:174, no tariff data. v1.4.1. Closed 2026-06-11. 2 comments.
- #76 issue electricity.export request. 25 comments. Closed 2026-07-15.
- #75 issue Config flow "Invalid handler specified". Closed 2026-07-15. 1 comment.
- #74 PR octaroot export meters, export lags ~24h, reads 0 until settled. Closed unmerged 2026-03-16. 2 comments.
- #73 issue no data a day, HTTPS errors, rate limiting from retries; asks for diagnostic entity. 6 comments. Closed 2026-03-24.
- #69 issue "Request failed" logged 669 times. 4 comments. Closed 2026-02-17.
- #68, #63, #61 dependabot closed unmerged.
- #65 issue cost sensor unit GBP for Energy dashboard. 1 comment. Closed 2026-03-24.
- #62 issue gaps in API; fetch hourly for past 48h; cites ha-historical-sensor. 4 comments. Closed 2025-11-15.

## Comments batch 1 (issues/N/comments, all HTTP 200)

- #86: reporter says working again next morning. No maintainer comment. (Glow outage Oct 2026)
- #77 jonandel 2026-05-09: error means Glow web API did not return data; outages usually short, sometimes days; contact Glow support/forum.
- #75 jonandel 2026-05-09: asks whether user runs this integration or old HandyHat one.
- #73: users report Glow outage from 22 Feb 2026 (Glowmarkt status page "performance issues"); Bright app had the same gap. One user: data resumed after logging out of Bright and re-agreeing terms, then disable/enable integration. jonandel 2026-02-25: rate limit is an HA dispatcher matter; considered adaptive throttling (Kalman-filter style) but declined: events rare (~once per 9 months), degradation unknown, recovery would need to be "fairly clever".
- #69 jonandel 2026-01-26: "Request failed" = request to Glow failed. Causes: short API outage; not registered with Bright (must be redone annually, per him); other Bright setup issues. Steps: check Bright app messages, re-add integration with logging, contact HG support. 2026-01-27: "just outages against the (free) HG Web API"; plans a release that filters this error class and reports an API problem rather than an integration problem.
- #65 jonandel 2025-12-10: cost sensors are GBP monetary; rate is GBP/energy unit; standing charge monetary. Blames wrong Energy dashboard slot or old version.
- #62 jonandel 2025-11-15: fetching more often doesn't fit how HA sensors work (sensors show current state). Cautious of writing directly to DB as it bypasses HA sensor functions. 2025-11-17: tried DB approach ~1 month before summer 2025; populated history but made downstream sensors harder to keep in sync. Prefers weekly/monthly/yearly summary sensors. Reporter: API lags hours, so 23:59 daily reads under-report. Fork mentioned: root0x/ha-hildebrandglow-dcc.
- #68: superseded by #70 (dependabot), no reasoning.

## Older closed items (per_page=30 page 2; total closed = 60 incl. PRs)

- #41 jonandel issue: multiple Bright installations duplicate first installation's meters. Closed completed 2025-10-02.
- #39 issue: non 200 status on fresh install (v1.3.0). 10 comments. Closed 2025-10-07.
- #37, #36, #30, #29, #28, #26, #25 deepsource autofix style PRs; #35, #18 dependabot.
- #34 issue: v1.3.0 "Migration handler not found". 16 comments. Closed 2025-10-02. (fork PR #5 / upstream #91 addresses)
- #31 wedobetter style changes PR.
- #24 issue: broken after 1.2.5, TypeError None to timedelta. 7 comments.
- #22 jonandel PR configurable scan interval; #21 wedobetter PR configurable scan intervals (7 comments).
- #19 issue: HA 2025.8.1 breaks it (500 error).
- (from a model summary, less reliable for 30 to 18). Not yet listed: #42-#60 range, #27, #23, #20, #17 and below.

## Comments batch 2: #78, #74, #76

- #78 jonandel 2026-05-10: tested; PR creates new HA devices (3 single-sensor devices per meter) instead of adding sensors to existing meters, "breaks this". Design: meters per locale (DCC ID) for multi-location accounts; gas and electricity separate devices. Export data "only showing yesterday". 2026-05-11: DCC sourced virtual entity varies per location; each meter own device; users can disable sensors; proposes lifetime use sensor (meter reading equivalent) for Energy panel. AndrewTapp then moved work to personal fork.
- #74: no maintainer comment; DeepSource flagged reaching into protected client fields. Author: export works with 24h+ delay.
- #76 (25): jonandel: export in Glow web API v2; AndrewTapp: older meters aggregate usage+export, usage_today falls with export. Vendor reply (Hildebrand): consumption negative when exporting > importing; overnight retrieval replaces negative half-hours with the meter's stored zero; real-time export via MQTT only. jonandel 2026-05-12: export/reactive lag "over six hours"; he agreed with Jane (Hildebrand) to limit API use compared with the old HandyHat integration, to reduce server load. Released Export-and-lifetime-sensors-testing pre-release. AndrewTapp proposes Usage state_class TOTAL; jonandel 2026-05-12: TOTAL would cause the opposite error for Energy panel users; wants Hildebrand input. 2026-05-14: Jane says aggregate usage+export common on older meters; Usage now accepts only positive values; v1.6.0-beta2. [summary, less certain] proposes Usage ignores small decreases (jitter) but allows resets to 0. 2026-07-15: export in pre-release only, not released; discussion #81.

## Code checks against fork main (856caf5)

- Maintainer's Export-and-lifetime-sensors-testing (d0d3134, = v1.6.0-beta2 + const fix) floors Usage (today) at 0: `round(max(0, data), 2)` "BETA FIX: Floor negative values at zero to prevent dashboard spikes". Fork main's Usage._update_native_value is `round(data.value, 2)` with no floor (Export, Reactive, Lifetime do floor). Lost when #89's DailyTotal merged with fork PR #6. Usage stays TOTAL_INCREASING in fork (matches maintainer's rejection of TOTAL in #76 / #78).
- daily_data sums PT30M readings including negatives; hourly_statistics has no negative clamp found by grep. Root-cause candidate: clamp each half-hour at 0 (mirrors Hildebrand overnight replacement of negative half-hours with the meter's stored zero).
- Export sensors are on the existing meter device (GlowDCCSensor.device_info uses self.meter when set). Need to confirm ExportUsage gets meter assigned (self.meter = None in __init__).
- "Request failed" from pyglowmarkt RuntimeError still logged as "Unexpected exception ... Please open an issue" in daily_data, catch-up and elsewhere: maintainer planned to report these as Glow API problems (#69).

## Comments batch 3: #41, #39, #34, #24, #21, #19

- #39 jonandel 2025-09: fresh install failures were Bright setup (terms not accepted, supplier switch, Hildebrand not configured) or two installations on the account (old address) which Hildebrand support must remove. "the API has very limited error codes". Multi-hour API gaps are "upstream". 1.4.1-beta added HTTP error reporting.
- #41 multiple installations fixed in 1.4.1-beta.
- #34/#24: 1.3.0 shipped without migration code; users told to delete and re-add (history and Energy config survive); 1.3.5-beta added migration fix and "daily data sensors should not show gaps when the API fails". v1.3 changed sensors to ignore gaps to avoid breaking statistics. HA does not record unchanged values (common for gas).
- #21 (wedobetter configurable scan intervals PR): jonandel kept defaults 15 min daily / 60 min tariff; deliberately does NOT await the first data pull at load, because past API outages made the whole integration fail to load; first pull starts 5 s after load. Accepted a resubmission.
- #19: could not reproduce HA 2025.8.1 break; resolved by HA update.

## Full list, items #2 to #60 (per_page=10 pages 2 to 6; some fields from a model summary)

Issues of note: #60 gas rate not updating vs Bright (6c); #59 authentication failed (33c); #57 standing charge doubles after migrating (3c); #56 moving from HandyHat, same sensor names? (12c); #51 config via UI unsupported (2c); #49 stopped end Sept, Bright login hangs (5c); #48 migration handler not found (5c); #47 worked 2 days then cost but usage unknown (6c); #46 migration path from HandyHat (18c); #16 not refreshing after 2 h (2c); #14 setup issues, no entities, ConfigEntryNotReady, non 200 (64c); #10 data timing 3 h late, midnight reset at 01:00 (10c).
PRs of note: #15 jonandel setup robustness (create hub and sensors first, unavailable until data); #12 daily data strategy; #22 configurable scan interval (merged). Rest: dependabot and deepsource style.

## Comments batch 4: #60, #59, #57, #56, #46

- #60 jonandel 2025-11-03: gas tariff stale; his own gas data stale 4 days; logs `TypeError: float() argument ... NoneType` at current_rates.rate.value = API not returning a rate value. Closed 2025-12-10 as Glow API problems. Supplier change: Glow support must liaise so tariff reaches DCC.
- #59 (owner comments from model summary, secondhand): auth failures from ~27 Oct 2025 were Glow-side; no need to delete in HA; new Glowmarkt T&Cs may need re-accepting yearly. Users: fix was Glowmarkt password reset + website login + accept T&Cs; one needed a shorter password; status page noted unplanned auth maintenance.
- #57 jonandel 2025-10-27: P1D day data is by UTC so drifts with DST; API 30 min to 2-3 h behind; gas day reset can be late morning; "Solving it will be tricky!". 2025-10-28: will log feature request for weekly/monthly/yearly sensors. (Fork 3a addresses root cause.)
- #56/#46 jonandel Oct 2025: names gained entity prefix in v1.4 ("oversight/bug" in original); deleting integration keeps sensor data if names match; recorder short-term only ~10 days; integration only fetches from today forward; renaming old sensors possible but untested; original may break with HA deprecations. Reboot between removing HandyHat and installing avoids migration error. One user renamed old entities first and kept history.

## Comments batch 5: #14, #10, #47, #49 (parts of #14 from a model summary)

- #14 jonandel Jul-Aug 2025: several hours before some data appears after install; Hildebrand raised concern about the old five-minute polling rate. 1.1.0 leaves a sensor unknown when the API returns nothing; beta returned zero, which "isnt right" and caused downstream problems. Gas daily failure stopped all sensor creation; fix (PR #15, 1.1.5) creates hub and sensors first, unavailable until data, first pull not awaited, called "best practice" for an external API. Debug logging via configuration.yaml.
- #10 jonandel Jul 2025: lag is by design of the data chain; gas much later than electricity, gas values can change up to 8 h later; historical 30-min data at least 90 min behind. API daily use resets at UTC 00:00; he changed getdata to match Bright app across DST. Tried root0x fork with ha-historical-sensor in parallel: fills corrected data but no current state.
- #47/#49: Oct 2025 outage; Bright support: 1 Oct price change caused DCC-requested delay of daily schedules, some did not restart; data resumed 8-9 Oct. jonandel: "not a problem with the Integration - but where the data is coming from".
