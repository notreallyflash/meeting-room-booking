from collections.abc import AsyncIterator

from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.db import get_session
from app.main import app


async def test_health_reports_api_and_database(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok", "calendar_sync": "off"}


async def test_health_reports_unavailable_database() -> None:
    # Port 1 has no PostgreSQL behind it.
    dead_engine = create_async_engine("postgresql+asyncpg://nobody:x@127.0.0.1:1/none")

    async def dead_session() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(dead_engine) as session:
            yield session

    app.dependency_overrides[get_session] = dead_session
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
            response = await http.get("/api/v1/health")
    finally:
        app.dependency_overrides.pop(get_session, None)
        await dead_engine.dispose()

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "unavailable", "calendar_sync": "off"}
