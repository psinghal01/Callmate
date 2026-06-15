import asyncio
import uuid
from typing import Any, Callable, Coroutine, Generic, Sequence, TypeVar
import asyncpg
import httpx
from fastapi import HTTPException
from config import settings

T = TypeVar("T")


class LoopBound(Generic[T]):
    """Lazily create an asyncio primitive bound to the current running event loop."""

    def __init__(self, factory: Callable[[], T]) -> None:
        self._factory = factory
        self._value: T | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def get(self) -> T:
        loop = asyncio.get_running_loop()
        if self._value is None or self._loop is not loop:
            self._value = self._factory()
            self._loop = loop
        return self._value

    def reset(self) -> None:
        self._value = None
        self._loop = None


_pool: asyncpg.Pool | None = None
_pool_loop: asyncio.AbstractEventLoop | None = None
_pool_lock: LoopBound[asyncio.Lock] = LoopBound(asyncio.Lock)
_http_client: httpx.AsyncClient | None = None
_http_client_loop: asyncio.AbstractEventLoop | None = None
_bg_tasks: set[asyncio.Task[Any]] = set()


def spawn_task(coro: Coroutine[Any, Any, Any]) -> asyncio.Task[Any]:
    """Schedule a background task while retaining a strong reference until done."""
    task = asyncio.create_task(coro)
    _bg_tasks.add(task)
    task.add_done_callback(_bg_tasks.discard)
    return task


async def safe_close(obj: Any) -> None:
    """Best-effort close for sync or async SDK/HTTP clients."""
    if obj is None:
        return
    close_fn = getattr(obj, "close", None)
    if callable(close_fn):
        try:
            res = close_fn()
            if asyncio.iscoroutine(res):
                await res
        except Exception:
            pass


def normalize_host(raw: str) -> str:
    """Strip scheme and trailing slashes from a configured SERVER_HOST."""
    host = raw.strip().rstrip("/")
    for prefix in ("https://", "http://"):
        if host.startswith(prefix):
            host = host[len(prefix) :]
    return host.rstrip("/")


def get_http_client() -> httpx.AsyncClient:
    """Return a shared async HTTP client bound to the current event loop."""
    global _http_client, _http_client_loop
    loop = asyncio.get_running_loop()
    if _http_client is None or _http_client.is_closed or _http_client_loop is not loop:
        _http_client = httpx.AsyncClient(timeout=20.0)
        _http_client_loop = loop
    return _http_client


async def close_http_client() -> None:
    global _http_client, _http_client_loop
    if _http_client is not None and not _http_client.is_closed:
        await _http_client.aclose()
    _http_client = None
    _http_client_loop = None


async def get_pool() -> asyncpg.Pool:
    global _pool, _pool_loop
    loop = asyncio.get_running_loop()
    if _pool is not None and _pool_loop is loop:
        return _pool
    async with _pool_lock.get():
        if _pool is not None and _pool_loop is not loop:
            try:
                await _pool.close()
            except Exception:
                pass
            _pool = None
        if _pool is None:
            if not settings.DATABASE_URL:
                raise RuntimeError("DATABASE_URL is not configured")
            _pool = await asyncpg.create_pool(settings.DATABASE_URL, min_size=1, max_size=10)
            _pool_loop = loop
    return _pool


async def close_pool() -> None:
    global _pool, _pool_loop
    if _pool is not None:
        await _pool.close()
        _pool = None
    _pool_loop = None
    _pool_lock.reset()


def is_zero_rows(status: str) -> bool:
    """Check whether an asyncpg command tag affected zero rows (e.g. 'UPDATE 0')."""
    return status in ("UPDATE 0", "DELETE 0")


def parse_uuid(value: str, label: str = "id") -> uuid.UUID:
    try:
        return uuid.UUID(value.strip())
    except (ValueError, AttributeError) as exc:
        raise HTTPException(400, f"Invalid {label}") from exc


def to_pgvector(vec: Sequence[float]) -> str:
    return "[" + ",".join(f"{x:.8f}" for x in vec) + "]"


async def fetch_all(query: str, *args: Any) -> list[dict[str, Any]]:
    pool = await get_pool()
    rows = await pool.fetch(query, *args)
    return [dict(r) for r in rows]


async def fetch_one(query: str, *args: Any) -> dict[str, Any] | None:
    pool = await get_pool()
    row = await pool.fetchrow(query, *args)
    return dict(row) if row is not None else None


async def fetch_val(query: str, *args: Any) -> Any:
    pool = await get_pool()
    return await pool.fetchval(query, *args)


async def execute(query: str, *args: Any) -> str:
    pool = await get_pool()
    return await pool.execute(query, *args)


async def execute_many(query: str, args_list: list[tuple[Any, ...]]) -> None:
    if not args_list:
        return
    pool = await get_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.executemany(query, args_list)
