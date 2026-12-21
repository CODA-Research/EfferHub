"""Bot management routes."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import List

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import JSONResponse
from sqlmodel import Session, select
from markitdown import MarkItDown

from .. import schemas
from ..config import get_settings
from ..crypto import decrypt_bot_token
from ..crypto import encrypt_token
from ..db import get_session
from ..mm_client import create_mm_client
from ..models import AgentOutputLog, Bot, RagFile
from ..rag import splitter, store as rag_store
from ..runtime import ensure_ws_listener, get_ws_listener_status
from ..security import require_admin_and_csrf, require_admin_session


logger = logging.getLogger(__name__)


router = APIRouter(prefix="/bots", tags=["bots"])


def _safe_file_stem(filename: str) -> str:
    sanitized = re.sub(r"[^A-Za-z0-9._-]+", "_", filename).strip("._")
    return sanitized or "document"


def _extract_text_with_markitdown(filename: str, content: bytes) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix == ".txt":
        return content.decode("utf-8", errors="ignore")

    with NamedTemporaryFile(delete=True, suffix=suffix) as temp:
        temp.write(content)
        temp.flush()
        converter = MarkItDown()
        result = converter.convert(temp.name)
        return (result.text_content or "").strip()


def _safe_unlink(path_value: str) -> None:
    raw = (path_value or "").strip()
    if not raw or raw in {".", "./"}:
        return
    path = Path(raw)
    if not path.exists():
        return
    if path.is_file():
        path.unlink()
        return
    logger.warning("Skipping delete for non-file path: %s", path)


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
        reply_decay_limit=payload.reply_decay_limit,
        min_gap_seconds=payload.min_gap_seconds,
        cancel_on_new_message=payload.on_new_message == "cancel",
        on_new_message=payload.on_new_message,
        reply_in_thread=payload.reply_in_thread,
        context_scope=payload.context_scope,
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
    if "on_new_message" in update_data and update_data["on_new_message"] is not None:
        update_data["cancel_on_new_message"] = update_data["on_new_message"] == "cancel"
    elif "cancel_on_new_message" in update_data and update_data["cancel_on_new_message"] is not None:
        update_data["on_new_message"] = "cancel" if update_data["cancel_on_new_message"] else "ignore"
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
    if suffix not in {".txt", ".pdf"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only .txt and .pdf files are supported")

    content = await file.read()
    text = _extract_text_with_markitdown(file.filename, content)
    if not text.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Could not extract text from file")

    settings = get_settings()
    chunks = splitter.split_text(
        text,
        chunk_size=settings.rag_chunk_size,
        overlap=settings.rag_chunk_overlap,
    )
    if not chunks:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No chunks generated from file")

    files_dir = rag_store.files_dir(bot_id)
    files_dir.mkdir(parents=True, exist_ok=True)
    processed_dir = rag_store.processed_dir(bot_id)

    version_statement = (
        select(RagFile)
        .where(
            RagFile.bot_id == bot_id,
            RagFile.filename == file.filename,
        )
        .order_by(RagFile.version.desc())
    )
    previous = session.exec(version_statement).first()
    next_version = (previous.version + 1) if previous else 1

    rag_record = RagFile(
        bot_id=bot_id,
        filename=file.filename,
        path="",
        json_path="",
        version=next_version,
        embedding_model=settings.rag_embedding_model,
        size_bytes=len(content),
    )

    safe_name = _safe_file_stem(file.filename)
    target_path = files_dir / f"v{next_version}_{safe_name}"
    json_name = f"{safe_name}.json" if next_version == 1 else f"{safe_name}.v{next_version}.json"
    json_path = processed_dir / json_name

    try:
        # Allocate DB id without committing partial state.
        session.add(rag_record)
        session.flush()

        embeddings = rag_store.embed_texts(chunks, settings.rag_embedding_model)
        if len(embeddings) != len(chunks):
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to generate embeddings for all chunks",
            )

        target_path.write_bytes(content)
        rag_store.write_processed_json(
            target_path=json_path,
            bot_id=bot_id,
            file_id=rag_record.id,
            filename=file.filename,
            version=next_version,
            embedding_model=settings.rag_embedding_model,
            original_text=text,
            chunks=chunks,
            embeddings=embeddings,
        )

        rag_record.path = str(target_path)
        rag_record.json_path = str(json_path)
        session.add(rag_record)
        session.commit()
        session.refresh(rag_record)
        return rag_record
    except HTTPException:
        session.rollback()
        _safe_unlink(str(target_path))
        _safe_unlink(str(json_path))
        raise
    except Exception as exc:
        session.rollback()
        _safe_unlink(str(target_path))
        _safe_unlink(str(json_path))
        logger.exception("Failed to process RAG upload for bot %s", bot_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to process RAG upload: {str(exc)}",
        )


@router.get("/{bot_id}/rag", response_model=List[schemas.RagFileRead], dependencies=[Depends(require_admin_session)])
def list_rag_files(bot_id: int, session: Session = Depends(get_session)) -> List[schemas.RagFileRead]:
    statement = select(RagFile).where(RagFile.bot_id == bot_id).order_by(RagFile.created_at.desc())
    files = list(session.exec(statement))

    response: List[schemas.RagFileRead] = []
    for item in files:
        response.append(
            schemas.RagFileRead(
                id=item.id,
                bot_id=item.bot_id,
                filename=item.filename,
                version=item.version,
                embedding_model=item.embedding_model,
                size_bytes=item.size_bytes,
                created_at=item.created_at,
            )
        )
    return response


@router.delete("/{bot_id}/rag/{file_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_admin_and_csrf)])
def delete_rag_file(bot_id: int, file_id: int, session: Session = Depends(get_session)) -> None:
    rag_file = session.get(RagFile, file_id)
    if not rag_file or rag_file.bot_id != bot_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="RAG file not found")

    _safe_unlink(rag_file.path)
    _safe_unlink(rag_file.json_path)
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
        token = decrypt_bot_token(bot.name, bot.mm_token_encrypted)
        if not token:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Could not decrypt the stored token for bot {bot.name}",
            )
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


