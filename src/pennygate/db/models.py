"""SQLAlchemy models for every PennyGate table."""

import datetime
import decimal
import uuid

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Mapped
from sqlalchemy.orm import mapped_column

from pennygate.db import base


class VirtualKey(base.Base):
    """A key that an application uses to call PennyGate.

    Attributes:
        id: Identifies the key in the admin API.
        key_hash: SHA-256 of the plain key, in hex. The plain key itself is
            never stored.
        name: Label for people.
        team_id: Team that owns the key. Also its cache scope (ADR 0002).
        daily_budget_usd: Most it may spend per UTC day. ``None`` means no
            limit.
        monthly_budget_usd: Most it may spend per UTC month. ``None`` means
            no limit.
        allowed_models: Registered models it may use. Empty means all.
        semantic_cache_enabled: Whether similar prompts may share an answer.
        similarity_threshold: How similar those prompts must be, up to 1.
        max_cacheable_temp: Highest temperature whose answers are cached.
        isolate_cache: Whether the key has its own cache scope instead of
            its team's.
        is_active: Whether the key works.
        created_at: When it was created.
        revoked_at: When it was revoked, or ``None``.
    """

    __tablename__ = "virtual_keys"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, server_default=sa.text("gen_random_uuid()")
    )
    key_hash: Mapped[str] = mapped_column(sa.Text, unique=True)
    name: Mapped[str] = mapped_column(sa.Text)
    team_id: Mapped[str] = mapped_column(sa.Text)
    daily_budget_usd: Mapped[decimal.Decimal | None] = mapped_column(
        sa.Numeric(12, 6)
    )
    monthly_budget_usd: Mapped[decimal.Decimal | None] = mapped_column(
        sa.Numeric(12, 6)
    )
    allowed_models: Mapped[list[str]] = mapped_column(
        postgresql.ARRAY(sa.Text), server_default=sa.text("'{}'")
    )
    semantic_cache_enabled: Mapped[bool] = mapped_column(
        server_default=sa.false()
    )
    similarity_threshold: Mapped[decimal.Decimal] = mapped_column(
        sa.Numeric(4, 3), server_default=sa.text("0.920")
    )
    max_cacheable_temp: Mapped[decimal.Decimal] = mapped_column(
        sa.Numeric(3, 2), server_default=sa.text("0.00")
    )
    isolate_cache: Mapped[bool] = mapped_column(server_default=sa.false())
    is_active: Mapped[bool] = mapped_column(server_default=sa.true())
    created_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    revoked_at: Mapped[datetime.datetime | None] = mapped_column(
        sa.DateTime(timezone=True)
    )


class ModelPricing(base.Base):
    """A registered model: which provider serves it, and its prices.

    This table is the model registry (ADR 0007).

    Attributes:
        model_name: Name that callers use, which is also the provider's name
            for the model.
        provider: ``openai``, ``anthropic``, ``gemini`` or ``ollama``.
        input_cost_per_1m_tokens: USD per million input tokens.
        output_cost_per_1m_tokens: USD per million output tokens.
        max_output_tokens: Most tokens the model can generate. Used to
            reserve budget (ADR 0004).
        updated_at: When the row was last changed.
    """

    __tablename__ = "model_pricing"

    model_name: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    provider: Mapped[str] = mapped_column(sa.Text)
    input_cost_per_1m_tokens: Mapped[decimal.Decimal] = mapped_column(
        sa.Numeric(12, 6)
    )
    output_cost_per_1m_tokens: Mapped[decimal.Decimal] = mapped_column(
        sa.Numeric(12, 6)
    )
    max_output_tokens: Mapped[int]
    updated_at: Mapped[datetime.datetime] = mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
        onupdate=sa.func.now(),
    )
