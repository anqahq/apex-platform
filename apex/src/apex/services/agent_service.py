"""Agent lifecycle management service."""

import logging
from typing import Any, Optional
from uuid import UUID

from apex.models.agent import Agent
from apex.repositories.agent_repository import AgentRepository
from apex.repositories.agent_version_repository import AgentVersionRepository
from apex.repositories.model_ref_repository import ModelRefRepository
from apex.repositories.tool_repository import AgentToolRepository, ToolRepository
from apex.services.name_conflicts import agent_name_taken

logger = logging.getLogger(__name__)

_UNSET = object()
# In version snapshots, but a draft stores them only when the caller sets them, so shipping a
# prompt-only draft does not undo a later rename or attachment change.
_VERSION_ONLY_KEYS = ("name", "description", "self_querying_enabled", "accepted_mime_types")


class AgentService:
    """Service for managing agents."""

    def __init__(
        self,
        agent_repo: AgentRepository,
        tool_repo: ToolRepository,
        agent_tool_repo: AgentToolRepository,
        model_ref_repo: ModelRefRepository,
        version_repo: AgentVersionRepository | None = None,
    ):
        self.agent_repo = agent_repo
        self.tool_repo = tool_repo
        self.agent_tool_repo = agent_tool_repo
        self.model_ref_repo = model_ref_repo
        self.version_repo = version_repo

    async def _sync_kb_tools(
        self,
        agent_id: UUID,
        organization_id: UUID,
        knowledge_base_ids: list[UUID],
    ) -> None:
        for kb_id in knowledge_base_ids:
            kb = await self.tool_repo.get_org_knowledge_base(kb_id, organization_id)
            if kb is None:
                raise ValueError(f"Knowledge base {kb_id} not found")
            tool_name = f"kb-rag-{kb_id}"
            tool = await self.tool_repo.get_by_name(tool_name, organization_id)
            if not tool:
                kb_name = kb.name

                tool = await self.tool_repo.create(
                    name=tool_name,
                    description=f"Search {kb_name}",
                    tool_type="rag",
                    knowledge_base_id=kb_id,
                    config={},
                    organization_id=organization_id,
                )
            existing = await self.agent_tool_repo.get_by_agent(agent_id)
            already_attached = any(at.tool_id == tool.id for at in existing)
            if not already_attached:
                await self.agent_tool_repo.add_tool_to_agent(agent_id, tool.id)

    async def _snapshot_config(self, agent: Agent) -> dict:
        agent_tools = await self.agent_tool_repo.get_by_agent(agent.id)
        tool_ids = []
        knowledge_base_ids = []
        for at in agent_tools:
            tool = await self.tool_repo.get(at.tool_id)
            if tool and tool.name.startswith("kb-rag-") and tool.knowledge_base_id:
                knowledge_base_ids.append(str(tool.knowledge_base_id))
            else:
                tool_ids.append(str(at.tool_id))
        return {
            "system_message": agent.system_message,
            "model_ref_id": str(agent.model_ref_id),
            "tool_ids": tool_ids,
            "knowledge_base_ids": knowledge_base_ids,
            "guardrail_config": agent.guardrail_config,
            "pii_config": agent.pii_config,
            "max_iterations": agent.max_iterations,
            "temperature": agent.temperature,
            "max_tokens": agent.max_tokens,
            "config": agent.config,
            "name": agent.name,
            "description": agent.description,
            "self_querying_enabled": agent.self_querying_enabled,
            "accepted_mime_types": agent.accepted_mime_types,
        }

    async def _record_version(
        self, agent: Agent, user_id: UUID | None, note: str | None = None
    ) -> None:
        if self.version_repo is None:
            return
        snapshot = await self._snapshot_config(agent)
        version_number = await self.version_repo.next_version_number(agent.id)
        await self.version_repo.create_version(
            agent_id=agent.id,
            version_number=version_number,
            config=snapshot,
            created_by_user_id=user_id,
            note=note,
        )

    async def create_agent(
        self,
        name: str,
        organization_id: UUID,
        model_ref_id: UUID,
        description: Optional[str] = None,
        system_message: Optional[str] = None,
        max_iterations: int = 10,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        config: Optional[dict] = None,
        tool_ids: Optional[list[UUID]] = None,
        knowledge_base_ids: Optional[list[UUID]] = None,
        self_querying_enabled: bool = False,
        accepted_mime_types: Optional[list[str]] = None,
        user_id: Optional[UUID] = None,
    ) -> Agent:
        """Create a new agent.

        Args:
            name: Agent name
            organization_id: Organization ID
            model_ref_id: Model reference ID (pins agent to a deployable model)
            description: Optional description
            system_message: Optional system message
            max_iterations: Maximum tool-calling iterations
            temperature: Model temperature
            max_tokens: Maximum tokens in response
            config: Additional configuration
            tool_ids: List of tool IDs to attach

        Returns:
            Created agent

        Raises:
            ValueError: If tool IDs are invalid or don't belong to organization
        """
        # Validate model ref belongs to organization
        model_ref = await self.model_ref_repo.get_for_org(model_ref_id, organization_id)
        if not model_ref:
            raise ValueError(f"ModelRef {model_ref_id} not found")

        # Validate tool IDs if provided
        if tool_ids:
            for tool_id in tool_ids:
                tool = await self.tool_repo.get(tool_id)
                if not tool:
                    raise ValueError(f"Tool {tool_id} not found")
                if tool.organization_id != organization_id:
                    raise ValueError(
                        f"Tool {tool_id} does not belong to organization {organization_id}"
                    )

        # Create agent
        async with agent_name_taken(name):
            agent = await self.agent_repo.create(
                name=name,
                description=description,
                model_ref_id=model_ref_id,
                system_message=system_message,
                max_iterations=max_iterations,
                temperature=temperature,
                max_tokens=max_tokens,
                config=config or {},
                organization_id=organization_id,
                self_querying_enabled=self_querying_enabled,
                accepted_mime_types=accepted_mime_types,
            )

        logger.info(f"Created agent: {name} (id: {agent.id})")

        # Attach tools if provided
        if tool_ids:
            for tool_id in tool_ids:
                await self.agent_tool_repo.add_tool_to_agent(agent.id, tool_id)
            logger.info(f"Attached {len(tool_ids)} tools to agent {agent.id}")

        if knowledge_base_ids:
            await self._sync_kb_tools(agent.id, organization_id, knowledge_base_ids)

        await self._record_version(agent, user_id, note="initial")
        return agent

    async def get_agent(self, agent_id: UUID, organization_id: UUID) -> Optional[Agent]:
        """Get an agent by ID.

        Args:
            agent_id: Agent ID
            organization_id: Organization ID (for authorization)

        Returns:
            Agent if found and belongs to organization, None otherwise
        """
        agent = await self.agent_repo.get(agent_id)
        if agent and agent.organization_id == organization_id:
            return await self.agent_repo.get_with_tools(agent_id)
        return None

    async def get_default_agent(self, organization_id: UUID) -> Optional[Agent]:
        agent = await self.agent_repo.get_default(organization_id)
        return await self.get_agent(agent.id, organization_id) if agent else None

    async def set_default_agent(self, agent_id: UUID, organization_id: UUID) -> Optional[Agent]:
        agent = await self.agent_repo.set_default(agent_id, organization_id)
        return await self.get_agent(agent_id, organization_id) if agent else None

    async def list_agents_with_tools(
        self, organization_id: UUID, skip: int = 0, limit: int = 100
    ) -> list[Agent]:
        agents = await self.list_agents(organization_id, skip=skip, limit=limit)
        loaded = [await self.get_agent(a.id, organization_id) for a in agents]
        return [a for a in loaded if a is not None]

    async def list_agents(
        self, organization_id: UUID, skip: int = 0, limit: int = 100
    ) -> list[Agent]:
        """List agents for an organization.

        Args:
            organization_id: Organization ID
            skip: Number of records to skip
            limit: Maximum number of records to return

        Returns:
            List of agents
        """
        return await self.agent_repo.get_by_organization(organization_id, skip=skip, limit=limit)

    async def update_agent(
        self,
        agent_id: UUID,
        organization_id: UUID,
        name: Optional[str] = None,
        description: Optional[str] = None,
        model_ref_id: Optional[UUID] = None,
        system_message: Optional[str] = None,
        max_iterations: Optional[int] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        config: Optional[dict] = None,
        tool_ids: Optional[list[UUID]] = None,
        knowledge_base_ids: Optional[list[UUID]] = None,
        self_querying_enabled: object = _UNSET,
        accepted_mime_types: object = _UNSET,
        guardrail_config: object = _UNSET,
        pii_config: object = _UNSET,
        user_id: Optional[UUID] = None,
    ) -> Optional[Agent]:
        """Update an agent.

        Args:
            agent_id: Agent ID
            organization_id: Organization ID (for authorization)
            name: New name
            description: New description
            model_ref_id: New model reference ID (pins agent to a deployable model)
            system_message: New system message
            max_iterations: New max iterations
            temperature: New temperature
            max_tokens: New max tokens
            config: New config (will merge with existing)
            tool_ids: New tool IDs (will replace existing tools)

        Returns:
            Updated agent or None if not found/unauthorized

        Raises:
            ValueError: If tool IDs are invalid
        """
        agent = await self.agent_repo.get(agent_id)
        if not agent or agent.organization_id != organization_id:
            return None

        await self._record_version(agent, user_id)

        if model_ref_id is not None:
            model_ref = await self.model_ref_repo.get_for_org(model_ref_id, organization_id)
            if not model_ref:
                raise ValueError(f"ModelRef {model_ref_id} not found")

        # Validate tool IDs if provided
        if tool_ids is not None:
            for tool_id in tool_ids:
                tool = await self.tool_repo.get(tool_id)
                if not tool:
                    raise ValueError(f"Tool {tool_id} not found")
                if tool.organization_id != organization_id:
                    raise ValueError(
                        f"Tool {tool_id} does not belong to organization {organization_id}"
                    )

        # Build update dict
        update_data: dict[str, Any] = {}
        if name is not None:
            update_data["name"] = name
        if description is not None:
            update_data["description"] = description
        if model_ref_id is not None:
            update_data["model_ref_id"] = model_ref_id
        if system_message is not None:
            update_data["system_message"] = system_message
        if max_iterations is not None:
            update_data["max_iterations"] = max_iterations
        if temperature is not None:
            update_data["temperature"] = temperature
        if max_tokens is not None:
            update_data["max_tokens"] = max_tokens
        if config is not None:
            # Merge with existing config
            existing_config = agent.config or {}
            update_data["config"] = {**existing_config, **config}
        if self_querying_enabled is not _UNSET:
            update_data["self_querying_enabled"] = self_querying_enabled
        if accepted_mime_types is not _UNSET:
            update_data["accepted_mime_types"] = accepted_mime_types
        if guardrail_config is not _UNSET:
            update_data["guardrail_config"] = guardrail_config
        if pii_config is not _UNSET:
            update_data["pii_config"] = pii_config

        # Update agent
        if update_data:
            async with agent_name_taken(update_data.get("name")):
                agent = await self.agent_repo.update(agent_id, **update_data)
            logger.info(f"Updated agent {agent_id}")

        # Update tools if provided
        if tool_ids is not None:
            # Remove existing tools
            existing_agent_tools = await self.agent_tool_repo.get_by_agent(agent_id)
            for agent_tool in existing_agent_tools:
                await self.agent_tool_repo.delete(agent_tool.id)

            # Add new tools
            for tool_id in tool_ids:
                await self.agent_tool_repo.add_tool_to_agent(agent_id, tool_id)
            logger.info(f"Updated tools for agent {agent_id}: {len(tool_ids)} tools")

        if knowledge_base_ids is not None:
            # Remove existing managed KB tools
            existing_agent_tools = await self.agent_tool_repo.get_by_agent(agent_id)
            for at in existing_agent_tools:
                tool = await self.tool_repo.get(at.tool_id)
                if tool and tool.name.startswith("kb-rag-"):
                    await self.agent_tool_repo.delete(at.id)
            # Sync new KB tools
            if knowledge_base_ids:
                await self._sync_kb_tools(agent_id, organization_id, knowledge_base_ids)

        return await self.agent_repo.get_with_tools(agent_id)

    async def list_versions(self, agent_id: UUID, organization_id: UUID):
        agent = await self.agent_repo.get(agent_id)
        if not agent or agent.organization_id != organization_id:
            return None
        if self.version_repo is None:
            return None
        return await self.version_repo.list_for_agent(agent_id)

    async def get_version(self, agent_id: UUID, organization_id: UUID, version_number: int):
        agent = await self.agent_repo.get(agent_id)
        if not agent or agent.organization_id != organization_id:
            return None
        if self.version_repo is None:
            return None
        return await self.version_repo.get_version(agent_id, version_number)

    async def _without_kb_tools(self, organization_id: UUID, tool_ids: list) -> list:
        """Tool ids minus the org's managed ``kb-rag-*`` tools (they follow ``knowledge_base_ids``);
        foreign or unknown ids stay so validation still rejects them."""
        kept = []
        for tool_id in tool_ids:
            tool = await self.tool_repo.get(UUID(str(tool_id)))
            managed = (
                tool
                and tool.organization_id == organization_id
                and tool.name.startswith("kb-rag-")
                and tool.knowledge_base_id
            )
            if not managed:
                kept.append(tool_id)
        return kept

    async def _apply_config(self, agent_id: UUID, organization_id: UUID, cfg: dict) -> None:
        update_data: dict = {}
        for field in ("system_message", "max_iterations", "temperature", "max_tokens",
                      "guardrail_config", "pii_config", "config"):
            if field in cfg:
                update_data[field] = cfg[field]
        for field in ("name", "description", "self_querying_enabled"):
            if cfg.get(field) is not None:
                update_data[field] = cfg[field]
        if "accepted_mime_types" in cfg:
            update_data["accepted_mime_types"] = cfg["accepted_mime_types"]
        if "model_ref_id" in cfg:
            update_data["model_ref_id"] = UUID(str(cfg["model_ref_id"]))

        if update_data:
            async with agent_name_taken(update_data.get("name")):
                await self.agent_repo.update(agent_id, **update_data)

        existing_tools = await self.agent_tool_repo.get_by_agent(agent_id)
        for at in existing_tools:
            await self.agent_tool_repo.delete(at.id)

        for tool_id in cfg.get("tool_ids", []):
            await self.agent_tool_repo.add_tool_to_agent(agent_id, UUID(str(tool_id)))

        if cfg.get("knowledge_base_ids"):
            await self._sync_kb_tools(
                agent_id,
                organization_id,
                [UUID(str(kb_id)) for kb_id in cfg["knowledge_base_ids"]],
            )

    async def _validate_config(self, organization_id: UUID, cfg: dict) -> None:
        """Raise ValueError unless every id in a snapshot-shaped config belongs to the org."""
        if "model_ref_id" in cfg:
            model_ref_id = UUID(str(cfg["model_ref_id"]))
            if not await self.model_ref_repo.get_for_org(model_ref_id, organization_id):
                raise ValueError(f"ModelRef {model_ref_id} not found")
        for tool_id in cfg.get("tool_ids", []):
            tool = await self.tool_repo.get(UUID(str(tool_id)))
            if not tool or tool.organization_id != organization_id:
                raise ValueError(f"Tool {tool_id} not found")
        for kb_id in cfg.get("knowledge_base_ids", []):
            if not await self.tool_repo.get_org_knowledge_base(UUID(str(kb_id)), organization_id):
                raise ValueError(f"Knowledge base {kb_id} not found")

    async def _get_org_agent(self, agent_id: UUID, organization_id: UUID) -> Optional[Agent]:
        agent = await self.agent_repo.get(agent_id)
        if not agent or agent.organization_id != organization_id:
            return None
        return agent

    async def get_live_config(self, agent_id: UUID, organization_id: UUID) -> Optional[dict]:
        agent = await self._get_org_agent(agent_id, organization_id)
        return await self._snapshot_config(agent) if agent else None

    async def get_draft(self, agent_id: UUID, organization_id: UUID) -> Optional[dict]:
        agent = await self._get_org_agent(agent_id, organization_id)
        return agent.draft_config if agent else None

    async def put_draft(
        self, agent_id: UUID, organization_id: UUID, draft: dict
    ) -> Optional[dict]:
        """Store a draft; keys the caller left out are filled from the live config."""
        live = await self._get_org_agent(agent_id, organization_id)
        if not live:
            return None
        if draft.get("config") is None:
            draft = {k: v for k, v in draft.items() if k != "config"}
        snapshot = await self._snapshot_config(live)
        full = {**{k: v for k, v in snapshot.items() if k not in _VERSION_ONLY_KEYS}, **draft}
        full["tool_ids"] = await self._without_kb_tools(organization_id, full.get("tool_ids", []))
        await self._validate_config(organization_id, full)
        agent = await self.agent_repo.update(agent_id, draft_config=full)
        return agent.draft_config if agent else None

    async def delete_draft(self, agent_id: UUID, organization_id: UUID) -> bool:
        """True when a draft existed and was removed."""
        agent = await self._get_org_agent(agent_id, organization_id)
        if not agent or agent.draft_config is None:
            return False
        await self.agent_repo.update(agent_id, draft_config=None)
        return True

    async def ship_draft(
        self,
        agent_id: UUID,
        organization_id: UUID,
        user_id: Optional[UUID],
        note: Optional[str] = None,
    ) -> Optional[Agent]:
        """Apply the draft to the agent, record a version, clear the draft."""
        agent = await self._get_org_agent(agent_id, organization_id)
        if not agent or agent.draft_config is None or self.version_repo is None:
            return None
        draft = dict(agent.draft_config)
        await self._validate_config(organization_id, draft)
        await self._record_version(agent, user_id, note="before shipping draft")
        await self._apply_config(agent_id, organization_id, draft)
        await self.agent_repo.update(agent_id, draft_config=None)
        shipped = await self.agent_repo.get_with_tools(agent_id)
        if shipped:
            await self._record_version(shipped, user_id, note=note or "shipped draft")
        return shipped

    async def restore_version(
        self,
        agent_id: UUID,
        organization_id: UUID,
        version_number: int,
        user_id: Optional[UUID],
    ) -> Optional[Agent]:
        agent = await self.agent_repo.get(agent_id)
        if not agent or agent.organization_id != organization_id:
            return None
        if self.version_repo is None:
            return None

        target = await self.version_repo.get_version(agent_id, version_number)
        if not target:
            return None

        await self._record_version(agent, user_id, note=f"before restore to v{version_number}")

        await self._apply_config(agent_id, organization_id, target.config)

        return await self.agent_repo.get_with_tools(agent_id)

    async def delete_agent(self, agent_id: UUID, organization_id: UUID) -> bool:
        """Delete an agent.

        Args:
            agent_id: Agent ID
            organization_id: Organization ID (for authorization)

        Returns:
            True if deleted, False if not found/unauthorized
        """
        agent = await self.agent_repo.get(agent_id)
        if not agent or agent.organization_id != organization_id:
            return False

        await self.agent_repo.delete(agent_id)
        logger.info(f"Deleted agent {agent_id}")
        return True
