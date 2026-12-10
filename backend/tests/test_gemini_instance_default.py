"""Tests for the instance-wide default Gemini LLM and user override flow."""

from collections.abc import AsyncIterator
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.agents.config import get_instance_default_llm
from app.agents.models.agent import Agent
from app.agents.providers.gemini import DEFAULT_GEMINI_MODEL, GEMINI_OPENAI_BASE_URL, GeminiProvider
from app.agents.providers.registry import build_provider, list_providers
from app.agents.runtime.executor import _provider_and_model_for
from app.agents.services import agent_service, connection_service
from app.core.database import Base
import app.models  # noqa: F401
import app.agents.models  # noqa: F401
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember
from app.services import document_ai_settings_service


@pytest_asyncio.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with session_maker() as session:
        yield session

    await engine.dispose()


async def _seed_user_and_workspace(session: AsyncSession, name: str = "Main") -> tuple[User, Workspace]:
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="hashed-password",
        is_active=True,
        is_superuser=False,
        is_verified=True,
        preferences={"language": "pt-BR"},
    )
    workspace = Workspace(
        id=uuid.uuid4(),
        name=name,
        kind="personal",
        created_by_user_id=user.id,
        default_currency="BRL",
    )
    member = WorkspaceMember(
        workspace_id=workspace.id,
        user_id=user.id,
        role="owner",
    )
    session.add_all([user, workspace, member])
    await session.commit()
    return user, workspace


def test_gemini_provider_registered_and_configured():
    assert "gemini" in list_providers()
    provider = build_provider("gemini", api_key="test-gemini-key")
    assert isinstance(provider, GeminiProvider)
    assert provider.base_url == GEMINI_OPENAI_BASE_URL
    assert provider.default_model == DEFAULT_GEMINI_MODEL
    assert provider.api_key == "test-gemini-key"


def test_instance_default_llm_resolution(monkeypatch: pytest.MonkeyPatch):
    for key in (
        "AGENTS_DEFAULT_PROVIDER",
        "AGENTS_DEFAULT_MODEL",
        "AGENTS_GEMINI_API_KEY",
        "AGENTS_OPENAI_API_KEY",
        "AGENTS_ANTHROPIC_API_KEY",
        "AGENTS_OPENAI_COMPAT_BASE_URL",
    ):
        monkeypatch.delenv(key, raising=False)

    # Without credentials or an Ollama model, no instance default is configured.
    assert get_instance_default_llm().configured is False

    # Setting only AGENTS_GEMINI_API_KEY activates Gemini 3.5 Flash-Lite out of the box.
    monkeypatch.setenv("AGENTS_GEMINI_API_KEY", "AIza-free-key")
    default_llm = get_instance_default_llm()
    assert default_llm.configured is True
    assert default_llm.provider == "gemini"
    assert default_llm.model == "gemini-3.5-flash-lite"
    assert default_llm.api_key == "AIza-free-key"

    # Explicit model override is respected.
    monkeypatch.setenv("AGENTS_DEFAULT_MODEL", "gemini-3.5-flash")
    assert get_instance_default_llm().model == "gemini-3.5-flash"


@pytest.mark.asyncio
async def test_default_assistant_uses_gemini_and_user_can_override(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("AGENTS_DEFAULT_PROVIDER", "gemini")
    monkeypatch.setenv("AGENTS_DEFAULT_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv("AGENTS_GEMINI_API_KEY", "AIza-operator-key")

    user, workspace = await _seed_user_and_workspace(db_session)

    # 1. Auto-provisions an editable default assistant on first open.
    agent = await agent_service.ensure_default_agent(db_session, workspace.id, user.id)
    assert agent is not None
    assert agent.is_managed is False
    assert agent.connection_id is None

    # Idempotent on repeated calls.
    again = await agent_service.ensure_default_agent(db_session, workspace.id, user.id)
    assert again is not None
    assert again.id == agent.id

    # Runs on the operator's free Gemini by default.
    provider, model = await _provider_and_model_for(db_session, agent)
    assert provider.name == "gemini"
    assert provider.api_key == "AIza-operator-key"
    assert model == "gemini-3.5-flash-lite"

    # 2. User later adds their own OpenAI connection and sets it as default -> overrides Gemini!
    user_conn = await connection_service.create_connection(
        db_session,
        user.id,
        name="My OpenAI",
        kind="openai",
        api_key="sk-user-key",
        default_model="gpt-4o-mini",
        is_default=True,
    )
    provider2, model2 = await _provider_and_model_for(db_session, agent)
    assert provider2.name == "openai"
    assert provider2.api_key == "sk-user-key"
    assert model2 == "gpt-4o-mini"

    # 3. User deletes their connection -> gracefully falls back to free Gemini.
    assert await connection_service.delete_connection(db_session, user_conn.id, user.id) is True
    provider3, model3 = await _provider_and_model_for(db_session, agent)
    assert provider3.name == "gemini"
    assert model3 == "gemini-3.5-flash-lite"


@pytest.mark.asyncio
async def test_default_assistant_second_workspace_does_not_collide(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("AGENTS_GEMINI_API_KEY", "AIza-operator-key")
    user, ws1 = await _seed_user_and_workspace(db_session, "WS 1")
    ws2 = Workspace(
        id=uuid.uuid4(),
        name="WS 2",
        kind="personal",
        created_by_user_id=user.id,
        default_currency="BRL",
    )
    db_session.add_all([ws2, WorkspaceMember(workspace_id=ws2.id, user_id=user.id, role="owner")])
    await db_session.commit()

    a1 = await agent_service.ensure_default_agent(db_session, ws1.id, user.id)
    a2 = await agent_service.ensure_default_agent(db_session, ws2.id, user.id)
    assert a1 is not None and a2 is not None
    assert a1.id != a2.id
    assert a1.is_default is True
    assert a2.is_default is False

    all_agents = (await db_session.execute(select(Agent))).scalars().all()
    assert len(all_agents) == 2


@pytest.mark.asyncio
async def test_document_ai_defaults_to_gemini_and_can_be_overridden_or_turned_off(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("AGENTS_ENABLED", "true")
    monkeypatch.setenv("AGENTS_DEFAULT_PROVIDER", "gemini")
    monkeypatch.setenv("AGENTS_DEFAULT_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv("AGENTS_GEMINI_API_KEY", "AIza-operator-key")

    user, workspace = await _seed_user_and_workspace(db_session)

    # 1. No workspace row yet -> falls back to instance default Gemini with vision=yes.
    resolved = await document_ai_settings_service.resolve_model(db_session, workspace.id)
    assert resolved.configured is True
    assert resolved.is_instance_default is True
    assert resolved.provider == "gemini"
    assert resolved.model == "gemini-3.5-flash-lite"
    vision = await document_ai_settings_service.vision_for(resolved, probe=False)
    assert vision.vision == "yes"

    # 2. User switches Document AI to their own Anthropic connection.
    conn = await connection_service.create_connection(
        db_session,
        user.id,
        name="My Claude",
        kind="anthropic",
        api_key="sk-ant-user",
        default_model="claude-haiku-4-5",
    )
    await document_ai_settings_service.save_workspace_settings(
        db_session, workspace.id, user.id, connection_id=conn.id, model=None, vision="auto"
    )
    resolved_user = await document_ai_settings_service.resolve_model(db_session, workspace.id)
    assert resolved_user.configured is True
    assert resolved_user.is_instance_default is False
    assert resolved_user.provider == "anthropic"
    assert resolved_user.model == "claude-haiku-4-5"

    # 3. User explicitly turns Document AI off.
    await document_ai_settings_service.save_workspace_settings(
        db_session, workspace.id, user.id, connection_id=None, model=None, vision="auto"
    )
    resolved_off = await document_ai_settings_service.resolve_model(db_session, workspace.id)
    assert resolved_off.configured is False

    # 4. User resets back to instance default.
    await document_ai_settings_service.delete_workspace_settings(db_session, workspace.id)
    resolved_back = await document_ai_settings_service.resolve_model(db_session, workspace.id)
    assert resolved_back.configured is True
    assert resolved_back.is_instance_default is True
    assert resolved_back.provider == "gemini"
