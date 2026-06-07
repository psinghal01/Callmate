import asyncio
from dataclasses import dataclass, field
from typing import Optional, Any


@dataclass
class CallState:
    call_sid: str
    websocket: Any = None
    stream_sid: Optional[str] = None

    # Set after business lookup
    business_id: Optional[str] = None
    business: Optional[dict] = None
    conversation_id: Optional[str] = None

    conversation_history: list = field(default_factory=list)

    is_processing: bool = False
    is_speaking: bool = False
    has_knowledge: bool = False
    ready_at: float = 0.0

    # RAG prefetch — starts on is_final, ready by speech_final
    prefetch_task: Optional[asyncio.Task] = None
    prefetched_knowledge: str = ""
    cached_knowledge: str = ""  # reused for short follow-up turns

    llm_task: Optional[asyncio.Task] = None
