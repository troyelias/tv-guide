# tv-guide

A personal TV setup that looks after itself: one programme guide, one channel list, two TV services.

**Guide link for the TV app:** `https://raw.githubusercontent.com/<this repo>/guide/guide.xml.gz`
**Status page:** `https://<owner>.github.io/<this repo>/`

## How it fits together
- **`catalog.json`** - the channel list: every channel's name, folder, guide ID and logo, in order.
  It belongs to no service. Each night the robot finds each service's copy of every channel
  (by the service's own guide tag or a cleaned-up name), so changing service means changing a login only.
- **Nightly check-up** (`nightly.yml`, about 4:02 AM India time; an early GitHub start waits for the window, so it needs no outside starter):
  1. test-plays each channel for a few seconds on both services (skips a service if someone is watching),
  2. switches a channel to the backup service if it fails twice on the main one, and back after it works two nights running,
  3. rebuilds the playlist (plus a "Backup" folder of must-have channels from the backup service) and replaces it in Dropbox if anything changed,
  4. marks any channel that plays on neither service with "⚠" in the channel list, and shows
     "⚠ Not available right now" in its guide until the next check-up,
  5. gives anything that failed a second try at about 5:45 AM (channels often drop out for a few minutes),
  6. moves a channel that has played nowhere for 7 check-ups in a row into a "Not working" folder at the bottom
     (it returns to its own folder as soon as it plays again), and suggests replacements for a favourite that's
     been down 3 check-ups in a row,
  7. rebuilds the guide, status page and alerts. Nothing is tested or changed after 6:30 AM India time.
  A self-test (`tests/selftest.py`) rehearses all of this on made-up services first; if it fails, nothing is changed.
- **Channel numbers:** each channel keeps a fixed number (`"number"` in `catalog.json`) - Tata Play's own number where
  Tata Play carries it (from Tata Play's published channel list, 21 Jul 2026), otherwise a number in a block per folder
  (2001+ Hindi entertainment, 3001+ UK feeds, 3101+ Pakistan UK feeds, 3201+ Pakistan, and so on).
  The "Favourites" folder at the top is numbered 1, 2, 3...; the "Backup" folder 5001+.
- **Best copy:** where a service has several copies of a channel, the one that keeps up with live, then the sharpest
  picture, then one with catch-up, then the quickest to start, is used.
- **Sports closer to live:** a sports channel marked `"prefer": "backup"` in `catalog.json` plays from the backup service while
  the daily timing check finds it running ahead (3 s or more) and it plays; otherwise the normal rules apply. Only channels whose
  backup picture was measured as good as the main one (same size and frame rate, similar data rate) are marked.
- **Midday guide refresh** (`midday-guide.yml`, about 1 PM India time): listings only; no contact with either service.
- **Outage watch** (`outage-watch.yml`, hourly): checks both services still log in (no channel is played).
  Main service failing twice, 40+ minutes apart, switches every channel to the backup service at once; the backup failing
  twice raises a "Backup service not answering" alert (usually a new server address: update `PRO_2`). Closes itself when it answers.
- **Daytime spot check** (`spot-check.yml`, every 3 hours): tests the favourites only while nobody is watching; records results
  (status page, weekly report) and warns if a favourite stops playing during the day. Changes nothing on the TV.
- **Grabber update test** (`grabber-update.yml`, weekly): the listings grabber is pinned to a known-good version
  (`grabber.lock`); a newer one is adopted only after it produces listings for a sample of channels.
- **Self-test** (`tests.yml`): runs on every change to the scripts or channel list, and before every morning check-up.

## Safety rails
- **Hold-back gates:** a playlist more than 10% smaller than the last one (or missing a whole folder) is not uploaded;
  a guide with far fewer channels than the current one is not published. Three mornings running = accepted as real.
- **Leak check** (`scripts/leakcheck.py`): everything published is scanned for login details and server addresses first.
- **Pinned, walled-off outside code:** GitHub actions are pinned to exact versions. The listings grabber runs in its own
  job (`grab-listings.yml`) with no secrets and read-only access; a newer version is adopted only by the weekly test.
- **Late or failed runs:** nothing reaches the TV after 6:55 AM India time; a night where most channels "fail", an outage
  switch with an empty backup list, or unreadable memory all keep the TV's current playlist and raise an alert.
- **Shadow mode:** a proposed change to the switching rules (`scripts/rules_candidate.py`) runs beside the real rules
  (`scripts/rules.py`) and its differences are shown on the status page before it is promoted.
- **Separate job lanes:** light jobs (outage watch, spot checks, guide refresh) can never cancel a waiting check-up.
- **Dependabot** proposes updates to the pinned actions monthly; each proposal runs the self-test first.
- **On demand:** `Replace playlist link` (switches off the old Dropbox link if it may have been passed around), `Report a problem` (family reports, tracked until fixed), `Close look at channels`, `Account status`, `Channel health check`, `Fetch backup lineup`, `Dropbox setup (one time)`.

## Privacy
Logins, Dropbox keys and the file location are private repository secrets. The switch-over memory is stored encrypted
with its own key (`STATE_KEY`) and the Dropbox key with the Dropbox secret (`secure/*.enc`). The playlist itself (which contains logins) only ever goes to Dropbox.
