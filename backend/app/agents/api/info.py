from fastapi import APIRouter

from app.agents.config import get_agent_settings, get_instance_default_llm
from app.agents.providers import list_providers

router = APIRouter(prefix="/api/agents", tags=["agents"])


@router.get("/info")
async def get_agents_info():
    """Capability discovery for the frontend. Always available when the
    agents router is mounted (i.e. the feature is enabled instance-wide)."""
    s = get_agent_settings()
    default_llm = get_instance_default_llm()
    return {
        "enabled": True,
        "providers": list_providers(),
        "embedding_dim": s.embedding_dim,
        "default_top_n": s.default_top_n,
        "default_similarity_threshold": s.default_similarity_threshold,
        "extra_mcp_servers_configured": bool(s.extra_mcp_servers.strip()),
        "mcp_external_ttl_days": s.mcp_external_ttl_days,
        # Empty string means "let the frontend derive it from window.location".
        "external_mcp_url": s.external_mcp_url.strip(),
        # Whether the instance ships a ready-to-use default LLM (e.g. Gemini)
        # so users can start chatting without adding an API key first.
        # Credentials are never returned.
        "instance_default_configured": default_llm.configured,
        "instance_default_provider": default_llm.provider if default_llm.configured else None,
        "instance_default_model": default_llm.model if default_llm.configured else None,
    }
