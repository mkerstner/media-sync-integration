<div align="center">

<img src="https://raw.githubusercontent.com/mkerstner/media-sync/main/media_sync/logo.png" alt="Media Sync" width="420">

<h3>Home Assistant integration for Media Sync</h3>
<p>Buttons, status and deletion confirmation for the app that does the syncing.</p>

<a href="https://github.com/mkerstner/media-sync-integration/releases"><img alt="Release" src="https://img.shields.io/github/v/release/mkerstner/media-sync-integration?style=flat-square"></a>
<a href="https://github.com/mkerstner/media-sync"><img alt="App" src="https://img.shields.io/badge/companion-app-03a9f4?style=flat-square"></a>
<!-- ha-marketplace:exclude-start -->
<a href="https://my.home-assistant.io/redirect/hacs_repository/?owner=mkerstner&repository=media-sync-integration&category=integration"><img alt="Marketplace" src="https://img.shields.io/badge/Marketplace-add_from_link-41bdf5?style=flat-square"></a>
<!-- ha-marketplace:exclude-end -->

</div>

---

Buttons, status and deletion confirmation for the
[Media Sync app](https://github.com/mkerstner/media-sync), which keeps
your media library and a remote server in sync in both directions.

The app does the syncing. This integration gives it a face in Home Assistant.

<!-- ha-marketplace:exclude-start -->
## Install

Install the [Media Sync app](https://github.com/mkerstner/media-sync) first.
The integration comes from the Home Assistant **Marketplace**, which replaced
HACS in Home Assistant 2026.11.

[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=mkerstner&repository=media-sync-integration&category=integration)

1. Select the button above - or go to **Settings → Marketplace**, select
   **Add from link** in the upper-right corner, enter
   `mkerstner/media-sync-integration` and select **Add**. The first time, the
   Marketplace asks you to connect a GitHub account.
2. Open **Media Sync** and install it. It goes straight on to setup, which
   only asks you to confirm - no restart needed.

Updates arrive under **Settings → Updates**, like Home Assistant's own, with
the release notes alongside. Installing an update does need a restart.

On Home Assistant older than 2026.11 it installs through HACS instead: **⋮ →
Custom repositories**, add `https://github.com/mkerstner/media-sync-integration`
with the category **Integration**, install **Media Sync**, restart, then add it
under **Settings → Devices & services → Add integration**. Updating Home
Assistant moves it over to the Marketplace by itself.
<!-- ha-marketplace:exclude-end -->

## What you get

| Entity | |
| --- | --- |
| `button.media_sync_sync_now` | Run a full two-way sync |
| `button.media_sync_dry_run` | Show what would happen, change nothing |
| `button.media_sync_scan_for_deletions` | Look for deletions without copying |
| `sensor.media_sync_status` | Idle, running, completed or failed |
| `sensor.media_sync_pending_deletions` | How many items are awaiting a decision |
| `sensor.media_sync_last_successful_sync` | When the last real sync finished |
| `sensor.media_sync_last_run` | When anything last ran |
| `sensor.media_sync_last_run_duration` | How long the last run took |
| `sensor.media_sync_next_scheduled_check` | When the next scheduled check is due |
| `sensor.media_sync_recent_files` | The file processed last, with the latest 50 in its attributes |
| `sensor.media_sync_ssh_public_key` | The app's SSH public key, to give to the server - over SSH only (diagnostic) |

The SSH public key entity appears after the first run over SSH (with Media
Sync app 2.7.0 or newer). Open it to copy the key; a key too long for an
entity's value is shown whole in its attributes. Over WebDAV there is no key,
and an entity left from an earlier SSH setup shows as unavailable.

Actions for automations: `media_sync.sync` (with a direction and a dry-run
option), `media_sync.scan_deletions`, `media_sync.get_pending_deletions`,
`media_sync.get_changes`, and
`media_sync.confirm_deletions` for administrators.

### The files processed last

**Recent files** names the file that was copied or deleted last. Open it to see
the latest 50 in its attributes, with the time, whether each was `uploaded`,
`downloaded`, `deleted` or `failed`, and the path. It fills from the first file
that moves with Media Sync app 2.10.0 or newer, and says *Unknown* until then.

For a list on a dashboard, add a card, choose **Manual**, and paste this:

```yaml
type: markdown
title: Recent files
content: |
  | When | What | File |
  | :--- | :--- | :--- |
  {% for f in state_attr('sensor.media_sync_recent_files', 'files') or [] -%}
  | {{ as_timestamp(f.time) | timestamp_custom('%d %b %H:%M') }} | {{ f.action | capitalize }} | `{{ f.path | replace('|', '\\|') }}`{% if f.get('reason') %} - {{ f.reason | replace('|', '\\|') }}{% endif %} |
  {% endfor %}
```

For only the last ten, loop over
`(state_attr('sensor.media_sync_recent_files', 'files') or [])[:10]` instead.

The list is not recorded in Home Assistant's database. The app keeps all files
of the last days in `/config/media_sync/history.tsv`, and names those of each run
at the end of its log.

## Automations

### First, tell the app which folders to sync

Folders are configured once in the app, not per automation. An automation
decides *when* a sync runs and *how* — never *what*. Open
**Settings → Apps → Media Sync → Configuration** and add a pair for each
folder:

```yaml
folders:
  - name: Movies
    remote: Media/Movies
    local: /media/Movies
    exclude: ""
  - name: Photos
    remote: Media/Photos
    local: /media/Photos
    exclude: /Originals/
```

Both pairs are handled by every run, in one pass.

### Then trigger it

```yaml
automation:
  - alias: "Nightly media sync"
    triggers:
      - trigger: time
        at: "03:30:00"
    actions:
      - action: media_sync.sync
        data:
          config_entry: 01JQ8ZK4M7WXYZ0123456789AB
          direction: both
```

`config_entry` is the hard part to type by hand. Don't — go to
**Developer tools → Actions**, pick **Media Sync: Sync**, choose the
configuration from the dropdown, then switch the editor to YAML and copy what
it produced.

### Options you can vary per run

| Field | Values | Effect |
| --- | --- | --- |
| `direction` | `both`, `pull`, `push` | `both` keeps whichever copy is newer. `pull` only brings files down, `push` only sends them up. |
| `dry_run` | `true`, `false` | Report what would happen and change nothing. |
| `full` | `true`, `false` | Compare everything, including folders the server says have not changed. Needs app 2.1.0. |

A daily full comparison alongside a frequent quick one is the pairing worth
having. The quick check trusts the server when it says a folder has not
changed, which is right until something other than the server writes to the
storage behind the share:

```yaml
automation:
  - alias: "Full media sync overnight"
    triggers:
      - trigger: time
        at: "03:30:00"
    actions:
      - action: media_sync.sync
        data:
          config_entry: 01JQ8ZK4M7WXYZ0123456789AB
          direction: both
          full: true
```

Expect it to take as long as a first run, because that is what it is doing.

A weekly rehearsal that changes nothing, so you can see what has drifted:

```yaml
automation:
  - alias: "Weekly media sync rehearsal"
    triggers:
      - trigger: time
        at: "09:00:00"
    conditions:
      - condition: time
        weekday: [sun]
    actions:
      - action: media_sync.sync
        data:
          config_entry: 01JQ8ZK4M7WXYZ0123456789AB
          dry_run: true
```

One-way, after something else has written to the library:

```yaml
      - action: media_sync.sync
        data:
          config_entry: 01JQ8ZK4M7WXYZ0123456789AB
          direction: push
```

### Scheduled checks

A convenience for the common case. Set an interval and a check runs on its
own, doing exactly what pressing **Sync** does. It is worth having because the
remote server cannot announce its own changes — looking on a timer is the only
way to notice them.

Set it under **Settings → Devices & services → Media Sync → Configure**:

| Setting | Meaning |
| --- | --- |
| Run a check every | Minutes between checks. `0` turns it off, which is the default. |
| Which way a check should sync | `pull` for remote changes only, `push` for the reverse, or leave it on the app setting. |

#### What a check actually runs with

A check is an ordinary run. It takes everything from the app's own settings
and overrides only the direction:

| Setting | Comes from |
| --- | --- |
| Folders, includes, excludes | The app |
| Deletion protection | The app — a check never deletes while it is on |
| Test run only | The app — if that is on, checks change nothing |
| Remove leftover folders | The app |
| Sync log detail | The app |
| Direction | This option, unless left on *Whatever the app is set to* |

So a check cannot do anything a manual Sync would not. If deletion protection
is on, a check that finds deletions raises the usual notification and waits.

#### Choosing an interval

Two sensors help:

- `sensor.media_sync_last_run_duration` — how long the last run took.
- `sensor.media_sync_next_scheduled_check` — when the next one is due.

**Watch the duration before shortening the interval.** Every check compares
the whole tree over SSH, so on a large library a check can take minutes, and
an aggressive interval means near-continuous load on both ends. Pick an
interval comfortably longer than a typical run.

#### When an automation is the better answer

The interval is deliberately the only knob. For anything else — conditions, a
schedule helper, reacting to another entity, per-run options — write an
automation calling the Media Sync actions and leave the interval at 0:

```yaml
automation:
  - alias: "Overnight media check"
    triggers:
      - trigger: time_pattern
        hours: "/2"
    conditions:
      - condition: time
        after: "23:00:00"
        before: "07:00:00"
      - condition: state
        entity_id: media_player.living_room
        state: "idle"
    actions:
      - action: media_sync.sync
        data:
          config_entry: 01JQ8ZK4M7WXYZ0123456789AB
          direction: pull
```

That also gives you traces, which the built-in interval does not.

### Reacting to what a sync finds

Nothing is ever deleted without you confirming it, so a sync can end with items
waiting on a decision. Tell yourself about it rather than waiting to notice the
repair notification:

```yaml
automation:
  - alias: "Tell me about pending deletions"
    triggers:
      - trigger: numeric_state
        entity_id: sensor.media_sync_pending_deletions
        above: 0
    actions:
      - action: media_sync.get_pending_deletions
        data:
          config_entry: 01JQ8ZK4M7WXYZ0123456789AB
        response_variable: pending
      - action: notify.persistent_notification
        data:
          title: "Media Sync: {{ pending.count }} item(s) to decide on"
          message: >-
            {{ pending.deletions | join('\n') }}
```

`media_sync.get_pending_deletions` returns `count`, `deletions` and
`groups`. The first two give you the total and the paths; `groups` is the
folder-by-folder view, each entry carrying `label`, `side`, `folder`,
`count` and a couple of example filenames.

To catch failures, trigger on the status sensor instead:

```yaml
      - trigger: state
        entity_id: sensor.media_sync_status
        to: failed
```

### Getting told what a run did

Three ways, in order of how little you have to write.

#### 1. Let the integration send it

Under **Settings → Devices & services → Media Sync → Configure**:

| Setting | Meaning |
| --- | --- |
| Send a summary to | A notify entity - an email address, the mobile app, a chat service. Empty sends nothing, which is the default. |
| When to send a summary | *Only when something happened* · *After every run* · *Only when a run fails* |

*Only when something happened* is the useful one. It covers a run that moved
files, a run that failed, and a change to the review list - and nothing else,
so a check every ten minutes that finds nothing to do says nothing, and an
unanswered review of 4530 items is reported once rather than 144 times a day.

**A run that keeps failing the same way** is reported once, and again after a
day at most, until something else fails or a run works. That goes for *Only when
a run fails* too. *After every run* sends one every time.

What arrives:

```
Media Sync completed - 12 moved, 3 to review

Documents to the server: 12 new, 3 updated
Photos to Home Assistant: 0 new, 1 updated

3 item(s) exist on one side only:
  Documents push - Private/Tax 2026: 3, server only
Confirm or dismiss them from the repair notification.

Took 47 seconds.
```

When something did not go, the summary says what and why (names need app 2.9.3):

```
Media Sync FAILED - 0 moved, 1 failed, 3 to review

Nothing moved.

1 item(s) could not be transferred:
  Documents push - Work/report.pdf: Failed to copy: 507 Insufficient Storage
```

**It is plain text.** `notify.send_message` carries a title and a message and
nothing else, so there is no HTML and no attachment. Producing those would
mean the integration knowing about one particular mail integration, which it
deliberately does not. If you want the table, write the automation below.

**Every run says what happened to its summary.** The app's **Log** tab gets
one line per finished run, so a missing mail has an answer:

```
2026-10-18 10:21:04  summary sent to notify.send_email_example (files moved)
2026-10-18 10:31:03  summary not sent - nothing moved, nothing failed, and the review list did not change
2026-10-18 10:41:05  summary could not be sent to notify.send_email_example: <the notifier's own error>
2026-10-18 10:51:04  summary not sent - the same failure was already reported, and is mentioned again after a day at most
```

#### 2. Trigger an automation on the run finishing

The integration fires `media_sync_run_finished` once for every run that ends,
carrying everything a message could want - including a run over in seconds,
and one followed straight away by the next. No waiting for the status to
settle, no follow-up action calls, no entity ids to spell:

```yaml
automation:
  - alias: "Media Sync mail"
    triggers:
      - trigger: event
        event_type: media_sync_run_finished
        event_data:
          worth_reporting: true
    actions:
      - action: smtp.send_message
        target:
          entity_id: notify.YOUR_SMTP_ENTITY
        data:
          title: >-
            Media Sync {{ trigger.event.data.status }} -
            {{ trigger.event.data.totals.total }} moved,
            {{ trigger.event.data.pending.count }} to review
          message: "{{ trigger.event.data.summary }}"
```

`worth_reporting` in the trigger is the same judgement the built-in option
makes, so the automation stays quiet on a run that did nothing. Drop that line
to hear about every run.

The payload:

| Field | |
| --- | --- |
| `status` | `ok` or `failed` |
| `mode` | `sync`, or `dry_run` when it only rehearsed |
| `direction` | `both`, `pull` or `push` |
| `started`, `finished`, `duration` | timestamps, and seconds |
| `worth_reporting` | whether anything happened worth saying; the same failure again within a day is not |
| `repeated_failure` | whether the run failed the same way as one already reported within a day |
| `reasons` | any of `moved`, `review_changed`, `failed` |
| `totals` | `new`, `updated`, `deleted`, `failed`, `total` |
| `pairs` | the same per folder pair and direction, with `examples`, and `failed_examples` as `path: reason` |
| `pending` | `count` and `groups`, as *Get pending deletions* returns them |
| `summary` | the whole thing as readable text, ready to send |

For an HTML mail, build the body from `pairs` and `pending.groups`:

```jinja
{% set d = trigger.event.data %}
<h2>Media Sync {{ d.status }}</h2>
<p>Took {{ d.duration }} seconds.</p>
{% if d.totals.total %}
  <ul>
  {% for p in d.pairs %}
    <li>{{ p.pair }} {{ 'to the server' if p.direction == 'push' else 'to Home Assistant' }}:
        {{ p.new }} new, {{ p.updated }} updated</li>
  {% endfor %}
  </ul>
{% endif %}
{% if d.pending.count %}
  <table cellpadding="6" border="1" style="border-collapse:collapse">
    {% for g in d.pending.groups %}
      <tr><td>{{ g.label }}</td><td>{{ g.folder }}</td>
          <td align="right">{{ g.count }}</td>
          <td>{{ 'Home Assistant only' if g.side == 'local' else 'server only' }}</td></tr>
    {% endfor %}
  </table>
{% endif %}
```

#### 3. Ask afterwards

`media_sync.get_pending_deletions` and `media_sync.get_changes` return the same
facts on demand, for an automation that runs on its own schedule rather than on
the run. Both read the recorded result and do no work on the server.

#### Two things that catch people out

**Do not write `trigger.to_state`** unless a state trigger is the only thing
that can start the automation. On a time trigger, or when you press **Run
actions** to test it, there is no such thing and the template fails with
`'dict object' has no attribute 'to_state'`. With the event above, use
`trigger.event.data` instead - it is always there.

**Pressing the button does not wait.** `button.press` starts a run and returns
at once, so reading the results on the next line reports the *previous* run and
the mail goes out while this one is still going. Triggering on the event avoids
the problem entirely. If you must start the run yourself and then read it:

```yaml
      - action: button.press
        target:
          entity_id: button.media_sync_sync_now
      - wait_template: "{{ is_state('sensor.media_sync_status', 'running') }}"
        timeout: "00:02:00"
        continue_on_timeout: true
      - wait_template: "{{ not is_state('sensor.media_sync_status', 'running') }}"
        timeout: "00:30:00"
        continue_on_timeout: true
```

`wait_template` rather than `wait_for_trigger`: it passes immediately if the
condition already holds, where waiting for a state *change* misses a run that
finished before the wait was registered and then sits until its timeout.
### What moved

`media_sync.get_changes` returns what the last run actually transferred:

```yaml
mode: sync                  # dry_run means it only rehearsed
direction: both
totals:
  new: 12
  updated: 3
  deleted: 0
  failed: 0
  total: 15
pairs:
  - label: Documents push
    pair: Documents
    direction: push         # push is to the server, pull is to Home Assistant
    new: 12
    updated: 3
    deleted: 0
    failed: 0
    total: 15
    examples:
      - Alex/Documents/Work/notes.md
    failed_examples: []     # "path: reason", with app 2.9.3
```

Counts are exact. `examples` is a handful per pair, for the same reason the
deletion groups only carry a few: a run can move tens of thousands of files.

In a mail body:

```jinja
{% if changes.totals.total > 0 %}
  <h3>{{ changes.totals.new }} new, {{ changes.totals.updated }} updated</h3>
  <ul>
  {% for p in changes.pairs %}
    <li>{{ p.pair }} {{ 'to the server' if p.direction == 'push' else 'to Home Assistant' }}:
        {{ p.new }} new, {{ p.updated }} updated{% if p.failed %}, {{ p.failed }} failed{% endif %}</li>
  {% endfor %}
  </ul>
{% else %}
  <p>Nothing moved.</p>
{% endif %}
```

Pairing `sync` with `dry_run: true` and then `get_changes` gives a preview of
what a real run would move. `mode` says which kind of run it was, so an
automation cannot act on a rehearsal by mistake.

#### Attaching a file

`smtp.send_message` takes attachments as **media sources**, not file paths, so
`/config/media_sync/` has to be exposed as one first:

```yaml
homeassistant:
  media_dirs:
    media: /media
    media_sync: /config/media_sync
```

Then add to the same `data:` block:

```yaml
          attachments:
            - media_source:
                media_content_id: media-source://media_source/media_sync/pending.tsv
                media_content_type: text/plain
              filename: pending.tsv
```

`pending.tsv` holds the current run's candidates. `deletions.txt` is the
other obvious choice and usually the wrong one: it is appended to on every
run, so it only grows.

### What automations deliberately cannot do

`media_sync.confirm_deletions` exists, but it requires an administrator and is
meant for a person, not a schedule. Automating it would undo the one safeguard
that stops a sync deleting things on its own — if you automate it anyway, know
that you have turned this into a tool that deletes without asking.

## One run at a time

Only one sync runs at once — the Supervisor allows a single instance of the
app, and the integration checks with it before starting anything.

While a run is in progress the buttons go unavailable, so there is nothing
to press. The `media_sync.sync` action still answers with an error naming
when the current run started, which is what an automation needs to see.

## Deletions

From version 2.9.0 the app remembers which files it has seen on both sides, so
it can tell a new file from a deleted one. New files go to the other side by
themselves when the app's **New files** setting is on `copy`. What was deleted
on one side, or cannot be told, waits: with deletion protection on — the
default — nothing is removed automatically. Home Assistant raises a repair
notification listing the items and asks you to decide.

Deletion protection is a setting in the app, and turning it off means runs
delete as they go. No repair notification appears then, because there is
nothing left to confirm.

### Reviewing folder by folder

Opening the notification shows every folder the last sync left alone, with
what has been decided for each so far:

```
What should happen?
The last sync found 8 item(s) in 2 folder(s) ...
▸ Show all 8 files                          ← folds open into every file, folder by folder

  Review and apply - 3 of 8 decided, not applied yet
  Decide on everything at once
  Documents · Private/Tax 2026 - 5 files on the server only · undecided
  Media · Phone Uploads/2026/10 - 3 files on Home Assistant only · all to copy
```

**Open a folder** to choose file by file. Its files are listed twice, under
*Copy* and under *Delete*, each named for the side involved - "Copy to Home
Assistant", "Delete from the server". Tick each file under what should happen
to it; a file in neither list stays undecided. **Done with this folder** only
notes the choices and takes you back to the folders, where the row now says
what you chose.

To decide a whole folder at once, use **Every file in this folder** at the top
of its form: *Copy all*, *Delete all* or *Leave all undecided* apply to every
file and override the ticks below, while *As ticked below* (the default) leaves
it to the ticks. For "all but a few", choose *Delete all*, then open the folder
again - every file is ticked - and untick the few.

A folder's form starts with where the folder is, on both sides, and which side
is missing the files:

```
Media › Summer 2026 · 3 files on Home Assistant only

On Home Assistant: /media/Media/Summer 2026
On the server: /NAS/Media/Summer 2026 · not there · open in Nextcloud · trash bin
```

With Nextcloud, **open in Nextcloud** shows that folder in its web interface,
and **trash bin** appears when files of the folder were deleted there and can
still be restored. Over SSH the server folder is given as `user@host:path`.
This needs Media Sync app 2.6.1. The list of deletions before **Apply now**
names the pair with each file.

Each file comes with what is known about it, newest first:

```
IMG_2041.jpg · 3.4 MB · modified 28 Nov 2026, 09:15 · gone from Home Assistant since 2–3 Dec 2026
Contract.pdf · 1.2 MB · modified 12 Nov 2026, 14:03 · deleted on the server 3 Dec 2026, 19:12
```

- **Size and modified** come from the side that has the file. Copies and
  uploads usually keep the original time, so an old date does not prove the
  file has been there long.
- **Deleted on the server** is read from the Nextcloud trash bin, so it is
  there for files deleted through Nextcloud - its web interface, its apps, or
  this app - and not for changes made to the storage behind it directly.
- **Gone from … since** means the file was on both sides before, **new on …
  since** that it was not. The span lies between the last time the pair was in
  step and the run that found the difference. It is there for both sides and
  both ways of connecting, with app 2.9.0.
- **On one side only since** is the same for a file where the app cannot tell
  which it is - one from before it kept count, for example.

The details need Media Sync app 2.6.0. Files that were already waiting before
the update get their size and date on the first run, but not when they became
one-sided.

**Decide on everything at once** is the short path, since a whole run usually
goes one way. It replaces earlier choices, and single folders can still be
opened and changed afterwards.

**Review and apply** shows what the choices come to - how many files are
copied, which are deleted, file by file, and how many stay undecided - and
**Apply now** carries them out. Until that point nothing happens, so you can go
back and forth as often as you like.

Choices that have not been applied are kept when you close the review, and the
overview says so ("not applied yet"). They are dropped for anything that is no
longer waiting, after they have been applied, and when Home Assistant
restarts.

**Copy** puts files back on the side that is missing them - use it when they
were added, not deleted. **Delete** removes them from the side that still has
them - use it when they were deleted on purpose and that should carry across.
Copying is what actually clears an item that was *added* on one side.

Worth knowing:

- **Only the listed files are touched.** A folder holding two candidates
  usually holds hundreds of correctly synced files, and those are never part
  of the review.
- **A folder of more than 200 files** is decided as a whole rather than file by
  file - a form with thousands of boxes helps nobody.
- **Deletions are re-checked as they are applied.** Anything that has since
  appeared on the other side is skipped, so a review can sit unanswered
  without becoming unsafe.
- **The review works from a copy** taken when it opens, so a sync starting in
  the meantime does not change what you are looking at. Applying waits for a
  running sync to finish - the review says so, and keeps your choices.

Choosing file by file needs Media Sync app 2.5.1 or newer; with an older app,
decide each folder as a whole. An app older than 1.5.0 gets the previous
all-or-nothing question.

The **Log** tab of the app ends every run with the same folder rows, so what
is waiting can be read there too.

## Configuration

Under **Configure**:

| Setting | Meaning |
| --- | --- |
| Run a check every | Minutes between scheduled checks. `0` turns them off, which is the default. |
| Which way a check should sync | `pull`, `push`, or whatever the app itself is set to. Defaults to `pull`. |
| Send a summary to | A notify entity to tell when a run ends. Empty sends nothing, which is the default. |
| When to send a summary | Only when something happened, after every run, or only on failure. |

Which server and which folders are set up in the app's own settings, so the
sync script stays usable on its own.

---

By Matthias Kerstner ([@mkerstner](https://github.com/mkerstner))
