"""Tests for jsoncrm.server FastAPI app."""

import json
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from jsoncrm.server import create_app


@pytest.fixture
def tmp_crm(tmp_path):
    """Create a temporary CRM directory with pipeline files."""
    leads = tmp_path / "leads.json"
    leads.write_text(json.dumps([
        {"name": "Alice", "company": "Acme", "score": "⭐⭐⭐⭐", "linkedin_url": "https://linkedin.com/in/alice"},
        {"name": "Bob", "company": "Bio", "score": None, "linkedin_url": "https://linkedin.com/in/bob"},
    ]))
    prospects = tmp_path / "prospects.json"
    prospects.write_text(json.dumps([
        {"name": "Charlie", "company": "Chem", "linkedin_url": "https://linkedin.com/in/charlie"},
    ]))
    customers = tmp_path / "customers.json"
    customers.write_text("[]\n")
    competitors = tmp_path / "competitors.json"
    competitors.write_text(json.dumps({
        "companies": [{"name": "Schrödinger", "url": "https://schrodinger.com"}],
        "people": [],
    }))

    config = {
        "name": "test-crm",
        "pipeline": {
            "stages": [
                {"name": "leads", "file": "leads.json"},
                {"name": "prospects", "file": "prospects.json"},
                {"name": "customers", "file": "customers.json"},
            ],
            "transitions": {"leads": ["prospects"], "prospects": ["customers"]},
        },
        "identity": {"primary": "linkedin_url", "fallback": ["id"]},
        "scores": {"order": ["⭐", "⭐⭐", "⭐⭐⭐", "⭐⭐⭐⭐", "⭐⭐⭐⭐⭐"], "disqualified": "❌"},
        "blocklist": {"file": "competitors.json", "match_fields": ["company", "name"]},
    }
    config_path = tmp_path / ".crm.json"
    config_path.write_text(json.dumps(config))

    yield tmp_path


@pytest_asyncio.fixture
async def client(tmp_crm):
    app = create_app(config_path=str(tmp_crm / ".crm.json"))
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


class TestConfig:
    @pytest.mark.asyncio
    async def test_get_config(self, client):
        r = await client.get("/api/config")
        assert r.status_code == 200
        data = r.json()
        assert data["stages"][0]["name"] == "leads"
        assert data["github_configured"] is False


class TestData:
    @pytest.mark.asyncio
    async def test_get_data(self, client):
        r = await client.get("/api/data/leads")
        assert r.status_code == 200
        data = r.json()
        assert len(data["rows"]) == 2
        assert data["rows"][0]["name"] == "Alice"

    @pytest.mark.asyncio
    async def test_get_data_unknown_stage(self, client):
        r = await client.get("/api/data/unknown")
        assert r.status_code == 404

    @pytest.mark.asyncio
    async def test_add_record(self, client, tmp_crm):
        r = await client.post("/api/data/leads", json={
            "record": {"name": "Eve", "company": "Evil", "linkedin_url": "https://linkedin.com/in/eve"},
        })
        assert r.status_code == 200
        data = r.json()
        assert data["ok"] is True
        # Verify on disk
        rows = json.loads((tmp_crm / "leads.json").read_text())
        assert any(r["name"] == "Eve" for r in rows)

    @pytest.mark.asyncio
    async def test_add_duplicate_rejected(self, client):
        r = await client.post("/api/data/leads", json={
            "record": {"name": "Alice2", "linkedin_url": "https://linkedin.com/in/alice"},
        })
        assert r.status_code == 409

    @pytest.mark.asyncio
    async def test_update_record(self, client, tmp_crm):
        r = await client.patch("/api/data/leads", json={
            "updates": {"linkedin_url": "https://linkedin.com/in/alice", "company": "Acme Corp"},
        })
        assert r.status_code == 200
        rows = json.loads((tmp_crm / "leads.json").read_text())
        alice = next(r for r in rows if r["name"] == "Alice")
        assert alice["company"] == "Acme Corp"

    @pytest.mark.asyncio
    async def test_update_missing_record(self, client):
        r = await client.patch("/api/data/leads", json={
            "updates": {"linkedin_url": "https://linkedin.com/in/nobody", "company": "X"},
        })
        assert r.status_code == 404

    @pytest.mark.asyncio
    async def test_delete_record(self, client, tmp_crm):
        r = await client.request("DELETE", "/api/data/leads", json={
            "identity": {"linkedin_url": "https://linkedin.com/in/bob"},
        })
        assert r.status_code == 200
        rows = json.loads((tmp_crm / "leads.json").read_text())
        assert not any(r["name"] == "Bob" for r in rows)

    @pytest.mark.asyncio
    async def test_delete_missing_record(self, client):
        r = await client.request("DELETE", "/api/data/leads", json={
            "identity": {"linkedin_url": "https://linkedin.com/in/nobody"},
        })
        assert r.status_code == 404


class TestCompetitors:
    @pytest.mark.asyncio
    async def test_get_competitors(self, client):
        r = await client.get("/api/competitors")
        assert r.status_code == 200
        data = r.json()
        assert len(data["companies"]) == 1
        assert data["companies"][0]["name"] == "Schrödinger"


class TestPromoteDemote:
    @pytest.mark.asyncio
    async def test_promote(self, client, tmp_crm):
        r = await client.post("/api/promote", json={
            "linkedin_url": "https://linkedin.com/in/alice",
        })
        assert r.status_code == 200
        data = r.json()
        assert data["action"] == "promoted"
        leads = json.loads((tmp_crm / "leads.json").read_text())
        prospects = json.loads((tmp_crm / "prospects.json").read_text())
        assert not any(r["name"] == "Alice" for r in leads)
        assert any(r["name"] == "Alice" for r in prospects)

    @pytest.mark.asyncio
    async def test_demote(self, client, tmp_crm):
        r = await client.post("/api/demote", json={
            "linkedin_url": "https://linkedin.com/in/charlie",
        })
        assert r.status_code == 200
        data = r.json()
        assert data["action"] == "demoted"
        prospects = json.loads((tmp_crm / "prospects.json").read_text())
        leads = json.loads((tmp_crm / "leads.json").read_text())
        assert not any(r["name"] == "Charlie" for r in prospects)
        assert any(r["name"] == "Charlie" for r in leads)

    @pytest.mark.asyncio
    async def test_promote_missing(self, client):
        r = await client.post("/api/promote", json={
            "linkedin_url": "https://linkedin.com/in/nobody",
        })
        assert r.status_code == 404


class TestPagination:
    @pytest.mark.asyncio
    async def test_pagination_limit_offset(self, client):
        r = await client.get("/api/data/leads?limit=1&offset=0")
        assert r.status_code == 200
        data = r.json()
        assert len(data["rows"]) == 1
        assert data["total"] == 2
        assert data["offset"] == 0

    @pytest.mark.asyncio
    async def test_pagination_second_page(self, client):
        r = await client.get("/api/data/leads?limit=1&offset=1")
        data = r.json()
        assert len(data["rows"]) == 1
        assert data["rows"][0]["name"] == "Bob"

    @pytest.mark.asyncio
    async def test_search_filters(self, client):
        r = await client.get("/api/data/leads?q=Alice")
        data = r.json()
        assert data["total_filtered"] == 1
        assert data["rows"][0]["name"] == "Alice"

    @pytest.mark.asyncio
    async def test_sort_asc(self, client):
        r = await client.get("/api/data/leads?sort_key=name&sort_dir=asc")
        data = r.json()
        assert data["rows"][0]["name"] == "Alice"
        assert data["rows"][1]["name"] == "Bob"

    @pytest.mark.asyncio
    async def test_sort_desc(self, client):
        r = await client.get("/api/data/leads?sort_key=name&sort_dir=desc")
        data = r.json()
        assert data["rows"][0]["name"] == "Bob"
        assert data["rows"][1]["name"] == "Alice"


class TestUI:
    @pytest.mark.asyncio
    async def test_root_serves_html(self, client):
        r = await client.get("/")
        assert r.status_code == 200
        assert "text/html" in r.headers.get("content-type", "")
        assert "jsoncrm" in r.text


class TestCrossSiteRequests:
    """The UI is same-origin, so the server grants no CORS permission: a page on
    another site must not be able to read or write the CRM through the browser."""

    @pytest.mark.asyncio
    async def test_preflight_is_refused(self, client):
        r = await client.options(
            "/api/data/leads",
            headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "DELETE"},
        )
        assert r.status_code == 405
        assert "access-control-allow-origin" not in r.headers

    @pytest.mark.asyncio
    async def test_responses_are_not_readable_cross_origin(self, client):
        r = await client.get("/api/data/leads", headers={"Origin": "https://evil.example"})
        assert r.status_code == 200
        assert "access-control-allow-origin" not in r.headers

    @pytest.mark.asyncio
    async def test_post_without_json_content_type_cannot_write(self, client, tmp_crm):
        """A "simple" cross-site POST skips the preflight, so it must not be taken as JSON."""
        before = (tmp_crm / "leads.json").read_text()
        r = await client.post(
            "/api/data/leads",
            content=json.dumps({"record": {"name": "Mallory", "linkedin_url": "https://linkedin.com/in/mallory"}}),
            headers={"Origin": "https://evil.example"},
        )
        assert r.status_code == 422
        assert (tmp_crm / "leads.json").read_text() == before
