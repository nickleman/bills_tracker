import tomllib
from pathlib import Path

from httpx import AsyncClient


async def test_openapi_schema_describes_ids(client: AsyncClient) -> None:
    resp = await client.get("/openapi.json")

    assert resp.status_code == 200
    schema = resp.json()
    bill_id = schema["components"]["schemas"]["PaymentCreate"]["properties"]["bill_id"]
    assert bill_id["type"] == "string"
    assert bill_id["pattern"] == "^[0-9a-fA-F]{24}$"
    assert bill_id["description"] == "ID of the bill being paid"
    assert {"/api/v1/bills", "/api/v1/payments", "/api/v1/categories"} <= schema["paths"].keys()


async def test_docs_page_loads(client: AsyncClient) -> None:
    resp = await client.get("/docs")

    assert resp.status_code == 200
    assert "/openapi.json" in resp.text


async def test_openapi_schema_lists_only_the_api(client: AsyncClient) -> None:
    paths = (await client.get("/openapi.json")).json()["paths"]

    assert paths
    assert [path for path in paths if not path.startswith("/api/v1/")] == []


async def test_api_version_matches_the_project(client: AsyncClient) -> None:
    project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())["project"]

    info = (await client.get("/openapi.json")).json()["info"]

    assert info["version"] == project["version"]
