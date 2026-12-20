import asyncio

import httpx
import pytest

from tests.support import new_test_database, test_application


@pytest.fixture
def sessions():
    engine, factory = new_test_database()
    try:
        yield factory
    finally:
        engine.dispose()


@pytest.fixture
def test_app(sessions):
    return test_application(sessions)


@pytest.fixture
def call(test_app):
    def request(method, route, **kwargs):
        async def send():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=test_app), base_url="http://testserver",
            ) as client:
                return await client.request(method, f"/api{route}", **kwargs)

        return asyncio.run(send())

    return request
