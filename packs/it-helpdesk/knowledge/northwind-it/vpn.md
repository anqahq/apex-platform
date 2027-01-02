# VPN Access (IT-201)

Northwind Logistics GmbH is a fictional company; this document is sample content.

## Who gets VPN
All employees with a managed Northwind laptop. Contractors need a sponsor (a Northwind employee) to file a request; access ends with the contract, at most 6 months per request.

## Installing and connecting
The "Northwind Connect" client is pre-installed on managed laptops. Start it, choose the profile "Northwind-Corporate" and approve the sign-in in the Authenticator app. Personal devices are not allowed to use the corporate profile.

## Common problems
- **"Authentication failed"**: check the system clock and that your password has not expired (IT-101).
- **Connects but internal sites do not load**: disconnect, wait 10 seconds, reconnect. If it persists, restart the client and collect the log via Help > Export diagnostics, then attach it to a ticket.
- **Slow connection**: use the split-tunnel profile "Northwind-Lite" for video calls. It routes only internal systems through the VPN.
- **Hotel or guest Wi-Fi blocks the VPN**: try your phone hotspot. Some networks block the VPN ports (UDP 4500, TCP 443).

## Rules
- Never share a VPN profile file or your credentials.
- Sessions disconnect after 12 hours and after 30 minutes of inactivity.
- Connecting from countries outside the EU, UK, Switzerland and USA requires approval from IT Security 3 working days before travel (ticket category "Travel access").
