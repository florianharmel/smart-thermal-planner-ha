# Smart Thermal Planner

[French documentation](../README.md) · [Dashboard API](api.md) · [Roadmap](../ROADMAP.md)

Smart Thermal Planner schedules arrival heating for one lounge. The SwitchBot is its indoor reference and the Mitsubishi outdoor unit is its local outdoor reference. Versatile Thermostat in `over_climate` mode regulates the lounge. The planner uses the public Home Assistant climate services on the virtual thermostat.

```mermaid
flowchart LR
    S[SwitchBot] --> P[Smart Thermal Planner]
    O[Mitsubishi outdoor sensor] --> P
    R[Recorder] --> P
    W[Optional weather] -.-> P
    A[Confirmed arrival] --> P
    P --> V[Versatile Thermostat]
    V --> M[MELCloud Home]
    M --> H[Mitsubishi heat pump]
```

## Installation and setup

Home Assistant Core 2026.11.3 or later is required.

1. Open **Settings → Marketplace → Add from link**. Enter `florianharmel/smart-thermal-planner-ha`, connect GitHub when prompted, and choose **Integration** if asked for the type. Open the Smart Thermal Planner repository page and select **Install**. Restart Core if Home Assistant requests it. If setup is not offered automatically, add **Smart Thermal Planner** under **Settings → Devices & services**. [Marketplace documentation](https://www.home-assistant.io/integrations/marketplace/#custom-repositories)
2. Select the registered Versatile Thermostat entity and the lounge SwitchBot temperature sensor. Select MELCloud Home’s Mitsubishi **Outdoor temperature** sensor, or select its carrier entity and enter the exact numeric attribute. The optional physical climate entity supplies availability and historical data. A local fallback sensor, an hourly weather entity, a humidity sensor and an occupancy entity are optional. [MELCloud Home documentation](https://www.home-assistant.io/integrations/melcloud_home/)
3. Check the virtual thermostat’s supported setpoint range and step. Default comfort and absence setpoints are 19 °C and 10 °C. Leave simulation enabled during commissioning. Options configure the reference heating rate, safety margin, calculation interval, sample interval, freshness, and history duration.

For manual installation, extract the component archive from a [GitHub release](https://github.com/florianharmel/smart-thermal-planner-ha/releases) into the Home Assistant configuration directory, restart Core, and add the integration under **Settings → Devices & services**.

## Schedule an arrival

Set the draft date/time, target temperature and absence temperature on the integration device, then select **Confirm arrival**. Changing the draft leaves an existing schedule in place until the next confirmation. The `schedule_arrival` action also confirms and replaces the schedule. The [native Lovelace example](../examples/lovelace.yaml) and [REST and WebSocket API guide](api.md) cover the initial dashboard workflow.

With 10 °C indoors, 2 °C outdoors, a 19 °C target, 0.8 °C/h assumed heating, and a 60-minute margin, an 8 p.m. arrival yields a calculated 7:45 a.m. start. A learned model can change that estimate. Default recalculation is every five minutes and default maximum lead time is 48 hours.

Disabling **Simulation mode** disarms the current arrival. Confirm an arrival again to enable real control. Confirmed arrivals can optionally apply the absence setpoint before heating. The thermostat holds the comfort setpoint after arrival. Cancellation defaults to preserving the current thermostat settings. The optional absence restoration reports any failed confirmation while cancelling the arrival.

## Model and troubleshooting

Recorder provides up to the configured history depth, which defaults to 30 days. Recorder retention and exclusions govern what is available. The integration aligns observed states on a UTC time grid, skips gaps and stores bounded aggregates. It refreshes learning hourly. In Options, provide previous entity IDs where applicable. When Home Assistant reports a rename while the integration is running, the integration updates its reference and retains one historical alias per primary source.

The model uses weighted medians, favoring recent episodes with similar room and outdoor temperatures. Explicit HVAC activity and the temperature response distinguish heating, cooling, holding, and fan-only periods. Without reported heating activity, a sustained rise in heating mode with a meaningful setpoint gap can contribute a low-weight observation. The documented native Air-to-Air MELCloud Home climate capabilities include mode and fan speed. Enable the heat-pump activity option only after verifying the meaning of its reports on the installation. Where occupancy is provided, occupied periods are excluded from learning. A chronological backtest uses previous episodes and the outside measurement at the start of the episode being evaluated.

Live outdoor preference is Mitsubishi, local fallback, weather, then the last local reading for up to twice the configured freshness limit. Freshness uses Home Assistant state timestamps. For numeric attributes, the entity timestamp can reflect unrelated attribute changes, so prefer a dedicated sensor. Optional hourly forecasts start from the live measurement and use a robust local bias. Without forecasts, the projection gradually drops the outdoor estimate by up to 1 °C and the confidence category is lowered.

A stale indoor report or unavailable configured climate device suspends new commands. The planner verifies reported settings and limits command retries. Changes to mode, setpoint or preset suspend automatic control until **Resume control**. A previously started session can continue after the scheduled time. An expired arrival that never started requires **Start now** or a new confirmed schedule. The target needs distinct reports within tolerance over the stabilization period. Check decision, source, temperature age and history status when troubleshooting.

To remove the integration, delete its entry in **Devices & services** and uninstall it through the **Marketplace** or remove the manually installed component. Restart Home Assistant if prompted. Deleting the entry removes planner storage. Recorder retains data under its own retention policy.

## Development and future work

Run `uv sync --no-install-project --python 3.14`, `uv run ruff check .`, `uv run ruff format --check .`, and `uv run pytest`. Reproduce the synthetic thermal trajectory with `uv run python -m simulator.thermal`. Integration tests use Home Assistant Core with temporary Recorder and simulated climate services.

GreenAlp provides house-wide consumption. Session attribution, energy and cost optimization, and the optional custom Lovelace card are roadmap items. The native dashboard example and API are available now. [Technical references](references.md)
