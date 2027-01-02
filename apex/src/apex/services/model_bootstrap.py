"""First-registration model bootstrap: connection, model ref and default judge from APEX_BOOTSTRAP_*."""

import logging
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from apex.core.config import settings
from apex.core.exceptions import ValidationError
from apex.ml.evaluation.judge import DEFAULT_JUDGE_PROMPT_TEMPLATE
from apex.repositories.connection_repository import ConnectionRepository
from apex.repositories.evaluation_repository import EvaluationJudgeConfigRepository
from apex.repositories.model_ref_repository import ModelRefRepository
from apex.runtime.providers import is_keyless_provider
from apex.services.connection_service import NO_ENCRYPTION_KEY_MESSAGE, ConnectionService

logger = logging.getLogger(__name__)

JUDGE_NAME = "Groundedness & helpfulness"
JUDGE_RUBRIC = {"groundedness": "1-5", "helpfulness": "1-5"}


@dataclass(frozen=True)
class BootstrapConfig:
    provider: str
    model: str
    base_url: str = ""
    api_key: str = field(default="", repr=False)


def config_from_settings() -> BootstrapConfig | None:
    provider = settings.apex_bootstrap_provider.strip().lower()
    if not provider:
        return None
    key = settings.apex_bootstrap_api_key
    return BootstrapConfig(
        provider=provider,
        model=settings.apex_bootstrap_model.strip(),
        base_url=settings.apex_bootstrap_base_url.strip(),
        api_key=key.get_secret_value().strip() if key else "",
    )


class ModelBootstrap:
    def __init__(
        self,
        session: AsyncSession,
        connections: ConnectionService,
        model_refs: ModelRefRepository,
        judges: EvaluationJudgeConfigRepository,
        config: BootstrapConfig,
    ):
        self.session = session
        self.connections = connections
        self.model_refs = model_refs
        self.judges = judges
        self.config = config

    async def run(self, organization_id: UUID, actor_id: UUID) -> None:
        """Create the model for a new org; any failure is logged (without the key) and swallowed."""
        try:
            async with self.session.begin_nested():
                await self._create(organization_id, actor_id)
        except ValidationError as e:
            if str(e) == NO_ENCRYPTION_KEY_MESSAGE:
                logger.warning("Model bootstrap skipped: %s", NO_ENCRYPTION_KEY_MESSAGE)
            else:
                logger.warning("Model bootstrap skipped: invalid APEX_BOOTSTRAP_* configuration")
        except ValueError:
            logger.warning("Model bootstrap skipped: invalid APEX_BOOTSTRAP_* configuration")
        except Exception as e:
            logger.warning("Model bootstrap skipped (%s)", type(e).__name__)

    async def _create(self, organization_id: UUID, actor_id: UUID) -> None:
        cfg = self.config
        if not cfg.model:
            raise ValueError("APEX_BOOTSTRAP_MODEL is not set")
        keyless = is_keyless_provider(cfg.provider)
        conn = await self.connections.create_connection(
            organization_id=organization_id,
            name=f"{cfg.provider} (default)",
            connection_type=cfg.provider if keyless else "vendor_api",
            provider=cfg.provider,
            base_url=cfg.base_url or None,
            auth_type="stored" if cfg.api_key else "none",
            api_key=cfg.api_key or None,
            actor_id=actor_id,
        )
        model_ref = await self.model_refs.create(
            organization_id=organization_id,
            name=cfg.model,
            runtime_id=cfg.model,
            connection_id=conn.id,
            config={},
        )
        await self.judges.create(
            organization_id=organization_id,
            name=JUDGE_NAME,
            prompt_template=DEFAULT_JUDGE_PROMPT_TEMPLATE,
            rubric=JUDGE_RUBRIC,
            model_ref_id=model_ref.id,
        )
        logger.info("Bootstrapped model %s for organization %s", cfg.model, organization_id)


def build_model_bootstrap(session: AsyncSession) -> ModelBootstrap | None:
    config = config_from_settings()
    if config is None:
        return None
    return ModelBootstrap(
        session,
        ConnectionService(ConnectionRepository(session)),
        ModelRefRepository(session),
        EvaluationJudgeConfigRepository(session),
        config,
    )
