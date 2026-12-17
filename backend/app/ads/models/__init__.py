# -*- coding: utf-8 -*-
"""ads 域 ORM 模型（导入本包即注册全部表到 AdsBase.metadata）。"""
from .agent import AgentProposal, EvalCase, EvalResult, EvalRun, EvalSet, LabelCache, PipelineRun
from .analysis import AnalysisMessage, AnalysisSession, MeetingRecord, ProductAnalysis
from .base import ADS_SCHEMA, AdsBase
from .case import LabelReason, OperationCase, Playbook
from .dims import ContextFact, DimAccount, DimOperationType, DimProduct, DimTargetSetting
from .imports import ImportConnection, ImportRecord
from .ods import OdsChangeEvent
from .snapshot import FactPerformanceDaily, FactProductDaily, SnapshotEntityDaily

__all__ = [
    "ADS_SCHEMA",
    "AdsBase",
    "DimAccount",
    "DimProduct",
    "DimTargetSetting",
    "DimOperationType",
    "ContextFact",
    "SnapshotEntityDaily",
    "FactPerformanceDaily",
    "FactProductDaily",
    "OdsChangeEvent",
    "OperationCase",
    "LabelReason",
    "Playbook",
    "AgentProposal",
    "EvalSet",
    "EvalCase",
    "EvalRun",
    "EvalResult",
    "LabelCache",
    "PipelineRun",
    "AnalysisSession",
    "AnalysisMessage",
    "ProductAnalysis",
    "MeetingRecord",
]
