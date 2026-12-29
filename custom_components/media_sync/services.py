"""Actions for the Media Sync integration."""

from typing import cast

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.selector import ConfigEntrySelector
from homeassistant.helpers.service import async_register_admin_service

from .const import (
    ARG_ASSUME_YES,
    ARG_DRY_RUN,
    ARG_FULL,
    ARG_SCAN_ONLY,
    DIRECTION_ARGS,
    DIRECTION_BOTH,
    DOMAIN,
)
from .coordinator import MediaSyncConfigEntry

ATTR_CONFIG_ENTRY = "config_entry"
ATTR_DIRECTION = "direction"
ATTR_DRY_RUN = "dry_run"
ATTR_FULL = "full"

SERVICE_SYNC = "sync"
SERVICE_SCAN_DELETIONS = "scan_deletions"
SERVICE_CONFIRM_DELETIONS = "confirm_deletions"
SERVICE_GET_PENDING_DELETIONS = "get_pending_deletions"
SERVICE_GET_CHANGES = "get_changes"

ENTRY_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_CONFIG_ENTRY): ConfigEntrySelector({"integration": DOMAIN}),
    }
)

SYNC_SCHEMA = ENTRY_SCHEMA.extend(
    {
        vol.Optional(ATTR_DIRECTION, default=DIRECTION_BOTH): vol.In(DIRECTION_ARGS),
        vol.Optional(ATTR_DRY_RUN, default=False): bool,
        vol.Optional(ATTR_FULL, default=False): bool,
    }
)


def _async_get_entry(
    hass: HomeAssistant, call: ServiceCall
) -> MediaSyncConfigEntry:
    """Resolve the config entry an action was called on."""
    entry_id = call.data[ATTR_CONFIG_ENTRY]
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="entry_not_found",
            translation_placeholders={"target": entry_id},
        )
    if entry.state is not ConfigEntryState.LOADED:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="entry_not_loaded",
            translation_placeholders={"target": entry.title},
        )
    return cast("MediaSyncConfigEntry", entry)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the Media Sync actions."""

    async def async_sync(call: ServiceCall) -> None:
        """Start a sync run."""
        entry = _async_get_entry(hass, call)
        args = list(DIRECTION_ARGS[call.data[ATTR_DIRECTION]])
        if call.data[ATTR_DRY_RUN]:
            args.append(ARG_DRY_RUN)
        if call.data[ATTR_FULL]:
            args.append(ARG_FULL)
        await entry.runtime_data.async_start_sync(*args, context=call.context)

    async def async_scan_deletions(call: ServiceCall) -> None:
        """Look for deletion candidates without transferring anything."""
        entry = _async_get_entry(hass, call)
        await entry.runtime_data.async_start_sync(ARG_SCAN_ONLY, context=call.context)

    async def async_confirm_deletions(call: ServiceCall) -> None:
        """Apply the deletions the last run refused to make."""
        entry = _async_get_entry(hass, call)
        await entry.runtime_data.async_start_sync(ARG_ASSUME_YES, context=call.context)

    async def async_get_pending_deletions(call: ServiceCall) -> ServiceResponse:
        """Return the paths a confirmed deletion would remove."""
        entry = _async_get_entry(hass, call)
        state = entry.runtime_data.data
        # The app caps the flat list, so the count and the list can disagree
        # on a large run. Report both rather than implying the list is whole.
        return {
            "count": state.pending_count,
            "deletions": list(state.pending),
            "groups": [
                {
                    "label": group.label,
                    "side": group.side,
                    "folder": group.folder,
                    "count": group.count,
                    "examples": list(group.examples),
                }
                for group in state.groups
            ],
        }

    async def async_get_changes(call: ServiceCall) -> ServiceResponse:
        """Return what the last run moved, in each direction."""
        entry = _async_get_entry(hass, call)
        state = entry.runtime_data.data
        totals = {
            "new": sum(change.new for change in state.changes),
            "updated": sum(change.updated for change in state.changes),
            "deleted": sum(change.deleted for change in state.changes),
            "timestamp_only": sum(change.timestamp_only for change in state.changes),
            "new_folders": sum(change.new_folders for change in state.changes),
            "failed": sum(change.failed for change in state.changes),
        }
        totals["total"] = sum(change.total for change in state.changes)
        # A dry run reports what it would have moved. Saying which kind of run
        # this was keeps an automation from acting on a rehearsal.
        return {
            "mode": state.mode,
            "direction": state.direction,
            "status": state.status,
            "started": state.started.isoformat() if state.started else None,
            "finished": state.finished.isoformat() if state.finished else None,
            "totals": totals,
            "pairs": [
                {
                    "label": change.label,
                    "pair": change.pair,
                    "direction": change.direction,
                    "new": change.new,
                    "updated": change.updated,
                    "deleted": change.deleted,
                    "timestamp_only": change.timestamp_only,
                    "new_folders": change.new_folders,
                    "failed": change.failed,
                    "total": change.total,
                    "examples": list(change.examples),
                    "failed_examples": list(change.failed_examples),
                }
                for change in state.changes
            ],
        }

    hass.services.async_register(DOMAIN, SERVICE_SYNC, async_sync, schema=SYNC_SCHEMA)
    hass.services.async_register(
        DOMAIN, SERVICE_SCAN_DELETIONS, async_scan_deletions, schema=ENTRY_SCHEMA
    )
    # Deleting files is destructive and cannot be undone from Home Assistant.
    async_register_admin_service(
        hass,
        DOMAIN,
        SERVICE_CONFIRM_DELETIONS,
        async_confirm_deletions,
        schema=ENTRY_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_PENDING_DELETIONS,
        async_get_pending_deletions,
        schema=ENTRY_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_CHANGES,
        async_get_changes,
        schema=ENTRY_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
