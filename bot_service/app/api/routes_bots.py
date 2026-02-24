"""Bot management routes."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import List

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import JSONResponse
from sqlmodel import Session, select

from .. import schemas
from ..config import get_settings
from ..crypto import decrypt_token
from ..crypto import encrypt_token
from ..db import get_session
from ..mm_client import create_mm_client
from ..models import AgentOutputLog, Bot, RagFile
from ..rag import splitter, store as rag_store
from ..runtime import ensure_ws_listener, get_ws_listener_status
from ..security import require_admin_and_csrf, require_admin_session


logger = logging.getLogger(__name__)


router = APIRouter(prefix="/bots", tags=["bots"])


@router.get("", response_model=List[schemas.BotRead], dependencies=[Depends(require_admin_session)])
def list_bots(session: Session = Depends(get_session)) -> List[schemas.BotRead]:
    bots = session.exec(select(Bot)).all()
    return bots


@router.get("/{bot_id}", response_model=schemas.BotRead, dependencies=[Depends(require_admin_session)])
def get_bot(bot_id: int, session: Session = Depends(get_session)) -> Bot:
    bot = session.get(Bot, bot_id)
    if not bot:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bot not found")
    return bot


@router.post("", response_model=schemas.BotRead, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_admin_and_csrf)])
def create_bot(payload: schemas.BotCreate, session: Session = Depends(get_session)) -> Bot:
    bot = Bot(
        name=payload.name,
        description=payload.description,
        mm_token_encrypted=encrypt_token(payload.mm_token),
        default_channel_id=payload.default_channel_id,
        engage_on_mention=payload.engage_on_mention,
        reply_probability=payload.reply_probability,
        min_gap_seconds=payload.min_gap_seconds,
        cancel_on_new_message=payload.cancel_on_new_message,
        mode=payload.mode,
    )
    session.add(bot)
    session.commit()
    session.refresh(bot)
    ensure_ws_listener(bot.id)
    return bot


@router.patch("/{bot_id}", response_model=schemas.BotRead, dependencies=[Depends(require_admin_and_csrf)])
def update_bot(bot_id: int, payload: schemas.BotUpdate, session: Session = Depends(get_session)) -> Bot:
    bot = session.get(Bot, bot_id)
    if not bot:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bot not found")

    update_data = payload.dict(exclude_unset=True)
    if "mm_token" in update_data:
        bot.mm_token_encrypted = encrypt_token(update_data.pop("mm_token"))

    for key, value in update_data.items():
        setattr(bot, key, value)

    session.add(bot)
    session.commit()
    session.refresh(bot)
    ensure_ws_listener(bot.id)
    return bot


@router.delete("/{bot_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_admin_and_csrf)])
def delete_bot(bot_id: int, session: Session = Depends(get_session)) -> None:
    bot = session.get(Bot, bot_id)
    if not bot:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bot not found")

    session.delete(bot)
    session.commit()


@router.post("/{bot_id}/rag/upload", response_model=schemas.RagFileRead, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_admin_and_csrf)])
async def upload_rag_file(
    bot_id: int,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
) -> RagFile:
    bot = session.get(Bot, bot_id)
    if not bot:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bot not found")

    if not file.filename:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="File name missing")

    suffix = Path(file.filename).suffix.lower()
    if suffix not in {".txt"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only .txt files supported")

    content = await file.read()
    text = content.decode("utf-8", errors="ignore")
    chunks = splitter.split_text(text)

    settings = get_settings()
    files_dir = Path(settings.rag_dir) / f"bot_{bot_id}" / "files"
    files_dir.mkdir(parents=True, exist_ok=True)

    rag_record = RagFile(
        bot_id=bot_id,
        filename=file.filename,
        path="",
        size_bytes=len(content),
    )
    session.add(rag_record)
    session.commit()
    session.refresh(rag_record)

    target_path = files_dir / f"{rag_record.id}_{file.filename}"
    target_path.write_bytes(content)
    rag_record.path = str(target_path)
    session.add(rag_record)
    session.commit()
    session.refresh(rag_record)

    rag_store.add_chunks(bot_id, rag_record.id, chunks)
    return rag_record


@router.get("/{bot_id}/rag", response_model=List[schemas.RagFileRead], dependencies=[Depends(require_admin_session)])
def list_rag_files(bot_id: int, session: Session = Depends(get_session)) -> List[RagFile]:
    statement = select(RagFile).where(RagFile.bot_id == bot_id).order_by(RagFile.created_at)
    return list(session.exec(statement))


@router.delete("/{bot_id}/rag/{file_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_admin_and_csrf)])
def delete_rag_file(bot_id: int, file_id: int, session: Session = Depends(get_session)) -> None:
    rag_file = session.get(RagFile, file_id)
    if not rag_file or rag_file.bot_id != bot_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="RAG file not found")

    path = Path(rag_file.path)
    if path.exists():
        path.unlink()
    rag_store.delete_file(bot_id, file_id)
    session.delete(rag_file)
    session.commit()


@router.get("/{bot_id}/listener-status", dependencies=[Depends(require_admin_session)])
def bot_listener_status(bot_id: int) -> JSONResponse:
    """Get the websocket listener status for a bot."""
    status = get_ws_listener_status(bot_id)
    return JSONResponse(status)


@router.post("/{bot_id}/force-listen", dependencies=[Depends(require_admin_and_csrf)])
def force_start_listener(bot_id: int) -> JSONResponse:
    """Force start a websocket listener for a bot."""
    ensure_ws_listener(bot_id)
    status = get_ws_listener_status(bot_id)
    return JSONResponse({"message": "Listener started", "status": status})


@router.post("/{bot_id}/pause", dependencies=[Depends(require_admin_and_csrf)])
def pause_bot(bot_id: int, session: Session = Depends(get_session)) -> JSONResponse:
    """Pause a bot - it will ignore all incoming messages."""
    bot = session.get(Bot, bot_id)
    if not bot:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bot not found")
    
    bot.paused = True
    session.add(bot)
    session.commit()
    session.refresh(bot)
    
    return JSONResponse({"message": "Bot paused", "paused": True})


@router.post("/{bot_id}/resume", dependencies=[Depends(require_admin_and_csrf)])
def resume_bot(bot_id: int, session: Session = Depends(get_session)) -> JSONResponse:
    """Resume a bot - it will start processing messages again."""
    bot = session.get(Bot, bot_id)
    if not bot:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bot not found")
    
    bot.paused = False
    session.add(bot)
    session.commit()
    session.refresh(bot)
    
    return JSONResponse({"message": "Bot resumed", "paused": False})


@router.get("/{bot_id}/channels", dependencies=[Depends(require_admin_session)])
def get_bot_channels(bot_id: int, session: Session = Depends(get_session)) -> JSONResponse:
    """Get all channels accessible to the bot."""
    bot = session.get(Bot, bot_id)
    if not bot:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bot not found")
    
    try:
        token = decrypt_token(bot.mm_token_encrypted)
        client = create_mm_client(token)
        channels = client.get_channels()
        
        # Format channels for frontend
        formatted_channels = [
            {
                "id": ch.get("id"),
                "name": ch.get("display_name") or ch.get("name", ""),
                "type": ch.get("type", ""),
            }
            for ch in channels
        ]
        
        return JSONResponse({"channels": formatted_channels})
    except Exception as e:
        logger.exception("Failed to fetch channels for bot %s", bot_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch channels: {str(e)}"
        )


@router.get(
    "/{bot_id}/agent-logs",
    response_model=List[schemas.AgentOutputLogRead],
    dependencies=[Depends(require_admin_session)],
)
def list_agent_logs(
    bot_id: int,
    limit: int = Query(default=50, ge=1, le=500),
    session: Session = Depends(get_session),
) -> List[AgentOutputLog]:
    bot = session.get(Bot, bot_id)
    if not bot:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bot not found")

    statement = (
        select(AgentOutputLog)
        .where(AgentOutputLog.bot_id == bot_id)
        .order_by(AgentOutputLog.created_at.desc())
        .limit(limit)
    )
    return list(session.exec(statement))


