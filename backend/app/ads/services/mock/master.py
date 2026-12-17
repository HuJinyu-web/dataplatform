# -*- coding: utf-8 -*-
"""Mock 主数据：3 账户 / 12 Campaign / 48 AdGroup / 96 Ad / 288 Keyword / 50 SKU。

所有随机都走同一个 `random.Random(seed)`，遍历只走 list，保证同 seed 输出逐字节一致。
"""
from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any

ACCOUNTS: list[dict[str, str]] = [
    {"customer_id": "1000000001", "name": "NorthStar US", "country": "US", "timezone": "UTC"},
    {"customer_id": "1000000002", "name": "NorthStar UK", "country": "GB", "timezone": "UTC"},
    {"customer_id": "1000000003", "name": "NorthStar DE", "country": "DE", "timezone": "UTC"},
]

CAMPAIGN_THEMES = [
    "Search-Brand",
    "Search-Generic",
    "Shopping-Core",
    "Shopping-Expansion",
    "Search-Competitor",
    "PMax-Core",
    "Search-LongTail",
    "Display-Retarget",
    "Video-Awareness",
    "Shopping-Clearance",
    "Search-NewArrivals",
    "DemandGen-Core",
]

# 12 个 campaign 的创建偏移（相对 start）：8 个在观察期前，4 个在期内
CAMPAIGN_OFFSETS = [-155, -125, -95, -65, -35, 15, 45, 75, 105, 135, -5, -110]

KEYWORD_SEEDS = [
    "wireless earbuds", "running shoes", "coffee maker", "yoga mat", "backpack",
    "smart watch", "bluetooth speaker", "water bottle", "desk lamp", "phone case",
    "usb c cable", "laptop stand", "air fryer", "electric toothbrush", "face serum",
    "hair dryer", "kitchen knife", "travel mug", "fitness tracker", "gaming mouse",
    "mechanical keyboard", "noise cancelling headphones", "portable charger", "led strip",
]

HEADLINES = [
    "Shop {word} Today", "Best {word} Deals", "{word} Sale", "Top Rated {word}",
    "Free Shipping on {word}", "New {word} Arrivals", "{word} Under $50",
]
DESCRIPTIONS = [
    "Limited time offer. Free returns.",
    "Trusted by 10k+ customers. Shop now.",
    "Fast delivery. 30-day money back.",
    "Official store. Secure checkout.",
]
CATEGORIES = ["Electronics", "Home", "Apparel", "Beauty", "Sports"]
PRODUCT_NOUNS = {
    "Electronics": ["Earbuds", "Watch", "Speaker", "Charger", "Camera"],
    "Home": ["Coffee Maker", "Lamp", "Air Fryer", "Blender", "Knife Set"],
    "Apparel": ["Jacket", "Running Shoes", "T-Shirt", "Hat", "Socks"],
    "Beauty": ["Face Serum", "Hair Dryer", "Lip Balm", "Shampoo", "Cream"],
    "Sports": ["Yoga Mat", "Water Bottle", "Backpack", "Dumbbell", "Tennis Ball"],
}

# 账户级经济参数（mock 常量，真实接入后可从账户/商品维度推）
ACCOUNT_MARGIN = 0.30
ACCOUNT_AOV = 60.0
ACCOUNT_BREAKEVEN_ROAS = round(1.0 / ACCOUNT_MARGIN, 4)  # 3.3333

MOCK_OUTPUTS = [
    "accounts.jsonl", "campaigns.jsonl", "ad_groups.jsonl", "ads.jsonl", "keywords.jsonl",
    "products.jsonl", "product_daily.jsonl", "target_settings.jsonl",
    "entity_state_daily.jsonl", "performance_daily.jsonl", "change_events.jsonl",
    "context_facts.jsonl",
]


def _money_micros(dollars: float) -> int:
    return int(round(dollars * 1_000_000))


def build_master(seed: int, start: date, days: int) -> dict[str, Any]:
    rng = random.Random(seed)
    entities: list[dict[str, Any]] = []
    now = lambda offset: start + timedelta(days=offset)

    # ---------- campaigns ----------
    for ai, acct in enumerate(ACCOUNTS):
        cid = acct["customer_id"]
        for ci, theme in enumerate(CAMPAIGN_THEMES):
            campaign_id = f"{cid}-c{ci + 1:02d}"
            created = now(CAMPAIGN_OFFSETS[ci])
            budget_dollars = rng.choice([30, 50, 80, 100, 120, 150, 200])
            target_roas = round(rng.uniform(2.8, 5.5), 2)
            target_cpa = round(rng.uniform(12, 45), 2)
            bid_strategy = rng.choice(["TARGET_ROAS", "TARGET_ROAS", "TARGET_CPA", "MAXIMIZE_CONVERSIONS"])
            roas_mult = rng.uniform(0.55, 1.95)
            decline_day = None
            if rng.random() < 0.14:
                decline_day = created + timedelta(days=rng.randint(40, 140))
            campaign = {
                "customer_id": cid,
                "entity_level": "campaign",
                "entity_id": campaign_id,
                "parent_id": cid,
                "entity_name": f"{acct['country']}_{theme}_{ci + 1:02d}",
                "created_date": created,
                "status": "ACTIVE",
                "attrs": {
                    "budget_micros": _money_micros(budget_dollars),
                    "bid_strategy": bid_strategy,
                    "target_roas": target_roas,
                    "target_cpa_micros": _money_micros(target_cpa),
                    "geo_targets": [acct["country"]],
                    "languages": ["en" if acct["country"] != "DE" else "de"],
                },
                "meta": {
                    "base_cost": float(budget_dollars),
                    "roas_mult": roas_mult,
                    "base_ctr": rng.uniform(0.030, 0.060),
                    "base_cpc": rng.uniform(0.6, 1.8),
                    "quality": 1.0,
                    "decline_day": decline_day,
                    "initial_budget_micros": _money_micros(budget_dollars),
                    "initial_target_roas": target_roas,
                    "initial_target_cpa_micros": _money_micros(target_cpa),
                    "aov": ACCOUNT_AOV,
                    "margin": ACCOUNT_MARGIN,
                    "breakeven_roas": ACCOUNT_BREAKEVEN_ROAS,
                },
            }
            entities.append(campaign)

            # ---------- ad groups ----------
            for gi in range(4):
                ag_id = f"{campaign_id}-g{gi + 1}"
                ag_created = created + timedelta(days=rng.randint(0, 12))
                ag_roas_mult = max(0.35, min(2.2, roas_mult * rng.uniform(0.8, 1.2)))
                ag_base_cost = budget_dollars / 4.0
                ag_bid = rng.choice([400_000, 600_000, 800_000, 1_000_000, 1_500_000])
                ag = {
                    "customer_id": cid,
                    "entity_level": "ad_group",
                    "entity_id": ag_id,
                    "parent_id": campaign_id,
                    "entity_name": f"{campaign['entity_name']}_AG{gi + 1}",
                    "created_date": ag_created,
                    "status": "ACTIVE",
                    "attrs": {
                        "cpc_bid_micros": ag_bid,
                        "audience": ["in-market:shoppers" if gi % 2 else "affinity:tech"],
                    },
                    "meta": {
                        "base_cost": ag_base_cost,
                        "roas_mult": ag_roas_mult,
                        "base_ctr": max(0.010, min(0.090, campaign["meta"]["base_ctr"] * rng.uniform(0.8, 1.25))),
                        "base_cpc": max(0.2, min(3.5, campaign["meta"]["base_cpc"] * rng.uniform(0.85, 1.2))),
                        "quality": 1.0,
                        "decline_day": None if campaign["meta"]["decline_day"] is None else ag_created + timedelta(days=rng.randint(40, 120)),
                        "initial_bid_micros": ag_bid,
                        "initial_budget_micros": campaign["meta"]["initial_budget_micros"],
                        "initial_target_roas": campaign["meta"]["initial_target_roas"],
                        "initial_target_cpa_micros": campaign["meta"]["initial_target_cpa_micros"],
                        "aov": ACCOUNT_AOV,
                        "margin": ACCOUNT_MARGIN,
                        "breakeven_roas": ACCOUNT_BREAKEVEN_ROAS,
                    },
                }
                entities.append(ag)

                # ---------- ads ----------
                for di in range(2):
                    ad_id = f"{ag_id}-a{di + 1}"
                    ad_created = ag_created + timedelta(days=rng.randint(0, 8))
                    word = rng.choice(KEYWORD_SEEDS)
                    ad = {
                        "customer_id": cid,
                        "entity_level": "ad",
                        "entity_id": ad_id,
                        "parent_id": ag_id,
                        "entity_name": f"{ag['entity_name']}_Ad{di + 1}",
                        "created_date": ad_created,
                        "status": "ACTIVE",
                        "attrs": {
                            "headline": rng.choice(HEADLINES).format(word=word.title()),
                            "description": rng.choice(DESCRIPTIONS),
                            "final_url": f"https://example.com/{cid}/{ad_id}",
                        },
                        "meta": {
                            "base_cost": ag_base_cost / 2.0,
                            "roas_mult": max(0.35, min(2.2, ag_roas_mult * rng.uniform(0.85, 1.15))),
                            "base_ctr": max(0.008, min(0.10, ag["meta"]["base_ctr"] * rng.uniform(0.85, 1.25))),
                            "base_cpc": ag["meta"]["base_cpc"],
                            "quality": 1.0,
                            "decline_day": None if ag["meta"]["decline_day"] is None else ag_created + timedelta(days=rng.randint(45, 110)),
                            "initial_bid_micros": ag_bid,
                            "initial_budget_micros": ag["meta"]["initial_budget_micros"],
                            "initial_target_roas": ag["meta"]["initial_target_roas"],
                            "initial_target_cpa_micros": ag["meta"]["initial_target_cpa_micros"],
                            "aov": ACCOUNT_AOV,
                            "margin": ACCOUNT_MARGIN,
                            "breakeven_roas": ACCOUNT_BREAKEVEN_ROAS,
                        },
                    }
                    entities.append(ad)

                # ---------- keywords ----------
                for ki in range(6):
                    kw_id = f"{ag_id}-k{ki + 1}"
                    kw_created = ag_created + timedelta(days=rng.randint(0, 25))
                    kw_bid = int(ag_bid * rng.uniform(0.7, 1.3))
                    kw_text = f"{rng.choice(KEYWORD_SEEDS)} {rng.choice(['cheap', 'best', 'buy', 'near me', 'online', '2026'])}"
                    kw = {
                        "customer_id": cid,
                        "entity_level": "keyword",
                        "entity_id": kw_id,
                        "parent_id": ag_id,
                        "entity_name": kw_text,
                        "created_date": kw_created,
                        "status": "ACTIVE",
                        "attrs": {
                            "text": kw_text,
                            "match_type": rng.choice(["EXACT", "PHRASE", "PHRASE", "BROAD"]),
                            "cpc_bid_micros": kw_bid,
                        },
                        "meta": {
                            "base_cost": ag_base_cost / 6.0,
                            "roas_mult": max(0.35, min(2.2, ag_roas_mult * rng.uniform(0.75, 1.25))),
                            "base_ctr": max(0.008, min(0.10, ag["meta"]["base_ctr"] * rng.uniform(0.8, 1.3))),
                            "base_cpc": ag["meta"]["base_cpc"] * rng.uniform(0.85, 1.2),
                            "quality": 1.0,
                            "decline_day": None if ag["meta"]["decline_day"] is None else ag_created + timedelta(days=rng.randint(45, 110)),
                            "initial_bid_micros": kw_bid,
                            "initial_budget_micros": ag["meta"]["initial_budget_micros"],
                            "initial_target_roas": ag["meta"]["initial_target_roas"],
                            "initial_target_cpa_micros": ag["meta"]["initial_target_cpa_micros"],
                            "aov": ACCOUNT_AOV,
                            "margin": ACCOUNT_MARGIN,
                            "breakeven_roas": ACCOUNT_BREAKEVEN_ROAS,
                        },
                    }
                    entities.append(kw)

    products = _build_products(rng, start, days)
    target_settings = _build_target_settings(entities, products, start)

    return {
        "accounts": ACCOUNTS,
        "entities": entities,
        "products": products,
        "target_settings": target_settings,
        "constants": {"margin": ACCOUNT_MARGIN, "aov": ACCOUNT_AOV, "breakeven_roas": ACCOUNT_BREAKEVEN_ROAS},
    }


def _build_products(rng: random.Random, start: date, days: int) -> list[dict[str, Any]]:
    products: list[dict[str, Any]] = []
    for i in range(50):
        category = CATEGORIES[i % len(CATEGORIES)]
        noun = PRODUCT_NOUNS[category][(i // len(CATEGORIES)) % len(PRODUCT_NOUNS[category])]
        price = round(rng.uniform(19.0, 299.0), 2)
        margin = round(rng.uniform(0.15, 0.45), 4)
        cost = round(price * (1 - margin), 2)
        # 20 个在观察期前已上架，30 个在期内陆续上架
        if i < 20:
            launch = start - timedelta(days=rng.randint(30, 180))
        else:
            launch = start + timedelta(days=rng.randint(5, max(6, days - 40)))
        products.append(
            {
                "sku": f"SKU-{i + 1:04d}",
                "title": f"{noun} {rng.choice(['Pro', 'Max', 'Lite', 'Plus', 'Air'])}",
                "category": category,
                "launch_date": launch,
                "price": price,
                "cost": cost,
                "gross_margin": margin,
                "breakeven_roas": round(1.0 / margin, 4),
                "base_orders": rng.randint(4, 40),
                "decline_offset": rng.randint(60, 150) if rng.random() < 0.35 else None,
            }
        )
    return products


def _build_target_settings(
    entities: list[dict[str, Any]], products: list[dict[str, Any]], start: date
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    effective_from = start - timedelta(days=365)
    for ai, acct in enumerate(ACCOUNTS):
        rows.append(
            {
                "customer_id": acct["customer_id"],
                "scope_level": "account",
                "scope_id": acct["customer_id"],
                "effective_from": effective_from,
                "effective_to": None,
                "target_roas": 4.0,
                "target_cpa": 25.0,
                "source": "manual",
            }
        )
    for p in products:
        rows.append(
            {
                "customer_id": ACCOUNTS[0]["customer_id"],
                "scope_level": "sku",
                "scope_id": p["sku"],
                "effective_from": effective_from,
                "effective_to": None,
                "target_roas": round(p["breakeven_roas"] * 1.2, 4),
                "target_cpa": round(p["price"] * p["gross_margin"] * 0.5, 2),
                "source": "manual",
            }
        )
    return rows
