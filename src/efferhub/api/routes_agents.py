"""Agent management routes."""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel import Session, select

from .. import schemas
from ..db import get_session
from ..models import Agent, Bot
from ..runtime import ensure_ws_listener
from ..security import require_admin_and_csrf, require_admin_session


router = APIRouter(tags=["agents"])


def _next_order_index(session: Session, bot_id: int) -> int:
    statement = select(Agent).where(Agent.bot_id == bot_id).order_by(Agent.order_index.desc())
    agent = session.exec(statement).first()
    if not agent:
        return 0
    return agent.order_index + 1


def _validate_order_index(session: Session, bot_id: int, order_index: int, exclude_agent_id: Optional[int] = None) -> None:
    """Validate that order_index is unique and increasing."""
    # Check for duplicate order_index
    statement = select(Agent).where(
        Agent.bot_id == bot_id,
        Agent.order_index == order_index
    )
    if exclude_agent_id:
        statement = statement.where(Agent.id != exclude_agent_id)
    existing = session.exec(statement).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Order index {order_index} is already in use by agent '{existing.name}'"
        )
    
    # Check that order_index is >= 0
    if order_index < 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Order index must be >= 0"
        )


@router.get("/bots/{bot_id}/agents", response_model=List[schemas.AgentRead], dependencies=[Depends(require_admin_session)])
def list_agents(bot_id: int, session: Session = Depends(get_session)) -> List[Agent]:
    statement = select(Agent).where(Agent.bot_id == bot_id).order_by(Agent.order_index, Agent.id)
    return list(session.exec(statement))


@router.post(
    "/bots/{bot_id}/agents",
    response_model=schemas.AgentRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_admin_and_csrf)],
)
def create_agent(bot_id: int, payload: schemas.AgentCreate, session: Session = Depends(get_session)) -> Agent:
    bot = session.get(Bot, bot_id)
    if not bot:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bot not found")

    # Auto-assign order_index if not provided
    if payload.order_index is None:  # type: ignore[attr-defined]
        order_index = _next_order_index(session, bot_id)
    else:
        order_index = payload.order_index  # type: ignore[attr-defined]
        # Validate order_index
        _validate_order_index(session, bot_id, order_index)

    agent = Agent(
        bot_id=bot_id,
        name=payload.name,
        role=payload.role,
        prompt_text=payload.prompt_text,
        tools_enabled=payload.tools_enabled,
        temperature=payload.temperature,
        top_p=payload.top_p,
        max_tokens=payload.max_tokens,
        model=payload.model,
        disable_thinking=payload.disable_thinking,
        order_index=order_index,
    )

    session.add(agent)
    session.commit()
    session.refresh(agent)
    ensure_ws_listener(bot_id)
    return agent


@router.patch("/agents/{agent_id}", response_model=schemas.AgentRead, dependencies=[Depends(require_admin_and_csrf)])
def update_agent(agent_id: int, payload: schemas.AgentUpdate, session: Session = Depends(get_session)) -> Agent:
    agent = session.get(Agent, agent_id)
    if not agent:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    update_data = payload.dict(exclude_unset=True)
    
    # Validate order_index if it's being updated
    if "order_index" in update_data:
        _validate_order_index(session, agent.bot_id, update_data["order_index"], exclude_agent_id=agent_id)
    
    for key, value in update_data.items():
        setattr(agent, key, value)

    session.add(agent)
    session.commit()
    session.refresh(agent)
    ensure_ws_listener(agent.bot_id)
    return agent


@router.delete("/agents/{agent_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_admin_and_csrf)])
def delete_agent(agent_id: int, session: Session = Depends(get_session)) -> None:
    agent = session.get(Agent, agent_id)
    if not agent:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    bot_id = agent.bot_id
    session.delete(agent)
    session.commit()
    ensure_ws_listener(bot_id)


