<div align="center">

<img src="https://raw.githubusercontent.com/mkerstner/media-sync/main/media_sync/logo.png" alt="Media Sync" width="420">

<h3>Home Assistant integration for Media Sync</h3>
<p>Buttons, status and deletion confirmation for the app that does the syncing.</p>

<a href="https://github.com/mkerstner/media-sync-integration/releases"><img alt="Release" src="https://img.shields.io/github/v/release/mkerstner/media-sync-integration?style=flat-square"></a>
<a href="https://github.com/mkerstner/media-sync"><img alt="App" src="https://img.shields.io/badge/companion-app-03a9f4?style=flat-square"></a>
<a href="https://hacs.xyz"><img alt="HACS" src="https://img.shields.io/badge/HACS-custom-41bdf5?style=flat-square"></a>

</div>

---

Buttons, status and deletion confirmation for the
[Media Sync app](https://github.com/mkerstner/media-sync), which keeps
your media library and a remote server in sync in both directions.

The app does the syncing. This integration gives it a face in Home Assistant.

## Install

Needs [HACS](https://hacs.xyz), and the Media Sync app installed first.

1. In HACS, go to **⋮ → Custom repositories** and add
   `https://github.com/mkerstner/media-sync-integration` with the category **Integration**.
2. Install **Media Sync** and restart Home Assistant.
3. Go to **Settings → Devices & services → Add integration** and pick
   **Media Sync**. It only asks you to confirm.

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

Actions for automations: `media_sync.sync` (with a direction and a dry-run
option), `media_sync.scan_deletions`, `media_sync.get_pending_deletions`,
`media_sync.get_changes`, and
`media_sync.confirm_deletions` for administrators.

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

### Emailing the result

A run's outcome makes a reasonable email. Use `groups` rather than
`deletions` for the body: a run can turn up thousands of paths, and the
folder view is the one a person can read over breakfast.

```yaml
automation:
  - alias: "Email the Media Sync result"
    triggers:
      - trigger: state
        entity_id: sensor.media_sync_status
        to:
          - ok
          - failed
    actions:
      - action: media_sync.get_pending_deletions
        data:
          config_entry: 01JQ8ZK4M7WXYZ0123456789AB
        response_variable: pending
      - action: smtp.send_message
        target:
          entity_id: notify.YOUR_SMTP_ENTITY
        data:
          title: >-
            Media Sync {{ 'completed' if states('sensor.media_sync_status') == 'ok' else 'FAILED' }}
            - {{ pending.count }} item(s) to review
          message: >-
            Media Sync {{ states('sensor.media_sync_status') }}.
            {{ pending.count }} item(s) exist on one side only.
          html: |
            <html><body style="font-family:system-ui,sans-serif">
              <h2>Media Sync {{ 'completed' if states('sensor.media_sync_status') == 'ok' else 'failed' }}</h2>
              <p>
                Finished {{ states('sensor.media_sync_last_run') }}<br>
                Took {{ states('sensor.media_sync_last_run_duration') }} seconds<br>
                Last clean sync {{ states('sensor.media_sync_last_successful_sync') }}
              </p>

              {% if pending.count > 0 %}
                <h3>{{ pending.count }} item(s) on one side only</h3>
                <table cellpadding="6" border="1" style="border-collapse:collapse">
                  <tr>
                    <th align="left">Pair</th><th align="left">Folder</th>
                    <th align="right">Files</th><th align="left">Where</th>
                    <th align="left">For example</th>
                  </tr>
                  {% for g in pending.groups %}
                    <tr>
                      <td>{{ g.label }}</td>
                      <td>{{ g.folder }}</td>
                      <td align="right">{{ g.count }}</td>
                      <td>{{ 'Home Assistant only' if g.side == 'local' else 'server only' }}</td>
                      <td>{{ g.examples | join(', ') }}</td>
                    </tr>
                  {% endfor %}
                </table>
                <p>Confirm or dismiss these from the repair notification.</p>
              {% else %}
                <p>Nothing is waiting on a decision.</p>
              {% endif %}
            </body></html>
```

Take the `config_entry` value from **Developer tools → Actions**: pick
**Media Sync: Get pending deletions**, choose your configuration, then switch
the editor to YAML and copy what it produced.

#### Emailing on a schedule rather than on the result

The automation above is triggered by the run finishing, so by the time it
sends, the results are in. Starting the run yourself at a fixed time is a
different shape, and two things go wrong if it is written the same way.

Pressing the button **starts** a run and returns at once. Reading the results
on the next line reports the *previous* run, and the mail goes out while this
one is still going. Wait for the status to settle first:

```yaml
automation:
  - alias: "Daily media sync, then email"
    triggers:
      - trigger: time
        at: "21:00:00"
    actions:
      - action: button.press
        target:
          entity_id: button.media_sync_sync_now
      - wait_for_trigger:
          - trigger: state
            entity_id: sensor.media_sync_status
            to:
              - ok
              - failed
        timeout: "04:00:00"
        continue_on_timeout: true
      - action: media_sync.get_pending_deletions
        data:
          config_entry: 01JQ8ZK4M7WXYZ0123456789AB
        response_variable: pending
      - action: media_sync.get_changes
        data:
          config_entry: 01JQ8ZK4M7WXYZ0123456789AB
        response_variable: changes
      # ... then smtp.send_message as above
```

And **never write `trigger.to_state`** in the message. It exists only when a
state trigger fired the automation - on a time trigger, or when you press
**Run actions** to test it, there is no such thing and the template fails with
`'dict object' has no attribute 'to_state'`. `states('sensor.media_sync_status')`
is the same answer and works whatever started the run.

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
      - Matthias/Documents/Work/notes.md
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

When a file is on one side but not the other, there is no way to tell whether
it was deleted there or added here. So with deletion protection on — the
default — nothing is removed automatically. Home Assistant raises a repair
notification listing the items and asks you to decide.

Deletion protection is a setting in the app, and turning it off means runs
delete as they go. No repair notification appears then, because there is
nothing left to confirm.

### Reviewing folder by folder

Opening the notification asks what should happen, folder by folder:

```
[ ] Copy all folders
Or pick folders to copy:    [ ] Documents pull — Notes/draft.md — on the server only

[x] Delete all folders
Or pick folders to delete:  [ ] Photos pull — 2019/jan — 38 files incl. a.jpg, b.jpg — on Home Assistant only
```

There are two ways to choose. Turn on a toggle to apply that action to *every*
folder, or leave it off and tick folders in the list below it. Home Assistant
forms are not reactive, so **the toggle does not tick the boxes for you** —
while it is on, the list under it is ignored completely.

A whole run usually goes one way, so the toggles are the short path. Reach for
the lists when it does not.

**Copy** puts files back on the side that is missing them — use it when they
were added, not deleted. **Delete** removes them from the side that still has
them — use it when they were deleted on purpose and that should carry across.

Both lists start empty, so nothing happens by default. Anything you leave out
of both stays pending, so you can decide on part of it now and the rest later.

Copying is what actually clears an item that was *added* on one side. Before
this the only outcomes were "delete everything" or "leave it", so anything left
alone came back on every run.

Three things worth knowing:

- **Grouping is presentation only.** Deciding on a folder acts on the recorded
  candidates inside it and nothing else. A folder holding two candidates
  usually holds hundreds of correctly synced files, and those are never
  touched.
- **The grouping adapts.** It stays as specific as it can and only rolls up to
  a shallower level when there would otherwise be too many rows.
- **Rows name files, not just folders.** A row standing for a single file shows
  that file. A row standing for several shows the count and the first couple of
  names. Needs app 1.6.0; with an older app the names are derived where possible
  and otherwise only the count is shown.
- **Deletions are re-checked as they are applied.** Anything that has since
  appeared on the other side is skipped, so a notification can sit unanswered
  without becoming unsafe.

This needs Media Sync app 1.5.0 or newer. With an older app the notification
falls back to the previous all-or-nothing question.

## Configuration

Only the scheduled check interval, under **Configure**. Which server and which
folders are set up in the app's own settings, so the sync script stays usable
on its own.

---

By Matthias Kerstner ([@mkerstner](https://github.com/mkerstner))
