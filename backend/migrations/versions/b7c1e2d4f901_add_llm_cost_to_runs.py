"""add llm cost to runs

Revision ID: b7c1e2d4f901
Revises: a3a7ad9b6720
Create Date: 2026-12-02 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b7c1e2d4f901'
down_revision: Union[str, Sequence[str], None] = 'a3a7ad9b6720'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('runs', sa.Column('prompt_tokens', sa.Integer(), server_default='0', nullable=False))
    op.add_column('runs', sa.Column('completion_tokens', sa.Integer(), server_default='0', nullable=False))
    op.add_column('runs', sa.Column('llm_cost_inr', sa.Float(), server_default='0', nullable=False))
    op.add_column('runs', sa.Column('budget_reached', sa.Boolean(), server_default='false', nullable=False))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('runs', 'budget_reached')
    op.drop_column('runs', 'llm_cost_inr')
    op.drop_column('runs', 'completion_tokens')
    op.drop_column('runs', 'prompt_tokens')
