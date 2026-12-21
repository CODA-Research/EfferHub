"""Pydantic schemas for API serialization."""

from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class BotBase(BaseModel):
    name: str
    description: Optional[str] = None
    default_channel_id: str
    engage_on_mention: bool = True
    reply_probability: int = Field(default=100, ge=0, le=100)
    reply_decay_limit: int = Field(default=0, ge=0)
    min_gap_seconds: int = Field(default=30, ge=0)
    cancel_on_new_message: bool = Field(default=False)
    on_new_message: Literal["ignore", "cancel", "rewrite"] = "ignore"
    reply_in_thread: bool = Field(default=True)
    context_scope: Literal["thread", "channel"] = "thread"
    paused: bool = Field(default=False)
    mode: str = Field(default="multi")


class BotCreate(BotBase):
    mm_token: str = Field(..., min_length=10)


class BotUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    default_channel_id: Optional[str] = None
    engage_on_mention: Optional[bool] = None
    reply_probability: Optional[int] = Field(default=None, ge=0, le=100)
    reply_decay_limit: Optional[int] = Field(default=None, ge=0)
    min_gap_seconds: Optional[int] = Field(default=None, ge=0)
    cancel_on_new_message: Optional[bool] = None
    on_new_message: Optional[Literal["ignore", "cancel", "rewrite"]] = None
    reply_in_thread: Optional[bool] = None
    context_scope: Optional[Literal["thread", "channel"]] = None
    paused: Optional[bool] = None
    mode: Optional[str] = None
    mm_token: Optional[str] = Field(default=None, min_length=10)


class BotRead(BotBase):
    id: int
    created_at: datetime
    updated_at: datetime

    class Config:
        orm_mode = True


class AgentBase(BaseModel):
    name: str
    role: str
    prompt_text: str
    tools_enabled: List[str] = Field(default_factory=list)
    temperature: float = Field(default=0.8, ge=0.0, le=2.0)
    top_p: float = Field(default=0.9, ge=0.0, le=1.0)
    max_tokens: int = Field(default=2048, ge=16, le=32768)
    model: Optional[str] = None
    disable_thinking: bool = False
    order_index: Optional[int] = None


class AgentCreate(AgentBase):
    pass


class AgentUpdate(BaseModel):
    name: Optional[str] = None
    role: Optional[str] = None
    prompt_text: Optional[str] = None
    tools_enabled: Optional[List[str]] = None
    temperature: Optional[float] = Field(default=None, ge=0.0, le=2.0)
    top_p: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    max_tokens: Optional[int] = Field(default=None, ge=16, le=32768)
    model: Optional[str] = None
    disable_thinking: Optional[bool] = None
    order_index: Optional[int] = None


class AgentRead(AgentBase):
    id: int
    bot_id: int
    created_at: datetime
    updated_at: datetime

    class Config:
        orm_mode = True


class RagFileRead(BaseModel):
    id: int
    bot_id: int
    agent_id: Optional[int] = None
    agent_name: Optional[str] = None
    filename: str
    version: int
    embedding_model: str
    size_bytes: int
    created_at: datetime

    class Config:
        orm_mode = True


class SimulateMessageRequest(BaseModel):
    bot_id: int
    channel_id: str
    text: str


class AgentOutputLogRead(BaseModel):
    id: int
    bot_id: int
    agent_id: int
    agent_name: str
    agent_role: str
    output_text: str
    channel_id: str
    thread_root_id: Optional[str] = None
    trigger_post_id: Optional[str] = None
    created_at: datetime

    class Config:
        orm_mode = True
