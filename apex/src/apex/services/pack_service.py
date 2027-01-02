"""Install a pack (agent manifest + knowledge files) into an organization."""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from apex.core.config import settings
from apex.core.exceptions import ConflictError, NotFoundError
from apex.jobs.enqueue import enqueue_embed_documents
from apex.packs import Pack, PackFile, PackSummary, ZipLimits, load_pack, load_zip_pack, summarize
from apex.services.knowledge_service import KnowledgeService
from apex.services.manifest_service import ManifestService
from apex.services.uploads import UploadedFile, extract_documents

logger = logging.getLogger(__name__)

CHUNK_SIZE = 1000
CHUNK_OVERLAP = 200
_PACK_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


@dataclass(frozen=True)
class InstallResult:
    pack: str
    agent_id: UUID
    agent_name: str
    knowledge_base_ids: dict[str, UUID]
    documents: int


def builtin_packs_dir() -> Path:
    """`APEX_PACKS_DIR`, else `<repo>/packs` (a source checkout)."""
    return Path(settings.packs_dir) if settings.packs_dir else Path(__file__).resolve().parents[4] / "packs"


def zip_limits() -> ZipLimits:
    return ZipLimits(max_file_bytes=settings.max_upload_size_mb * 1024 * 1024)


def _builtin_names(root: Path) -> list[str]:
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir() and not p.is_symlink() and (p / "apex.yaml").is_file())


async def _extract(files: list[PackFile]) -> list[dict]:
    uploads: list[UploadedFile] = list(files)
    return await extract_documents(uploads, settings.max_upload_size_mb * 1024 * 1024)


class PackService:
    def __init__(self, knowledge: KnowledgeService, manifests: ManifestService, packs_dir: Path | None = None) -> None:
        self.knowledge = knowledge
        self.manifests = manifests
        self.packs_dir = packs_dir or builtin_packs_dir()

    async def list_builtin(self) -> list[PackSummary]:
        def read() -> list[PackSummary]:
            summaries = []
            for name in _builtin_names(self.packs_dir):
                try:
                    summaries.append(summarize(load_pack(self.packs_dir / name)))
                except Exception:
                    logger.warning("Skipping invalid built-in pack %s", name, exc_info=True)
            return summaries

        return await asyncio.to_thread(read)

    async def load_builtin(self, name: str) -> Pack:
        # the name is matched against the listing, never joined into a path as given
        if not _PACK_NAME.match(name) or name not in _builtin_names(self.packs_dir):
            raise NotFoundError(f"Pack {name!r} not found")
        return await asyncio.to_thread(load_pack, self.packs_dir / name)

    async def load_upload(self, data: bytes) -> Pack:
        return await asyncio.to_thread(load_zip_pack, data, zip_limits())

    async def install(self, org_id: UUID, user_id: UUID | None, pack: Pack) -> InstallResult:
        """Create the knowledge bases and documents, then the agent, suites and judge.

        Everything that can fail before a write is checked first; if a later step still fails,
        the knowledge bases created here are removed again."""
        existing = {kb.name for kb in await self.knowledge.list_knowledge_bases(org_id)}
        clash = sorted(existing & set(pack.knowledge))
        if clash:
            raise ConflictError(f"Knowledge base {clash[0]!r} already exists")
        documents = {
            kb: await _extract(files)
            for kb, files in pack.knowledge.items()
        }
        await self.manifests.preflight_create(org_id, pack.manifest, set(pack.knowledge))
        created: dict[str, UUID] = {}
        try:
            for kb_name, docs in documents.items():
                kb = await self.knowledge.create_knowledge_base(name=kb_name, organization_id=org_id)
                created[kb_name] = kb.id
                await self.knowledge.ingest_documents(
                    kb.id,
                    docs,
                    CHUNK_SIZE,
                    CHUNK_OVERLAP,
                    lambda kb_id, ids: enqueue_embed_documents(self.knowledge.doc_repo.session, kb_id, ids, org_id),
                )
            applied = await self.manifests.apply(org_id, user_id, pack.manifest, "create")
        except Exception:
            await self._remove(created)
            raise
        return InstallResult(
            pack=pack.name,
            agent_id=applied.agent_id,
            agent_name=pack.manifest.agent.name,
            knowledge_base_ids=created,
            documents=sum(len(d) for d in documents.values()),
        )

    async def _remove(self, created: dict[str, UUID]) -> None:
        """Undo a failed install. Ingestion committed each knowledge base, so the request's rollback
        cannot remove them: drop what the session still holds, delete them, and commit."""
        session = self.knowledge.doc_repo.session
        await session.rollback()
        for kb_id in created.values():
            try:
                await self.knowledge.delete_knowledge_base(kb_id)
            except NotFoundError:
                pass  # never committed: the rollback already removed it
            except Exception:
                await session.rollback()
                logger.exception("Could not remove knowledge base %s after a failed pack install", kb_id)
        try:
            await session.commit()
        except Exception:
            logger.exception("Could not commit the cleanup of a failed pack install")
