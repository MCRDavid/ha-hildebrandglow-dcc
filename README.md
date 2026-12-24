# Hildebrand Glow (DCC) Integration

[![hacs_badge](https://img.shields.io/badge/HACS-Default-orange.svg?style=for-the-badge)](https://github.com/custom-components/hacs)
[![CodeFactor Grade](https://img.shields.io/codefactor/grade/github/JonandEl/ha-hildebrandglow-dcc?style=for-the-badge)](https://www.codefactor.io/repository/github/jonandel/ha-hildebrandglow-dcc)
[![DeepSource](https://deepsource.io/gh/jonandel/ha-hildebrandglow-dcc.svg/?label=active+issues&show_trend=true&token=gYN6CNb5ApHN5Pry_U-FFSYK)](https://deepsource.io/gh/JonandEl/ha-hildebrandglow-dcc/?ref=repository-badge)
[!["Buy the author A Coffee"](https://www.buymeacoffee.com/assets/img/custom_images/orange_img.png)](https://www.buymeacoffee.com/jonandel)

Home Assistant integration for energy consumption data from UK SMETS (Smart) meters using the Hildebrand Glow API.
The original from (HandyHat) of this project is now declared as abandoned, so after the local tweaks Ive been making over the last 24 months, and into the future, I decided to create my own fork, and release it.
The idea is that this new Repo will be a place where the community of users can contribute, and collectively we can improve this Integration.

> **About this fork (MCRDavid/ha-hildebrandglow-dcc).** This fork tracks [jonandel/ha-hildebrandglow-dcc](https://github.com/jonandel/ha-hildebrandglow-dcc) and adds upstream pull requests that have not been merged there yet: accurate Energy dashboard statistics (#89), migration from the HandyHat integration (#91), long-term statistics for the tariff sensors (#67), export and lifetime sensors, and the new brand images (#93). It uses the same domain, so it replaces upstream rather than sitting beside it. To install it, add `https://github.com/MCRDavid/ha-hildebrandglow-dcc` to HACS as a custom repository (type **Integration**); full steps are in [docs/fork/fork-workflow.md](docs/fork/fork-workflow.md).
>
> [![Open your Home Assistant instance and open this fork inside HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=MCRDavid&repository=ha-hildebrandglow-dcc&category=integration)
>
> Report problems with this fork in [its issue tracker](https://github.com/MCRDavid/ha-hildebrandglow-dcc/issues). How fork changes are offered upstream: [docs/fork/upstream-plan.md](docs/fork/upstream-plan.md).

Note: in order to create debugging information as the integration is setup, then you need to configure the logger (for debug) as defined below - ie BEFORE, you 'Add Integration'.
Please Note: in this version of the Integration, the devices and sensors are defined once the integration is setup (the part where you have added the integration, and then entered your Glow username and Password).  
The sensors will immediately appear as 'unavailable' for about five seconds whilst the Glow API is polled for your first set of data - the next poll is set at 30 minutes, and 60 minutes for the tariff data (see below on Integration Settings).


## Installation

### Coming from the original HandyHat integration

The original integration (by HandyHat, now abandoned) uses the same domain, so this one can be installed over it and keeps your existing sensors:

1. In HACS, remove the HandyHat repository. Do **not** delete the *Hildebrand Glow (DCC)* entry under Settings > Devices & services.
2. Install this integration as below and restart Home Assistant.

On start-up the old configuration is migrated: the usage, cost, rate and standing charge sensors keep their entity IDs, history and Energy dashboard settings. If a sensor with the new ID already exists (for example because you added this integration separately before), the old one is left alone and a warning is logged.

### Automated installation through HACS

You can install this component through [HACS](https://hacs.xyz/) to easily receive updates. Once HACS is installed, click this link:

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=jonandel&repository=ha-hildebrandglow-dcc)

<details>
  <summary>Manually add to HACS</summary>
  Visit the HACS Integrations pane and go to <i>Explore and download repositories</i>. Search for <code>Hildebrand Glow (DCC)</code>, and then hit <i>Download</i>. You'll then be able to install it through the <i>Integrations</i> pane.
</details>

### Manual installation

Copy the `custom_components/hildebrandglow_dcc/` directory and all of its files to your `config/custom_components/` directory.

## Configuration

Once downloaded, restart Home Assistant:

[![Open your Home Assistant instance and show the system dashboard.](https://my.home-assistant.io/badges/system_dashboard.svg)](https://my.home-assistant.io/redirect/system_dashboard/)

Then, add the integration:

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=hildebrandglow_dcc)


<details>
  <summary>Manually add the Integration</summary>
  Visit the <i>Integrations</i> section in Home Assistant and click the <i>Add</i> button in the bottom right corner. Search for <code>Hildebrand Glow (DCC)</code> and input your credentials. <b>You may need to clear your browser cache before the integration appears in the list.</b>
</details>

Once added, the integration will attempt to setup by taking your BRIGHT credentials, populating the device(s) and creating the sensors based upon what is configured in your account by Glow.

Each Bright account can be added once. Adding the same email address again is refused, as a second copy would double the requests to Glowmarkt and the imported statistics.

### Changing your Bright password

If you change your Bright password, or Glowmarkt stops accepting the saved one, Home Assistant shows a **Reconfigure** prompt for Hildebrand Glow (DCC) under Settings > Devices & services. Enter the new password there; the integration reloads and carries on with the same sensors and history. There is no need to delete and re-add it.

## Removing the integration

1. Go to Settings > Devices & services, open **Hildebrand Glow (DCC)**, choose the three dots menu on the account entry and **Delete**. This removes its devices and sensors.
2. If you installed it through HACS, open HACS, find *Hildebrand Glow (DCC)*, choose **Remove**, then restart Home Assistant. For a manual install, delete `custom_components/hildebrandglow_dcc` and restart.
3. The imported hourly statistics (`hildebrandglow_dcc:...`) stay in the recorder, so past Energy dashboard data is kept after removal. Take them out of the Energy dashboard settings if you no longer want them shown.

## Upgrading

Let HACS download the new version and restart Home Assistant. Settings and sensors are carried over, so there is normally no need to delete and re-add the integration. Only do that if the integration reports errors after the restart: delete the 'Hildebrand Glow (DCC)' hub from Settings > Devices & services, restart, then add the integration again.

### Upgrading to 1.7.0

- **Cost (today) now includes the standing charge exactly once a day.** Before, it was included once a day in winter but twice during British Summer Time. The cost without the standing charge is in its `cost_without_standing_charge` attribute (see [Sensors](#sensors)).
- New **hourly statistics** for the Energy dashboard. Switch the Energy dashboard to them and remove the *Usage (today)* and *Cost (today)* sensors from it, see [Hourly statistics](#hourly-statistics-energy-dashboard).
- New export and lifetime sensors, if your account has them.
- Rate and Standing charge now keep long-term statistics. Rate is recorded as a measurement (mean, min and max) in GBP/kWh.

If you are upgrading from a version before 1.4, or indeed from the original Integration Repo, then you will note the sensor names will be changed - this is due to the sensors now have the device name added, for those users that have more than one 'installation'.  Where the sensor names change, your old sensors will remain (but eventually be orphaned by Home Assistant onec they get 'stale').  You may have to investigate and adjust any historic use for example, if you wish to keep long term stats.

## Sensors

Once you've authenticated, the integration will automatically set up the following sensors for each of the smart meters on your account:

- Usage (Today) - Consumption today (kWh)
- Cost (Today) - Cost of today's consumption plus today's standing charge (GBP). Attributes: `cost_without_standing_charge` and `standing_charge`
- Standing Charge* - Current daily standing charge (GBP)
- Rate* - Current tariff (GBP/kWh)

The usage and cost sensors count from local midnight. They only show what has reached the DCC so far, which is often several hours behind; use the [hourly statistics](#hourly-statistics-energy-dashboard) for accurate history.

Cost (Today) is worked out as the cost of today's half-hourly usage plus the standing charge from your tariff, added once per day. Before 1.7.0 it used Glow's daily totals, but those days run from midnight UTC, so during British Summer Time each local day spanned two of them and the standing charge was counted twice. If your meter has no tariff in Glow, Cost (Today) is unavailable and Home Assistant shows a repair (see [No tariff in the Bright app](#no-tariff-in-the-bright-app)).

*The standing charge and rate sensors are disabled by default as they are less commonly used. Before enabling them, check that the Bright app shows your tariff. If Glow has no tariff for the meter, or sends one without a rate or standing charge, these sensors show as unavailable.

### Export (solar and battery)

If your Glow account has export data for your electricity meter (check the Bright app), the integration also adds these to the electricity meter:

- Export (Today) - Electricity exported to the grid today (kWh)
- Reactive import (Today) and Reactive export (Today)* - Reactive energy (kvarh), disabled by default

Some meters that export report usage net of export, so a half-hour of usage can arrive below zero until Hildebrand's overnight processing replaces it with zero. The integration counts those half-hours as zero straight away, so Usage (today), the lifetime sensors and the hourly statistics never go down. Cost is left as reported, since a half-hour can genuinely cost less than nothing on tariffs such as Octopus Agile.

### Lifetime sensors

Each electricity and gas meter also gets a Usage (cumulative rolling) sensor, and export gets an Export (cumulative rolling) sensor. These keep adding up and never reset at midnight, so they behave like a meter reading, for example for utility meters, automations or long-term graphs.

For the Energy dashboard, use the [hourly statistics](#hourly-statistics-energy-dashboard) instead: they put each reading in the hour it belongs to. Don't add both, or energy will be counted twice.

- They start counting from the day before they are first added, so they will not match the reading on your meter.
- Yesterday's figure keeps updating throughout today, so readings that reach the DCC late are still counted.
- They are kept across restarts. If Home Assistant is offline, missed days are filled in for up to 7 days.
- They share the readings request that Usage (today) makes, so they add no extra API calls.

If the data being shown is wrong, check the Bright app first. If it is also wrong there, you will need to contact your supplier and tell them to fix the data being provided to DCC Other Users, as Bright is one of these.

## Integration Settings

Once the integration is running, there is an options (settings 'cog') next to the 'Hildebrand Glow (DCC)' Hub - this lets you change the frequency at which the integration pulls the data.  The daily refresh can't be set below 15 minutes, nor the tariff refresh below 30. Hildebrand raised concerns about the five minute polling early versions allowed, and the data doesn't change that often. If an older install was set lower, the integration uses the minimum and logs a warning until you change the setting.
- Daily usage and cost refresh (default 30 minutes, minimum 15): the usage data from your meter (ie readings), which is updated at most every 30 minutes on the DCC, and usually only once a day. Also sets how often the lifetime sensors refresh. Earlier installs keep the value they were set up with (15 minutes for most); change it here if you want the lighter default.
- Tariff refresh (default 60 minutes, minimum 30): the daily standing charge and rate. Unless you are on a complex tariff, this will be mainly static for days. Also used to add the standing charge to Cost (today).
- Hourly statistics refresh (default 60 minutes, minimum 15): how often the hourly statistics are updated.
- Hourly statistics lookback (default 72 hours, 24 to 240): how far back each refresh re-reads. Readings that reach the DCC later than this are not picked up.
- Hourly statistics backfill (default 30 days, up to 400): how much history to import the first time. If you raise it later, the extra days are imported on the next refresh. The DCC keeps about 13 months.
  
Please note: Do not set these intervals too short, as the data is only updated on the DCC (at very best) every 30 minutes or so. Shorter intervals add load on the Glow API without giving you fresher data.

### API usage

Hildebrand does not publish a rate limit for the Glowmarkt API, so the integration follows the guidance it does give:

- It asks Glow to fetch missing readings from the DCC (a "catch-up") at most once every 30 minutes per meter resource, as Hildebrand recommends, however short the refresh interval.
- Each request stays within the documented maximum range (10 days of half-hourly data, 31 days of hourly data). The hourly statistics request at most 10 days at a time, pausing one second between requests and backing off on errors or HTTP 429.
- Glow sign-in tokens expire after 7 days, so the integration signs in again once a day.
- The "(today)" and "(cumulative rolling)" sensors for a meter share one half-hourly readings request per refresh, rather than each reading today's data separately.

With the default settings, one electricity and one gas meter with cost data make about 22 requests an hour (about 530 a day). An export meter adds about 5 an hour. The Rate and Standing charge sensors add nothing extra, as they share the tariff refresh Cost (today) uses. The reactive energy sensors add about 4 an hour each. With the older 15 minute daily refresh it is about 30 an hour. The first hourly statistics import makes 3 or 4 requests per statistic for the default 30 day backfill.

## Hourly statistics (Energy dashboard)

Smart meter readings reach the DCC, and so Glow, hours after they were taken (often 4 or more hours, sometimes a whole day). A sensor that shows "today so far" can't record that correctly: data that arrives after midnight is lost, and data that arrives late is booked to the hour it arrived rather than the hour you used it.

So the integration also writes **hourly long-term statistics** straight into Home Assistant's recorder, back-dated to the hour each reading belongs to. Every refresh re-reads the last 72 hours (configurable) and rewrites them, so hours that were missing are filled in once their data arrives. On first setup it backfills 30 days (configurable).

One statistic is created per meter resource:

| Statistic | Unit |
| --- | --- |
| `hildebrandglow_dcc:electricity_consumption_<resource id>` | kWh |
| `hildebrandglow_dcc:electricity_consumption_cost_<resource id>` | GBP |
| `hildebrandglow_dcc:gas_consumption_<resource id>` | kWh |
| `hildebrandglow_dcc:gas_consumption_cost_<resource id>` | GBP |
| `hildebrandglow_dcc:electricity_export_<resource id>` (only if you export) | kWh |

They are named after the meter, e.g. "Smart electricity meter usage" and "Smart electricity meter cost". They are statistics, not entities, so they don't appear in the entity list. You can find them under Developer tools → Statistics. Cost here is the usage cost only, without the standing charge, as the Energy dashboard prices energy per kWh. Home Assistant is adding a "Fixed costs" setting to the Energy dashboard (not released as of December 2026); once it is available, you can point it at the Standing charge sensor.

### Using them in the Energy dashboard

[![Open your Home Assistant instance and show your Energy configuration panel.](https://my.home-assistant.io/badges/config_energy.svg)](https://my.home-assistant.io/redirect/config_energy/)

1. Under **Electricity grid → Grid consumption**, add *Smart electricity meter usage*. For the cost, choose *Use an entity tracking the total costs* and pick *Smart electricity meter cost*.
2. If you export electricity, under **Electricity grid → Return to grid**, add *Smart electricity meter export*.
3. Under **Gas consumption**, add *Smart gas meter usage* with *Smart gas meter cost*.
4. Remove the *Usage (today)* and *Cost (today)* sensors from the Energy dashboard if they're there, or energy will be counted twice. The same goes for the *(cumulative rolling)* sensors.

The newest hours appear a few hours late, as the data reaches the DCC. Hours without data yet are left blank rather than shown as zero.

The Usage (today) and Cost (today) sensors are still there for display. They are not recommended for the Energy dashboard.

## Troubleshooting

This integration reads the same data as the Bright app, from Hildebrand's free Glowmarkt API. Most problems start there rather than in Home Assistant, so before opening an issue, work through these checks.

**The sensors are unavailable and the log says "Glowmarkt did not return ...".** Glowmarkt answered with an error or not at all. The message is logged once, the sensors show as unavailable, and a second message is logged when Glowmarkt recovers. This usually clears by itself. If it lasts, check whether the Bright app shows your data. Hildebrand has no status page; outages are announced on the [Glowmarkt forum](https://forum.glowmarkt.com).

**The Bright app shows nothing either.** The problem is with your Glow or Bright account or your meter's data, not this integration. Contact Hildebrand support through the Bright app or the forum.

**Sign-in fails, or Home Assistant asks you to sign in again.**
- Open the Bright app and accept any new terms. Users and the previous maintainer report that Bright asks for this again from time to time (roughly yearly), and the API rejects the account until you do.
- Reset your password on the Glowmarkt website and check that you can sign in there, then use the new password in Home Assistant. One user found a long password was rejected and a shorter one worked.

**Sensors appear for an old address, or for meters you no longer have.** The integration sets up every meter on the Glow account. Ask Hildebrand support to remove the old installation from your account.

**The rate or standing charge is wrong after a supplier switch or a price change.** Tariffs come from your supplier through the DCC, not from this integration or from Hildebrand. They can take a while to appear after a change, and some suppliers never send them.

**Today's figures look low or late.**
- Electricity readings often reach the DCC several hours late. Gas is usually later, and a gas reading can still change up to about eight hours after it first appears.
- Export readings are typically six hours or more behind.
- The [hourly statistics](#hourly-statistics-energy-dashboard) fill these hours in as they arrive, so the Energy dashboard catches up even when the "today" sensors lag.

If none of these fit, turn on debug logging (below) and open an issue with the log.

### No tariff in the Bright app

If Glow has no tariff for a meter, Home Assistant shows a repair under **Settings > System > Repairs** saying so. Usage readings and the usage statistics are not affected. Until a tariff appears:

- Rate, Standing charge and Cost (Today) show as unavailable. Without a tariff Glow prices every half-hour at zero, so a cost of £0.00 would look real but mean nothing.
- No cost statistics are imported for the Energy dashboard. Once a tariff appears, the cost history is backfilled like a first setup.

To fix it, add your tariff in the Bright app. On a time of use tariff, one user found that the app would not save a base rate of 0p, but did save a tiny one such as 0.00000001p, and then accepted the time of use rates. If the app still does not save it, contact Hildebrand support, who can check the tariff on your account. The repair clears by itself the next time the integration reads a tariff (every 60 minutes by default, see the tariff refresh setting).

If you get costs some other way, for example from your supplier's own integration, you can ignore the repair: choose **Ignore** on it and the integration carries on as before.

### Time of use (off-peak) tariffs

Once your off-peak rates are set in the Bright app, Glow prices each half-hour at the rate for that time, and the cost statistics use those prices. On one two-rate tariff:

- The new rates took effect from the day they were entered. Earlier days kept the old flat rate.
- The off-peak costs showed in Home Assistant about a day and a half later, when that day's readings arrived.
- The Rate sensor switched between the two rates by itself. It follows the tariff refresh, so with the default setting it can change up to an hour late. The costs do not depend on it.

## Debugging

To debug the integration, add the following to your `configuration.yaml`, and if you want to see the debug information as the Integration is setup, you will need to add this BEFORE clicking 'add integration'.

```yaml
logger:
  default: warning
  logs:
    custom_components.hildebrandglow_dcc: debug
```
Please Note: This Integration uses a (recent in 2025) best practice to Setup the Integration, ensuring the first call to the API verifying the resources, and creating the sensors, but does not then wait for the data in the sensors to be populated.  The first call of the data population is delayed for five seconds after successful Integration Setup.


## Development

To begin, it is recommended to create a virtual environment to install dependencies:

```bash
python -m venv dev-venv
. dev-venv\Scripts\activate
```

You can then install the dependencies that will allow you to develop:
`pip3 install -r requirements-dev.txt`

This will install `black`, `homeassistant`, `isort`, `pyglowmarkt`, `pylint` and `pytest-homeassistant-custom-component`.

### Tests

```bash
pytest
```

The tests cover building hourly statistics (late data, gaps, clock changes, pence to pounds), the importer against a real recorder (backfill, restarts, failed polls), Glowmarkt retries and back-off, catch-up throttling and token renewal, export and lifetime sensors, negative half-hours on export meters, HandyHat migration, the config, options and reauth flows (including sign-in errors and duplicate accounts), and setting up the integration with a fake client. They run on every pull request.

### Code Style

This project makes use of black, isort and pylint to enforce a consistent code style across the codebase.

## Credits

Thanks go to:

- The Hildebrand API [documentation](https://docs.glowmarkt.com/GlowmarktAPIDataRetrievalDocumentationIndividualUserForBright.pdf) and [Swagger UI](https://api.glowmarkt.com/api-docs/v0-1/resourcesys/).

- The [original project](https://github.com/HandyHat/ha-hildebrandglow) from which this project is forked.

- All of the contributors and users, without whom this integration wouldn't be where it is today.
