from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from httpx import ASGITransport, AsyncClient

from motionile.core.errors import AppError, handle_app_error, handle_request_validation_error
from motionile.modules.skills.router import ArchiveUploadDep


def build_app() -> FastAPI:
    app = FastAPI()
    app.add_exception_handler(AppError, handle_app_error)
    app.add_exception_handler(RequestValidationError, handle_request_validation_error)

    @app.post("/import")
    async def import_archive(archive: ArchiveUploadDep) -> dict[str, int]:
        return {"size": len(archive)}

    return app


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=build_app()), base_url="http://test") as http:
        yield http


async def test_a_single_archive_part_is_read(client: AsyncClient) -> None:
    response = await client.post("/import", files={"file": ("skill.zip", b"PK", "application/zip")})

    assert (response.status_code, response.json()) == (200, {"size": 2})


@pytest.mark.parametrize(
    "extra",
    [
        {"owner": ("owner.txt", b"someone-else", "text/plain")},
        {"owner": (None, b"someone-else")},
    ],
    ids=["file part", "field part"],
)
async def test_an_extra_part_next_to_the_archive_is_a_validation_failure(
    client: AsyncClient, extra: dict[str, tuple[str | None, bytes] | tuple[str | None, bytes, str]]
) -> None:
    response = await client.post("/import", files={"file": ("skill.zip", b"PK", "application/zip"), **extra})

    assert (response.status_code, response.json()["code"]) == (422, "validation_failed")
