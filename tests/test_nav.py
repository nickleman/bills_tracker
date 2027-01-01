import pytest
from httpx import AsyncClient

from app.main import app


@pytest.mark.parametrize("path", ["/", "/bills", "/categories", "/payments", "/reports"])
async def test_nav_shows_the_version_after_the_api_docs_link(
    client: AsyncClient, path: str
) -> None:
    html = (await client.get(path)).text

    _, _, footer = html.partition('<a href="/docs"')
    assert f"v{app.version}" in footer.partition("</aside>")[0]
