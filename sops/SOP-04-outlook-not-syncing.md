# SOP-04 — Outlook not syncing / not receiving new mail

Applies to: Outlook on laptop and Outlook on the web (OWA).

## When to use this SOP
- New emails arrive on the phone but not in Outlook on the laptop.
- Outlook shows "Disconnected", "Trying to connect", or "Need password".

## Steps
1. First check Outlook on the web. If new mail is there, the mailbox is fine — the problem is the laptop Outlook, not the mailbox.
2. If Outlook on the web also has no new mail, check the mailbox quota: a full mailbox stops new mail. Ask the user to archive or delete large attachments.
3. On the laptop, check the status bar at the bottom of Outlook. "Disconnected" usually means no network or VPN (see SOP-02). "Need password" means re-enter the password — see SOP-01 if the password itself fails.
4. If Outlook is connected but mail is stale, use Send/Receive > Update Folder, then restart Outlook once.
5. If a shared mailbox is the problem, confirm the user still has permission for it — permissions are removed when a project ends, and that looks like a sync failure.
6. Only rebuild the Outlook profile as a last step, because it re-downloads all mail and takes time on a slow connection.

## Do not
- Do not delete the user's mail profile without confirming their mail is also visible on the web.

## Close the ticket when
- A new test email arrives in laptop Outlook within 5 minutes.
