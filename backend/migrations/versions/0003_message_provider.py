"""Record which provider generated each assistant message."""

from alembic import op
import sqlalchemy as sa


revision = "0003_message_provider"
down_revision = "0002_conversations_analysis"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("message", sa.Column("provider", sa.String(length=16), nullable=True))


def downgrade():
    op.drop_column("message", "provider")
