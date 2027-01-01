"""Tests for the MelView climate entity."""

from collections.abc import Callable
from datetime import timedelta
import logging
from typing import Any

from aiohttp import ClientError
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.climate import (
    ATTR_CURRENT_TEMPERATURE,
    ATTR_FAN_MODE,
    ATTR_FAN_MODES,
    ATTR_HVAC_ACTION,
    ATTR_HVAC_MODE,
    ATTR_HVAC_MODES,
    ATTR_MAX_TEMP,
    ATTR_MIN_TEMP,
    ATTR_SWING_HORIZONTAL_MODE,
    ATTR_SWING_HORIZONTAL_MODES,
    ATTR_SWING_MODE,
    ATTR_SWING_MODES,
    ATTR_TARGET_TEMP_HIGH,
    ATTR_TARGET_TEMP_LOW,
    ATTR_TARGET_TEMP_STEP,
    DOMAIN as CLIMATE_DOMAIN,
    SERVICE_SET_FAN_MODE,
    SERVICE_SET_HVAC_MODE,
    SERVICE_SET_SWING_HORIZONTAL_MODE,
    SERVICE_SET_SWING_MODE,
    SERVICE_SET_TEMPERATURE,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_SUPPORTED_FEATURES,
    ATTR_TEMPERATURE,
    STATE_OFF,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .conftest import LOCAL_IP, NEW_LOCAL_IP, MelViewApi, reauth_started, setup_entry

CLIMATE = "climate.ducted_ac"


async def call(hass: HomeAssistant, service: str, **data: Any) -> None:
    """Call a climate action on the test entity."""
    await hass.services.async_call(
        CLIMATE_DOMAIN, service, {ATTR_ENTITY_ID: CLIMATE, **data}, blocking=True
    )


async def test_state(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """The unit's settings are shown on the entity."""
    state = hass.states.get(CLIMATE)

    assert state.state == HVACMode.HEAT
    assert state.attributes[ATTR_CURRENT_TEMPERATURE] == 21.5
    assert state.attributes[ATTR_TEMPERATURE] == 20
    assert state.attributes[ATTR_FAN_MODE] == "medium"
    assert state.attributes[ATTR_FAN_MODES] == ["low", "medium", "high", "Max", "auto"]
    assert state.attributes[ATTR_HVAC_MODES] == [
        HVACMode.AUTO,
        HVACMode.HEAT,
        HVACMode.COOL,
        HVACMode.DRY,
        HVACMode.FAN_ONLY,
        HVACMode.OFF,
    ]
    assert state.attributes[ATTR_MIN_TEMP] == 17
    assert state.attributes[ATTR_MAX_TEMP] == 28
    assert state.attributes[ATTR_TARGET_TEMP_STEP] == 0.5
    assert state.attributes.get(ATTR_HVAC_ACTION) is None
    assert (
        state.attributes[ATTR_SUPPORTED_FEATURES]
        & ClimateEntityFeature.TARGET_TEMPERATURE
    )


@pytest.mark.parametrize(
    ("caps", "modes"),
    [
        (
            {"hasautomode": 0},
            [HVACMode.HEAT, HVACMode.COOL, HVACMode.DRY, HVACMode.FAN_ONLY],
        ),
        (
            {"hasdrymode": 0},
            [HVACMode.AUTO, HVACMode.HEAT, HVACMode.COOL, HVACMode.FAN_ONLY],
        ),
        ({"hascoolonly": 1}, [HVACMode.COOL, HVACMode.DRY, HVACMode.FAN_ONLY]),
        # Flags the unit does not report leave every mode in
        (
            {"hasautomode": None, "hasdrymode": None, "hascoolonly": None},
            [
                HVACMode.AUTO,
                HVACMode.HEAT,
                HVACMode.COOL,
                HVACMode.DRY,
                HVACMode.FAN_ONLY,
            ],
        ),
    ],
)
async def test_modes_from_capabilities(
    hass: HomeAssistant,
    melview_api: MelViewApi,
    config_entry: MockConfigEntry,
    caps: dict[str, int | None],
    modes: list[HVACMode],
) -> None:
    """Only the modes the unit has are offered; None means the flag is missing."""
    for key, value in caps.items():
        if value is None:
            del melview_api.caps[key]
        else:
            melview_api.caps[key] = value
    await setup_entry(hass, config_entry)

    assert hass.states.get(CLIMATE).attributes[ATTR_HVAC_MODES] == [
        *modes,
        HVACMode.OFF,
    ]


async def test_state_off(
    hass: HomeAssistant, melview_api: MelViewApi, config_entry: MockConfigEntry
) -> None:
    """A unit that is off shows as off."""
    melview_api.unit["power"] = 0
    await setup_entry(hass, config_entry)

    state = hass.states.get(CLIMATE)
    assert state.state == STATE_OFF
    assert state.attributes[ATTR_HVAC_ACTION] == HVACAction.OFF


@pytest.mark.parametrize(
    ("unit", "action"),
    [
        ({"setmode": 1, "standby": 1}, HVACAction.PREHEATING),
        ({"setmode": 7}, HVACAction.FAN),
        ({"setmode": 3}, None),
    ],
)
async def test_hvac_action(
    hass: HomeAssistant,
    melview_api: MelViewApi,
    config_entry: MockConfigEntry,
    unit: dict[str, int],
    action: HVACAction | None,
) -> None:
    """Pre-heating and fan-only are reported; other actions are not known."""
    melview_api.unit.update(unit)
    await setup_entry(hass, config_entry)

    assert hass.states.get(CLIMATE).attributes.get(ATTR_HVAC_ACTION) == action


async def test_fan_only_mode(
    hass: HomeAssistant, melview_api: MelViewApi, config_entry: MockConfigEntry
) -> None:
    """Fan-only mode has no target temperature or temperature range."""
    melview_api.unit["setmode"] = 7
    await setup_entry(hass, config_entry)

    state = hass.states.get(CLIMATE)
    assert state.state == HVACMode.FAN_ONLY
    assert not (
        state.attributes[ATTR_SUPPORTED_FEATURES]
        & ClimateEntityFeature.TARGET_TEMPERATURE
    )
    assert state.attributes[ATTR_MIN_TEMP] == 7
    assert state.attributes[ATTR_MAX_TEMP] == 35


async def test_unknown_fan_code(
    hass: HomeAssistant,
    melview_api: MelViewApi,
    init_integration: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A fan code the unit does not support has no fan mode and is warned about once."""
    coordinator = init_integration.runtime_data.coordinators[0]
    melview_api.unit["setfan"] = 4

    await coordinator.async_refresh()
    await coordinator.async_refresh()

    assert hass.states.get(CLIMATE).attributes[ATTR_FAN_MODE] is None
    [record] = [
        record
        for record in caplog.records
        if "reported fan speed code" in record.getMessage()
    ]
    assert record.levelno == logging.WARNING
    assert record.getMessage() == (
        "Unit Ducted AC reported fan speed code 4, which is not one of its known "
        "speeds. Please raise an issue with a diagnostics download attached: "
        "https://github.com/jz-v/ha-melview#reporting-issues"
    )


async def test_missing_fan_code(
    hass: HomeAssistant,
    melview_api: MelViewApi,
    config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A unit that reports no fan code has no fan mode, without a warning."""
    del melview_api.unit["setfan"]
    await setup_entry(hass, config_entry)

    assert hass.states.get(CLIMATE).attributes[ATTR_FAN_MODE] is None
    assert "fan speed code" not in caplog.text


async def test_unknown_fanstage(
    hass: HomeAssistant,
    melview_api: MelViewApi,
    config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A fanstage the integration does not know gets three speeds and a warning."""
    melview_api.caps["fanstage"] = 9
    await setup_entry(hass, config_entry)

    assert hass.states.get(CLIMATE).attributes[ATTR_FAN_MODES] == [
        "low",
        "medium",
        "high",
        "auto",
    ]
    assert (
        "Unit Ducted AC reports fanstage 9, which this integration does not know, "
        "so it is given the low, medium and high speeds. Please raise an issue "
        "with a diagnostics download attached: "
        "https://github.com/jz-v/ha-melview#reporting-issues"
    ) in caplog.text


async def test_no_fan_control(
    hass: HomeAssistant,
    melview_api: MelViewApi,
    config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A unit with fanstage 0, like an air-to-water unit, has no fan modes."""
    melview_api.caps.update(fanstage=0, hasautofan=0)
    melview_api.unit["setfan"] = 0
    await setup_entry(hass, config_entry)

    state = hass.states.get(CLIMATE)
    assert not state.attributes[ATTR_SUPPORTED_FEATURES] & ClimateEntityFeature.FAN_MODE
    assert ATTR_FAN_MODE not in state.attributes
    assert ATTR_FAN_MODES not in state.attributes
    assert "fan speed code" not in caplog.text


@pytest.mark.parametrize(
    ("service", "data", "commands"),
    [
        (SERVICE_TURN_ON, {}, ["PW1"]),
        (SERVICE_TURN_OFF, {}, ["PW0"]),
        (SERVICE_SET_HVAC_MODE, {ATTR_HVAC_MODE: HVACMode.COOL}, ["MD3"]),
        (SERVICE_SET_HVAC_MODE, {ATTR_HVAC_MODE: HVACMode.OFF}, ["PW0"]),
        (SERVICE_SET_TEMPERATURE, {ATTR_TEMPERATURE: 22.5}, ["TS22.50"]),
        (
            SERVICE_SET_TEMPERATURE,
            {ATTR_TEMPERATURE: 25, ATTR_HVAC_MODE: HVACMode.COOL},
            ["MD3", "TS25.00"],
        ),
        (SERVICE_SET_FAN_MODE, {ATTR_FAN_MODE: "high"}, ["FS5.00"]),
    ],
)
async def test_actions(
    hass: HomeAssistant,
    melview_api: MelViewApi,
    init_integration: MockConfigEntry,
    service: str,
    data: dict[str, Any],
    commands: list[str],
) -> None:
    """Each action sends the matching command to the unit."""
    await call(hass, service, **data)
    assert melview_api.commands == commands


async def test_actions_update_state(
    hass: HomeAssistant, melview_api: MelViewApi, init_integration: MockConfigEntry
) -> None:
    """The entity shows the new settings straight after an action."""
    await call(hass, SERVICE_SET_TEMPERATURE, temperature=24, hvac_mode=HVACMode.COOL)
    await call(hass, SERVICE_SET_FAN_MODE, fan_mode="high")

    state = hass.states.get(CLIMATE)
    assert state.state == HVACMode.COOL
    assert state.attributes[ATTR_TEMPERATURE] == 24
    assert state.attributes[ATTR_FAN_MODE] == "high"


@pytest.mark.parametrize(
    ("service", "data", "commands"),
    [
        (SERVICE_SET_HVAC_MODE, {ATTR_HVAC_MODE: HVACMode.COOL}, ["PW1", "MD3"]),
        (SERVICE_SET_FAN_MODE, {ATTR_FAN_MODE: "high"}, ["PW1", "FS5.00"]),
    ],
)
async def test_mode_and_fan_turn_unit_on(
    hass: HomeAssistant,
    melview_api: MelViewApi,
    config_entry: MockConfigEntry,
    service: str,
    data: dict[str, Any],
    commands: list[str],
) -> None:
    """Changing mode or fan speed turns the unit on first."""
    melview_api.unit["power"] = 0
    await setup_entry(hass, config_entry)

    await call(hass, service, **data)
    assert melview_api.commands == commands


async def test_temperature_checked_against_new_mode(
    hass: HomeAssistant, melview_api: MelViewApi, init_integration: MockConfigEntry
) -> None:
    """A temperature valid for heat but not cool is rejected after the mode change."""
    with pytest.raises(ServiceValidationError, match="outside the range 19 to 30"):
        await call(hass, SERVICE_SET_TEMPERATURE, temperature=18, hvac_mode="cool")
    assert melview_api.commands == ["MD3"]


async def test_temperature_without_range_for_mode(
    hass: HomeAssistant,
    melview_api: MelViewApi,
    config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A temperature is still sent if the unit reports no range for the mode."""
    del melview_api.caps["max"]["8"]
    melview_api.unit["setmode"] = 8
    await setup_entry(hass, config_entry)

    await call(hass, SERVICE_SET_TEMPERATURE, temperature=22)

    assert melview_api.commands == ["TS22.00"]
    assert "No temperature range available for mode auto" in caplog.text


async def test_unset_temperature_is_unknown(
    hass: HomeAssistant, melview_api: MelViewApi, config_entry: MockConfigEntry
) -> None:
    """The 0 MelView sends when there is no set temperature is not shown as 0 °C."""
    melview_api.unit.update(setmode=3, settemp="0")
    await setup_entry(hass, config_entry)

    assert hass.states.get(CLIMATE).attributes[ATTR_TEMPERATURE] is None


@pytest.fixture
def dualset_api(melview_api: MelViewApi) -> MelViewApi:
    """Return the fake MelView API with a unit like the one in issue #41.

    Its zone controller controls the temperature, and the unit keeps separate
    heat and cool set temperatures instead of settemp.
    """
    melview_api.caps.update(dualset=1, deadband=2, zonever=2)
    melview_api.caps["max"]["8"] = {"min": 17, "max": 30}
    melview_api.unit.update(setmode=8, settemp="0", setheat="17", setcool="24")
    return melview_api


async def test_temperature_range_in_auto(
    hass: HomeAssistant, dualset_api: MelViewApi, config_entry: MockConfigEntry
) -> None:
    """In Auto, the heat and cool set temperatures are the low and high targets."""
    await setup_entry(hass, config_entry)

    state = hass.states.get(CLIMATE)
    assert state.state == HVACMode.AUTO
    assert state.attributes[ATTR_TARGET_TEMP_LOW] == 17
    assert state.attributes[ATTR_TARGET_TEMP_HIGH] == 24
    assert state.attributes.get(ATTR_TEMPERATURE) is None
    features = state.attributes[ATTR_SUPPORTED_FEATURES]
    assert features & ClimateEntityFeature.TARGET_TEMPERATURE_RANGE
    assert not features & ClimateEntityFeature.TARGET_TEMPERATURE
    assert state.attributes[ATTR_MIN_TEMP] == 17
    assert state.attributes[ATTR_MAX_TEMP] == 30


@pytest.mark.parametrize(
    ("low", "high", "command"),
    [
        (18, 25.5, "TH18,TL25.5"),
        (20, 22, "TH20,TL22"),
        # Closer than the deadband: cool is raised, as in the MelView app
        (22, 23, "TH22,TL24"),
        # Cool cannot go above the maximum, so heat is lowered instead
        (29, 29.5, "TH28,TL30"),
    ],
)
async def test_set_temperature_range(
    hass: HomeAssistant,
    dualset_api: MelViewApi,
    config_entry: MockConfigEntry,
    low: float,
    high: float,
    command: str,
) -> None:
    """Setting the range sends both set temperatures in one command."""
    await setup_entry(hass, config_entry)

    await call(
        hass,
        SERVICE_SET_TEMPERATURE,
        **{ATTR_TARGET_TEMP_LOW: low, ATTR_TARGET_TEMP_HIGH: high},
    )

    assert dualset_api.commands == [command]
    heat, cool = (float(value[2:]) for value in command.split(","))
    state = hass.states.get(CLIMATE)
    assert state.attributes[ATTR_TARGET_TEMP_LOW] == heat
    assert state.attributes[ATTR_TARGET_TEMP_HIGH] == cool


async def test_temperature_range_outside_auto_range(
    hass: HomeAssistant, dualset_api: MelViewApi, config_entry: MockConfigEntry
) -> None:
    """A range outside the unit's Auto range is rejected."""
    await setup_entry(hass, config_entry)

    with pytest.raises(ServiceValidationError):
        await call(
            hass,
            SERVICE_SET_TEMPERATURE,
            **{ATTR_TARGET_TEMP_LOW: 16, ATTR_TARGET_TEMP_HIGH: 24},
        )
    assert dualset_api.commands == []


@pytest.mark.parametrize(
    ("setmode", "temperature", "new_temperature", "command"),
    [(1, 17, 20, "TH20"), (3, 24, 23.5, "TL23.5")],
)
async def test_heat_and_cool_set_temperatures(
    hass: HomeAssistant,
    dualset_api: MelViewApi,
    config_entry: MockConfigEntry,
    setmode: int,
    temperature: float,
    new_temperature: float,
    command: str,
) -> None:
    """In Heat and Cool, the set temperature for that mode is shown and set."""
    dualset_api.unit["setmode"] = setmode
    await setup_entry(hass, config_entry)
    assert hass.states.get(CLIMATE).attributes[ATTR_TEMPERATURE] == temperature

    await call(hass, SERVICE_SET_TEMPERATURE, temperature=new_temperature)

    assert dualset_api.commands == [command]
    assert hass.states.get(CLIMATE).attributes[ATTR_TEMPERATURE] == new_temperature


@pytest.mark.parametrize(
    ("caps", "unit"),
    [
        # No temperature controlling zone controller
        ({"zonever": 1}, {"setmode": 1, "settemp": "21"}),
        # No heat set temperature reported in Heat
        ({}, {"setmode": 1, "settemp": "21", "setheat": "0"}),
        # Auto without both set temperatures
        ({}, {"setmode": 8, "settemp": "21", "setheat": None}),
        # No dual set point in Auto
        ({"dualset": 0}, {"setmode": 8, "settemp": "21"}),
    ],
)
async def test_single_set_temperature_used(
    hass: HomeAssistant,
    dualset_api: MelViewApi,
    config_entry: MockConfigEntry,
    caps: dict[str, int],
    unit: dict[str, Any],
) -> None:
    """Without what the MelView app needs for separate set temperatures, settemp is used."""
    dualset_api.caps.update(caps)
    for key, value in unit.items():
        if value is None:
            del dualset_api.unit[key]
        else:
            dualset_api.unit[key] = value
    await setup_entry(hass, config_entry)

    state = hass.states.get(CLIMATE)
    assert state.attributes[ATTR_TEMPERATURE] == 21
    assert state.attributes[ATTR_SUPPORTED_FEATURES] & (
        ClimateEntityFeature.TARGET_TEMPERATURE
    )
    await call(hass, SERVICE_SET_TEMPERATURE, temperature=22)
    assert dualset_api.commands == ["TS22.00"]


@pytest.mark.parametrize("setmode", [1, 3, 8])
async def test_zones_set_temperature(
    hass: HomeAssistant,
    dualset_api: MelViewApi,
    config_entry: MockConfigEntry,
    setmode: int,
) -> None:
    """When each zone has its own set temperatures, the unit shows none, as in the MelView app."""
    dualset_api.unit.update(setmode=setmode, ztc=1)
    await setup_entry(hass, config_entry)

    state = hass.states.get(CLIMATE)
    assert state.attributes.get(ATTR_TEMPERATURE) is None
    assert state.attributes.get(ATTR_TARGET_TEMP_LOW) is None
    features = state.attributes[ATTR_SUPPORTED_FEATURES]
    assert not features & ClimateEntityFeature.TARGET_TEMPERATURE
    assert not features & ClimateEntityFeature.TARGET_TEMPERATURE_RANGE


VERTICAL = [
    "Auto",
    "Top",
    "Upper-Middle",
    "Middle",
    "Lower-Middle",
    "Bottom",
    "Swing",
]
HORIZONTAL = [
    "Auto",
    "Left",
    "Centre-Left",
    "Centre",
    "Centre-Right",
    "Right",
    "Split",
    "Swing",
]
SWING = ClimateEntityFeature.SWING_MODE | ClimateEntityFeature.SWING_HORIZONTAL_MODE


@pytest.fixture
def vane_api(melview_api: MelViewApi) -> MelViewApi:
    """Return the fake MelView API with a unit that has vertical and horizontal vanes, like those in issue #40."""
    melview_api.caps.update(hasairdir=1, hasairdirh=1, hasswing=1, hasairauto=1)
    return melview_api


async def test_air_direction(
    hass: HomeAssistant, vane_api: MelViewApi, config_entry: MockConfigEntry
) -> None:
    """Vertical and horizontal air direction are the swing and horizontal swing modes."""
    await setup_entry(hass, config_entry)

    state = hass.states.get(CLIMATE)
    assert state.attributes[ATTR_SWING_MODE] == "Bottom"
    assert state.attributes[ATTR_SWING_MODES] == VERTICAL
    assert state.attributes[ATTR_SWING_HORIZONTAL_MODE] == "Auto"
    assert state.attributes[ATTR_SWING_HORIZONTAL_MODES] == HORIZONTAL


@pytest.mark.parametrize(
    ("caps", "features"),
    [
        ({"hasairdirh": 0}, ClimateEntityFeature.SWING_MODE),
        ({"hasairdir": 0}, ClimateEntityFeature.SWING_HORIZONTAL_MODE),
        ({"hasairdir": 0, "hasairdirh": 0}, 0),
    ],
)
async def test_air_direction_from_capabilities(
    hass: HomeAssistant,
    vane_api: MelViewApi,
    config_entry: MockConfigEntry,
    caps: dict[str, int],
    features: ClimateEntityFeature,
) -> None:
    """Only the vanes the unit has are offered."""
    vane_api.caps.update(caps)
    await setup_entry(hass, config_entry)

    state = hass.states.get(CLIMATE)
    assert state.attributes[ATTR_SUPPORTED_FEATURES] & SWING == features


@pytest.mark.parametrize(
    ("caps", "modes"),
    [
        ({"hasairauto": 0}, VERTICAL[1:]),
        ({"hasswing": 0}, VERTICAL[:-1]),
        ({"hasairauto": None, "hasswing": None}, VERTICAL[1:-1]),
    ],
)
async def test_vertical_auto_and_swing_from_capabilities(
    hass: HomeAssistant,
    vane_api: MelViewApi,
    config_entry: MockConfigEntry,
    caps: dict[str, int | None],
    modes: list[str],
) -> None:
    """Vertical Auto and Swing are offered only when the unit reports them, as in the MelView app; None means the flag is missing."""
    for key, value in caps.items():
        if value is None:
            del vane_api.caps[key]
        else:
            vane_api.caps[key] = value
    await setup_entry(hass, config_entry)

    state = hass.states.get(CLIMATE)
    assert state.attributes[ATTR_SWING_MODES] == modes
    assert state.attributes[ATTR_SWING_HORIZONTAL_MODES] == HORIZONTAL


async def test_unoffered_air_direction_shown(
    hass: HomeAssistant, vane_api: MelViewApi, config_entry: MockConfigEntry
) -> None:
    """A direction the unit reports is shown even when it is not offered."""
    vane_api.caps["hasairauto"] = 0
    vane_api.unit["airdir"] = 0
    await setup_entry(hass, config_entry)

    assert hass.states.get(CLIMATE).attributes[ATTR_SWING_MODE] == "Auto"


@pytest.mark.parametrize(
    ("service", "data", "command"),
    [
        (SERVICE_SET_SWING_MODE, {ATTR_SWING_MODE: "Top"}, "AV1"),
        (SERVICE_SET_SWING_MODE, {ATTR_SWING_MODE: "Swing"}, "AV7"),
        (
            SERVICE_SET_SWING_HORIZONTAL_MODE,
            {ATTR_SWING_HORIZONTAL_MODE: "Split"},
            "AH8",
        ),
    ],
)
async def test_set_air_direction(
    hass: HomeAssistant,
    vane_api: MelViewApi,
    config_entry: MockConfigEntry,
    service: str,
    data: dict[str, str],
    command: str,
) -> None:
    """Setting an air direction sends its code and updates the entity."""
    await setup_entry(hass, config_entry)

    await call(hass, service, **data)

    assert vane_api.commands == [command]
    state = hass.states.get(CLIMATE)
    for key, value in data.items():
        assert state.attributes[key] == value


async def test_air_direction_hidden_while_off(
    hass: HomeAssistant, vane_api: MelViewApi, config_entry: MockConfigEntry
) -> None:
    """As in the MelView app, air direction cannot be seen or changed while the unit is off."""
    vane_api.unit["power"] = 0
    await setup_entry(hass, config_entry)

    state = hass.states.get(CLIMATE)
    assert not state.attributes[ATTR_SUPPORTED_FEATURES] & SWING
    assert ATTR_SWING_MODES not in state.attributes
    assert ATTR_SWING_HORIZONTAL_MODES not in state.attributes
    with pytest.raises(ServiceValidationError):
        await call(hass, SERVICE_SET_SWING_MODE, **{ATTR_SWING_MODE: "Swing"})
    assert vane_api.commands == []


async def test_unknown_air_direction(
    hass: HomeAssistant,
    vane_api: MelViewApi,
    config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An air direction code the integration does not know is unknown and is warned about once."""
    vane_api.unit["airdirh"] = 6
    await setup_entry(hass, config_entry)
    await config_entry.runtime_data.coordinators[0].async_refresh()

    assert hass.states.get(CLIMATE).attributes[ATTR_SWING_HORIZONTAL_MODE] is None
    [record] = [
        record
        for record in caplog.records
        if "air direction code" in record.getMessage()
    ]
    assert record.levelno == logging.WARNING
    assert record.getMessage() == (
        "Unit Ducted AC reported horizontal air direction code 6, which is not "
        "one of its known directions. Please raise an issue with a diagnostics "
        "download attached: https://github.com/jz-v/ha-melview#reporting-issues"
    )


def expire_cached_data(freezer: FrozenDateTimeFactory) -> None:
    """Move the clock past the 30 second lease of the cached unit data."""
    freezer.tick(timedelta(seconds=31))


async def test_command_refreshes_expired_data_first(
    hass: HomeAssistant,
    melview_api: MelViewApi,
    init_integration: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Stale unit data is refreshed before a command is sent."""
    melview_api.unit["power"] = 0  # changed since the last poll
    expire_cached_data(freezer)

    await call(hass, SERVICE_SET_HVAC_MODE, hvac_mode=HVACMode.COOL)

    assert melview_api.commands == ["PW1", "MD3"]


async def test_comm_fault_blocks_commands(
    hass: HomeAssistant,
    melview_api: MelViewApi,
    init_integration: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A unit that has stopped talking to MelView explains why commands fail."""
    melview_api.unit["fault"] = "COMM"
    expire_cached_data(freezer)

    with pytest.raises(HomeAssistantError, match="Check the adapter is connected"):
        await call(hass, SERVICE_TURN_ON)
    assert melview_api.commands == []


def server_error(api: MelViewApi) -> None:
    """Make MelView fail commands with a server error."""
    api.status["unitcommand.aspx"] = 500


def network_error(api: MelViewApi) -> None:
    """Make commands fail with a network error."""
    api.errors["unitcommand.aspx"] = ClientError("Connection reset")


def timeout(api: MelViewApi) -> None:
    """Make commands time out."""
    api.errors["unitcommand.aspx"] = TimeoutError()


@pytest.mark.parametrize("break_api", [server_error, network_error, timeout])
async def test_action_failure_raises(
    hass: HomeAssistant,
    melview_api: MelViewApi,
    init_integration: MockConfigEntry,
    break_api: Callable[[MelViewApi], None],
) -> None:
    """A failed action raises an error instead of failing silently."""
    break_api(melview_api)
    with pytest.raises(
        HomeAssistantError, match="MelView command failed for Ducted AC"
    ):
        await call(hass, SERVICE_TURN_ON)


async def test_action_rejected_credentials_start_reauth(
    hass: HomeAssistant, melview_api: MelViewApi, init_integration: MockConfigEntry
) -> None:
    """Rejected credentials during an action raise and start reauth."""
    melview_api.status["unitcommand.aspx"] = 401
    melview_api.accept_logins = melview_api.login_count

    with pytest.raises(HomeAssistantError, match="rejected the stored credentials"):
        await call(hass, SERVICE_TURN_ON)
    await hass.async_block_till_done()

    assert reauth_started(hass)


async def test_local_commands(
    hass: HomeAssistant, melview_api: MelViewApi, local_config_entry: MockConfigEntry
) -> None:
    """With local commands on, each command is also sent to the unit over the LAN."""
    await setup_entry(hass, local_config_entry)

    await call(hass, SERVICE_TURN_ON)

    assert melview_api.local_commands == [
        '<?xml version="1.0" encoding="UTF-8"?>\n<ESV>LOCALCMD</ESV>'
    ]


@pytest.mark.parametrize(
    ("break_local", "message"),
    [
        (lambda api: api.status.update(smart=500), "Local command failed"),
        (lambda api: setattr(api, "local_command", None), "Missing local command key"),
        (
            lambda api: api.errors.update(smart=ClientError("No route to host")),
            "Local command to Ducted AC at 192.0.2.10 not delivered (No route to host)",
        ),
        (
            lambda api: api.errors.update(smart=TimeoutError()),
            "Local command to Ducted AC at 192.0.2.10 not delivered (timed out)",
        ),
    ],
)
async def test_local_command_problems_are_logged(
    hass: HomeAssistant,
    melview_api: MelViewApi,
    local_config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
    break_local: Callable[[MelViewApi], None],
    message: str,
) -> None:
    """The cloud command already went through, so local problems only log."""
    await setup_entry(hass, local_config_entry)
    break_local(melview_api)

    await call(hass, SERVICE_TURN_ON)

    assert melview_api.commands == ["PW1"]
    assert message in caplog.text


async def test_local_commands_without_local_ip(
    hass: HomeAssistant,
    melview_api: MelViewApi,
    local_config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A unit that reports no local IP only gets commands through MelView."""
    del melview_api.caps["localip"]
    await setup_entry(hass, local_config_entry)

    await call(hass, SERVICE_TURN_ON)

    assert "Ducted AC did not report a local IP address" in caplog.text
    assert melview_api.commands == ["PW1"]
    assert melview_api.local_commands == []


async def test_local_ip_change_is_picked_up(
    hass: HomeAssistant,
    melview_api: MelViewApi,
    local_config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """When the adapter moves to a new local IP, commands follow it."""
    await setup_entry(hass, local_config_entry)
    melview_api.caps["localip"] = NEW_LOCAL_IP
    melview_api.unreachable_ips.add(LOCAL_IP)

    await call(hass, SERVICE_TURN_ON)

    assert melview_api.local_command_ips == [LOCAL_IP, NEW_LOCAL_IP]
    assert (
        f"Ducted AC local IP address changed from {LOCAL_IP} to {NEW_LOCAL_IP}"
        in caplog.text
    )

    await call(hass, SERVICE_TURN_OFF)

    assert melview_api.local_command_ips == [LOCAL_IP, NEW_LOCAL_IP, NEW_LOCAL_IP]
    assert melview_api.commands == ["PW1", "PW0"]


async def test_local_ip_check_failure_is_ignored(
    hass: HomeAssistant, melview_api: MelViewApi, local_config_entry: MockConfigEntry
) -> None:
    """Failing to look up a new local IP does not fail the command."""
    await setup_entry(hass, local_config_entry)
    melview_api.unreachable_ips.add(LOCAL_IP)
    melview_api.status["unitcapabilities.aspx"] = 500

    await call(hass, SERVICE_TURN_ON)

    assert melview_api.commands == ["PW1"]
    assert melview_api.local_command_ips == [LOCAL_IP]
