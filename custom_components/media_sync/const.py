"""Constants for the Media Sync integration."""

from datetime import timedelta
import logging
from typing import Final

DOMAIN: Final = "media_sync"

LOGGER = logging.getLogger(__package__)

ADDON_NAME: Final = "Media Sync"

# The Supervisor builds an app's full slug from the repository it was installed
# from, so only this suffix is ours and the rest has to be discovered at
# runtime.
ADDON_SLUG_SUFFIX: Final = "media_sync"

CONF_ADDON_SLUG: Final = "addon_slug"

# Shared with the app through the config folder; all relative to it.
STATE_PATH: Final = "media_sync/state.json"
REQUEST_PATH: Final = "media_sync/request.json"
LOG_PATH: Final = "media_sync/media-sync.log"

UPDATE_INTERVAL_IDLE: Final = timedelta(minutes=5)
UPDATE_INTERVAL_RUNNING: Final = timedelta(seconds=15)

ARG_DRY_RUN: Final = "--dry-run"
ARG_SCAN_ONLY: Final = "--scan-only"
ARG_PULL_ONLY: Final = "--pull-only"
ARG_PUSH_ONLY: Final = "--push-only"
ARG_ASSUME_YES: Final = "--yes"

DIRECTION_BOTH: Final = "both"
DIRECTION_PULL: Final = "pull"
DIRECTION_PUSH: Final = "push"

DIRECTION_ARGS: Final = {
    DIRECTION_BOTH: (),
    DIRECTION_PULL: (ARG_PULL_ONLY,),
    DIRECTION_PUSH: (ARG_PUSH_ONLY,),
}

ISSUE_PENDING_DELETIONS: Final = "pending_deletions"

# Longest list of paths rendered into the repair issue description.
MAX_LISTED_DELETIONS: Final = 25

CONF_CHECK_INTERVAL: Final = "check_interval"

# A scheduled check can only override the direction. Sending no arguments
# leaves the app to use whatever direction its own settings say, so that is
# named honestly rather than being called "both".
CHECK_DIRECTION_APP: Final = "app"
CHECK_DIRECTION_ARGS: Final = {
    CHECK_DIRECTION_APP: (),
    DIRECTION_PULL: (ARG_PULL_ONLY,),
    DIRECTION_PUSH: (ARG_PUSH_ONLY,),
}
CONF_CHECK_DIRECTION: Final = "check_direction"

# 0 turns scheduled checks off, which is the default.
DEFAULT_CHECK_INTERVAL: Final = 0
DEFAULT_CHECK_DIRECTION: Final = DIRECTION_PULL

# --- telling Home Assistant a run has finished -------------------------------
# Fired once when a run ends, carrying everything a notification would want to
# say. An automation triggered on this needs no service calls, no waiting for
# the status to settle, and no entity ids - which is where hand-written ones
# tend to go wrong.
EVENT_RUN_FINISHED: Final = "media_sync_run_finished"

# Who to tell, and when. Empty means nobody, which is the default: an
# integration that starts mailing people because it was updated would be a
# poor guest.
CONF_NOTIFY_TARGET: Final = "notify_target"
CONF_NOTIFY_WHEN: Final = "notify_when"

NOTIFY_WHEN_CHANGES: Final = "changes"
NOTIFY_WHEN_ALWAYS: Final = "always"
NOTIFY_WHEN_FAILURES: Final = "failures"

# How long a run that keeps failing the same way goes without another mention.
REPEAT_FAILURE_AFTER: Final = timedelta(days=1)
NOTIFY_WHEN: Final = [
    NOTIFY_WHEN_CHANGES,
    NOTIFY_WHEN_ALWAYS,
    NOTIFY_WHEN_FAILURES,
]
DEFAULT_NOTIFY_WHEN: Final = NOTIFY_WHEN_CHANGES

# --- reviewing what a sync left alone ---------------------------------------
# Decisions are written here for the app's --resolve run to pick up.
DECISIONS_PATH: Final = "media_sync/decisions.tsv"

# The complete list of candidates, which the state file only summarises.
# Read when a review opens, so every file can be shown and chosen.
PENDING_PATH: Final = "media_sync/pending.tsv"

# What the app knows about each candidate: size and modification time from
# the side that has it, when it became one-sided, and when it was deleted on
# the server. Written from app 2.6.0; the review shows less without it.
PENDING_INFO_PATH: Final = "media_sync/pending-info.tsv"

# Every file the runs have processed, the oldest first, from app 2.10.0. Only
# the latest are shown.
HISTORY_PATH: Final = "media_sync/history.tsv"
MAX_RECENT_FILES: Final = 50

# Why an item waits, as the app (from 2.9.0) writes it there. It keeps the
# names of the files it has seen on both sides: one of those that is now on
# one side only was deleted on the other, any other was added. Neither is
# written when the app cannot tell.
REASON_GONE: Final = "gone"
REASON_NEW: Final = "new"

# Most folders the review offers to open one by one; anything beyond is still
# covered by deciding on everything at once.
MAX_REVIEW_FOLDERS: Final = 60

# Most files a folder lists for choosing one by one. A bigger folder is
# decided as a whole - a form of thousands of boxes helps nobody.
MAX_REVIEW_ITEMS: Final = 200

# The first app version that acts on a decision naming a single file.
APP_VERSION_FILE_DECISIONS: Final = "2.5.1"

# Form fields of the review beyond the two lists.
CONF_FOLDER_ACTION: Final = "folder_action"
CONF_EVERYTHING: Final = "everything"
REVIEW_UNDECIDED: Final = "undecided"
# The choice at the top of a folder's form that applies to all its files, and
# its default, which leaves the decision to the ticks below.
CONF_FOLDER_ALL: Final = "folder_all"
FOLDER_AS_TICKED: Final = "as_ticked"

ARG_RESOLVE: Final = "--resolve"

ACTION_KEEP: Final = "keep"
ACTION_DELETE: Final = "delete"

# The folder a candidate sitting directly at a pair's root is grouped under.
# The app writes this literal, so both halves must agree on it.
ROOT_GROUP: Final = "(root)"

# Which side of a pair still holds a candidate. The app writes these.
SIDE_LOCAL: Final = "local"
SIDE_REMOTE: Final = "remote"

# Form field holding the files the user chose to keep.
CONF_KEEP: Final = "keep"

# Form field holding the files the user chose to delete. Kept separate from
# CONF_KEEP so deleting is an outright choice rather than the absence of one.
CONF_DELETE: Final = "delete"

# Example paths shown per review group. Two fits a form row without wrapping.
MAX_EXAMPLES: Final = 2

# Compare everything, ignoring the server's word that a folder is unchanged.
ARG_FULL: Final = "--full"
