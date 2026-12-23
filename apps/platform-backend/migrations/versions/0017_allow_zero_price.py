"""Allow 0 VND free products, checkout sessions, and orders."""

from alembic import op

revision = "0017_allow_zero_price"
down_revision = "0016_out_of_stock_visibility"
branch_labels = None
depends_on = None

_CONSTRAINTS: tuple[tuple[str, str, str, str], ...] = (
    ("catalog_products", "ck_catalog_products_price_positive", "price_vnd >= 0", "price_vnd > 0"),
    (
        "checkout_sessions",
        "ck_checkout_sessions_unit_price_positive",
        "unit_price_vnd >= 0",
        "unit_price_vnd > 0",
    ),
    (
        "checkout_sessions",
        "ck_checkout_sessions_total_positive",
        "total_vnd >= 0",
        "total_vnd > 0",
    ),
    ("orders", "ck_orders_unit_price_positive", "unit_price_vnd >= 0", "unit_price_vnd > 0"),
    ("orders", "ck_orders_total_positive", "total_vnd >= 0", "total_vnd > 0"),
)


def _apply_constraints(*, downgrade: bool) -> None:
    bind = op.get_bind()
    by_table: dict[str, list[tuple[str, str]]] = {}
    for table, name, up_expr, down_expr in _CONSTRAINTS:
        by_table.setdefault(table, []).append((name, down_expr if downgrade else up_expr))

    if bind.dialect.name == "sqlite":
        for table, items in by_table.items():
            with op.batch_alter_table(table) as batch:
                for name, expr in items:
                    batch.drop_constraint(name, type_="check")
                    batch.create_check_constraint(name, expr)
    else:
        for table, items in by_table.items():
            for name, expr in items:
                op.drop_constraint(name, table, type_="check")
                op.create_check_constraint(name, table, expr)


def upgrade() -> None:
    _apply_constraints(downgrade=False)


def downgrade() -> None:
    _apply_constraints(downgrade=True)
