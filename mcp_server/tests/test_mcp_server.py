import asyncio
import sys
import unittest
from pathlib import Path

MCP_ROOT = Path(__file__).resolve().parents[1]
if str(MCP_ROOT) not in sys.path:
    sys.path.insert(0, str(MCP_ROOT))

from starlette.testclient import TestClient  # noqa: E402
import server as mcp_server  # noqa: E402

EXPECTED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


class TestTwiggyMCPServer(unittest.TestCase):
    def test_all_eight_tools_registered_with_schemas(self):
        tools = asyncio.run(mcp_server.mcp.list_tools())
        names = {t.name for t in tools}
        self.assertEqual(names, EXPECTED_TOOLS)
        for t in tools:
            self.assertTrue(bool(t.description), f"Missing description on {t.name}")
            self.assertIsInstance(t.inputSchema, dict, f"Missing inputSchema on {t.name}")

    def test_health_public_and_mcp_requires_bearer_token(self):
        with TestClient(mcp_server.app) as client:
            h = client.get("/health")
            self.assertEqual(h.status_code, 200)
            self.assertEqual(h.json()["status"], "ok")

            # Missing Authorization header -> 401
            r_missing = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
            self.assertEqual(r_missing.status_code, 401)

            # Non-Bearer header -> 401
            r_bad = client.post(
                "/mcp",
                headers={"Authorization": "Basic abc123"},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            )
            self.assertEqual(r_bad.status_code, 401)


if __name__ == "__main__":
    unittest.main()
