"""Constants for the Hildebrand Glow (DCC) integration."""

DOMAIN = "hildebrandglow_dcc"

# Virtual Entity Classifiers
ELEC_CONSUMPTION_CLASSIFIER = "electricity.consumption"
GAS_CONSUMPTION_CLASSIFIER = "gas.consumption"
ELEC_COST_CLASSIFIER = "electricity.consumption.cost"
GAS_COST_CLASSIFIER = "gas.consumption.cost"
ELEC_EXPORT_CLASSIFIER = "electricity.export"
ELEC_IMPORT_REACTIVE_CLASSIFIER = "electricity.import.reactive"
ELEC_EXPORT_REACTIVE_CLASSIFIER = "electricity.export.reactive"

# How many days back the lifetime sensors will look to fill a gap after downtime
LIFETIME_MAX_CATCHUP_DAYS = 7

# Device Types
ELECTRIC_METER = "electric_meter"
GAS_METER = "gas_meter"

# ADD THESE LINES
CONF_DAILY_INTERVAL = "daily_interval"
CONF_TARIFF_INTERVAL = "tariff_interval"
