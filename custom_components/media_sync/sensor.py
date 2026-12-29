"""Sensors for the Media Sync integration."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, override

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType

from .client import STATUSES, SyncState
from .coordinator import MediaSyncConfigEntry, MediaSyncCoordinator
from .entity import MediaSyncEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class MediaSyncSensorEntityDescription(SensorEntityDescription):
    """Describes a Media Sync sensor entity."""

    value_fn: Callable[[SyncState], StateType | datetime] | None = None
    # For values that come from the coordinator rather than the recorded run.
    coordinator_fn: Callable[[MediaSyncCoordinator], StateType | datetime] | None = (
        None
    )


def _last_duration(state: SyncState) -> int | None:
    """How long the last completed run took, in seconds."""
    if state.started is None or state.finished is None:
        return None
    seconds = (state.finished - state.started).total_seconds()
    return int(seconds) if seconds >= 0 else None


SENSORS: tuple[MediaSyncSensorEntityDescription, ...] = (
    MediaSyncSensorEntityDescription(
        key="status",
        translation_key="status",
        device_class=SensorDeviceClass.ENUM,
        options=STATUSES,
        value_fn=lambda state: state.status,
    ),
    MediaSyncSensorEntityDescription(
        key="pending_deletions",
        translation_key="pending_deletions",
        value_fn=lambda state: state.pending_count,
    ),
    MediaSyncSensorEntityDescription(
        key="last_successful_sync",
        translation_key="last_successful_sync",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda state: state.last_success,
    ),
    MediaSyncSensorEntityDescription(
        key="last_duration",
        translation_key="last_duration",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_last_duration,
    ),
    MediaSyncSensorEntityDescription(
        key="last_run",
        translation_key="last_run",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda state: state.finished,
    ),
    MediaSyncSensorEntityDescription(
        key="next_check",
        translation_key="next_check",
        device_class=SensorDeviceClass.TIMESTAMP,
        coordinator_fn=lambda coordinator: coordinator.next_check,
    ),
)


# A state is cut off past this many characters. An ed25519 key is about 90;
# a longer key still shows whole in the entity's attributes.
MAX_STATE_LENGTH = 255

RECENT_FILES_SENSOR = SensorEntityDescription(
    key="recent_files",
    translation_key="recent_files",
)

PUBLIC_KEY_SENSOR = SensorEntityDescription(
    key="ssh_public_key",
    translation_key="ssh_public_key",
    entity_category=EntityCategory.DIAGNOSTIC,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MediaSyncConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Media Sync sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            *(MediaSyncSensor(coordinator, description) for description in SENSORS),
            MediaSyncRecentFilesSensor(coordinator, RECENT_FILES_SENSOR),
        ]
    )

    # The SSH key only means something over SSH, so its entity is added once
    # the app reports one - at start-up, or on the first run after switching.
    added = False

    @callback
    def _add_public_key_sensor() -> None:
        nonlocal added
        if added or coordinator.data is None or not coordinator.data.ssh_public_key:
            return
        added = True
        async_add_entities([MediaSyncPublicKeySensor(coordinator, PUBLIC_KEY_SENSOR)])

    _add_public_key_sensor()
    entry.async_on_unload(coordinator.async_add_listener(_add_public_key_sensor))


class MediaSyncSensor(MediaSyncEntity, SensorEntity):
    """Exposes one field of the last recorded sync result."""

    entity_description: MediaSyncSensorEntityDescription

    @property
    @override
    def native_value(self) -> StateType | datetime:
        """Return the value of the sensor."""
        if (coordinator_fn := self.entity_description.coordinator_fn) is not None:
            return coordinator_fn(self.coordinator)
        assert self.entity_description.value_fn is not None
        return self.entity_description.value_fn(self.coordinator.data)


class MediaSyncRecentFilesSensor(MediaSyncEntity, SensorEntity):
    """The files that were copied or deleted last, or could not be transferred.

    The value is the latest one, the list is in the attributes.
    """

    # The list is for looking at. Recording it would store fifty paths again
    # with every file, and the app keeps the history itself.
    _unrecorded_attributes = frozenset({"files"})

    @property
    @override
    def native_value(self) -> str | None:
        """Return the path of the latest file, its end if it is too long."""
        if not (files := self.coordinator.recent_files):
            return None
        path = files[0].path
        if len(path) <= MAX_STATE_LENGTH:
            return path
        return f"…{path[1 - MAX_STATE_LENGTH :]}"

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the latest files, the latest first."""
        return {
            "files": [
                {
                    "time": file.time.isoformat(),
                    "action": file.action,
                    "path": file.path,
                }
                | ({"reason": file.reason} if file.reason else {})
                for file in self.coordinator.recent_files
            ]
        }


class MediaSyncPublicKeySensor(MediaSyncEntity, SensorEntity):
    """The public half of the app's SSH key, to give to the server.

    Unavailable while the app reports none, as over WebDAV.
    """

    @property
    @override
    def available(self) -> bool:
        """Return whether the app currently reports a key."""
        return super().available and bool(self.coordinator.data.ssh_public_key)

    @property
    @override
    def native_value(self) -> str | None:
        """Return the key, cut short only if it is too long for a state."""
        key = self.coordinator.data.ssh_public_key
        if key is None or len(key) <= MAX_STATE_LENGTH:
            return key
        return f"{key[: MAX_STATE_LENGTH - 1]}…"

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the whole key, so a long one can still be copied."""
        key = self.coordinator.data.ssh_public_key
        return {"public_key": key} if key else None
