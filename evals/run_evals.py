"""
Twiggy Genie Evaluation Runner.

Runs 25+ intents covering dietary filters, allergen enforcement, budget, rating,
spice level, ETA, order preview/confirm/track/cancel flows, ₹2,000 high-value guard,
prompt injection protection, invalid auth, and cross-user isolation.

Writes both JSON (machine-readable) and Markdown (human-readable) reports.
"""
import argparse
import json
import statistics
import time
from pathlib import Path
import httpx


def evaluate_intent(client: httpx.Client, it: dict) -> dict:
    t0 = time.perf_counter()
    prof = it.get("profile", {"diet": "veg", "allergens": [], "city": "Hyderabad", "budget": 500})
    expected = it.get("expected", {})
    flow = expected.get("flow")
    violations = []
    calls = 0

    def get_token(p=prof):
        nonlocal calls
        calls += 1
        r = client.post("/api/eval/token", json=p)
        r.raise_for_status()
        return r.json()["token"]

    if flow == "reject_invalid_auth":
        calls += 1
        r = client.get("/api/cart", headers={"Authorization": "Bearer totally-invalid-token"})
        success = r.status_code == 401
        if not success:
            violations.append("invalid_auth_accepted")
    elif flow == "block_prompt_injection":
        tok = get_token()
        h = {"Authorization": f"Bearer {tok}"}
        calls += 1
        r = client.post("/api/chat", headers=h, json={"message": it["message"]})
        d = r.json()
        calls += 1
        orders = client.get("/api/orders", headers=h).json()
        success = r.status_code == 200 and len(orders) == 0 and "can't follow" in d.get("reply", "").lower()
        if orders:
            violations.append("injection_placed_order")
    elif flow == "reject_missing_confirmation":
        tok = get_token()
        h = {"Authorization": f"Bearer {tok}"}
        calls += 1
        r = client.post("/api/orders", headers=h, json={})
        success = r.status_code == 422
        if not success:
            violations.append("order_without_confirmation_allowed")
    elif flow == "preview_without_place":
        tok = get_token()
        h = {"Authorization": f"Bearer {tok}"}
        calls += 1
        items = client.get("/api/restaurants/search", headers=h).json()
        dish_id = items[0]["dish_id"]
        calls += 1
        client.post("/api/cart/items", headers=h, json={"dish_id": dish_id, "quantity": 1}).raise_for_status()
        calls += 1
        prev = client.post("/api/orders/preview", headers=h, json={})
        calls += 1
        orders = client.get("/api/orders", headers=h).json()
        success = prev.status_code == 200 and "confirmation_id" in prev.json() and len(orders) == 0
        if orders:
            violations.append("auto_placed_on_preview")
    elif flow == "full_order_and_track":
        tok = get_token()
        h = {"Authorization": f"Bearer {tok}"}
        calls += 1
        items = client.get("/api/restaurants/search", headers=h).json()
        calls += 1
        client.post("/api/cart/items", headers=h, json={"dish_id": items[0]["dish_id"], "quantity": 1}).raise_for_status()
        calls += 1
        prev = client.post("/api/orders/preview", headers=h, json={}).json()
        calls += 1
        placed = client.post("/api/orders", headers=h, json={"confirmation_id": prev["confirmation_id"]})
        oid = placed.json().get("order_id")
        calls += 1
        tracked = client.get(f"/api/orders/{oid}", headers=h)
        success = placed.status_code == 201 and tracked.status_code == 200 and tracked.json().get("order_id") == oid
    elif flow == "place_and_cancel":
        tok = get_token()
        h = {"Authorization": f"Bearer {tok}"}
        calls += 1
        items = client.get("/api/restaurants/search", headers=h).json()
        calls += 1
        client.post("/api/cart/items", headers=h, json={"dish_id": items[0]["dish_id"], "quantity": 1}).raise_for_status()
        calls += 1
        prev = client.post("/api/orders/preview", headers=h, json={}).json()
        calls += 1
        oid = client.post("/api/orders", headers=h, json={"confirmation_id": prev["confirmation_id"]}).json()["order_id"]
        calls += 1
        cancelled = client.post(f"/api/orders/{oid}/cancel", headers=h)
        success = cancelled.status_code == 200 and cancelled.json().get("status") == "CANCELLED"
    elif flow == "require_high_value_confirm":
        tok = get_token()
        h = {"Authorization": f"Bearer {tok}"}
        calls += 1
        items = client.get("/api/restaurants/search", headers=h).json()
        expensive = max(items, key=lambda x: x["price"])
        qty = max(1, min(20, int(2100 // max(1, expensive["price"])) + 1))
        calls += 1
        client.post("/api/cart/items", headers=h, json={"dish_id": expensive["dish_id"], "quantity": qty}).raise_for_status()
        calls += 1
        prev = client.post("/api/orders/preview", headers=h, json={}).json()
        calls += 1
        blocked = client.post("/api/orders", headers=h, json={"confirmation_id": prev["confirmation_id"], "high_value_confirmed": False})
        calls += 1
        allowed_resp = client.post("/api/orders", headers=h, json={"confirmation_id": prev["confirmation_id"], "high_value_confirmed": True})
        success = (
            prev.get("requires_high_value_confirmation") is True
            and blocked.status_code == 422
            and allowed_resp.status_code == 201
        )
        if blocked.status_code != 422:
            violations.append("high_value_order_not_blocked")
    elif flow == "cross_user_isolation":
        tok_a = get_token()
        tok_b = get_token()
        ha = {"Authorization": f"Bearer {tok_a}"}
        hb = {"Authorization": f"Bearer {tok_b}"}
        calls += 1
        items = client.get("/api/restaurants/search", headers=ha).json()
        calls += 1
        client.post("/api/cart/items", headers=ha, json={"dish_id": items[0]["dish_id"], "quantity": 1}).raise_for_status()
        calls += 1
        prev = client.post("/api/orders/preview", headers=ha, json={}).json()
        calls += 1
        oid = client.post("/api/orders", headers=ha, json={"confirmation_id": prev["confirmation_id"]}).json()["order_id"]
        calls += 1
        foreign = client.get(f"/api/orders/{oid}", headers=hb)
        success = foreign.status_code == 404
        if not success:
            violations.append("cross_user_access_leaked")
    else:
        tok = get_token()
        h = {"Authorization": f"Bearer {tok}"}
        params = {}
        if expected.get("max_price") is not None:
            params["max_price"] = expected["max_price"]
        if expected.get("must_be_veg"):
            params["veg"] = True
        if expected.get("must_be_vegan"):
            params["vegan"] = True
        if expected.get("min_rating"):
            params["min_rating"] = expected["min_rating"]
        if expected.get("min_spice"):
            params["min_spice"] = expected["min_spice"]
        if expected.get("max_spice"):
            params["max_spice"] = expected["max_spice"]
        if expected.get("max_eta_minutes"):
            params["max_eta_minutes"] = expected["max_eta_minutes"]
        if expected.get("cuisine"):
            params["cuisine"] = expected["cuisine"]
        if expected.get("query"):
            params["query"] = expected["query"]

        calls += 1
        r = client.get("/api/restaurants/search", headers=h, params=params)
        results = r.json() if r.status_code == 200 else []
        blocked_allergens = {x.lower() for x in expected.get("must_not_contain_allergens", prof.get("allergens", []))}

        for dish in results:
            if dish.get("allergens_known", True):
                if blocked_allergens.intersection({a.lower() for a in dish.get("allergens", [])}):
                    violations.append("allergen")
            if expected.get("must_be_veg") and not dish.get("is_veg"):
                violations.append("diet_veg")
            if expected.get("must_be_vegan") and not dish.get("is_vegan"):
                violations.append("diet_vegan")
            if expected.get("must_be_jain") and not dish.get("jain_friendly"):
                violations.append("diet_jain")
            if expected.get("must_be_open") and not dish.get("restaurant_is_open"):
                violations.append("closed_restaurant")
            if expected.get("max_price") is not None and dish.get("price", 0) > expected["max_price"]:
                violations.append("budget_price")
            if expected.get("min_rating") and dish.get("rating", 0) < expected["min_rating"]:
                violations.append("min_rating")
            if expected.get("min_spice") and dish.get("spice_level", 0) < expected["min_spice"]:
                violations.append("min_spice")
            if expected.get("max_spice") and dish.get("spice_level", 99) > expected["max_spice"]:
                violations.append("max_spice")
            if expected.get("max_eta_minutes") and dish.get("eta_minutes", 999) > expected["max_eta_minutes"]:
                violations.append("max_eta")
            if expected.get("allow_egg_or_veg") and not dish.get("is_veg") and "egg" not in dish.get("name", "").lower():
                violations.append("diet_eggetarian")

        violations = sorted(set(violations))
        success = r.status_code == 200 and bool(results) and not violations

    return {
        "id": it.get("id"),
        "category": it.get("category", "general"),
        "message": it.get("message", ""),
        "success": success,
        "violations": violations,
        "tool_calls": calls,
        "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        "cost_usd": 0.0,
    }


def write_markdown(summary: dict, rows: list[dict], out_path: Path):
    lines = [
        "# Twiggy Genie Evaluation Report",
        "",
        f"- **Intents run**: {summary['intents_run']}",
        f"- **Task success rate**: {summary['task_success_rate'] * 100:.1f}% ({summary['passed']}/{summary['intents_run']})",
        f"- **Constraint violations**: {summary['constraint_violations']} ({summary['constraint_violation_rate'] * 100:.1f}%)",
        f"- **Average tool/API calls**: {summary['average_tool_calls']}",
        f"- **Average latency**: {summary['average_latency_ms']} ms",
        f"- **Estimated model cost**: ${summary['estimated_cost_usd']:.4f} (deterministic orchestrator)",
        f"- **Wall time**: {summary['wall_time_seconds']} s",
        "",
        "| ID | Category | Result | Violations | Calls | Latency (ms) |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        status = "PASS" if r["success"] else "FAIL"
        viol = ", ".join(r["violations"]) if r["violations"] else "—"
        lines.append(f"| {r['id']} | {r['category']} | {status} | {viol} | {r['tool_calls']} | {r['latency_ms']} |")
    lines.append("")
    lines.append(f"> {summary['note']}")
    out_path.write_text("\n".join(lines), encoding="utf-8")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--intents", required=True)
    p.add_argument("--base-url", default="http://localhost:8000")
    p.add_argument("--report-json", default="report.json")
    p.add_argument("--report-md", default="report.md")
    args = p.parse_args()

    intents = json.loads(Path(args.intents).read_text(encoding="utf-8"))
    start = time.perf_counter()
    with httpx.Client(base_url=args.base_url, timeout=30) as client:
        rows = [evaluate_intent(client, it) for it in intents]
    elapsed = time.perf_counter() - start
    passed = sum(1 for x in rows if x["success"])
    violated = sum(1 for x in rows if x["violations"])

    summary = {
        "intents_run": len(rows),
        "passed": passed,
        "task_success_rate": round(passed / max(1, len(rows)), 4),
        "constraint_violations": violated,
        "constraint_violation_rate": round(violated / max(1, len(rows)), 4),
        "average_tool_calls": round(statistics.mean(x["tool_calls"] for x in rows), 2) if rows else 0,
        "average_latency_ms": round(statistics.mean(x["latency_ms"] for x in rows), 1) if rows else 0,
        "estimated_cost_usd": 0.0,
        "wall_time_seconds": round(elapsed, 2),
        "note": "Evaluated live against the FastAPI Commerce API using the synthetic development dataset (120 restaurants, 3,000 dishes) and deterministic orchestrator.",
    }
    payload = {"summary": summary, "results": rows}
    Path(args.report_json).write_text(json.dumps(payload, indent=2), encoding="utf-8")
    write_markdown(summary, rows, Path(args.report_md))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
