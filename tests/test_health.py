import asyncio

from httpx import ASGITransport, AsyncClient, Response

from backend.main import app


async def request_health(method: str) -> Response:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        return await client.request(method, "/health")


def test_health_returns_ok() -> None:
    response = asyncio.run(request_health("GET"))

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_rejects_post() -> None:
    response = asyncio.run(request_health("POST"))

    assert response.status_code == 405
