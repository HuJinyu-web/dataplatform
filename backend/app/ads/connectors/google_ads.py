# -*- coding: utf-8 -*-
"""Google Ads API Connector 骨架（只搭协议，真实实现后续补）。

对应关系（Google Ads API v18+ 资源）：
- fetch_accounts          ← customer_client
- fetch_entities          ← campaign / ad_group / ad_group_ad / ad_group_criterion(keyword)
- fetch_entity_states     ← 以上资源每日全量（配合 change_status 做 diff）
- fetch_performance       ← metrics.cost_micros / impressions / clicks / conversions / conversions_value
- fetch_change_events     ← change_event（含 changed_fields）
- fetch_context_facts     ← 外部系统（ERP/库存/活动日历），不来自 Google Ads

认证：service account 或 OAuth refresh token；要求 developer-token + login-customer-id 请求头。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from .base import AdsConnector


class GoogleAdsConnector:
    name = "google"

    def __init__(
        self,
        developer_token: str = "",
        client_id: str = "",
        client_secret: str = "",
        refresh_token: str = "",
        login_customer_id: str | None = None,
        api_version: str = "v18",
    ):
        self.developer_token = developer_token
        self.client_id = client_id
        self.client_secret = client_secret
        self.refresh_token = refresh_token
        self.login_customer_id = login_customer_id
        self.api_version = api_version

    def _client(self):
        raise NotImplementedError(
            "Google Ads client not wired yet. "
            "Use google-ads python library with developer_token / refresh_token."
        )

    def _gaql(self, customer_id: str, query: str) -> list[dict[str, Any]]:
        raise NotImplementedError("GAQL search not implemented in skeleton")

    def fetch_accounts(self) -> list[dict[str, Any]]:
        # SELECT customer_client.id, customer_client.descriptive_name, customer_client.currency_code, customer_client.time_zone
        # FROM customer_client WHERE customer_client.level <= 1 AND customer_client.manager = FALSE
        raise NotImplementedError

    def fetch_entities(self, customer_id: str) -> list[dict[str, Any]]:
        # campaign: campaign.id, campaign.name, campaign.status, campaign_budget.amount_micros,
        #           bidding_strategy / target_roas / target_cpa_micros
        # ad_group: ad_group.id, ad_group.name, ad_group.status, ad_group.cpc_bid_micros
        # ad: ad_group_ad.ad.id, ad_group_ad.ad.responsive_search_ad.headlines/descriptions, final_urls
        # keyword: ad_group_criterion.keyword.text, keyword.match_type, cpc_bid_micros, status
        raise NotImplementedError

    def fetch_entity_states(self, customer_id: str, stat_date: date) -> list[dict[str, Any]]:
        # 建议每日拉全量写入 snapshot，再由 diff 兜底；同时用 change_event 作为最佳来源
        raise NotImplementedError

    def fetch_performance(self, customer_id: str, start: date, end: date) -> list[dict[str, Any]]:
        # SELECT segments.date, campaign.id, metrics.impressions, metrics.clicks, metrics.cost_micros,
        #        metrics.conversions, metrics.conversions_value,
        #        metrics.search_impression_share, metrics.search_budget_lost_impression_share,
        #        metrics.search_rank_lost_impression_share
        # FROM customer WHERE segments.date BETWEEN 'YYYY-MM-DD' AND 'YYYY-MM-DD'
        # 注意：search_* 字段只对 search campaign 有效；货币统一 micros → 元。
        raise NotImplementedError

    def fetch_change_events(self, customer_id: str, start: date, end: date) -> list[dict[str, Any]]:
        # SELECT change_event.change_date_time, change_event.change_resource_type,
        #        change_event.resource_change_operation, change_event.changed_fields,
        #        change_event.campaign, change_event.ad_group, change_event.ad_group_ad,
        #        change_event.ad_group_criterion
        # FROM change_event WHERE change_event.change_date_time BETWEEN ... LIMIT 10000
        raise NotImplementedError

    def fetch_context_facts(self, customer_id: str, start: date, end: date) -> list[dict[str, Any]]:
        # 外部数据（库存/活动/竞品），占位
        return []


__all__ = ["GoogleAdsConnector", "AdsConnector"]
