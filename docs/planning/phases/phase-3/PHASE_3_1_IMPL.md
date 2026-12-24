# Phase 3.1 — Implementation Plan (SSO / SAML)

**Spec:** `docs/planning/phases/PHASE_3_ENTERPRISE.md §3.1`
**Status:** Not started — **ship first** (top deal blocker)
**Prerequisite reading:** `docs/PROJECT_STATE.md`, `CLAUDE.md`, the auth stack
(`apex/src/apex/api/v1/routes/auth.py`, `apex/src/apex/core/security.py` —
`create_access_token`, refresh-token helpers, `hmac_sha256`), and the org/member model
(`apex/src/apex/models/user.py` — `User`, `Organization`, `OrganizationMember.role`).

> **Scope: org members (control plane), not runtime end users.** This is SSO for the
> people who log into the **portal** to build/evaluate agents. It is a *different
> principal* from Phase 1.5's federated end-user identity (external runtime users of an
> agent, no portal account). Different code paths — do **not** merge them. The output of
> a successful SAML login is the **same Apex JWT** a password login issues, via the
> exact same `create_access_token` + refresh-token flow.

---

## Prerequisites (before starting)

| Requirement | Used by | How to get it |
|-------------|---------|---------------|
| `python3-saml` (or `pysaml2`) + `xmlsec1` system lib | C, D | `poetry add python3-saml`; `xmlsec1` must be installed in the apex Docker image (`apt-get install -y xmlsec1 libxmlsec1-dev`) — add to `apex/Dockerfile`. |
| An IdP to test against | E2E | Okta/Azure free dev tenant, or a local `samltest.id` / `mocksaml.com` for assertion testing |
| Public ACS URL | live IdP test | `ngrok http 8000` → `https://<ngrok>/api/v1/auth/saml/{org_slug}/acs` |

> A + B + C and the metadata endpoint are fully unit-testable against a **canned
> signed assertion fixture** (mocksaml.com provides one). You don't need a live IdP
> until the round-trip E2E.

---

## Architecture at a glance

```
Browser ─▶ GET /auth/saml/{org_slug}/login
               │ load SsoConfig(org) → build SAML AuthnRequest
               ▼ 302 redirect to IdP SSO URL (with signed RelayState)
            [IdP authenticates user]
               ▼ POST SAMLResponse
          POST /auth/saml/{org_slug}/acs
               │ 1. validate signature against IdP cert (python3-saml)
               │ 2. check audience, recipient (acs_url), NotOnOrAfter, replay (InResponseTo)
               │ 3. extract attrs via SsoConfig.attribute_mapping
               │ 4. find-or-provision OrganizationMember (by email, within org)
               │ 5. create_access_token(...) + refresh token  ← SAME as password login
               ▼ 302 redirect to portal with tokens (set httpOnly cookie / fragment)

GET /auth/saml/{org_slug}/metadata → SP metadata XML (paste into the IdP)
```

---

## Dependency order

```
A. SsoConfig model + migration                         (no deps)
B. SsoConfigRepository                                  (needs A)
C. SAML SP helper (python3-saml wrapper)                (no deps — pure lib wrapper)
D. SAML endpoints (login / acs / metadata) on auth.py   (needs B, C)
E. Find-or-provision + JWT issuance (reuse auth helpers) (needs B)
F. Portal SSO settings tab                               (needs D)
G. Tests                                                 (alongside)
```

---

## A — `SsoConfig` model + migration

**File:** `apex/src/apex/models/sso.py` *(new)*

```python
class SsoConfig(BaseModel):
    __tablename__ = "sso_configs"

    organization_id: Mapped[UUID]      # FK organizations.id ON DELETE CASCADE, UNIQUE (one per org)
    provider: Mapped[str]              # okta | azure_ad | google | generic_saml
    metadata_url: Mapped[str | None]   # IdP metadata URL (fetch + cache) ...
    metadata_xml: Mapped[str | None]   # ... or pasted IdP metadata XML (one of the two required)
    entity_id: Mapped[str]             # SP entity id, auto-derived from org slug
    acs_url: Mapped[str]               # SP ACS, auto-derived from org slug + base URL
    attribute_mapping: Mapped[dict]    # JSONB: {"email": "...", "first_name": "...", "role": "..."}
    enabled: Mapped[bool]              # default False
    force_sso: Mapped[bool]            # default False — if True, password login disabled for the org
```

- `entity_id` / `acs_url` are derived from `settings.public_base_url` + `org.slug`
  (e.g. `acs_url = f"{base}/api/v1/auth/saml/{slug}/acs"`); store the resolved value so
  the metadata endpoint and validation use one source of truth.
- Exactly one of `metadata_url` / `metadata_xml` must be set — enforce in the service.
- No secret column needed: IdP signs assertions with **its** cert (from metadata); the
  SP signing cert (if we sign AuthnRequests) lives in settings/env, not per-org.

**Checklist:**
- [ ] `models/sso.py` with `SsoConfig`; import in `models/__init__.py`.
- [ ] Migration; UNIQUE on `organization_id`, FK CASCADE.

---

## B — `SsoConfigRepository`

**File:** `apex/src/apex/repositories/sso_repository.py` *(new)*

```python
class SsoConfigRepository(BaseRepository[SsoConfig]):
    async def get_by_org(self, org_id: UUID) -> SsoConfig | None
    async def get_by_org_slug(self, slug: str) -> SsoConfig | None   # hot path for /login + /acs
    async def upsert(self, org_id: UUID, **fields) -> SsoConfig
```

`get_by_org_slug` joins `organizations` on slug — it is hit on every login redirect.

**Checklist:**
- [ ] Repo with `get_by_org_slug` (joined lookup) + `upsert`.

---

## C — SAML SP helper

**File:** `apex/src/apex/services/sso_service.py` *(new)*

Wrap `python3-saml`'s `OneLogin_Saml2_Auth`. Build its settings dict dynamically from
`SsoConfig` (SP entity_id/acs_url + IdP cert/SSO-URL parsed from metadata):

```python
class SsoService:
    def __init__(self, repo: SsoConfigRepository): ...

    async def build_settings(self, cfg: SsoConfig) -> dict:
        # parse IdP metadata (from metadata_xml or fetched+cached metadata_url)
        # via OneLogin_Saml2_IdPMetadataParser → merge with SP block
        ...

    async def login_redirect_url(self, slug: str, relay_state: str) -> str:
        # OneLogin_Saml2_Auth(...).login(return_to=relay_state)

    async def parse_assertion(self, slug: str, form_data, request_meta) -> SamlAssertion:
        # auth.process_response(); raise if errors; enforce audience/recipient/notOnOrAfter
        # return normalized {name_id, email, attributes}
```

- **RelayState/CSRF:** sign the RelayState with the existing `hmac_sha256(value, secret)`
  (carry `{org_slug, next}` + short expiry); verify on the ACS leg. Reuse — do not invent.
- **Replay protection:** reject reused assertion IDs — store `saml_assertion:{id}` in
  Redis with TTL = assertion validity window.
- Cache fetched `metadata_url` documents (Redis, ~1h) to avoid an IdP round-trip per login.

**Checklist:**
- [ ] `poetry add python3-saml`; `xmlsec1` in `apex/Dockerfile`.
- [ ] `SsoService` with `build_settings`, `login_redirect_url`, `parse_assertion`.
- [ ] Signed RelayState (reuse `hmac_sha256`); Redis assertion-replay guard.

---

## D — SAML endpoints

**File:** `apex/src/apex/api/v1/routes/auth.py` *(extend — add a SAML sub-section)*

```python
@router.get("/saml/{org_slug}/login")
async def saml_login(org_slug, ...):
    cfg = await repo.get_by_org_slug(org_slug)   # 404 if none / not enabled
    relay = sign_relay_state({"slug": org_slug, "next": "/dashboard"})
    return RedirectResponse(await sso.login_redirect_url(org_slug, relay))

@router.post("/saml/{org_slug}/acs")
async def saml_acs(org_slug, request: Request, ...):
    assertion = await sso.parse_assertion(org_slug, await request.form(), _meta(request))
    member = await provision_member(assertion, cfg)         # E
    tokens = _build_token_response(member.user, member.organization, member.role)  # reuse auth.py
    return _redirect_to_portal_with_tokens(tokens)

@router.get("/saml/{org_slug}/metadata")
async def saml_metadata(org_slug, ...):
    return Response(sp_metadata_xml(cfg), media_type="application/xml")
```

- These are **public** (no JWT) — login happens before a session exists. Gate the
  *config* endpoints (Section F's API) with `require_enterprise`, but the login/acs/
  metadata round-trip must work whenever an enabled `SsoConfig` exists.
- `force_sso`: if set for the org, the password `/login` endpoint must reject with a
  message pointing to the SSO URL.

**Checklist:**
- [ ] `/saml/{slug}/login`, `/saml/{slug}/acs`, `/saml/{slug}/metadata`.
- [ ] ACS reuses `_build_token_response` + refresh-token storage from `auth.py`.
- [ ] `force_sso` disables password login for that org.

---

## E — Find-or-provision + JWT issuance

Reuse the existing session machinery — **do not** write a parallel token path.

```python
async def provision_member(assertion, cfg) -> OrganizationMember:
    email = assertion.attributes[cfg.attribute_mapping["email"]]
    member = await member_repo.get_by_email_in_org(email, cfg.organization_id)
    role = map_role(assertion, cfg) or "end_user"
    if member is None:
        user = await user_repo.get_or_create_by_email(email, name=...)   # no password set
        member = await member_repo.create(user.id, cfg.organization_id, role=role)
    else:
        await member_repo.update(member, name=..., role=role)   # sync name/role from IdP
    return member
```

Then `create_access_token(...)` + `_store_refresh_token(...)` exactly as password login.

**Checklist:**
- [ ] Auto-provision on first SAML login (no password); update name/role on subsequent.
- [ ] Default role `end_user` when IdP sends none; role mapped via `attribute_mapping`.

---

## F — Portal SSO settings tab

**Files:** `portal/src/app/(dashboard)/settings/sso/page.tsx` *(new)*,
`portal/src/lib/api/sso.ts` *(new)*.

- Provider selector (Okta / Azure AD / Google / Generic SAML).
- Paste IdP metadata XML **or** enter metadata URL.
- Read-only SP block to copy into the IdP: **Entity ID**, **ACS URL**, link to
  `/auth/saml/{slug}/metadata`.
- "Test SSO connection" → opens `/saml/{slug}/login` in a popup; report success/fail.
- "Force SSO" toggle, "Enabled" toggle.
- Active sessions list (reuse refresh-token records keyed in Redis).
- Config API endpoints (`GET/PUT /orgs/sso`) gated by `require_enterprise` + org admin.

**Checklist:**
- [ ] SSO settings page + `sso.ts` client.
- [ ] Config CRUD endpoints (`require_enterprise`, org-admin).

---

## G — Tests

- **Unit** `tests/unit/services/test_sso_service.py`: canned signed assertion → correct
  attrs; tampered signature / wrong audience / expired `NotOnOrAfter` / replayed ID → reject.
- **Unit** `tests/unit/api/test_saml_relaystate.py`: RelayState sign/verify round-trip; tamper rejected.
- **Integration** `tests/integration/api/test_saml_acs.py`: ACS provisions a member +
  issues a working JWT; existing user updates role; org isolation (org A assertion can't
  mint org B session); `force_sso` blocks password login.

---

## Completion criteria

- [ ] An org admin pastes IdP metadata, copies SP entity/ACS into the IdP, clicks "Test"
      and completes a real SSO login that lands in the portal authenticated.
- [ ] First-time SSO users are auto-provisioned as `OrganizationMember` (not runtime
      end users); role comes from the IdP attribute mapping.
- [ ] SAML session yields the **same** Apex JWT + refresh flow as password login.
- [ ] Signature, audience, recipient, expiry, and replay are all validated.
- [ ] `force_sso` disables password login for the org.
- [ ] `docs/PROJECT_STATE.md` Phase 3.1 → ✅; `docs/DECISIONS.md` entry (python3-saml
      vs pysaml2; org-member SSO vs 1.5 federated identity; signed RelayState for CSRF).

---

## Files touched — quick reference

| File | Action |
|------|--------|
| `apex/src/apex/models/sso.py` | New — `SsoConfig` |
| `apex/src/apex/models/__init__.py` | Import `SsoConfig` |
| `apex/src/apex/repositories/sso_repository.py` | New — `get_by_org_slug`, `upsert` |
| `apex/src/apex/services/sso_service.py` | New — SAML SP wrapper |
| `apex/src/apex/api/v1/routes/auth.py` | Add `/saml/{slug}/login|acs|metadata` + config CRUD |
| `apex/src/apex/core/config.py` | `public_base_url`, optional SP signing cert/key |
| `apex/Dockerfile` | Install `xmlsec1 libxmlsec1-dev` |
| `apex/pyproject.toml` | `python3-saml` |
| `portal/src/app/(dashboard)/settings/sso/page.tsx` | New — SSO tab |
| `portal/src/lib/api/sso.ts` | New — client |
| `docs/PROJECT_STATE.md`, `docs/DECISIONS.md` | Status + decision |
| `alembic/versions/` | One migration (sso_configs) |
