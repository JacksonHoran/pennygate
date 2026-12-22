import sqlalchemy as sa

from pennygate.db import base


def test_constraints_sharing_a_first_column_get_distinct_names() -> None:
    # A separate MetaData keeps these tables out of the real one.
    metadata = sa.MetaData(
        naming_convention=base.Base.metadata.naming_convention
    )
    sa.Table(
        "parent",
        metadata,
        sa.Column("a", sa.Integer),
        sa.Column("b", sa.Integer),
        sa.Column("c", sa.Integer),
    )
    child = sa.Table(
        "child",
        metadata,
        sa.Column("a", sa.Integer),
        sa.Column("b", sa.Integer),
        sa.Column("c", sa.Integer),
        sa.UniqueConstraint("a"),
        sa.UniqueConstraint("a", "b"),
        sa.ForeignKeyConstraint(["a", "b"], ["parent.a", "parent.b"]),
        sa.ForeignKeyConstraint(["a", "c"], ["parent.a", "parent.c"]),
    )

    names = {str(constraint.name) for constraint in child.constraints}

    assert names == {
        "pk_child",
        "uq_child_a",
        "uq_child_a_b",
        "fk_child_a_b_parent",
        "fk_child_a_c_parent",
    }


def test_indexes_sharing_a_first_column_get_distinct_names() -> None:
    table = sa.Table(
        "child",
        sa.MetaData(naming_convention=base.Base.metadata.naming_convention),
        sa.Column("a", sa.Integer, index=True),
        sa.Column("b", sa.Integer),
        sa.Index(None, "a", "b"),
    )

    names = sorted(str(index.name) for index in table.indexes)

    assert names == ["ix_child_a", "ix_child_a_b"]
