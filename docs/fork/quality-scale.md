# HA integration quality scale status

Fork-only notes. Checked against the [quality scale rules](https://developers.home-assistant.io/docs/core/integration-quality-scale/rules) on 4 December 2026. Custom integrations cannot claim a tier officially; this tracks where the code stands. Each change below is its own fork PR, kept free of fork-only files so it can go upstream on its own once tested on David's Home Assistant.

## Bronze

| Rule | Status | Where |
| --- | --- | --- |
| action-setup, docs-actions | Exempt | No service actions. |
| appropriate-polling | Done | Catch-up throttled to 30 min (#13); daily refresh default 30 min for new installs. |
| brands | Done | Brand images in the integration folder (#3, upstream #93). |
| common-modules | Not done | Coordinators live in `sensor.py`. Left for the upstream maintainer: moving them would rewrite most of `sensor.py` and conflict with every upstream sensor change. |
| config-flow | Done | `data_description` on the sign-in form (#16). |
| config-flow-test-coverage | Done | `tests/test_config_flow.py` (#16, #17, #21). |
| dependency-transparency | Done | pyglowmarkt is open source on PyPI. |
| docs-high-level-description, docs-installation-instructions | Done | README. |
| docs-removal-instructions | Done | README "Removing the integration". |
| entity-event-setup | Exempt | Entities subscribe only to coordinators, through `CoordinatorEntity` and `async_on_remove`. |
| entity-unique-id, has-entity-name | Done | Already upstream. |
| runtime-data | Done | `entry.runtime_data` (#18). |
| test-before-configure | Done | Sign-in errors told apart by `GlowClient` (#16). |
| test-before-setup | Done | Sign-in and meter read in `async_setup_entry` (#16, #19). |
| unique-config-entry | Done | Account email as unique ID (#17). |

## Silver

| Rule | Status | Where |
| --- | --- | --- |
| action-exceptions | Exempt | No service actions. |
| config-entry-unloading | Done | Already upstream. |
| docs-configuration-parameters, docs-installation-parameters | Done | README "Integration Settings" and "Changing your Bright password". |
| entity-unavailable, log-when-unavailable | Done | `DataUpdateCoordinator` handles both. |
| integration-owner | Done | `@JonandEl` in `manifest.json` (upstream owner). |
| parallel-updates | Done | `PARALLEL_UPDATES = 0` (#24). |
| reauthentication-flow | Done | Reauth flow, also started by a rejected daily token renewal (#21). |
| test-coverage | Done | 98% with the coordinator error tests; pytest runs in CI (#24). |

## Next (Gold), not started

Entity names as `translation_key`, diagnostics, reconfigure flow, stale device removal, exception translations. Worth doing only with the upstream maintainer, as translation keys touch every sensor class.
