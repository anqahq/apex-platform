"""Pydantic schemas for authentication endpoints."""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, EmailStr, Field


# Request Schemas
class RegisterRequest(BaseModel):
    """User registration request."""

    email: EmailStr
    password: str
    name: Optional[str] = None
    organization_name: Optional[str] = None  # Auto-create org on registration


class LoginRequest(BaseModel):
    """User login request."""

    email: EmailStr
    password: str


class SwitchOrgRequest(BaseModel):
    """Switch active organization request."""

    org_id: str


class InviteRequest(BaseModel):
    """Invite a user to the organization."""

    email: EmailStr
    name: Optional[str] = None


class AcceptInviteRequest(BaseModel):
    """Accept an invite and set password."""

    token: str
    password: str = Field(..., min_length=8)


# Response Schemas
class OrganizationInfo(BaseModel):
    """Organization information in token."""

    id: str
    name: str
    role: str

    class Config:
        from_attributes = True


class PendingInvitationResponse(BaseModel):
    """An invitation to an organization that the signed-in user has not accepted yet."""

    org_id: str
    org_name: str
    role: str
    invited_at: datetime


class UserResponse(BaseModel):
    """User information response."""

    id: str
    email: str
    name: Optional[str] = None
    is_super_admin: bool
    current_org_id: str
    current_org_name: Optional[str] = None
    current_role: str
    permissions: List[str]
    organizations: List[OrganizationInfo]

    class Config:
        from_attributes = True


class TokenResponse(BaseModel):
    """Authentication token response."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    user: UserResponse


class RefreshTokenRequest(BaseModel):
    """Request a new access token using a refresh token."""

    refresh_token: str


class LogoutRequest(BaseModel):
    """Logout request — refresh token is optional for graceful invalidation."""

    refresh_token: Optional[str] = None


class MessageResponse(BaseModel):
    """Generic message response."""

    message: str


class SsoConfigRequest(BaseModel):
    """Create or update SSO config for an org."""

    provider: str = Field(..., pattern="^(okta|azure_ad|google|generic_saml)$")
    metadata_url: Optional[str] = None
    metadata_xml: Optional[str] = None
    attribute_mapping: Optional[dict] = None
    enabled: bool = False
    force_sso: bool = False


class SsoConfigResponse(BaseModel):
    """SSO config view returned to the portal."""

    id: str
    organization_id: str
    provider: str
    metadata_url: Optional[str] = None
    has_metadata_xml: bool
    entity_id: str
    acs_url: str
    attribute_mapping: dict
    enabled: bool
    force_sso: bool

    class Config:
        from_attributes = True
