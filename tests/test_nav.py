import re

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


async def test_small_screens_get_a_menu_button_for_the_sidebar(client: AsyncClient) -> None:
    html = (await client.get("/")).text

    assert 'name="viewport" content="width=device-width' in html
    button = html.partition('id="menu-button"')[2].partition(">")[0]
    assert 'aria-controls="sidebar"' in button
    assert 'aria-expanded="false"' in button
    assert '<aside id="sidebar"' in html


@pytest.mark.parametrize("path", ["/", "/reports"])
async def test_css_and_js_addresses_change_with_each_version(
    client: AsyncClient, path: str
) -> None:
    html = (await client.get(path)).text

    files = re.findall(r'(?:href|src)="([^"]*/static/[^"]+\.(?:css|js)[^"]*)"', html)
    assert files
    assert [f for f in files if not f.endswith(f"?v={app.version}")] == []
