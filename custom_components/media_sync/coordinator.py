"""Coordinator for the Media Sync integration."""

from dataclasses import replace
from datetime import datetime
from typing import Any, override

import voluptuous as vol

from homeassistant.components.hassio import AddonError, AddonManager, AddonState
from homeassistant.components.notify import DOMAIN as NOTIFY_DOMAIN
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .client import (
    STATUS_FAILED,
    STATUS_RUNNING,
    MediaSyncClient,
    MediaSyncError,
    SyncState,
)
from .const import (
    ARG_RESOLVE,
    CONF_NOTIFY_TARGET,
    CONF_NOTIFY_WHEN,
    DEFAULT_NOTIFY_WHEN,
    DOMAIN,
    EVENT_RUN_FINISHED,
    LOGGER,
    NOTIFY_WHEN_CHANGES,
    NOTIFY_WHEN_FAILURES,
    UPDATE_INTERVAL_IDLE,
    UPDATE_INTERVAL_RUNNING,
)
from .log import async_log, async_log_run_requested
from .repairs import async_manage_pending_deletions_issue

def _pending_signature(state: SyncState) -> tuple[int, tuple[str, ...]]:
    """What the review list looks like, for spotting that it has moved.

    The count alone would miss three items resolved and three found, so the
    folders come with it.
    """
    return (
        state.pending_count,
        tuple(sorted(f"{group.label}\t{group.folder}" for group in state.groups)),
    )


def _summary_lines(state: SyncState) -> list[str]:
    """The body of a notification, in the order a person reads it."""
    lines: list[str] = []
    moved = [change for change in state.changes if change.total]
    if moved:
        for change in moved:
            where = (
                "to the server"
                if change.direction == "push"
                else "to Home Assistant"
            )
            part = f"{change.pair} {where}: {change.new} new, {change.updated} updated"
            if change.deleted:
                part += f", {change.deleted} deleted"
            if change.failed:
                part += f", {change.failed} failed"
            lines.append(part)
    else:
        lines.append("Nothing moved.")

    if state.pending_count:
        lines.append("")
        lines.append(f"{state.pending_count} item(s) exist on one side only:")
        for group in state.groups[:5]:
            side = (
                "Home Assistant only" if group.side == "local" else "server only"
            )
            lines.append(f"  {group.label} - {group.folder}: {group.count}, {side}")
        if len(state.groups) > 5:
            lines.append(f"  ... and {len(state.groups) - 5} more folder(s)")
        lines.append("Confirm or dismiss them from the repair notification.")

    if state.error:
        lines.append("")
        lines.append(state.error)
    return lines


def _run_payload(
    state: SyncState, *, worth: bool, reasons: list[str]
) -> dict[str, Any]:
    """Everything a notification could want, so nothing has to be looked up."""
    duration: int | None = None
    if state.started is not None and state.finished is not None:
        seconds = (state.finished - state.started).total_seconds()
        duration = int(seconds) if seconds >= 0 else None
    return {
        "status": state.status,
        "mode": state.mode,
        "direction": state.direction,
        "started": state.started.isoformat() if state.started else None,
        "finished": state.finished.isoformat() if state.finished else None,
        "duration": duration,
        "worth_reporting": worth,
        "reasons": reasons,
        "totals": {
            "new": sum(change.new for change in state.changes),
            "updated": sum(change.updated for change in state.changes),
            "deleted": sum(change.deleted for change in state.changes),
            "failed": sum(change.failed for change in state.changes),
            "total": sum(change.total for change in state.changes),
        },
        "pairs": [
            {
                "pair": change.pair,
                "direction": change.direction,
                "new": change.new,
                "updated": change.updated,
                "deleted": change.deleted,
                "failed": change.failed,
                "total": change.total,
                "examples": list(change.examples),
            }
            for change in state.changes
        ],
        "pending": {
            "count": state.pending_count,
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
        },
        "summary": "\n".join(_summary_lines(state)),
    }


type MediaSyncConfigEntry = ConfigEntry[MediaSyncCoordinator]


class MediaSyncCoordinator(DataUpdateCoordinator[SyncState]):
    """Track what the app recorded, and ask it to run again."""

    config_entry: MediaSyncConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: MediaSyncConfigEntry,
        client: MediaSyncClient,
        addon_manager: AddonManager,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            logger=LOGGER,
            config_entry=config_entry,
            name=config_entry.title,
            update_interval=UPDATE_INTERVAL_IDLE,
        )
        self.client = client
        self.addon_manager = addon_manager
        self.next_check: datetime | None = None
        # What the review list looked like when a finished run was last seen.
        self._reported_pending: tuple[int, tuple[str, ...]] | None = None

    @override
    async def _async_update_data(self) -> SyncState:
        """Combine the recorded result with whether the app is running."""
        try:
            addon_info = await self.addon_manager.async_get_addon_info()
        except AddonError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="addon_info_failed",
                translation_placeholders={"error": str(err)},
            ) from err

        try:
            state = await self.client.async_get_state()
        except MediaSyncError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="state_read_error",
                translation_placeholders={"error": str(err)},
            ) from err

        running = addon_info.state is AddonState.RUNNING
        if running:
            state = replace(state, status=STATUS_RUNNING)
        elif state.running:
            # The container is gone but no result was recorded, so it was killed
            # before its own cleanup could run.
            state = replace(state, status=STATUS_FAILED)

        self.update_interval = (
            UPDATE_INTERVAL_RUNNING if running else UPDATE_INTERVAL_IDLE
        )
        async_manage_pending_deletions_issue(self.hass, self.config_entry, state)
        await self._async_report_finished(state, running=running)
        return state

    async def _async_report_finished(
        self, state: SyncState, *, running: bool
    ) -> None:
        """Announce a run that has just ended, once.

        Only the transition matters. The state file is re-read every few
        seconds and says the same thing each time, so firing on its contents
        would announce one run over and over.
        """
        was_running = self.data is not None and self.data.status == STATUS_RUNNING
        if running or not was_running:
            return

        moved = any(change.total for change in state.changes)
        failed = state.status == STATUS_FAILED
        signature = _pending_signature(state)
        # The first run seen after a restart has nothing to compare against.
        # Saying the review "changed" then would mail on every restart, so it
        # only counts once there is a previous answer.
        review_moved = (
            self._reported_pending is not None and signature != self._reported_pending
        )
        self._reported_pending = signature

        reasons = [
            name
            for name, hit in (
                ("failed", failed),
                ("moved", moved),
                ("review_changed", review_moved),
            )
            if hit
        ]
        payload = _run_payload(state, worth=bool(reasons), reasons=reasons)
        payload["entry_id"] = self.config_entry.entry_id
        payload["title"] = self.config_entry.title
        self.hass.bus.async_fire(EVENT_RUN_FINISHED, payload)
        await self._async_notify(state, payload)

    async def _async_notify(
        self, state: SyncState, payload: dict[str, Any]
    ) -> None:
        """Send the summary on, if the configuration asks for one."""
        options = self.config_entry.options
        target = options.get(CONF_NOTIFY_TARGET)
        if not target:
            return
        when = options.get(CONF_NOTIFY_WHEN, DEFAULT_NOTIFY_WHEN)
        if when == NOTIFY_WHEN_FAILURES:
            if state.status != STATUS_FAILED:
                return
        elif when == NOTIFY_WHEN_CHANGES and not payload["worth_reporting"]:
            return

        outcome = "completed" if state.status != STATUS_FAILED else "FAILED"
        totals = payload["totals"]
        title = (
            f"Media Sync {outcome}"
            f" - {totals['total']} moved, {state.pending_count} to review"
        )
        body = [payload["summary"]]
        if payload["duration"] is not None:
            body.append("")
            body.append(f"Took {payload['duration']} seconds.")
        try:
            await self.hass.services.async_call(
                NOTIFY_DOMAIN,
                "send_message",
                {
                    ATTR_ENTITY_ID: target,
                    "title": title,
                    "message": "\n".join(body),
                },
                blocking=False,
            )
        except (HomeAssistantError, vol.Invalid) as err:
            # A notifier that has gone away must not take the run down with it.
            LOGGER.warning("Could not send the Media Sync summary: %s", err)

    def _started_phrase(self) -> str:
        """Describe when the run in progress began, for the error message."""
        if (started := self.data.started) is None:
            return "a moment ago"
        return f"at {dt_util.as_local(started).strftime('%H:%M')}"

    async def async_resolve(
        self,
        decisions: list[tuple[str, str, str]],
        context: Context | None = None,
        requested_by: str | None = None,
    ) -> None:
        """Record keep/delete choices and have the app carry them out."""
        if not decisions:
            return

        try:
            await self.client.async_write_decisions(decisions)
        except MediaSyncError as err:
            await async_log(self.hass, "action", f"decisions were not saved: {err}")
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="decisions_failed",
                translation_placeholders={"error": str(err)},
            ) from err

        # The app reads the decisions file itself, so a resolve run needs no
        # arguments beyond being told that is what it is.
        await self.async_start_sync(
            ARG_RESOLVE, context=context, requested_by=requested_by
        )

    async def async_start_sync(
        self,
        *args: str,
        context: Context | None = None,
        requested_by: str | None = None,
    ) -> None:
        """Queue the arguments for the next run and start the app."""
        # Ask the app itself rather than trusting a poll that may be minutes
        # old, or a second press slips through and leaves a stray request.
        try:
            addon_info = await self.addon_manager.async_get_addon_info()
        except AddonError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="addon_info_failed",
                translation_placeholders={"error": str(err)},
            ) from err

        if addon_info.state is AddonState.RUNNING:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="already_running",
                translation_placeholders={"since": self._started_phrase()},
            )

        await async_log_run_requested(
            self.hass, args, context=context, requested_by=requested_by
        )

        try:
            await self.client.async_write_request(args)
        except MediaSyncError as err:
            await async_log(self.hass, "action", f"could not be queued: {err}")
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="request_failed",
                translation_placeholders={"error": str(err)},
            ) from err

        try:
            await self.addon_manager.async_start_addon()
        except AddonError as err:
            # Leaving the request behind would apply these options to some
            # later run instead, long after anyone expects them.
            await self.client.async_clear_request()
            await async_log(self.hass, "action", f"app would not start: {err}")
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="start_failed",
                translation_placeholders={"error": str(err)},
            ) from err

        await self.async_request_refresh()
