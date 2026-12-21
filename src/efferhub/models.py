"""Database models for the Mattermost multi-bot service."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.sqlite import JSON
from sqlalchemy.orm import Mapped, relationship
from sqlmodel import Field, Relationship, SQLModel


class Bot(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(index=True, nullable=False, max_length=128)
    description: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))

    mm_token_encrypted: str = Field(sa_column=Column("mm_token_encrypted", Text, nullable=False))
    default_channel_id: str = Field(nullable=False, max_length=128)

    engage_on_mention: bool = Field(default=True)
    reply_probability: int = Field(default=100, ge=0, le=100)
    reply_decay_limit: int = Field(default=0, ge=0)
    min_gap_seconds: int = Field(default=30, ge=0)
    cancel_on_new_message: bool = Field(default=False)
    on_new_message: str = Field(default="ignore", max_length=16)
    reply_in_thread: bool = Field(default=True)
    context_scope: str = Field(default="thread", max_length=16)
    paused: bool = Field(default=False)
    mode: str = Field(default="multi", max_length=16)

    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime, nullable=False, default=datetime.utcnow),
    )
    updated_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(
            DateTime,
            nullable=False,
            default=datetime.utcnow,
            onupdate=datetime.utcnow,
        ),
    )

    agents: Mapped[list["Agent"]] = Relationship(
        sa_relationship=relationship(
            "Agent", back_populates="bot", cascade="all, delete-orphan"
        )
    )
    rag_files: Mapped[list["RagFile"]] = Relationship(
        sa_relationship=relationship(
            "RagFile", back_populates="bot", cascade="all, delete-orphan"
        )
    )


class Agent(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    bot_id: int = Field(foreign_key="bot.id", nullable=False)

    name: str = Field(max_length=128)
    role: str = Field(max_length=128)
    prompt_text: str = Field(sa_column=Column(Text, nullable=False))

    tools_enabled: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False, default=list))
    temperature: float = Field(default=0.8, ge=0.0, le=2.0)
    top_p: float = Field(default=0.9, ge=0.0, le=1.0)
    max_tokens: int = Field(default=2048, ge=16, le=32768)
    model: Optional[str] = Field(default=None, max_length=128)
    disable_thinking: bool = Field(default=False)
    order_index: int = Field(default=0, sa_column=Column(Integer, nullable=False))

    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime, nullable=False, default=datetime.utcnow),
    )
    updated_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(
            DateTime,
            nullable=False,
            default=datetime.utcnow,
            onupdate=datetime.utcnow,
        ),
    )

    bot: Mapped["Bot"] = Relationship(
        sa_relationship=relationship("Bot", back_populates="agents")
    )


class RagFile(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    bot_id: int = Field(foreign_key="bot.id", nullable=False)
    agent_id: Optional[int] = Field(default=None, foreign_key="agent.id", nullable=True, index=True)
    filename: str = Field(max_length=256, nullable=False)
    path: str = Field(max_length=512, nullable=False)
    json_path: str = Field(default="", max_length=512, nullable=False)
    version: int = Field(default=1, ge=1)
    embedding_model: str = Field(default="", max_length=128, nullable=False)

    size_bytes: int = Field(default=0, ge=0)
    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime, nullable=False, default=datetime.utcnow),
    )

    bot: Mapped["Bot"] = Relationship(
        sa_relationship=relationship("Bot", back_populates="rag_files")
    )


class AgentOutputLog(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    bot_id: int = Field(foreign_key="bot.id", nullable=False, index=True)
    agent_id: int = Field(foreign_key="agent.id", nullable=False, index=True)

    agent_name: str = Field(max_length=128, nullable=False)
    agent_role: str = Field(max_length=128, nullable=False)
    output_text: str = Field(sa_column=Column(Text, nullable=False))
    channel_id: str = Field(max_length=128, nullable=False)
    thread_root_id: Optional[str] = Field(default=None, max_length=128)
    trigger_post_id: Optional[str] = Field(default=None, max_length=128)

    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime, nullable=False, default=datetime.utcnow, index=True),
    )
