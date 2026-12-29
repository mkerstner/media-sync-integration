"""Read and drive the state the Media Sync app records."""

from dataclasses import dataclass, field, replace
from datetime import datetime
import json
from os import SEEK_END
from pathlib import Path
from typing import Any, Final, Self

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import (
    DECISIONS_PATH,
    HISTORY_PATH,
    LOGGER,
    MAX_EXAMPLES,
    MAX_RECENT_FILES,
    PENDING_INFO_PATH,
    PENDING_PATH,
    REASON_GONE,
    REASON_NEW,
    REQUEST_PATH,
    ROOT_GROUP,
    STATE_PATH,
)

STATUS_IDLE: Final = "idle"
STATUS_RUNNING: Final = "running"
STATUS_OK: Final = "ok"
STATUS_FAILED: Final = "failed"

STATUSES: Final = [STATUS_IDLE, STATUS_RUNNING, STATUS_OK, STATUS_FAILED]

# How much of the end of the history is read. The latest files fit in many
# times over, and the whole of it can run to megabytes.
HISTORY_TAIL_BYTES: Final = 131072


@dataclass(frozen=True, kw_only=True)
class PairLocation:
    """Where a folder pair lives, as the app reports it (from app 2.6.1).

    local is the folder on Home Assistant, server the folder on the server -
    as Nextcloud's file list shows it, or user@host:path over SSH - and web
    the address of Nextcloud's web interface, when there is one. The folders
    end in a slash.
    """

    local: str = ""
    server: str = ""
    web: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        """Parse one entry of the state file's pairs list."""
        return cls(
            local=str(data.get("local") or ""),
            server=str(data.get("server") or ""),
            web=str(data.get("web") or "").rstrip("/"),
        )


@dataclass(frozen=True, kw_only=True)
class ItemDetails:
    """What the app knows about one item in the review.

    since_from and since_to bound when the item became one-sided: the pair was
    last known to be in step at since_from, and the item was first found at
    since_to. deleted is when it went to the Nextcloud trash bin. reason is
    REASON_GONE for a file that was on both sides before, REASON_NEW for one
    that was not, and empty when the app cannot tell.
    """

    size: int | None = None
    is_dir: bool = False
    modified: datetime | None = None
    since_from: datetime | None = None
    since_to: datetime | None = None
    deleted: datetime | None = None
    reason: str = ""


def _from_epoch(value: str) -> datetime | None:
    """A time the app wrote as seconds since 1970, or None."""
    if not value.isdigit():
        return None
    try:
        return dt_util.utc_from_timestamp(int(value))
    except (OverflowError, OSError, ValueError):
        return None


def parse_pending_details(raw: str) -> dict[tuple[str, str], ItemDetails]:
    """Read the details file the app keeps next to the review list.

    One line per item: label, path, size, modified, since_from, since_to,
    deleted, reason. Anything unreadable is simply not known, and an app
    before 2.9.0 writes no reason.
    """
    details: dict[tuple[str, str], ItemDetails] = {}
    for line in raw.splitlines():
        fields = (line.split("\t") + [""] * 8)[:8]
        label, path, size, modified, since_from, since_to, deleted, reason = fields
        if not label or not path:
            continue
        details[(label, path)] = ItemDetails(
            size=int(size) if size.isdigit() else None,
            is_dir=size == "dir",
            modified=_from_epoch(modified),
            since_from=_from_epoch(since_from),
            since_to=_from_epoch(since_to),
            deleted=_from_epoch(deleted),
            reason=reason if reason in (REASON_GONE, REASON_NEW) else "",
        )
    return details


class MediaSyncError(Exception):
    """Raised when the app's state cannot be read or a run cannot be queued."""


@dataclass(frozen=True, kw_only=True)
class PendingGroup:
    """A folder holding items the last sync found on one side only.

    The app groups candidates because a run can turn up thousands of them and
    nobody reviews that one by one. Deciding on a group acts on the recorded
    candidates inside it, never on the folder as a whole.
    """

    label: str
    side: str
    folder: str
    count: int
    # A few real paths, relative to the folder above. A folder name says
    # nothing when it stands for a single file. Empty when the app predates
    # 1.6.0, in which case the integration derives them from the flat list.
    examples: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        """Return the value identifying this group in a form.

        A tab separates the two halves because the app already exchanges these
        as TSV, so neither a pair label nor a folder can contain one.
        """
        return f"{self.label}\t{self.folder}"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self | None:
        """Parse one group, or return None when it is not usable."""
        label = str(data.get("label", ""))
        folder = str(data.get("folder", ""))
        if not label or not folder:
            return None
        try:
            count = int(data.get("count", 0))
        except (TypeError, ValueError):
            count = 0
        raw = data.get("examples") or []
        return cls(
            label=label,
            side=str(data.get("side", "")),
            folder=folder,
            count=count,
            examples=[str(item) for item in raw][:MAX_EXAMPLES],
        )


@dataclass(frozen=True, kw_only=True)
class ChangeGroup:
    """What one direction of one folder pair moved during the last run.

    Counts are exact. The examples are a handful the app kept back, the same
    compromise the deletion groups make: a run can move tens of thousands of
    files and the state file is re-read every few seconds.
    """

    label: str
    pair: str
    direction: str
    new: int = 0
    updated: int = 0
    deleted: int = 0
    timestamp_only: int = 0
    metadata: int = 0
    new_folders: int = 0
    failed: int = 0
    examples: list[str] = field(default_factory=list)
    # A handful of what did not go, each as "path: reason". From app 2.9.3.
    failed_examples: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self | None:
        """Parse one entry, or None when it is not one."""
        label = str(data.get("label") or "").strip()
        if not label:
            return None

        def _count(name: str) -> int:
            try:
                return max(0, int(data.get(name, 0)))
            except (TypeError, ValueError):
                return 0

        return cls(
            label=label,
            pair=str(data.get("pair") or label),
            direction=str(data.get("direction") or ""),
            new=_count("new"),
            updated=_count("updated"),
            deleted=_count("deleted"),
            timestamp_only=_count("timestamp_only"),
            metadata=_count("metadata"),
            new_folders=_count("new_folders"),
            failed=_count("failed"),
            examples=[str(item) for item in data.get("examples", []) if item],
            failed_examples=[
                str(item) for item in (data.get("failed_examples") or []) if item
            ],
        )

    @property
    def total(self) -> int:
        """Everything this direction moved, however it moved it."""
        return (
            self.new
            + self.updated
            + self.deleted
            + self.timestamp_only
            + self.metadata
            + self.new_folders
        )


@dataclass(frozen=True, kw_only=True)
class ProcessedFile:
    """One file a run copied or deleted, or could not transfer."""

    time: datetime
    # One of uploaded, downloaded, deleted and failed.
    action: str
    path: str
    reason: str | None = None


def parse_history(raw: str, limit: int) -> list[ProcessedFile]:
    """Read the last lines of the app's history, the latest file first."""
    files: list[ProcessedFile] = []
    for line in reversed(raw.split("\n")):
        if len(files) >= limit:
            break
        when, action, pair, path, reason = (line.split("\t", 4) + [""] * 4)[:5]
        if not (when.isascii() and when.isdigit() and action and path):
            continue
        try:
            time = dt_util.utc_from_timestamp(int(when))
        except (OverflowError, OSError, ValueError):
            continue
        files.append(
            ProcessedFile(
                time=time,
                action=action,
                # rsync names what failed by its whole path.
                path=path if path.startswith("/") else f"{pair}/{path}",
                reason=reason.strip() or None,
            )
        )
    return files


@dataclass(frozen=True, kw_only=True)
class SyncState:
    """Result of the most recent run of the sync script."""

    status: str
    mode: str | None = None
    direction: str | None = None
    started: datetime | None = None
    finished: datetime | None = None
    last_success: datetime | None = None
    pending: list[str]
    groups: list[PendingGroup] = field(default_factory=list)
    # The app caps the flat list it writes, so this is the only trustworthy
    # total once a run turns up more candidates than the cap.
    pending_count: int = 0
    changes: list[ChangeGroup] = field(default_factory=list)
    # Pair name -> where it lives. Empty with an app before 2.6.1.
    pairs: dict[str, PairLocation] = field(default_factory=dict)
    # The public half of the app's SSH key, over SSH from app 2.7.0.
    ssh_public_key: str | None = None
    error: str | None = None

    @property
    def running(self) -> bool:
        """Return whether a run is currently in progress."""
        return self.status == STATUS_RUNNING

    @classmethod
    def unknown(cls) -> Self:
        """Return the state used before the app has ever run."""
        return cls(status=STATUS_IDLE, pending=[])

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        """Parse the JSON state file written by the sync script."""
        status = data.get("status") or STATUS_IDLE
        # An app older than 1.5.0 writes no groups at all. The flat list still
        # drives the count and the notification, so the integration keeps
        # working and only the folder-by-folder review is unavailable.
        raw_groups = data.get("pending_groups") or []
        groups = [
            group
            for item in raw_groups
            if isinstance(item, dict) and (group := PendingGroup.from_dict(item))
        ]
        pending = [str(item) for item in data.get("pending", [])]
        try:
            count = int(data.get("pending_count", len(pending)))
        except (TypeError, ValueError):
            count = len(pending)
        return cls(
            status=status if status in STATUSES else STATUS_IDLE,
            mode=data.get("mode") or None,
            direction=data.get("direction") or None,
            started=_parse_timestamp(data.get("started")),
            finished=_parse_timestamp(data.get("finished")),
            last_success=_parse_timestamp(data.get("last_success")),
            pending=pending,
            groups=_with_derived_examples(groups, pending),
            pending_count=count,
            changes=[
                change
                for item in (data.get("changes") or [])
                if isinstance(item, dict)
                and (change := ChangeGroup.from_dict(item))
            ],
            pairs={
                str(item["name"]): PairLocation.from_dict(item)
                for item in (data.get("pairs") or [])
                if isinstance(item, dict) and item.get("name")
            },
            ssh_public_key=str(data.get("ssh_public_key") or "").strip() or None,
            error=data.get("error") or None,
        )


def _relative(folder: str, path: str) -> str | None:
    """Return path relative to folder, or None when it is not inside it."""
    if folder == ROOT_GROUP:
        return path if "/" not in path else None
    prefix = f"{folder}/"
    return path[len(prefix) :] if path.startswith(prefix) else None


def _with_derived_examples(
    groups: list[PendingGroup], pending: list[str]
) -> list[PendingGroup]:
    """Fill in examples from the flat list, for an app older than 1.6.0.

    The flat list is capped by the app, so a group beyond the cap simply keeps
    none and falls back to showing its count. Once the app supplies examples
    itself this does nothing.
    """
    if not groups or all(group.examples for group in groups):
        return groups

    by_label: dict[str, list[str]] = {}
    for entry in pending:
        label, separator, path = entry.partition(": ")
        if separator:
            by_label.setdefault(label, []).append(path)

    filled: list[PendingGroup] = []
    for group in groups:
        if group.examples:
            filled.append(group)
            continue
        found: list[str] = []
        for path in by_label.get(group.label, []):
            relative = _relative(group.folder, path)
            if relative is not None:
                found.append(relative)
                if len(found) >= MAX_EXAMPLES:
                    break
        filled.append(replace(group, examples=found))
    return filled


def _parse_timestamp(value: Any) -> datetime | None:
    """Parse a timestamp written by the sync script."""
    if not isinstance(value, str) or not value:
        return None
    return dt_util.parse_datetime(value)


class MediaSyncClient:
    """Exchange files with the app through the shared config folder."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize the client."""
        self._hass = hass
        self._state_file = Path(hass.config.path(STATE_PATH))
        self._request_file = Path(hass.config.path(REQUEST_PATH))
        self._decisions_file = Path(hass.config.path(DECISIONS_PATH))
        self._pending_file = Path(hass.config.path(PENDING_PATH))
        self._pending_info_file = Path(hass.config.path(PENDING_INFO_PATH))
        self._history_file = Path(hass.config.path(HISTORY_PATH))

    async def async_get_pending_items(self) -> list[tuple[str, str]] | None:
        """Return every candidate the last run left, as (label, path).

        None when the list cannot be read, so the review can fall back to
        deciding whole folders rather than pretending there is nothing in them.
        """
        return await self._hass.async_add_executor_job(self._read_pending_items)

    def _read_pending_items(self) -> list[tuple[str, str]] | None:
        """Read the candidate list the app keeps next to the state file."""
        try:
            raw = self._pending_file.read_text(encoding="utf-8")
        except OSError as err:
            LOGGER.debug("Could not read %s: %s", self._pending_file, err)
            return None
        items: list[tuple[str, str]] = []
        for line in raw.splitlines():
            label, _side, path = (line.split("\t", 2) + ["", ""])[:3]
            if label and path:
                items.append((label, path))
        return items

    async def async_get_pending_details(self) -> dict[tuple[str, str], ItemDetails]:
        """Return what the app knows about each candidate, keyed (label, path).

        Empty when there is nothing to read - an app before 2.6.0 does not
        write it - and the review then shows the names alone.
        """
        return await self._hass.async_add_executor_job(self._read_pending_details)

    def _read_pending_details(self) -> dict[tuple[str, str], ItemDetails]:
        """Read the details file the app keeps next to the candidate list."""
        try:
            raw = self._pending_info_file.read_text(encoding="utf-8")
        except OSError as err:
            LOGGER.debug("Could not read %s: %s", self._pending_info_file, err)
            return {}
        return parse_pending_details(raw)

    async def async_get_recent_files(self) -> list[ProcessedFile]:
        """Return the files processed last, the latest first.

        Empty when there is nothing to read - an app before 2.10.0 does not
        write it.
        """
        return await self._hass.async_add_executor_job(self._read_recent_files)

    def _read_recent_files(self) -> list[ProcessedFile]:
        """Read the end of the app's history, which can be some megabytes long."""
        try:
            with self._history_file.open("rb") as file:
                size = file.seek(0, SEEK_END)
                start = max(0, size - HISTORY_TAIL_BYTES)
                file.seek(start)
                raw = file.read()
        except OSError as err:
            LOGGER.debug("Could not read %s: %s", self._history_file, err)
            return []
        if start:
            # It starts somewhere within a line.
            raw = raw.partition(b"\n")[2]
        return parse_history(raw.decode("utf-8", "replace"), MAX_RECENT_FILES)

    async def async_get_state(self) -> SyncState:
        """Return the result the app recorded for its last run."""
        return await self._hass.async_add_executor_job(self._read_state)

    def _read_state(self) -> SyncState:
        """Read and parse the state file."""
        try:
            raw = self._state_file.read_text(encoding="utf-8")
        except FileNotFoundError:
            return SyncState.unknown()
        except OSError as err:
            raise MediaSyncError(str(err)) from err

        try:
            data = json.loads(raw)
        except ValueError:
            LOGGER.debug("Ignoring malformed state file contents: %s", raw)
            return SyncState.unknown()
        return SyncState.from_dict(data)

    async def async_write_request(self, args: tuple[str, ...]) -> None:
        """Leave the arguments for the next run where the app will find them."""
        await self._hass.async_add_executor_job(self._write_request, args)

    async def async_clear_request(self) -> None:
        """Withdraw a queued request so a later run cannot pick it up."""
        await self._hass.async_add_executor_job(self._clear_request)

    async def async_write_decisions(
        self, decisions: list[tuple[str, str, str]]
    ) -> None:
        """Record keep/delete choices for the app's next resolve run."""
        await self._hass.async_add_executor_job(self._write_decisions, decisions)

    def _write_decisions(self, decisions: list[tuple[str, str, str]]) -> None:
        """Write the decisions file as the TSV the app reads."""
        lines = "".join(
            f"{action}\t{label}\t{folder}\n" for action, label, folder in decisions
        )
        try:
            self._decisions_file.parent.mkdir(parents=True, exist_ok=True)
            self._decisions_file.write_text(lines, encoding="utf-8")
        except OSError as err:
            raise MediaSyncError(str(err)) from err

    def _clear_request(self) -> None:
        """Remove the request file, ignoring one that is already gone."""
        try:
            self._request_file.unlink(missing_ok=True)
        except OSError as err:
            LOGGER.warning("Could not remove %s: %s", self._request_file, err)

    def _write_request(self, args: tuple[str, ...]) -> None:
        """Write the request file."""
        try:
            self._request_file.parent.mkdir(parents=True, exist_ok=True)
            self._request_file.write_text(
                json.dumps({"args": list(args)}), encoding="utf-8"
            )
        except OSError as err:
            raise MediaSyncError(str(err)) from err
