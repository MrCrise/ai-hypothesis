import httpx
from api.main import app


async def test_demo_ui_serves_offline_assets_without_affecting_api_routes() -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        follow_redirects=False,
    ) as client:
        root = await client.get("/")
        assert root.status_code == 307
        assert root.headers["location"] == "/demo"

        page = await client.get("/demo")
        assert page.status_code == 200
        assert "text/html" in page.headers["content-type"]
        assert "/demo/assets/styles.css" in page.text
        assert "/demo/assets/app.js" in page.text
        assert 'src="http' not in page.text
        assert 'href="http' not in page.text
        assert "/health/ready" in page.text

        css = await client.get("/demo/assets/styles.css")
        assert css.status_code == 200
        assert ".inspector-content" in css.text

        js = await client.get("/demo/assets/app.js")
        assert js.status_code == 200
        assert "/api/v1/chat" in js.text
        assert "HTTP 404" in js.text

        live = await client.get("/health/live")
        assert live.status_code == 200
