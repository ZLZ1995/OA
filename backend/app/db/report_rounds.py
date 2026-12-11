from alembic.migration import MigrationContext
from alembic.operations import Operations
import sqlalchemy as sa


def upgrade_report_rounds(connection):
    inspector = sa.inspect(connection)
    ops = Operations(MigrationContext.configure(connection))
    if "report_round" not in {c["name"] for c in inspector.get_columns("work_orders")}:
        ops.add_column("work_orders", sa.Column("report_round", sa.Integer(), server_default="0", nullable=False))
    if "report_round" in {c["name"] for c in inspector.get_columns("print_room_records")}:
        return
    names = {"uq": "uq_%(table_name)s_%(column_0_name)s"}
    with ops.batch_alter_table("print_room_records", naming_convention=names) as batch:
        for constraint in inspector.get_unique_constraints("print_room_records"):
            if constraint["column_names"] == ["work_order_id"]:
                batch.drop_constraint(constraint["name"] or "uq_print_room_records_work_order_id", type_="unique")
        batch.add_column(sa.Column("report_round", sa.Integer(), server_default="0", nullable=False))
        batch.create_unique_constraint("uq_print_order_round", ["work_order_id", "report_round"])
