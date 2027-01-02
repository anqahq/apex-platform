"""Webhook request/response schemas."""

from typing import Optional
from uuid import UUID

from pydantic import BaseModel, Field, HttpUrl, field_validator

VALID_EVENTS = {
    "conversation.ended",
    "evaluation.run.completed",
    "check.completed",
    "evaluation.score.below_threshold",
    "monitoring.error_rate.spike",
    "agent.updated",
    "webhook.delivery_failed",
    "quota.threshold_reached",
}


class WebhookCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    url: HttpUrl
    events: list[str] = Field(..., min_length=1)

    @field_validator("events")
    @classmethod
    def validate_events(cls, v: list[str]) -> list[str]:
        invalid = set(v) - VALID_EVENTS
        if invalid:
            raise ValueError(f"Invalid event names: {sorted(invalid)}. Valid: {sorted(VALID_EVENTS)}")
        return v


class WebhookUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    url: Optional[HttpUrl] = None
    events: Optional[list[str]] = None
    enabled: Optional[bool] = None

    @field_validator("events")
    @classmethod
    def validate_events(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        if v is None:
            return v
        invalid = set(v) - VALID_EVENTS
        if invalid:
            raise ValueError(f"Invalid event names: {sorted(invalid)}. Valid: {sorted(VALID_EVENTS)}")
        return v


class WebhookResponse(BaseModel):
    id: UUID
    name: str
    url: str
    events: list[str]
    enabled: bool
    failure_count: int
    last_delivery_at: Optional[str]
    last_failure_at: Optional[str]
    created_at: str


class WebhookCreateResponse(WebhookResponse):
    plaintext_secret: str


class WebhookDeliveryResponse(BaseModel):
    id: UUID
    event: str
    status: str
    attempt_count: int
    response_code: Optional[int]
    delivered_at: Optional[str]
    next_retry_at: Optional[str]
    created_at: str


class WebhookTestResponse(BaseModel):
    status_code: Optional[int]
    response_body: Optional[str]
    latency_ms: float
    delivered: bool
