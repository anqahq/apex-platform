"""Audit action vocabulary — shared between the logger and the viewer filter."""

from enum import StrEnum


class Action(StrEnum):
    # Agent
    AGENT_CREATED = "agent.created"
    AGENT_UPDATED = "agent.updated"
    AGENT_DELETED = "agent.deleted"
    AGENT_SET_DEFAULT = "agent.set_default"

    # Knowledge base
    KB_CREATED = "knowledge_base.created"
    KB_UPDATED = "knowledge_base.updated"
    KB_DELETED = "knowledge_base.deleted"

    # Document
    DOCUMENT_UPLOADED = "document.uploaded"
    DOCUMENT_DELETED = "document.deleted"
    DOCUMENT_BULK_DELETED = "document.bulk_deleted"

    # Tool
    TOOL_CREATED = "tool.created"
    TOOL_UPDATED = "tool.updated"
    TOOL_DELETED = "tool.deleted"

    # Connection
    CONNECTION_CREATED = "connection.created"
    CONNECTION_UPDATED = "connection.updated"
    CONNECTION_DELETED = "connection.deleted"
    CONNECTION_KEY_REPLACED = "connection.key_replaced"
    CONNECTION_TEST_FAILED = "connection.test_failed"

    # User / Member
    MEMBER_INVITED = "member.invited"
    MEMBER_INVITE_ACCEPTED = "member.invite_accepted"
    MEMBER_INVITE_DECLINED = "member.invite_declined"
    MEMBER_ROLE_CHANGED = "member.role_changed"
    MEMBER_REMOVED = "member.removed"

    # API key
    API_KEY_CREATED = "api_key.created"
    API_KEY_REVOKED = "api_key.revoked"

    # SSO config
    SSO_UPDATED = "sso.updated"
    SSO_ENABLED = "sso.enabled"
    SSO_DISABLED = "sso.disabled"

    # Evaluation
    EVAL_RUN_CREATED = "eval_run.created"

    # Webhook
    WEBHOOK_CREATED = "webhook.created"
    WEBHOOK_UPDATED = "webhook.updated"
    WEBHOOK_DELETED = "webhook.deleted"

    # Org settings
    ORG_SETTINGS_UPDATED = "org_settings.updated"
