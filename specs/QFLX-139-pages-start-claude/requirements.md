---
spec: QFLX-139-pages-start-claude
phase: requirements
status: approved
baseline: REQUIREMENTS.md@7616cff2
approved: 2026-12-29
body_sha: f614c31a4c7f6afce8a2e9cb6b472ba09ad79b76da3c1adeeb27d01c0e2e0643
---
# Alerts that page also start Claude: requirements

Ticket: QFLX-139

## Summary

Every alert that pages the operator also starts Claude on the box, paid from the API credit. The page says so. Claude posts in the same channel when it has the job and again when the job is over. In the 30 days to 2026-12-29 there were 16 such pages, in fewer separate incidents.

This is a new feature. The release bar allows only maintenance; the operator asked for this one directly on 2026-12-29.

## Requirements

### FR-FIX-01 A page opens one Claude job

- Baseline: new
- Story: As the operator, I want each page to start a repair by itself, so that I do not have to start it.
- Acceptance:
  - WHEN a monitor of the manifest `paging:` block goes DOWN in Kuma, or a `warning`, `error` or `critical` notify is posted for such a monitor, THE SYSTEM SHALL open a Claude job within 2 minutes.
  - WHILE a job is open THE SYSTEM SHALL add further pages to that job and SHALL NOT start a second one.
  - THE SYSTEM SHALL NOT open a job for a page that is held for the weekly summary, for an `info` post, or for Claude's own posts.
  - WHILE the Monday maintenance window or a provider maintenance is active THE SYSTEM SHALL keep the job waiting and start it afterwards, if the monitor is still DOWN.
  - WHEN every monitor of a job is UP before Claude has started THE SYSTEM SHALL close the job without using the API.

### FR-FIX-02 Claude reports in the alert channel

- Baseline: new
- Story: As the operator, I want to see in the channel that Claude has the job and how it ended, so that I know whether I must act.
- Acceptance:
  - WHEN a job is opened THE SYSTEM SHALL post "Claude: job received" with the monitor names to the alert channel, without a mention.
  - WHEN a job ends and every monitor of the job is UP THE SYSTEM SHALL post "Claude: complete" with the cause, what was done and the cost, without a mention.
  - IF a monitor of the job is still DOWN 10 minutes after Claude has finished, or Claude failed, ran out of time or money, or could not start, THEN THE SYSTEM SHALL post "Claude: operator needed" with the reason and mention the operator.
  - THE SYSTEM SHALL decide "complete" from the monitor state, never from Claude's own statement.
  - THE SYSTEM SHALL mask member addresses in these posts and SHALL NOT name a member or what a member watches.

### FR-FIX-03 Claude repairs through a fixed list of actions

- Baseline: new
- Story: As the operator, I want an unattended Claude to be unable to do harm, so that a hostile file name in a log cannot steer it into damage.
- Acceptance:
  - THE SYSTEM SHALL give Claude one program with a fixed list of actions, and no other shell command, file access or web access.
  - THE SYSTEM SHALL offer: status, quota, unit state, logs, a canary run, recovery or restart of an app of the manifest, restart of Kuma or of the pusher, a missing search and removal of a stuck download.
  - THE SYSTEM SHALL refuse logs of Plex, Seerr, Tautulli, Listmonk and nginx, because they hold member identity.
  - THE SYSTEM SHALL offer no action that deletes library media, changes member access, changes code or configuration, or shows a secret.
  - WHILE an app is still inside its start grace (FR-HEAL-01) THE SYSTEM SHALL refuse to restart it.
  - WHERE the monitor is QFlix Entitlement Gate, Canary Quota or Canary REA Liveness THE SYSTEM SHALL offer only the reading actions, and Claude reports the cause.
  - WHEN the cause is a defect in the code THE SYSTEM SHALL report it as "operator needed" and SHALL NOT change the code, because code changes need an approved specification.
  - THE SYSTEM SHALL record every action of a job on the box.

### FR-FIX-04 Spending limits and off switch

- Baseline: new
- Story: As the operator, I want the free monthly credit to be enough, so that a bad day never costs money.
- Acceptance:
  - THE SYSTEM SHALL stop a job at 5 US dollars or 25 minutes.
  - IF the jobs of the UTC day have cost 20 dollars, or those of the UTC month 100 dollars, THEN THE SYSTEM SHALL NOT start Claude and SHALL post "operator needed" with that reason.
  - IF a monitor already had 2 jobs in the last 24 hours THEN THE SYSTEM SHALL NOT start a third one and SHALL post "operator needed".
  - IF the cost of a job cannot be read THEN THE SYSTEM SHALL count it as 5 dollars.
  - WHEN the operator switches the fixer off THE SYSTEM SHALL page as before, without a job.
  - THE SYSTEM SHALL use an API key of its own and SHALL NOT use the subscription.

### FR-FIX-05 The fixer is watched

- Baseline: new
- Story: As the operator, I want to know when the fixer itself is dead, so that I do not wait for it.
- Acceptance:
  - WHEN the fixer has not run for 10 minutes THE SYSTEM SHALL turn its own Kuma monitor DOWN.
  - WHEN a job is found that was cut off, for example by a restart of the box, THE SYSTEM SHALL close it as "operator needed".

### FR-PAGE-01 Member-facing paging set

- Baseline: changes FR-PAGE-01
- Acceptance:
  - WHEN a page that opens a job is posted by notify THE SYSTEM SHALL add the line "Claude has been called." to it; when the fixer is off or at a limit the line SHALL say that instead.
  - THE SYSTEM SHALL put a fixed line on Kuma's own channel messages that says Claude answers DOWN alerts there.

## Not in scope

- Code fixes and pull requests by the fixer. The Fix page on the phone (FR-PHONE-02) stays the way to start those.
- Alerts held for the weekly summary.
- An outage of the whole box: Kuma runs there too, so nothing pages and nothing starts.
- Other Discord channels, for example the one of qflix-dash.

## Done when

`bash tests/run.sh -q` exits 0, and on the live box one test page has produced "job received" and "complete".
