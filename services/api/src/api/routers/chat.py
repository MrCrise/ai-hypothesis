import json
import logging
from collections.abc import AsyncIterator

import httpx
from common.db.session import get_db_session
from common.inference import InferenceClient
from common.inference.client import (
    InferenceClientError,
    InferenceTimeoutError,
    TransientInferenceError,
)
from common.schemas.chat import ChatRequest, ChatResponse
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from api.services.grounded_chat import TopicNotFound, answer_question

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/chat", tags=["chat"])


async def get_inference_client(request: Request) -> AsyncIterator[InferenceClient]:
    shared = getattr(request.app.state, "inference_client", None)
    if isinstance(shared, InferenceClient):
        yield shared
        return
    async with InferenceClient() as client:
        yield client


@router.post("", response_model=ChatResponse)
async def ask_corpus(
    req: ChatRequest,
    session: AsyncSession = Depends(get_db_session),
    client: InferenceClient = Depends(get_inference_client),
) -> ChatResponse:
    try:
        return await answer_question(req, session, client)
    except TopicNotFound as exc:
        raise HTTPException(404, "Topic not found") from exc
    except (InferenceTimeoutError, httpx.TimeoutException) as exc:
        logger.warning("Chat inference timed out for topic %s", req.topic_id, exc_info=True)
        raise HTTPException(504, "Inference timed out") from exc
    except (TransientInferenceError, httpx.NetworkError) as exc:
        logger.warning("Chat inference unavailable for topic %s", req.topic_id, exc_info=True)
        raise HTTPException(503, "Inference service unavailable") from exc
    except (InferenceClientError, ValidationError, json.JSONDecodeError) as exc:
        logger.warning("Invalid chat inference response for topic %s", req.topic_id, exc_info=True)
        raise HTTPException(502, "Invalid response from inference service") from exc
