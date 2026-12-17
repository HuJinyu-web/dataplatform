import { useCallback, useEffect, useState } from 'react'
import { FileText, FileUp, Search, ShieldCheck } from 'lucide-react'
import {
  getProductAnalyses,
  getProductAnalysisSummary,
  submitProductAnalysisReview,
} from '../adsApi'
import { AdsReviewView } from './AdsViews'

const CORRECT_LABEL: Record<string, string> = {
  correct: '正确',
  partial: '部分正确',
  wrong: '错误',
}
const VALUE_LABEL: Record<string, string> = {
  high: '高价值',
  medium: '中价值',
  low: '低价值',
  none: '无价值',
}
const STATUS_LABEL: Record<string, string> = {
  pending: '待审核',
  approved: '已通过',
  rejected: '已驳回',
  partial: '部分通过',
}
const DECISION_LABEL: Record<string, string> = {
  approved: '通过',
  partial: '部分通过',
  rejected: '驳回',
}

const REASONS = ['口径正确', '结论与数据不一致', '建议不可执行', '证据不足', '已覆盖关键指标', '建议过于激进', '根因判断错误']

function statusTone(s: string | null): string {
  if (s === 'approved') return 'bg-accent-success/20 text-accent-success'
  if (s === 'rejected') return 'bg-accent-error/20 text-accent-error'
  if (s === 'partial') return 'bg-accent-warning/20 text-accent-warning'
  return 'bg-dark-600 text-gray-300'
}

const fmt = (v: any, d = 2) => (v == null || Number.isNaN(Number(v)) ? '—' : Number(v).toFixed(d))

export default function AuditCenterView() {
  const [tab, setTab] = useState<'product' | 'cases'>('product')
  const [reviewStatus, setReviewStatus] = useState('pending')
  const [q, setQ] = useState('')
  const [loading, setLoading] = useState(false)
  const [summary, setSummary] = useState<any>(null)
  const [items, setItems] = useState<any[]>([])
  const [total, setTotal] = useState(0)
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [correctness, setCorrectness] = useState('correct')
  const [valueRating, setValueRating] = useState('high')
  const [decision, setDecision] = useState('approved')
  const [reason, setReason] = useState('')
  const [comment, setComment] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [notice, setNotice] = useState('')

  const selected = items.find((p) => p.id === selectedId) || null

  const loadSummary = useCallback(async () => {
    try {
      setSummary(await getProductAnalysisSummary())
    } catch {
      setSummary(null)
    }
  }, [])

  const loadItems = useCallback(async () => {
    setLoading(true)
    try {
      const data = await getProductAnalyses({
        review_status: reviewStatus || undefined,
        q: q || undefined,
        page_size: 60,
      })
      const list = data.items || []
      setItems(list)
      setTotal(data.total || 0)
      setSelectedId((prev) => {
        if (prev && list.some((p: any) => p.id === prev)) return prev
        return list.length ? list[0].id : null
      })
    } catch {
      setItems([])
      setTotal(0)
    } finally {
      setLoading(false)
    }
  }, [reviewStatus, q])

  useEffect(() => {
    loadSummary()
  }, [loadSummary])

  useEffect(() => {
    loadItems()
  }, [loadItems])

  useEffect(() => {
    if (!selected) return
    setCorrectness(selected.correctness || 'correct')
    setValueRating(selected.value_rating || 'high')
    setDecision(selected.review_status && selected.review_status !== 'pending' ? selected.review_status : 'approved')
    setReason(selected.reason_code || '')
    setComment(selected.comment || '')
    setNotice('')
  }, [selectedId])

  const submit = async () => {
    if (!selected) return
    setSubmitting(true)
    try {
      await submitProductAnalysisReview(selected.id, {
        review_status: decision,
        correctness,
        value_rating: valueRating,
        reason_code: reason || undefined,
        comment: comment || undefined,
        reviewer: 'reviewer',
      })
      setNotice('审核已提交')
      await Promise.all([loadItems(), loadSummary()])
    } catch (err: any) {
      setNotice(err?.response?.data?.detail || '提交失败')
    } finally {
      setSubmitting(false)
    }
  }

  const metrics = selected?.metrics_snapshot?.current || {}
  const delta = selected?.metrics_snapshot?.delta_pct || {}
  const productMetrics = selected?.metrics_snapshot?.product || {}

  return (
    <div className="flex h-full w-full overflow-hidden">
      <aside className="w-[430px] flex-shrink-0 border-r border-dark-600 bg-dark-900 flex flex-col overflow-hidden">
        <div className="p-4 border-b border-dark-600">
          <div className="flex items-center justify-between mb-3">
            <h1 className="text-lg font-semibold bg-gradient-to-r from-accent-primary to-accent-secondary bg-clip-text text-transparent">
              审核中心
            </h1>
            <span className="text-xs text-gray-500">{total} 条</span>
          </div>
          <div className="flex items-center gap-1 border-b border-dark-700 pb-2 mb-3">
            <button
              onClick={() => setTab('product')}
              className={`px-3 py-1.5 rounded-md text-xs transition ${tab === 'product' ? 'bg-accent-primary/20 text-accent-primary' : 'text-gray-400 hover:text-white'}`}
            >
              产品分析审核
            </button>
            <button
              onClick={() => setTab('cases')}
              className={`px-3 py-1.5 rounded-md text-xs transition ${tab === 'cases' ? 'bg-accent-primary/20 text-accent-primary' : 'text-gray-400 hover:text-white'}`}
            >
              操作案例审核
            </button>
          </div>
        </div>

        {tab === 'cases' ? (
          <div className="flex-1 overflow-y-auto">
            <AdsReviewView />
          </div>
        ) : (
          <>
            {summary && (
              <div className="p-4 border-b border-dark-700">
                <div className="grid grid-cols-3 gap-2">
                  {[
                    { k: '分析总数', v: summary.total, cls: 'text-gray-200' },
                    { k: '待审核', v: summary.pending, cls: 'text-yellow-300' },
                    { k: '已审核', v: summary.reviewed, cls: 'text-gray-200' },
                    { k: '正确率', v: summary.accuracy_rate == null ? '—' : `${(summary.accuracy_rate * 100).toFixed(0)}%`, cls: 'text-accent-success' },
                    { k: '有价值率', v: summary.value_rate == null ? '—' : `${(summary.value_rate * 100).toFixed(0)}%`, cls: 'text-accent-success' },
                    { k: '平均置信度', v: summary.avg_confidence == null ? '—' : `${(summary.avg_confidence * 100).toFixed(0)}%`, cls: 'text-gray-200' },
                  ].map((c) => (
                    <div key={c.k} className="px-3 py-2 rounded-lg bg-dark-800 border border-dark-600">
                      <div className="text-[10px] text-gray-500 mb-1">{c.k}</div>
                      <div className={`text-sm font-medium ${c.cls}`}>{c.v}</div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="p-4 border-b border-dark-700">
              <div className="flex items-center justify-between mb-2">
                <div className="flex items-center gap-2">
                  <ShieldCheck size={14} className="text-gray-500" />
                  <span className="text-xs text-gray-300">状态筛选</span>
                </div>
                <div className="flex gap-1">
                  {['', 'pending', 'approved', 'rejected', 'partial'].map((st) => (
                    <button
                      key={st || 'all'}
                      onClick={() => setReviewStatus(st)}
                      className={`px-2 py-1 rounded-md text-[11px] transition ${
                        reviewStatus === st ? 'bg-accent-primary/20 text-accent-primary' : 'bg-dark-800 text-gray-400 hover:text-gray-200'
                      }`}
                    >
                      {st === '' ? '全部' : STATUS_LABEL[st]}
                    </button>
                  ))}
                </div>
              </div>
              <div className="relative">
                <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-500" />
                <input
                  value={q}
                  onChange={(e) => setQ(e.target.value)}
                  placeholder="搜索产品名称 / SKU…"
                  className="w-full bg-dark-800 border border-dark-600 rounded-lg pl-9 pr-3 py-2 text-sm text-gray-200 placeholder:text-gray-500 focus:outline-none focus:border-accent-primary/50"
                />
              </div>
            </div>

            <div className="flex-1 overflow-y-auto">
              {loading && <div className="p-4 text-sm text-gray-500">加载中…</div>}
              {!loading && items.length === 0 && <div className="p-4 text-sm text-gray-500">暂无符合条件的分析</div>}
              {items.map((p) => (
                <button
                  key={p.id}
                  onClick={() => setSelectedId(p.id)}
                  className={`w-full text-left p-3 border-b border-dark-700 transition ${
                    selectedId === p.id ? 'bg-accent-primary/10' : 'hover:bg-dark-800/60'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2 mb-1">
                    <h3 className="text-sm font-medium text-white truncate">{p.product_name}</h3>
                    <span className={`inline-flex items-center px-2 py-0.5 rounded-md text-[10px] ${statusTone(p.review_status)}`}>
                      {STATUS_LABEL[p.review_status] || p.review_status}
                    </span>
                  </div>
                  <div className="text-[11px] text-gray-500 mb-1">
                    {p.sku} · {p.account_name} · {p.period_start}~{p.period_end} · 置信度 {(Number(p.confidence || 0) * 100).toFixed(0)}%
                  </div>
                  <div className="text-xs text-gray-400 line-clamp-2">{p.summary}</div>
                  <div className="mt-2 flex flex-wrap items-center gap-1">
                    {(p.diagnosis || []).slice(0, 3).map((d: any, i: number) => (
                      <span key={i} className="px-2 py-0.5 rounded bg-dark-700 text-[10px] text-gray-300">
                        {d.label || d.cause}
                      </span>
                    ))}
                  </div>
                </button>
              ))}
            </div>
          </>
        )}
      </aside>

      <main className="flex-1 min-w-0 bg-dark-950 overflow-y-auto">
        {tab === 'cases' ? (
          <div className="h-full flex flex-col items-center justify-center text-sm text-gray-500">
            <ShieldCheck size={36} className="mb-2 opacity-30" />
            <p>操作案例审核已移到左侧面板（与产品分析审核同页切换）</p>
          </div>
        ) : !selected ? (
          <div className="h-full flex flex-col items-center justify-center text-sm text-gray-500">
            <FileText size={40} className="mb-2 opacity-30" />
            <p>左侧选择一条产品分析进行人工审核</p>
          </div>
        ) : (
          <div className="p-6 max-w-4xl">
            <header className="mb-4">
              <div className="flex items-center gap-2 mb-1">
                <FileUp size={16} className="text-accent-primary" />
                <h2 className="text-lg font-semibold text-white">{selected.product_name}</h2>
                <span className={`inline-flex items-center px-2 py-0.5 rounded-md text-[11px] ${statusTone(selected.review_status)}`}>
                  {STATUS_LABEL[selected.review_status] || selected.review_status}
                </span>
              </div>
              <div className="text-xs text-gray-400">
                {selected.sku} · {selected.account_name} · {selected.campaign_name} · {selected.category} · {selected.period_start}~{selected.period_end}
              </div>
            </header>

            <section className="rounded-xl border border-dark-600 bg-dark-900/60 p-4 mb-4">
              <div className="text-xs text-gray-500 mb-2">分析结论</div>
              <div className="text-sm text-gray-200 leading-relaxed mb-3">{selected.summary}</div>
              <div className="grid grid-cols-4 gap-2">
                {[
                  { k: '花费', v: `$${fmt(metrics.spend)}`, d: delta.spend },
                  { k: 'ROAS', v: fmt(metrics.roas), d: delta.roas },
                  { k: 'CPA', v: `$${fmt(metrics.cpa)}`, d: delta.cpa },
                  { k: '转化', v: fmt(metrics.conversions, 0), d: delta.conversions },
                ].map((c) => (
                  <div key={c.k} className="px-3 py-2 rounded-lg bg-dark-800 border border-dark-600">
                    <div className="text-[10px] text-gray-500 mb-1">{c.k}</div>
                    <div className="text-sm font-mono text-gray-200">{c.v}</div>
                    {c.d != null && (
                      <div className={`text-[10px] ${Number(c.d) >= 0 ? 'text-accent-success' : 'text-accent-error'}`}>
                        {(Number(c.d) * 100).toFixed(1)}%
                      </div>
                    )}
                  </div>
                ))}
              </div>
              {productMetrics.revenue != null && (
                <div className="mt-2 text-[11px] text-gray-400">
                  同期 SKU 成交 {fmt(productMetrics.orders, 0)} 单、营收 ${fmt(productMetrics.revenue, 0)}
                  （较前 14 天 {((Number(productMetrics.revenue_delta_pct) || 0) * 100).toFixed(1)}%）
                </div>
              )}
            </section>

            <section className="rounded-xl border border-dark-600 bg-dark-900/60 p-4 mb-4">
              <div className="text-xs text-gray-500 mb-2">诊断依据</div>
              {(selected.diagnosis || []).map((d: any, i: number) => (
                <div key={i} className="mb-2">
                  <span className={`inline-flex items-center px-2 py-0.5 rounded text-[11px] mr-2 ${statusTone(d.cause === 'normal_fluctuation' ? null : 'partial')}`}>
                    {d.symptom || d.label || d.cause}
                  </span>
                  <span className="text-xs text-gray-300">{d.evidence}</span>
                </div>
              ))}
              {(selected.recommendations || []).length > 0 && (
                <div className="mt-3">
                  <div className="text-xs text-gray-500 mb-1">建议动作</div>
                  {selected.recommendations.map((r: any, i: number) => (
                    <div key={i} className="text-xs text-gray-300 flex items-center gap-2 mb-1">
                      <span className="px-2 py-0.5 rounded bg-accent-primary/15 text-accent-primary text-[11px]">
                        {r.action_label || r.action}
                      </span>
                      <span className="text-gray-400">{r.target_type}: {r.target_name}</span>
                      <span className="text-gray-500">· {r.expected_effect}</span>
                      <span className="text-gray-500">· {r.priority}</span>
                    </div>
                  ))}
                </div>
              )}
              <div className="mt-2 text-[11px] text-gray-500">
                引用操作案例 {selected.cited_case_ids?.length ?? 0} 条 · 分析会话 {selected.cited_session_ids?.length ?? 0} 条 · 生成口径 {selected.generator}
              </div>
            </section>

            <section className="rounded-xl border border-dark-600 bg-dark-900/60 p-4">
              <div className="text-xs text-gray-500 mb-3">人工审核</div>
              <div className="grid grid-cols-3 gap-3 mb-3">
                <div>
                  <label className="text-[11px] text-gray-400 block mb-1">结论正确性</label>
                  <select
                    value={correctness}
                    onChange={(e) => setCorrectness(e.target.value)}
                    className="w-full bg-dark-800 border border-dark-600 rounded-lg px-3 py-2 text-sm text-gray-200 focus:outline-none focus:border-accent-primary/50"
                  >
                    {Object.entries(CORRECT_LABEL).map(([v, l]) => (
                      <option key={v} value={v}>
                        {l}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="text-[11px] text-gray-400 block mb-1">业务价值</label>
                  <select
                    value={valueRating}
                    onChange={(e) => setValueRating(e.target.value)}
                    className="w-full bg-dark-800 border border-dark-600 rounded-lg px-3 py-2 text-sm text-gray-200 focus:outline-none focus:border-accent-primary/50"
                  >
                    {Object.entries(VALUE_LABEL).map(([v, l]) => (
                      <option key={v} value={v}>
                        {l}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="text-[11px] text-gray-400 block mb-1">审核结论</label>
                  <select
                    value={decision}
                    onChange={(e) => setDecision(e.target.value)}
                    className="w-full bg-dark-800 border border-dark-600 rounded-lg px-3 py-2 text-sm text-gray-200 focus:outline-none focus:border-accent-primary/50"
                  >
                    {Object.entries(DECISION_LABEL).map(([v, l]) => (
                      <option key={v} value={v}>
                        {l}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="mb-3">
                <label className="text-[11px] text-gray-400 block mb-1">理由标签</label>
                <div className="flex flex-wrap gap-1.5 mb-2">
                  {REASONS.map((r) => (
                    <button
                      key={r}
                      onClick={() => setReason(r)}
                      className={`px-2 py-1 rounded text-[11px] transition ${
                        reason === r ? 'bg-accent-primary/20 text-accent-primary' : 'bg-dark-800 text-gray-300 hover:text-white'
                      }`}
                    >
                      {r}
                    </button>
                  ))}
                </div>
              </div>

              <div className="mb-3">
                <label className="text-[11px] text-gray-400 block mb-1">评语</label>
                <textarea
                  value={comment}
                  onChange={(e) => setComment(e.target.value)}
                  rows={3}
                  placeholder="填写对这条分析的人工判断依据…"
                  className="w-full bg-dark-800 border border-dark-600 rounded-lg px-3 py-2 text-sm text-gray-200 placeholder:text-gray-600 focus:outline-none focus:border-accent-primary/50"
                />
              </div>

              <div className="flex items-center gap-3">
                <button
                  onClick={submit}
                  disabled={submitting}
                  className="px-5 py-2 rounded-lg bg-gradient-to-r from-accent-primary to-accent-secondary text-white text-sm font-semibold disabled:opacity-50 transition hover:opacity-90"
                >
                  {submitting ? '提交中…' : '提交审核'}
                </button>
                {notice && <span className="text-xs text-gray-400">{notice}</span>}
                {selected.reviewed_at && (
                  <span className="text-xs text-gray-500">
                    上次审核：{selected.reviewer} · {selected.reviewed_at.slice(0, 16).replace('T', ' ')}
                  </span>
                )}
              </div>
            </section>
          </div>
        )}
      </main>
    </div>
  )
}
