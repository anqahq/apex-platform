# Apex Enterprise License

## Community License (Apache 2.0)

The Apex source code in this repository is licensed under the Apache License 2.0.
You are free to use, modify, and distribute it — including commercially — subject
to the terms of that license. See `LICENSE` for the full text.

Apache 2.0 was chosen over MIT because it includes an explicit patent grant,
which matters for enterprise legal teams evaluating open-source software.

### What the community license covers

- Self-hosting Apex for any purpose (internal tooling, products, services)
- Modifying and distributing Apex
- Building products on top of Apex
- Contributing back to the project

### What it does NOT cover (Enterprise features)

Certain features are gated behind an enterprise license key
(`APEX_LICENSE_KEY` env var). These features are present in the source code
but return HTTP 403 when accessed without a valid key. The source is visible
to encourage auditability, not redistribution of those specific features.

Enterprise-gated features (`require_enterprise`; subject to change as the roadmap evolves). Where a feature switch is also needed, it is listed:

- **Audit log viewer** — `GET /api/v1/audit-logs` (org admins)
- **Agent version history and restore** — `/api/v1/agents/{id}/versions...` (also needs `agent_versioning`)
- **Custom roles** — `/api/v1/roles` (also needs `custom_roles`)
- **Org quota** — `GET /api/v1/orgs/quota`, `PUT /api/v1/orgs/{org_id}/quota`
- **Retention policy** — `GET /api/v1/orgs/retention`, `PUT /api/v1/orgs/{org_id}/retention` (also needs `retention`)
- **SSO configuration** — `GET/PUT /api/v1/auth/sso` (also needs `sso`); the SAML login, ACS and metadata endpoints need only `sso`. There is no OIDC.
- **Priority support SLA** — a service, not a code feature

This list is generated from the code (`require_enterprise`); if they differ, the code is authoritative.

## How to obtain an Enterprise License

Contact us at **enterprise@apex-platform.io** or open a discussion on GitHub.
Enterprise licenses are issued as a signed key string — set it as `APEX_LICENSE_KEY`
in your environment and restart the stack.

Pricing is usage-based (per seat or per active organization) and negotiated
directly. There is no usage phone-home in the community edition.

## Questions

Open an issue tagged `licensing` on GitHub or email the address above.
