# -*- coding: utf-8 -*-
"""接口导入链路冒烟测试：accounts → create → sync → overview → records。"""
import json
import sys
import urllib.request

BASE = "http://localhost:8000"


def call(method: str, path: str, payload: dict | None = None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        BASE + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> None:
    accounts = call("GET", "/api/ads/import/accounts")
    print("accounts:", [(a["customer_id"], a["name"]) for a in accounts])

    conn = call(
        "POST",
        "/api/ads/import/connections",
        {
            "platform": "amazon_ads",
            "label": "NorthStar US 主账号",
            "account_id": "amzn-profile-1001",
            "region": "NA",
            "customer_id": accounts[0]["customer_id"],
            "credentials": {
                "client_id": "amzn1.application-oa2-client.test1234",
                "client_secret": "amzn1.oa2-cs.v1.secret5678",
                "refresh_token": "Atzr|refresh9999",
                "profile_id": "1001",
            },
        },
    )
    print("created:", conn["id"], conn["status"], conn["credentials_masked"])

    sync = call("POST", f"/api/ads/import/connections/{conn['id']}/sync", {"mode": "demo", "days": 30})
    print("sync:", sync)

    overview = call("GET", f"/api/ads/import/overview?connection_id={conn['id']}")
    print("overview records:", overview["records"], "days:", len(overview["by_day"]))
    print("families:", [(f["family"], f["count"]) for f in overview["by_family"]])
    print("verdicts:", overview["by_verdict"])

    rec = call("GET", f"/api/ads/import/records?connection_id={conn['id']}&page=1&page_size=3")
    print("records total:", rec["total"], "sample:", [(i["stat_date"], i["op_family"], i["verdict"]) for i in rec["items"]])


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        print("FAILED:", type(exc).__name__, exc, file=sys.stderr)
        raise
