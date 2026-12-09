"""rename built-in MCP server rows in agent_tools from securo to kofre

Revision ID: 158
Revises: 157
"""

import sqlalchemy as sa
from alembic import op

revision = "158"
down_revision = "157"
branch_labels = None
depends_on = None

OLD_SERVER = "securo"
NEW_SERVER = "kofre"


def _rename_server(source: str, target: str) -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "DELETE FROM agent_tools "
            "WHERE server = CAST(:source AS VARCHAR) "
            "AND EXISTS ("
            "  SELECT 1 FROM agent_tools t2 "
            "  WHERE t2.agent_id = agent_tools.agent_id "
            "    AND t2.server = CAST(:target AS VARCHAR) "
            "    AND t2.tool_name = agent_tools.tool_name"
            ")"
        ),
        {"source": source, "target": target},
    )
    bind.execute(
        sa.text(
            "UPDATE agent_tools "
            "SET server = CAST(:target AS VARCHAR) "
            "WHERE server = CAST(:source AS VARCHAR)"
        ),
        {"source": source, "target": target},
    )


def upgrade() -> None:
    _rename_server(OLD_SERVER, NEW_SERVER)


def downgrade() -> None:
    _rename_server(NEW_SERVER, OLD_SERVER)
