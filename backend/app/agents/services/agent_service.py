from __future__ import annotations

import uuid
from typing import Optional

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.config import get_instance_default_llm
from app.agents.models.agent import Agent, AgentTool
from app.agents.models.conversation import Conversation
from app.agents.models.knowledge import KnowledgeDoc
from app.agents.schemas.agent import AgentCreate, AgentUpdate
from app.models.workspace import Workspace
from app.services.workspace_status_service import hold_active, is_suspended

DEFAULT_ASSISTANT_NAME = "Assistente"
DEFAULT_ASSISTANT_PROMPT = (
    "You are the assistant of this workspace in a personal finance app. "
    "You help the people of this workspace understand and organize their "
    "money: balances, spending, income, budgets, goals, recurring bills, "
    "investments and their documents.\n"
    "\n"
    "- Answer from the workspace's data. Use the tools to read it every time "
    "a number matters; never guess an amount, a date or a balance.\n"
    "- Say which period, accounts and currency a number covers.\n"
    "- When the knowledge base has documents, use them for rules and facts "
    "that are not in the transactions, and say which document you used.\n"
    "- Changes to the data are proposals the person confirms. Prepare one "
    "only when asked.\n"
    "- Always reply in the language the person writes in.\n"
    "- Be brief and plain.\n"
    "- You give information, not regulated financial, tax or legal advice. "
    "When a question needs a professional, say so."
)


async def list_agents(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    *,
    include_archived: bool = False,
) -> list[Agent]:
    q = select(Agent).where(Agent.workspace_id == workspace_id).order_by(Agent.created_at.desc())
    if not include_archived:
        q = q.where(Agent.is_archived.is_(False))
    rows = list((await session.execute(q)).scalars().all())
    # One scalar query per (conv, kb) so the agents list page can show
    # counts without N+1. Cheap on small fan-out; if agent counts grow
    # we should switch to a single GROUP BY join.
    if rows:
        ids = [a.id for a in rows]
        conv_counts = dict(
            (r[0], r[1])
            for r in (
                await session.execute(
                    select(Conversation.agent_id, func.count(Conversation.id))
                    .where(Conversation.agent_id.in_(ids))
                    .group_by(Conversation.agent_id)
                )
            ).all()
        )
        kb_counts = dict(
            (r[0], r[1])
            for r in (
                await session.execute(
                    select(KnowledgeDoc.agent_id, func.count(KnowledgeDoc.id))
                    .where(KnowledgeDoc.agent_id.in_(ids))
                    .group_by(KnowledgeDoc.agent_id)
                )
            ).all()
        )
        # Stash on the model instances; pydantic AgentRead reads them.
        for a in rows:
            a.conversation_count = int(conv_counts.get(a.id, 0))  # type: ignore[attr-defined]
            a.knowledge_count = int(kb_counts.get(a.id, 0))  # type: ignore[attr-defined]
    return rows


async def get_agent(
    session: AsyncSession,
    agent_id: uuid.UUID,
    workspace_id: uuid.UUID,
) -> Optional[Agent]:
    return (await session.execute(
        select(Agent).where(Agent.id == agent_id, Agent.workspace_id == workspace_id)
    )).scalar_one_or_none()


async def create_agent(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    data: AgentCreate,
    discovered: Optional[list[tuple[str, str]]] = None,
) -> Agent:
    """Create an agent and its tool list in one transaction.

    `data.tools` set (even empty) is the exact list. Left out, every tool in
    `discovered` is enabled. When `discovered` is None (no complete
    discovery was possible), the agent is created uninitialized and its
    first complete discovery enables what it finds.
    """
    agent = Agent(
        user_id=user_id,
        workspace_id=workspace_id,
        name=data.name,
        description=data.description,
        system_prompt=data.system_prompt,
        icon=data.icon,
        color=data.color,
        connection_id=data.connection_id,
        provider=data.provider,
        model=data.model,
        temperature=data.temperature,
        max_history_messages=data.max_history_messages,
        top_n=data.top_n,
        similarity_threshold=data.similarity_threshold,
        extra=data.extra or {},
        auto_context=data.auto_context,
        memory_enabled=data.memory_enabled,
    )
    session.add(agent)
    if data.tools is not None:
        items = [(t.server, t.tool_name, t.enabled) for t in data.tools]
    elif discovered is not None:
        items = [(server, name, True) for server, name in discovered]
    else:
        items = None
    if items is not None:
        agent.tools_initialized = True
        await session.flush()
        for server, name, enabled in items:
            session.add(AgentTool(agent_id=agent.id, server=server, tool_name=name, enabled=enabled))
    await session.commit()
    await session.refresh(agent)
    return agent


async def update_agent(
    session: AsyncSession,
    agent_id: uuid.UUID,
    workspace_id: uuid.UUID,
    data: AgentUpdate,
) -> Optional[Agent]:
    agent = await get_agent(session, agent_id, workspace_id)
    if agent is None:
        return None
    payload = data.model_dump(exclude_unset=True)
    # If turning this agent into the default, clear the flag on every
    # other agent in the same workspace first — the partial unique
    # index would otherwise reject the commit.
    if payload.get("is_default") is True:
        await session.execute(
            update(Agent)
            .where(
                Agent.workspace_id == workspace_id,
                Agent.id != agent_id,
                Agent.is_default.is_(True),
            )
            .values(is_default=False)
        )
    for field, value in payload.items():
        setattr(agent, field, value)
    await session.commit()
    await session.refresh(agent)
    return agent


async def get_default_agent(
    session: AsyncSession, workspace_id: uuid.UUID
) -> Optional[Agent]:
    """The default agent is what the global slide-over chat panel uses.
    Falls back to the most-recently-created non-archived agent so the
    panel still works for workspaces that haven't picked one yet."""
    explicit = (await session.execute(
        select(Agent).where(
            Agent.workspace_id == workspace_id,
            Agent.is_default.is_(True),
            Agent.is_archived.is_(False),
        )
    )).scalar_one_or_none()
    if explicit is not None:
        return explicit
    return (await session.execute(
        select(Agent)
        .where(Agent.workspace_id == workspace_id, Agent.is_archived.is_(False))
        .order_by(Agent.created_at.desc())
        .limit(1)
    )).scalar_one_or_none()


async def ensure_default_agent(
    session: AsyncSession, workspace_id: uuid.UUID, user_id: uuid.UUID
) -> Optional[Agent]:
    """Return the workspace's default agent, creating an editable one backed by
    the instance's default LLM (e.g. free Gemini) when the workspace has none
    yet and the instance provides a default LLM.

    The created agent is an ordinary user-editable agent (`is_managed=False`,
    `connection_id=None`), so users can customize it or switch to their own
    LLM connection at any time.
    """
    existing = await get_default_agent(session, workspace_id)
    if existing is not None:
        return existing

    if not get_instance_default_llm().configured:
        return None
    if await is_suspended(session, workspace_id):
        return None

    # Serialize concurrent first-open requests for the same workspace on Postgres
    # so two tabs don't create duplicate default assistants.
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        await session.execute(
            select(Workspace.id).where(Workspace.id == workspace_id).with_for_update()
        )
        existing = await get_default_agent(session, workspace_id)
        if existing is not None:
            return existing

    # The partial unique index `uq_agents_one_default_per_user` allows at most
    # one `is_default=True` agent per user across workspaces; only set it when
    # the user doesn't already have one elsewhere.
    user_has_default = (
        await session.execute(
            select(Agent.id)
            .where(Agent.user_id == user_id, Agent.is_default.is_(True))
            .limit(1)
        )
    ).scalar_one_or_none() is not None

    agent = Agent(
        user_id=user_id,
        workspace_id=workspace_id,
        name=DEFAULT_ASSISTANT_NAME,
        system_prompt=DEFAULT_ASSISTANT_PROMPT,
        icon="sparkles",
        color="#6366F1",
        connection_id=None,
        provider=None,
        model=None,
        temperature=0.4,
        max_history_messages=20,
        top_n=6,
        similarity_threshold=0.25,
        extra={},
        auto_context=True,
        memory_enabled=True,
        is_archived=False,
        is_default=not user_has_default,
        tools_initialized=False,
        is_managed=False,
    )
    session.add(agent)
    await session.commit()
    await session.refresh(agent)
    return agent


async def delete_agent(
    session: AsyncSession, agent_id: uuid.UUID, workspace_id: uuid.UUID
) -> bool:
    agent = await get_agent(session, agent_id, workspace_id)
    if agent is None:
        return False
    await session.delete(agent)
    await session.commit()
    return True


async def list_tools(session: AsyncSession, agent_id: uuid.UUID) -> list[AgentTool]:
    return list((await session.execute(
        select(AgentTool).where(AgentTool.agent_id == agent_id)
    )).scalars().all())


async def set_tool_enabled(
    session: AsyncSession, agent_id: uuid.UUID, server: str, tool_name: str, enabled: bool
) -> AgentTool:
    existing = (await session.execute(
        select(AgentTool).where(
            AgentTool.agent_id == agent_id,
            AgentTool.server == server,
            AgentTool.tool_name == tool_name,
        )
    )).scalar_one_or_none()
    if existing is None:
        existing = AgentTool(agent_id=agent_id, server=server, tool_name=tool_name, enabled=enabled)
        session.add(existing)
    else:
        existing.enabled = enabled
    await session.commit()
    return existing


async def allowed_tool_pairs(session: AsyncSession, agent_id: uuid.UUID) -> set[tuple[str, str]]:
    """The (server, tool_name) pairs the agent may call: its enabled rows.
    No rows means no tools."""
    rows = await list_tools(session, agent_id)
    return {(r.server, r.tool_name) for r in rows if r.enabled}


async def initialize_tools(
    session: AsyncSession, agent: Agent, discovered: list[tuple[str, str]]
) -> None:
    """Enable every discovered tool for an agent whose list was never
    written out (created before tool lists were explicit, or while an MCP
    server was down). Callers pass only a complete discovery."""
    if agent.tools_initialized:
        return
    # Do not write into a suspended workspace, and hold it active through the
    # commit in case a suspension landed during MCP discovery (ADR 0052).
    if await is_suspended(session, agent.workspace_id):
        return
    if agent.workspace_id not in await hold_active(session, [agent.workspace_id]):
        await session.rollback()
        await session.refresh(agent)
        return
    # Claim the initialization atomically. Two requests (a chat turn and the
    # Tools tab) can discover at once, and an explicit save can land in
    # between: only the request whose UPDATE flips the flag writes rows. The
    # UPDATE also takes the agent's row lock, which replace_tool_enablement
    # takes first, so an explicit save and this claim never interleave.
    claimed = await session.execute(
        update(Agent)
        .where(Agent.id == agent.id, Agent.tools_initialized.is_(False))
        .values(tools_initialized=True)
        .execution_options(synchronize_session=False)
    )
    if getattr(claimed, "rowcount", 0) != 1:
        # Another request initialized it, or the owner saved a list: keep it.
        # End the transaction first, so the workspace lock taken above does not
        # stay held through the rest of the caller's turn.
        await session.commit()
        await session.refresh(agent)
        return
    existing = {(r.server, r.tool_name) for r in await list_tools(session, agent.id)}
    for server, name in dict.fromkeys(discovered):
        if (server, name) not in existing:
            session.add(AgentTool(agent_id=agent.id, server=server, tool_name=name, enabled=True))
    await session.commit()
    await session.refresh(agent)


async def replace_tool_enablement(
    session: AsyncSession, agent_id: uuid.UUID, items: list[tuple[str, str, bool]]
) -> None:
    # Mark the list as written before touching the rows: the UPDATE takes the
    # agent's row lock, so a concurrent initialize_tools either finished
    # already (and its rows are replaced here) or waits and then finds the
    # list initialized.
    await session.execute(
        update(Agent).where(Agent.id == agent_id).values(tools_initialized=True)
    )
    await session.execute(delete(AgentTool).where(AgentTool.agent_id == agent_id))
    for server, name, enabled in items:
        session.add(AgentTool(agent_id=agent_id, server=server, tool_name=name, enabled=enabled))
    await session.commit()
