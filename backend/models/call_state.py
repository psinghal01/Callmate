import asyncio
from dataclasses import dataclass, field
from typing import Any, Optional
from services.language import LanguageState


@dataclass
class CallState:
    call_sid: str
    websocket: Any = None
    stream_sid: Optional[str] = None

    business_id: Optional[str] = None
    business: dict = field(default_factory=dict)
    conversation_id: Optional[str] = None
    caller_number: str = "unknown"
    started_at: float = 0.0

    conversation_history: list[dict[str, str]] = field(default_factory=list)
    setup_done: asyncio.Event = field(default_factory=asyncio.Event)

    is_speaking: bool = False
    has_knowledge: bool = False
    ready_at: float = 0.0
    cached_knowledge: str = ""

    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    audio_queue: asyncio.Queue[bytes | None] = field(default_factory=lambda: asyncio.Queue(maxsize=256))
    language_state: LanguageState = field(default_factory=LanguageState)
    turn_task: Optional[asyncio.Task] = None
    asr_task: Optional[asyncio.Task] = None
