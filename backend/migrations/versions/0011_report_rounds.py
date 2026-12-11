"""Keep issued reports and their revisions by work order and round."""
from alembic import op

from app.db.report_rounds import upgrade_report_rounds
from app.models.report_revision import ReportRevision

revision = "0011_report_rounds"
down_revision = "0010_contract_print_handler"
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    upgrade_report_rounds(connection)
    ReportRevision.__table__.create(connection, checkfirst=True)


def downgrade():
    raise RuntimeError("Downgrade requires exporting and reconciling report revision history first.")
