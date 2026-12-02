# SOP-02 — VPN not connecting

Applies to: employees working from home on the company VPN.

## When to use this SOP
- VPN client shows "connection failed", "authentication failed", or drops every few minutes.
- User can browse the internet but cannot open internal apps.

## Steps
1. Ask the user to confirm they are on home Wi-Fi and can open an external website. If no internet at all, this is a home-network problem, not a VPN problem.
2. Check the VPN error message exactly as shown. "Authentication failed" means credentials or MFA; "timeout" usually means network or firewall.
3. Ask the user to disconnect, wait 30 seconds, and reconnect. Then try a different VPN gateway/region if the client offers one.
4. If authentication fails: confirm the password works on webmail first. If webmail works but VPN does not, re-enrol MFA (see SOP-01 step 7) — do not keep retrying the same password.
5. If the VPN connects but internal apps do not open: check the user's network location — some internal apps only work when the VPN shows "Connected" with the company DNS.
6. If it drops every few minutes: ask the user to switch from Wi-Fi to a wired cable if possible, and check whether a home firewall or antivirus is blocking the VPN client.
7. Collect the VPN client version and the exact error text before escalating to the network team.

## Do not
- Do not ask the user to turn off their firewall or antivirus permanently.
- Do not share VPN configuration files outside the approved portal.

## Close the ticket when
- The VPN stays connected for 15 minutes and the user can open one internal app.
