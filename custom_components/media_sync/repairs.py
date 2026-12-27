"""Repairs for the Media Sync integration."""

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, cast, override
from urllib.parse import quote

from awesomeversion import AwesomeVersion
import voluptuous as vol

from homeassistant.components.repairs import RepairsFlow, RepairsFlowResult
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from homeassistant.util import dt as dt_util

from .client import ItemDetails, PairLocation, PendingGroup, SyncState
from .const import (
    ACTION_DELETE,
    ACTION_KEEP,
    APP_VERSION_FILE_DECISIONS,
    ARG_ASSUME_YES,
    CONF_DELETE,
    CONF_EVERYTHING,
    CONF_FOLDER_ACTION,
    CONF_FOLDER_ALL,
    CONF_KEEP,
    DOMAIN,
    FOLDER_AS_TICKED,
    ISSUE_PENDING_DELETIONS,
    MAX_LISTED_DELETIONS,
    MAX_REVIEW_FOLDERS,
    MAX_REVIEW_ITEMS,
    REASON_GONE,
    REASON_NEW,
    REVIEW_UNDECIDED,
    ROOT_GROUP,
    SIDE_LOCAL,
    SIDE_REMOTE,
)

if TYPE_CHECKING:
    from .coordinator import MediaSyncConfigEntry

# Files named in the overview's "show all files" list. It folds away, but a
# dialog still has to carry it.
MAX_SHOWN_FILES = 400


def _issue_id(entry: ConfigEntry) -> str:
    """Return the issue id used for an entry's pending deletions."""
    return f"{ISSUE_PENDING_DELETIONS}_{entry.entry_id}"


def _format_deletions(pending: list[str]) -> str:
    """Render the pending deletions as a markdown list."""
    listed = [f"- `{path}`" for path in pending[:MAX_LISTED_DELETIONS]]
    if len(pending) > MAX_LISTED_DELETIONS:
        listed.append(f"- … and {len(pending) - MAX_LISTED_DELETIONS} more")
    return "\n".join(listed)


def async_manage_pending_deletions_issue(
    hass: HomeAssistant, entry: ConfigEntry, state: SyncState
) -> None:
    """Raise or clear the repair issue that confirms pending deletions."""
    if not state.pending:
        ir.async_delete_issue(hass, DOMAIN, _issue_id(entry))
        return

    ir.async_create_issue(
        hass,
        DOMAIN,
        _issue_id(entry),
        is_fixable=True,
        issue_domain=DOMAIN,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_PENDING_DELETIONS,
        translation_placeholders={
            "title": entry.title,
            "count": str(state.pending_count),
            "deletions": _format_deletions(state.pending),
        },
        data={"entry_id": entry.entry_id},
    )


def _side_phrase(side: str) -> str:
    """Say where a group's files actually are."""
    if side == SIDE_LOCAL:
        return "on Home Assistant only"
    if side == SIDE_REMOTE:
        return "on the server only"
    return "on one side only"


def _sides(side: str) -> tuple[str, str]:
    """Where copying takes a group's files, and where deleting removes them."""
    if side == SIDE_LOCAL:
        return "to the server", "from Home Assistant"
    if side == SIDE_REMOTE:
        return "to Home Assistant", "from the server"
    return "to the other side", "for good"


def _escape(text: str) -> str:
    """Make a name safe to put inside HTML in a markdown description."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _code(text: str) -> str:
    """Show a name as code, so markdown leaves its characters alone."""
    fence = "``" if "`" in text else "`"
    return f"{fence}{text}{fence}"


def _plural(count: int, one: str, many: str) -> str:
    """Say a count with the right noun."""
    return f"{count} {one if count == 1 else many}"


def _format_size(size: int) -> str:
    """A size the way a file manager shows it."""
    if size < 1024:
        return f"{size} B"
    value = float(size)
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024
        if value < 1024 or unit == "TB":
            break
    return f"{value:.1f} {unit}" if value < 100 else f"{value:.0f} {unit}"


def _day(moment: datetime, *, year: bool = True) -> str:
    """A date in Home Assistant's time zone, such as 3 Dec 2026."""
    local = dt_util.as_local(moment)
    return f"{local.day} {local:%b %Y}" if year else f"{local.day} {local:%b}"


def _when(moment: datetime) -> str:
    """A date and time in Home Assistant's time zone."""
    return f"{_day(moment)}, {dt_util.as_local(moment):%H:%M}"


def _state(reason: str, side: str) -> str:
    """What is known about why an item is on one side only."""
    here, there = "Home Assistant", "the server"
    if side == SIDE_REMOTE:
        here, there = there, here
    if reason == REASON_GONE:
        return f"gone from {there}"
    if reason == REASON_NEW:
        return f"new on {here}"
    return ""


def _window(
    since_from: datetime | None, since_to: datetime | None, state: str = ""
) -> str:
    """When an item became one-sided, as closely as it is known."""
    if since_to is None:
        return state
    if since_from is None:
        if state:
            return f"{state}, noticed on {_when(since_to)}"
        return f"found on one side only on {_when(since_to)}"
    start, end = dt_util.as_local(since_from), dt_util.as_local(since_to)
    if start.date() == end.date():
        span = f"{_day(end)}, {start:%H:%M}–{end:%H:%M}"
    elif (start.year, start.month) == (end.year, end.month):
        span = f"{start.day}–{end.day} {end:%b %Y}"
    elif start.year == end.year:
        span = f"{_day(start, year=False)} – {_day(end)}"
    else:
        span = f"{_day(start)} – {_day(end)}"
    return f"{state or 'on one side only'} since {span}"


def _trim(path: str) -> str:
    """A folder without its trailing slash, unless that would leave nothing."""
    trimmed = path.rstrip("/")
    return path if not trimmed or trimmed.endswith(":") else trimmed


def _describe(details: ItemDetails | None, side: str = SIDE_LOCAL) -> str:
    """What is known about an item, to follow its name."""
    if details is None:
        return ""
    parts: list[str] = []
    if details.is_dir:
        parts.append("folder")
    elif details.size is not None:
        parts.append(_format_size(details.size))
    if details.modified is not None:
        parts.append(f"modified {_when(details.modified)}")
    if details.deleted is not None:
        parts.append(f"deleted on the server {_when(details.deleted)}")
    elif window := _window(
        details.since_from, details.since_to, _state(details.reason, side)
    ):
        parts.append(window)
    return "".join(f" · {part}" for part in parts)


@dataclass(kw_only=True)
class _Row:
    """One folder the review shows, with the candidates inside it.

    items is None when the full list could not be read; such a folder can
    only be decided as a whole.
    """

    group: PendingGroup
    items: list[str] | None

    @property
    def pair(self) -> str:
        """The folder pair, without the direction."""
        label = self.group.label
        for direction in (" pull", " push"):
            if label.endswith(direction):
                return label[: -len(direction)]
        return label

    @property
    def folder(self) -> str:
        """The folder as a person would name it."""
        return "top level" if self.group.folder == ROOT_GROUP else self.group.folder

    @property
    def count(self) -> int:
        """How many candidates the folder holds."""
        return len(self.items) if self.items is not None else self.group.count

    def relative(self, path: str) -> str:
        """A candidate's path inside its folder."""
        if self.group.folder == ROOT_GROUP:
            return path
        return path[len(self.group.folder) + 1 :]

    def contains(self, path: str) -> bool:
        """Whether a candidate path lies in this folder."""
        if self.group.folder == ROOT_GROUP:
            return "/" not in path
        return path.startswith(f"{self.group.folder}/")


def _build_rows(
    groups: list[PendingGroup], items: list[tuple[str, str]] | None
) -> list[_Row]:
    """Put every candidate into the folder row the app grouped it under.

    Folders can nest when the grouping mixes levels, so a candidate goes to
    the deepest folder that holds it - never to two.
    """
    if items is None:
        return [_Row(group=group, items=None) for group in groups]
    rows = [_Row(group=group, items=[]) for group in groups]
    for label, path in items:
        best: _Row | None = None
        for row in rows:
            if row.group.label != label or not row.contains(path):
                continue
            if best is None or len(row.group.folder) > len(best.group.folder):
                best = row
        if best is not None:
            cast("list[str]", best.items).append(path)
    return [row for row in rows if row.items]


class PendingDeletionsRepairFlow(RepairsFlow):
    """Let the user decide, folder by folder and file by file.

    The overview lists every folder with what has been decided for it so far.
    Opening one lists its files; deciding on everything at once is the short
    path. Nothing is carried out until the choices are reviewed and applied,
    and until then they can be changed as often as you like.
    """

    def __init__(self, entry: MediaSyncConfigEntry) -> None:
        """Initialize the flow."""
        self.entry = entry
        self._rows: list[_Row] = []
        # (label, path) -> keep or delete, for rows whose files are known.
        # (label, folder) -> keep or delete, for rows decided only as a whole.
        # Both are the coordinator's, so choices not applied yet are still
        # there when the review is opened again.
        self._choices: dict[tuple[str, str], str] = {}
        self._whole: dict[tuple[str, str], str] = {}
        # (label, path) -> what the app knows about the item.
        self._details: dict[tuple[str, str], ItemDetails] = {}
        # Pair name -> where it lives on both sides.
        self._pairs: dict[str, PairLocation] = {}
        self._current = 0

    @override
    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        """Take a copy of what is waiting, then show the overview."""
        coordinator = self.entry.runtime_data
        groups = coordinator.data.groups
        # An app older than 1.5.0 reports no groups, so there is nothing to
        # review folder by folder. Fall back to the all-or-nothing question
        # rather than showing an empty form.
        if not groups:
            return await self.async_step_confirm()
        # The review works from a copy taken now. A run that starts while it
        # is open replaces the live list, and choices made here must keep
        # meaning what they meant when they were made.
        items = await coordinator.client.async_get_pending_items()
        self._details = await coordinator.client.async_get_pending_details()
        self._pairs = coordinator.data.pairs
        self._rows = _build_rows(groups, items)
        if not self._rows:
            return self.async_abort(reason="nothing_pending")
        # Newest first within a folder: what changed most recently is usually
        # what the review is about. Items without a time keep their order,
        # after the rest.
        for row in self._rows:
            if row.items:
                row.items.sort(key=lambda path, row=row: self._age(row, path))
        self._restore_choices()
        return await self.async_step_overview()

    def _detail(self, row: _Row, path: str) -> str:
        """What is known about one item of a row, to follow its name."""
        return _describe(
            self._details.get((row.group.label, path)), row.group.side
        )

    def _age(self, row: _Row, path: str) -> float:
        """A sort key that puts the most recently modified item first."""
        details = self._details.get((row.group.label, path))
        if details is None or details.modified is None:
            return float("inf")
        return -details.modified.timestamp()

    def _restore_choices(self) -> None:
        """Pick up the choices made last time, for what is still waiting.

        Closing the review used to lose every choice that had not been
        applied, and nothing said that they had not been. Choices for items
        that are no longer waiting are dropped, so a choice is never carried
        over to something it was not made for.
        """
        coordinator = self.entry.runtime_data
        files = {
            (row.group.label, path) for row in self._rows for path in row.items or []
        }
        folders = {
            (row.group.label, row.group.folder)
            for row in self._rows
            if row.items is None
        }
        for key in [key for key in coordinator.review_choices if key not in files]:
            del coordinator.review_choices[key]
        for key in [key for key in coordinator.review_whole if key not in folders]:
            del coordinator.review_whole[key]
        self._choices = coordinator.review_choices
        self._whole = coordinator.review_whole

    # ---- what has been decided ------------------------------------------

    def _row_choices(self, index: int) -> list[str | None]:
        """Each candidate's choice in one row, or the whole row's."""
        row = self._rows[index]
        if row.items is None:
            return [self._whole.get((row.group.label, row.group.folder))] * row.count
        label = row.group.label
        return [self._choices.get((label, path)) for path in row.items]

    def _set_row(self, index: int, action: str | None) -> None:
        """Decide a whole row, or clear it with None."""
        row = self._rows[index]
        if row.items is None:
            key = (row.group.label, row.group.folder)
            if action:
                self._whole[key] = action
            else:
                self._whole.pop(key, None)
            return
        for path in row.items:
            if action:
                self._choices[(row.group.label, path)] = action
            else:
                self._choices.pop((row.group.label, path), None)

    def _status(self, index: int) -> str:
        """Say what has been decided for one row."""
        choices = self._row_choices(index)
        keep = choices.count(ACTION_KEEP)
        delete = choices.count(ACTION_DELETE)
        if not keep and not delete:
            return "undecided"
        if keep == len(choices):
            return "all to copy"
        if delete == len(choices):
            return "all to delete"
        parts = []
        if keep:
            parts.append(f"{keep} to copy")
        if delete:
            parts.append(f"{delete} to delete")
        if undecided := len(choices) - keep - delete:
            parts.append(f"{undecided} undecided")
        return ", ".join(parts)

    def _decided(self) -> int:
        """How many candidates have a choice."""
        return sum(
            sum(1 for choice in self._row_choices(index) if choice)
            for index in range(len(self._rows))
        )

    # ---- the overview -----------------------------------------------------

    async def async_step_overview(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        """List every folder with its state, plus the two ways forward."""
        total = sum(row.count for row in self._rows)
        decided = self._decided()
        # Said plainly: a choice made in a folder is only noted, and closing
        # the review without applying used to look as if it had been done.
        apply = f"Review and apply - {decided} of {total} decided"
        if decided:
            apply += ", not applied yet"
        options: dict[str, str] = {
            "apply": apply,
            "everything": "Decide on everything at once",
        }
        for index, row in enumerate(self._rows[:MAX_REVIEW_FOLDERS]):
            options[f"folder_{index}"] = (
                f"{row.pair} · {row.folder} - "
                f"{_plural(row.count, 'file', 'files')} "
                f"{_side_phrase(row.group.side)} · {self._status(index)}"
            )
        more = ""
        if len(self._rows) > MAX_REVIEW_FOLDERS:
            hidden = len(self._rows) - MAX_REVIEW_FOLDERS
            more = (
                f"\n\n{_plural(hidden, 'more folder is', 'more folders are')} "
                "not listed here. Deciding on everything at once covers them."
            )
        return self.async_show_menu(
            step_id="overview",
            menu_options=options,
            description_placeholders={
                "count": str(total),
                "folders": str(len(self._rows)),
                "files": self._all_files(),
                "more": more,
                "explain": self._explain(),
            },
        )

    def _explain(self) -> str:
        """Say why the items wait, as far as the app could tell.

        The app cannot always: an item found before it kept count of what was
        on both sides, or by an older app, may be either.
        """
        reasons = {
            details.reason
            if (details := self._details.get((row.group.label, path)))
            else ""
            for row in self._rows
            for path in row.items or [""]
        }
        if reasons == {REASON_GONE}:
            return (
                "They were on both sides before and are now gone from one of them, "
                "so they were deleted there. **Delete** carries that over and "
                "removes them from the side that still has them. **Copy** brings "
                "them back."
            )
        if reasons == {REASON_NEW}:
            return (
                "They were never on both sides, so they are new. **Copy** gives "
                "them to the other side. **Delete** removes them from the side "
                "that has them."
            )
        known = (
            "Where a file says it is gone, it was on both sides before and was "
            "deleted on one; where it says it is new, it was not. For the others "
            "there is no way to tell"
            if reasons - {""}
            else "Something can be missing because it was deleted there, or because "
            "it was just added here - there is no way to tell the two apart"
        )
        return (
            f"{known}, so you decide. **Copy** gives the other side the files. "
            "**Delete** removes them from the side that still has them."
        )

    def _all_files(self) -> str:
        """Every file, folder by folder, folded away until asked for."""
        lines: list[str] = []
        shown = 0
        for number, row in enumerate(self._rows):
            if shown >= MAX_SHOWN_FILES:
                left = len(self._rows) - number
                lines.append(
                    f"… and {_plural(left, 'more folder', 'more folders')} - "
                    "open them from the list below."
                )
                break
            lines.append(
                f"**{_escape(row.pair)} · {_escape(row.folder)}** "
                f"({_side_phrase(row.group.side)})"
            )
            names = (
                [
                    f"{_code(row.relative(path))}{self._detail(row, path)}"
                    for path in row.items
                ]
                if row.items is not None
                else [_code(name) for name in row.group.examples]
            )[: MAX_SHOWN_FILES - shown]
            lines.extend(f"- {name}" for name in names)
            shown += len(names)
            if len(names) < row.count:
                lines.append(f"- … {_plural(row.count, 'file', 'files')} in all")
            lines.append("")
        total = sum(row.count for row in self._rows)
        body = "\n".join(lines).rstrip()
        return (
            f"<details><summary>Show all {_plural(total, 'file', 'files')}</summary>"
            f"\n\n{body}\n\n</details>"
        )

    # ---- one folder -------------------------------------------------------

    async def _async_open_folder(self, index: int) -> RepairsFlowResult:
        """Show one folder, chosen from the overview."""
        self._current = index
        return self._show_folder()

    def _folder_placeholders(self, row: _Row) -> dict[str, str]:
        """What a folder's form says about it."""
        to, away = _sides(row.group.side)
        return {
            "pair": row.pair,
            "folder": row.folder,
            "count": str(row.count),
            "where": _side_phrase(row.group.side),
            "copy_to": f"Copy {to}",
            "delete_from": f"Delete {away}",
            "location": self._location(row),
        }

    def _location(self, row: _Row) -> str:
        """Where a folder is, on both sides, for the top of its form.

        The title only names the folder within its pair. Without where that
        is, an old photo and a new one look the same.
        """
        heading = (
            f"**{_escape(row.pair)} › {_escape(row.folder)}** · "
            f"{_plural(row.count, 'file', 'files')} {_side_phrase(row.group.side)}"
        )
        where = self._pairs.get(row.pair)
        if where is None or not (where.local or where.server):
            return heading
        inside = "" if row.group.folder == ROOT_GROUP else f"{row.group.folder}/"
        missing = " · not there"
        lines: list[str] = []
        if where.local:
            lines.append(
                f"On Home Assistant: {_code(_trim(where.local + inside))}"
                f"{missing if row.group.side == SIDE_REMOTE else ''}"
            )
        if where.server:
            server = _trim(where.server + inside)
            line = (
                f"On the server: {_code(server)}"
                f"{missing if row.group.side == SIDE_LOCAL else ''}"
            )
            if where.web:
                line += (
                    f" · [open in Nextcloud]({where.web}/index.php/apps/files/"
                    f"?dir={quote(server, safe='/')})"
                )
                if any(
                    (details := self._details.get((row.group.label, path)))
                    and details.deleted
                    for path in row.items or []
                ):
                    line += (
                        f" · [trash bin]({where.web}/index.php/apps/files/"
                        "?view=trashbin)"
                    )
            lines.append(line)
        # Two spaces end a line in markdown without starting a new paragraph.
        return f"{heading}\n\n" + "  \n".join(lines)

    def _show_folder(self, errors: dict[str, str] | None = None) -> RepairsFlowResult:
        """List a folder's files under the two actions, as chosen so far."""
        row = self._rows[self._current]
        placeholders = self._folder_placeholders(row)

        if row.items is None or len(row.items) > MAX_REVIEW_ITEMS:
            choices = set(self._row_choices(self._current))
            current = choices.pop() if len(choices) == 1 else None
            schema = vol.Schema(
                {
                    vol.Required(CONF_FOLDER_ACTION): SelectSelector(
                        SelectSelectorConfig(
                            options=[REVIEW_UNDECIDED, ACTION_KEEP, ACTION_DELETE],
                            mode=SelectSelectorMode.LIST,
                            translation_key="folder_action",
                        )
                    )
                }
            )
            return self.async_show_form(
                step_id="folder_whole",
                data_schema=self.add_suggested_values_to_schema(
                    schema, {CONF_FOLDER_ACTION: current or REVIEW_UNDECIDED}
                ),
                errors=errors,
                description_placeholders=placeholders,
                last_step=False,
            )

        label = row.group.label
        options = [
            SelectOptionDict(
                value=path, label=f"{row.relative(path)}{self._detail(row, path)}"
            )
            for path in row.items
        ]
        list_config = SelectSelectorConfig(
            options=options, multiple=True, mode=SelectSelectorMode.LIST
        )
        # A form cannot tick its own boxes, so "all" is a choice of its own,
        # carried out when the form is sent. It overrides the ticks.
        to, away = _sides(row.group.side)
        them = "the file" if row.count == 1 else f"all {row.count}"
        all_config = SelectSelectorConfig(
            options=[
                SelectOptionDict(value=FOLDER_AS_TICKED, label="As ticked below"),
                SelectOptionDict(value=ACTION_KEEP, label=f"Copy {them} {to}"),
                SelectOptionDict(value=ACTION_DELETE, label=f"Delete {them} {away}"),
                SelectOptionDict(
                    value=REVIEW_UNDECIDED, label=f"Leave {them} undecided"
                ),
            ],
            mode=SelectSelectorMode.LIST,
        )
        schema = vol.Schema(
            {
                vol.Required(CONF_FOLDER_ALL, default=FOLDER_AS_TICKED): SelectSelector(
                    all_config
                ),
                vol.Optional(CONF_KEEP): SelectSelector(list_config),
                vol.Optional(CONF_DELETE): SelectSelector(list_config),
            }
        )
        suggested = {
            CONF_FOLDER_ALL: FOLDER_AS_TICKED,
            CONF_KEEP: [
                path
                for path in row.items
                if self._choices.get((label, path)) == ACTION_KEEP
            ],
            CONF_DELETE: [
                path
                for path in row.items
                if self._choices.get((label, path)) == ACTION_DELETE
            ],
        }
        return self.async_show_form(
            step_id="folder",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
            description_placeholders=placeholders,
            # The button only notes the choices and goes back to the folders.
            # A plain "Submit" here read as if the files were dealt with.
            last_step=False,
        )

    async def async_step_folder(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        """Take the choices for one folder's files, then go back."""
        if user_input is None:
            return self._show_folder()
        row = self._rows[self._current]
        everything = user_input.get(CONF_FOLDER_ALL, FOLDER_AS_TICKED)
        if everything in (ACTION_KEEP, ACTION_DELETE, REVIEW_UNDECIDED):
            # Every file of the folder, whatever is ticked below.
            self._set_row(
                self._current, None if everything == REVIEW_UNDECIDED else everything
            )
            return await self.async_step_overview()
        keep = set(user_input.get(CONF_KEEP, []))
        delete = set(user_input.get(CONF_DELETE, []))
        if keep & delete:
            return self._show_folder(errors={"base": "both_lists"})
        for path in row.items or []:
            key = (row.group.label, path)
            if path in keep:
                self._choices[key] = ACTION_KEEP
            elif path in delete:
                self._choices[key] = ACTION_DELETE
            else:
                self._choices.pop(key, None)
        return await self.async_step_overview()

    async def async_step_folder_whole(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        """Take one choice for a folder too big to list, then go back."""
        if user_input is None:
            return self._show_folder()
        action = user_input.get(CONF_FOLDER_ACTION)
        self._set_row(
            self._current, action if action in (ACTION_KEEP, ACTION_DELETE) else None
        )
        return await self.async_step_overview()

    # ---- everything at once ---------------------------------------------

    async def async_step_everything(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        """One choice for every folder - a whole run usually goes one way."""
        if user_input is not None:
            action = user_input.get(CONF_EVERYTHING)
            for index in range(len(self._rows)):
                self._set_row(
                    index, action if action in (ACTION_KEEP, ACTION_DELETE) else None
                )
            return await self.async_step_overview()

        total = sum(row.count for row in self._rows)
        return self.async_show_form(
            step_id="everything",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_EVERYTHING): SelectSelector(
                        SelectSelectorConfig(
                            options=[ACTION_KEEP, ACTION_DELETE, REVIEW_UNDECIDED],
                            mode=SelectSelectorMode.LIST,
                            translation_key="everything_action",
                        )
                    )
                }
            ),
            description_placeholders={
                "count": str(total),
                "folders": str(len(self._rows)),
            },
            last_step=False,
        )

    # ---- carrying it out --------------------------------------------------

    def _app_reads_files(self) -> bool:
        """Whether the app acts on a decision naming a single file.

        An older app leaves such a decision alone, which is safe but would
        look as if nothing had happened. When the version is not known, the
        file-level form is used and the worst case is that same safe outcome.
        """
        version = self.entry.runtime_data.app_version
        if not version:
            return True
        try:
            return AwesomeVersion(version) >= AwesomeVersion(APP_VERSION_FILE_DECISIONS)
        except Exception:  # noqa: BLE001 - an odd version string is not fatal
            return True

    def _decisions(self) -> tuple[list[tuple[str, str, str]], bool]:
        """Turn the choices into decisions for the app, and say if they fit.

        A folder decided as a whole is named as the folder, which every app
        version understands. Anything picked file by file names each file,
        which needs app 2.5.1 - the second value says whether that is a
        problem.
        """
        decisions: list[tuple[str, str, str]] = []
        needs_files = False
        reads_files = self._app_reads_files()
        for index, row in enumerate(self._rows):
            label = row.group.label
            choices = self._row_choices(index)
            if not any(choices):
                continue
            uniform = len(set(choices)) == 1
            # A folder can hold another row's folder, and a folder decision
            # takes everything below it - so a folder is only named for a row
            # that nothing else nests inside.
            nested = any(
                other is not row
                and other.group.label == label
                and row.group.folder != ROOT_GROUP
                and other.group.folder.startswith(f"{row.group.folder}/")
                for other in self._rows
            )
            if row.items is None or (uniform and not nested and not reads_files):
                if uniform:
                    decisions.append((cast("str", choices[0]), label, row.group.folder))
                continue
            if not reads_files:
                needs_files = True
                continue
            for path, choice in zip(row.items, choices, strict=True):
                if choice:
                    decisions.append((choice, label, path))
        return decisions, not needs_files

    def _apply_placeholders(self) -> dict[str, str]:
        """Counts and the deletions, file by file, for the last look."""
        keep = delete = 0
        doomed: list[str] = []
        for index, row in enumerate(self._rows):
            choices = self._row_choices(index)
            keep += choices.count(ACTION_KEEP)
            delete += choices.count(ACTION_DELETE)
            if row.items is None:
                # A whole row has one choice, repeated for each of its files.
                if choices and choices[0] == ACTION_DELETE:
                    doomed.append(
                        f"- {_code(f'{row.pair} › {row.folder}')} - all "
                        f"{_plural(row.count, 'file', 'files')} {_side_phrase(row.group.side)}"
                    )
                continue
            for path, choice in zip(row.items, choices, strict=True):
                if choice == ACTION_DELETE:
                    doomed.append(
                        f"- {_code(f'{row.pair} › {path}')} - "
                        f"{_side_phrase(row.group.side)}"
                        f"{self._detail(row, path)}"
                    )
        total = sum(row.count for row in self._rows)
        if len(doomed) > MAX_LISTED_DELETIONS:
            doomed = doomed[:MAX_LISTED_DELETIONS] + [
                f"- … and {len(doomed) - MAX_LISTED_DELETIONS} more"
            ]
        return {
            "keep_count": str(keep),
            "delete_count": str(delete),
            "skipped_count": str(total - keep - delete),
            "delete_list": "\n".join(doomed) or "- nothing",
            "version": APP_VERSION_FILE_DECISIONS,
        }

    async def async_step_apply(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        """Show what the choices come to, then carry them out."""
        decisions, fits = self._decisions()
        placeholders = self._apply_placeholders()
        errors: dict[str, str] = {}

        if not fits:
            # Said as soon as the summary opens: choices the app cannot carry
            # out are left out of the decisions, and the counts alone would
            # make it look as if nothing had been chosen.
            errors["base"] = "app_too_old"
        elif not decisions:
            # Nothing to carry out: going on simply returns to the overview.
            if user_input is not None:
                return await self.async_step_overview()
            errors["base"] = "nothing_chosen"
        elif user_input is not None:
            coordinator = self.entry.runtime_data
            if coordinator.data.running:
                errors["base"] = "running"
            else:
                try:
                    await coordinator.async_resolve(
                        decisions, requested_by="the review"
                    )
                except ServiceValidationError:
                    errors["base"] = "running"
                except HomeAssistantError:
                    errors["base"] = "start_failed"
                else:
                    # Carried out, so there is nothing left to remember.
                    coordinator.review_choices.clear()
                    coordinator.review_whole.clear()
                    return self.async_create_entry(data={})

        return self.async_show_form(
            step_id="apply",
            data_schema=vol.Schema({}),
            errors=errors,
            description_placeholders=placeholders,
            last_step=True,
        )

    # ---- an app too old to group -----------------------------------------

    async def async_step_confirm(
        self, user_input: dict[str, str] | None = None
    ) -> RepairsFlowResult:
        """Ask the all-or-nothing question, for an app too old to group."""
        coordinator = self.entry.runtime_data
        if user_input is not None:
            await coordinator.async_start_sync(
                ARG_ASSUME_YES, requested_by="the repair notification"
            )
            return self.async_create_entry(data={})

        return self.async_show_form(
            step_id="confirm",
            data_schema=vol.Schema({}),
            description_placeholders={
                "count": str(coordinator.data.pending_count),
                "deletions": _format_deletions(coordinator.data.pending),
            },
        )


def _folder_step(index: int) -> Any:
    """Make the step that opens one folder from the overview.

    The overview offers each folder as a menu entry, and a menu entry is the
    name of a step, so every folder it can list needs a step of its own.
    """

    async def step(
        self: PendingDeletionsRepairFlow, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        return await self._async_open_folder(index)

    step.__name__ = f"async_step_folder_{index}"
    return step


for _index in range(MAX_REVIEW_FOLDERS):
    setattr(
        PendingDeletionsRepairFlow, f"async_step_folder_{_index}", _folder_step(_index)
    )


async def async_create_fix_flow(
    hass: HomeAssistant,
    issue_id: str,
    data: dict[str, str | int | float | None] | None,
) -> RepairsFlow:
    """Create a flow to fix a Media Sync issue."""
    assert data is not None
    entry = hass.config_entries.async_get_entry(str(data["entry_id"]))
    assert entry is not None
    return PendingDeletionsRepairFlow(cast("MediaSyncConfigEntry", entry))
