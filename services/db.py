import asyncio
from supabase import create_client, Client
from config import settings

_client: Client | None = None


def get_db() -> Client:
    global _client
    if _client is None:
        _client = create_client(settings.SUPABASE_URL, settings.SUPABASE_SERVICE_KEY)
    return _client


async def run(fn):
    """Run a synchronous Supabase call on the thread pool — safe inside async."""
    return await asyncio.to_thread(fn)
