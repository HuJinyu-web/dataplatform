import { useCallback, useEffect, useState } from 'react'
import {
  getAdsAgentProposals,
  getAdsCases,
  getAdsCase,
  getAdsEvalCurves,
  getAdsMeta,
  getAdsOverview,
  getAdsReviewQueue,
  getAdsShadowSummary,
  postAdsProposalFeedback,
  submitAdsReview,
} from '../adsApi'

const CAUSE_OPTIONS = [
  'budget_limited', 'growth_opportunity', 'roas_below_target', 'zero_conversion', 'rank_limited',
  'low_ctr', 'value_drop', 'tracking_broken', 'stockout', 'keyword_mismatch',
  'audience_saturation', 'insufficient_data', 'normal_fluctuation',
]
const INTENT_OPTIONS = [
  'growth_expand', 'stop_loss', 'cost_control', 'budget_realloc', 'cleanup',
  'test_creative', 'compliance_risk', 'seasonal_capture', 'other',
]

type Tone = 'gray' | 'green' | 'red' | 'yellow' | 'indigo' | 'blue'

const TONE_CLASS: Record<Tone, string> = {
  gray: 'bg-dark-600 text-gray-300',
  green: 'bg-accent-success/20 text-accent-success',
  red: 'bg-accent-error/20 text-accent-error',
  yellow: 'bg-accent-warning/20 text-accent-warning',
  indigo: 'bg-accent-primary/20 text-accent-primary',
  blue: 'bg-blue-500/20 text-blue-300',
}

function Badge({ children, tone = 'gray' }: { children: any; tone?: Tone }) {
  return <span className={`inline-flex items-center px-2 py-0.5 rounded-md text-xs ${TONE_CLASS[tone]}`}>{children}</span>
}

function verdictTone(v: string): Tone {
  if (v === 'positive') return 'green'
  if (v === 'negative') return 'red'
  if (v === 'neutral') return 'yellow'
  return 'gray'
}

function reviewTone(s: string): Tone {
  if (s === 'approved' || s === 'auto_approved') return 'green'
  if (s === 'rejected') return 'red'
  if (s === 'modified') return 'blue'
  return 'yellow'
}

const num = (v: any, digits = 2) => (v == null ? '-' : Number(v).toFixed(digits))

function MetricTable({ title, metrics }: { title: string; metrics: any }) {
  const windows = ['7', '14', '28']
  return (
    <div className="mt-3">
      <div className="text-xs text-gray-400 mb-1">{title}</div>
      <table className="w-full text-xs text-gray-300">
        <thead>
          <tr className="text-gray-500">
            <th className="text-left font-normal py-1">窗口</th>
            <th className="text-right font-normal py-1">cost</th>
            <th className="text-right font-normal py-1">conv</th>
            <th className="text-right font-normal py-1">ROAS</th>
            <th className="text-right font-normal py-1">CTR</th>
            <th className="text-right font-normal py-1">budget_lost</th>
            <th className="text-right font-normal py-1">rank_lost</th>
          </tr>
        </thead>
        <tbody>
          {windows.map((w) => {
            const m = metrics?.[w] || {}
            return (
              <tr key={w} className="border-t border-dark-600/60">
                <td className="py-1">{w}d</td>
                <td className="text-right">{num(m.cost)}</td>
                <td className="text-right">{num(m.conversions)}</td>
                <td className="text-right">{num(m.roas, 3)}</td>
                <td className="text-right">{num(m.ctr, 4)}</td>
                <td className="text-right">{num(m.budget_lost_is, 3)}</td>
                <td className="text-right">{num(m.rank_lost_is, 3)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function CaseDetail({ detail, meta, onReviewed }: { detail: any; meta?: any; onReviewed?: () => void }) {
  const [decision, setDecision] = useState('approved')
  const [cause, setCause] = useState('')
  const [intent, setIntent] = useState('')
  const [reasonCode, setReasonCode] = useState('')
  const [evidence, setEvidence] = useState<string[]>([])
  const [reasonText, setReasonText] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [msg, setMsg] = useState('')

  const causeOptions: { code: string; label: string }[] = meta?.causes || CAUSE_OPTIONS.map((c) => ({ code: c, label: c }))
  const intentOptions: { code: string; label: string }[] = meta?.intents || INTENT_OPTIONS.map((c) => ({ code: c, label: c }))
  const evidenceOptions: { code: string; label: string }[] = meta?.evidence_metrics || []

  useEffect(() => {
    setDecision('approved')
    setCause(detail?.primary_cause || '')
    setIntent(detail?.intent_code || '')
    setReasonCode(detail?.primary_cause ? `cause_${detail.primary_cause}` : '')
    setEvidence([])
    setReasonText('')
    setMsg('')
  }, [detail?.id])

  const toggleEvidence = (code: string) => {
    setEvidence((prev) => (prev.includes(code) ? prev.filter((c) => c !== code) : [...prev, code]))
  }

  const submit = async () => {
    if (!reasonCode) { setMsg('请选择理由代码 reason_code'); return }
    if (evidence.length === 0) { setMsg('请至少勾选一条支撑证据'); return }
    if ((decision === 'rejected' || decision === 'modified') && !reasonText.trim()) {
      setMsg('驳回 / 改正时必须填写理由说明'); return
    }
    setSubmitting(true)
    setMsg('')
    try {
      await submitAdsReview(detail.id, {
        decision,
        primary_cause: decision === 'modified' ? cause : undefined,
        intent_code: decision === 'modified' ? intent : undefined,
        reason_code: reasonCode,
        evidence,
        reason_text: reasonText || undefined,
        note: reasonText || undefined,
      })
      setMsg('已提交（理由已入理由库）')
      onReviewed?.()
    } catch (e: any) {
      setMsg('提交失败: ' + (e?.response?.data?.detail || e?.message || e))
    } finally {
      setSubmitting(false)
    }
  }

  const showForm = detail.review_status === 'pending' || detail.review_status === 'auto_approved'

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-lg font-semibold text-gray-100">Case #{detail.id}</span>
        <Badge tone={verdictTone(detail.verdict)}>verdict: {detail.verdict}</Badge>
        <Badge tone={reviewTone(detail.review_status)}>review: {detail.review_status}</Badge>
        <Badge tone="indigo">stage: {detail.lifecycle_stage || '-'}</Badge>
        <Badge>{detail.learning_state}</Badge>
      </div>
      <div className="text-sm text-gray-300 grid grid-cols-1 md:grid-cols-2 gap-x-8 gap-y-1">
        <div>日期: {detail.stat_date}</div>
        <div>账户: {detail.customer_id}</div>
        <div>实体: [{detail.entity_level}] {detail.entity_name || detail.entity_id}</div>
        <div>操作: {detail.operation_type_code}</div>
        <div className="md:col-span-2">变更: {detail.change_summary}</div>
        <div>根因: <span className="text-accent-primary">{detail.primary_cause}</span>（{detail.label_source}, conf {num(detail.label_confidence, 3)}）</div>
        <div>意图: {detail.intent_code}</div>
        <div>reward_14d: {num(detail.reward_14d, 4)}</div>
        <div>priority: {num(detail.review_priority, 1)}</div>
        <div>truth_cause: {detail.truth?.primary_cause ?? '-'} / truth_intent: {detail.truth?.intent ?? '-'}</div>
        <div>good_action: {String(detail.truth?.is_good_action)}</div>
      </div>

      <div className="flex flex-wrap gap-1">
        {(detail.symptoms || []).map((s: string) => <Badge key={s} tone="yellow">{s}</Badge>)}
        {(detail.symptoms || []).length === 0 && <span className="text-xs text-gray-500">无显性症状</span>}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="bg-dark-800 rounded-xl p-3 border border-dark-600">
          <MetricTable title="before（操作前窗口）" metrics={detail.before_metrics} />
        </div>
        <div className="bg-dark-800 rounded-xl p-3 border border-dark-600">
          <MetricTable title="after（操作后窗口）" metrics={detail.after_metrics} />
        </div>
      </div>

      {showForm && (
        <div className="bg-dark-800 rounded-xl p-4 border border-dark-600 space-y-3">
          <div className="flex items-center gap-2">
            <span className="text-sm text-gray-200 font-medium">人工审核</span>
            <span className="text-xs text-gray-500">结构化理由 = 理由代码 + 支撑证据 + 自由补充（三者缺一不可）</span>
          </div>

          <div className="flex flex-wrap gap-3 text-sm">
            <select value={decision} onChange={(e) => setDecision(e.target.value)} className="bg-dark-700 text-gray-200 rounded-lg px-3 py-1.5 border border-dark-600">
              <option value="approved">approved 通过</option>
              <option value="rejected">rejected 驳回</option>
              <option value="modified">modified 改正</option>
            </select>
            {decision === 'modified' && (
              <>
                <select value={cause} onChange={(e) => setCause(e.target.value)} className="bg-dark-700 text-gray-200 rounded-lg px-3 py-1.5 border border-dark-600">
                  {causeOptions.map((c) => <option key={c.code} value={c.code}>{c.label}（{c.code}）</option>)}
                </select>
                <select value={intent} onChange={(e) => setIntent(e.target.value)} className="bg-dark-700 text-gray-200 rounded-lg px-3 py-1.5 border border-dark-600">
                  {intentOptions.map((c) => <option key={c.code} value={c.code}>{c.label}（{c.code}）</option>)}
                </select>
              </>
            )}
            <select value={reasonCode} onChange={(e) => setReasonCode(e.target.value)} className="bg-dark-700 text-gray-200 rounded-lg px-3 py-1.5 border border-dark-600">
              <option value="">选择理由代码…</option>
              {causeOptions.map((c) => <option key={c.code} value={`cause_${c.code}`}>cause_{c.code}</option>)}
              <option value="label_consistent">label_consistent（标注与事实一致）</option>
              <option value="evidence_insufficient">evidence_insufficient（证据不足）</option>
              <option value="context_missing">context_missing（缺外部上下文）</option>
              <option value="action_mismatch">action_mismatch（建议动作不匹配）</option>
              <option value="gate_conflict">gate_conflict（与套路卡/闸门冲突）</option>
            </select>
          </div>

          <div>
            <div className="text-xs text-gray-400 mb-1">支撑证据（勾选可验证的指标字段，至少 1 条）</div>
            <div className="flex flex-wrap gap-1.5">
              {evidenceOptions.map((m) => {
                const on = evidence.includes(m.code)
                return (
                  <button
                    key={m.code}
                    onClick={() => toggleEvidence(m.code)}
                    className={`text-xs px-2 py-1 rounded-lg border transition-colors ${
                      on ? 'bg-accent-primary/20 border-accent-primary text-accent-primary' : 'bg-dark-700 border-dark-600 text-gray-300'
                    }`}
                    title={m.code}
                  >
                    {on ? '✓ ' : ''}{m.label}
                  </button>
                )
              })}
              {evidenceOptions.length === 0 && <span className="text-xs text-gray-500">（未加载词表，检查 /api/ads/meta）</span>}
            </div>
          </div>

          <textarea
            value={reasonText}
            onChange={(e) => setReasonText(e.target.value)}
            placeholder="理由说明（驳回/改正必填；会写入理由库并作为下一轮 few-shot 记忆）"
            className="w-full bg-dark-700 text-gray-200 rounded-lg px-3 py-2 text-sm border border-dark-600"
            rows={2}
          />
          <div className="flex items-center gap-3">
            <button
              onClick={() => {
                setDecision('approved')
                if (detail.primary_cause) setReasonCode(`cause_${detail.primary_cause}`)
                setMsg('已采纳 AI 结论，请勾选支撑证据后提交')
              }}
              className="px-3 py-1.5 rounded-lg bg-dark-700 text-gray-200 text-sm border border-dark-600"
            >
              采纳 AI 结论
            </button>
            <button onClick={submit} disabled={submitting} className="px-4 py-1.5 rounded-lg bg-accent-primary text-white text-sm disabled:opacity-50">
              {submitting ? '提交中...' : '提交审核'}
            </button>
            {msg && <span className="text-xs text-gray-400">{msg}</span>}
          </div>
        </div>
      )}

      {(detail.reasons || []).length > 0 && (
        <div className="bg-dark-800 rounded-xl p-3 border border-dark-600">
          <div className="text-sm text-gray-200 mb-2">理由库记录</div>
          {(detail.reasons || []).map((r: any) => (
            <div key={r.id} className="text-xs text-gray-400 py-1 border-t border-dark-600/60">
              <span className="text-gray-200">{r.reason_code}</span> · {r.author_type} · {r.created_by} · {r.free_text}
            </div>
          ))}
        </div>
      )}

      {(detail.proposals || []).length > 0 && (
        <div className="bg-dark-800 rounded-xl p-3 border border-dark-600">
          <div className="text-sm text-gray-200 mb-2">Agent 提案</div>
          {(detail.proposals || []).map((p: any) => (
            <div key={p.id} className="text-xs text-gray-400 py-1 border-t border-dark-600/60">
              #{p.id} <Badge>{p.status}</Badge> action={p.action?.action_type} conf={num(p.confidence, 2)}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

// ============================================================
// 1. 决策概览
// ============================================================
export function AdsOverviewView() {
  const [data, setData] = useState<any>(null)
  const [shadow, setShadow] = useState<any>(null)
  const [err, setErr] = useState('')

  useEffect(() => {
    getAdsOverview().then(setData).catch((e) => setErr(String(e?.message || e)))
    getAdsShadowSummary(6).then(setShadow).catch(() => {})
  }, [])

  if (err) return <div className="p-8 text-accent-error">加载失败：{err}</div>
  if (!data) return <div className="p-8 text-gray-400">加载中...</div>

  const verdicts = data.verdicts || {}
  const review = data.review_status || {}
  const proposals = data.proposals || {}

  return (
    <div className="h-full overflow-y-auto p-8 space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-100">投放决策概览</h1>
        <p className="text-sm text-gray-400 mt-1">Google Ads 决策中台 · 操作识别 / 效果评估 / 粗打标 / 审核 / Agent 影子模式</p>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <div className="bg-dark-800 rounded-2xl p-4 border border-dark-600">
          <div className="text-xs text-gray-400">操作案例</div>
          <div className="text-3xl font-bold text-gray-100 mt-1">{data.total_cases}</div>
        </div>
        <div className="bg-dark-800 rounded-2xl p-4 border border-dark-600">
          <div className="text-xs text-gray-400">待人工审核</div>
          <div className="text-3xl font-bold text-accent-warning mt-1">{data.pending_review}</div>
          <div className="text-xs text-gray-500 mt-1">高优先级 {data.high_priority_pending}</div>
        </div>
        <div className="bg-dark-800 rounded-2xl p-4 border border-dark-600">
          <div className="text-xs text-gray-400">Agent 提案</div>
          <div className="flex flex-wrap gap-2 mt-2">
            {Object.entries(proposals).map(([k, v]) => <Badge key={k} tone="indigo">{k}: {String(v)}</Badge>)}
            {Object.keys(proposals).length === 0 && <span className="text-gray-500 text-sm">-</span>}
          </div>
        </div>
        <div className="bg-dark-800 rounded-2xl p-4 border border-dark-600">
          <div className="text-xs text-gray-400">最新评测（golden set）</div>
          {data.latest_eval ? (
            <div className="text-sm text-gray-200 mt-1">
              round {data.latest_eval.round_no} · acc {num(data.latest_eval.metrics?.accuracy, 3)} · f1 {num(data.latest_eval.metrics?.f1, 3)}
            </div>
          ) : <div className="text-gray-500 text-sm mt-1">尚未运行学习闭环</div>}
          <div className="text-xs text-gray-500 mt-1">{data.golden_set ? `${data.golden_set.name} · n=${data.golden_set.sample_size}` : 'golden set 未创建'}</div>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="bg-dark-800 rounded-2xl p-4 border border-dark-600">
          <div className="text-sm text-gray-200 mb-2">效果 verdict</div>
          <div className="flex flex-wrap gap-2">
            {Object.entries(verdicts).map(([k, v]) => <Badge key={k} tone={verdictTone(k)}>{k}: {String(v)}</Badge>)}
          </div>
        </div>
        <div className="bg-dark-800 rounded-2xl p-4 border border-dark-600">
          <div className="text-sm text-gray-200 mb-2">审核状态</div>
          <div className="flex flex-wrap gap-2">
            {Object.entries(review).map(([k, v]) => <Badge key={k} tone={reviewTone(k)}>{k}: {String(v)}</Badge>)}
          </div>
        </div>
        <div className="bg-dark-800 rounded-2xl p-4 border border-dark-600">
          <div className="text-sm text-gray-200 mb-2">标签来源</div>
          <div className="flex flex-wrap gap-2">
            {Object.entries(data.label_sources || {}).map(([k, v]) => <Badge key={k} tone="indigo">{k}: {String(v)}</Badge>)}
          </div>
        </div>
      </div>

      <div className="bg-dark-800 rounded-2xl p-5 border border-dark-600">
        <div className="flex flex-wrap items-baseline gap-3">
          <div className="text-sm text-gray-200 font-medium">Agent 一致率 · 影子模式</div>
          <span className="text-xs text-gray-500">
            影子模式：Agent 只看不发，对同一操作给出建议，与投手真实决策逐条比对
          </span>
        </div>
        {(() => {
          const sh = shadow || data.shadow || {}
          const rate = sh.consistency_rate
          const gates: any[] = sh.gates || []
          const samples: any[] = sh.samples || []
          return (
            <>
              <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mt-3">
                <div>
                  <div className="text-xs text-gray-400">一致率</div>
                  <div className="text-3xl font-bold text-accent-primary">
                    {rate == null ? '-' : `${(rate * 100).toFixed(1)}%`}
                  </div>
                  <div className="text-xs text-gray-500">
                    {sh.consistent ?? '-'} / {sh.total ?? '-'} 条同向（动作族口径） · 严格口径（家族+方向）：{(sh.strict_rate == null ? '-' : `${(sh.strict_rate * 100).toFixed(1)}%`)}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-gray-400">分歧案例</div>
                  <div className="text-3xl font-bold text-accent-warning">{sh.disagreements ?? '-'}</div>
                  <div className="text-xs text-gray-500">Agent 建议 ≠ 投手决策</div>
                </div>
                <div>
                  <div className="text-xs text-gray-400">Agent 事后正确</div>
                  <div className="text-3xl font-bold text-accent-success">{sh.agent_vindicated ?? '-'}</div>
                  <div className="text-xs text-gray-500">
                    分歧中投手操作 verdict=negative
                    {sh.vindicated_rate != null ? ` · ${(sh.vindicated_rate * 100).toFixed(1)}%` : ''}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-gray-400">7 条闸门全过</div>
                  <div className="text-3xl font-bold text-gray-100">{sh.gates_all_passed ?? '-'}</div>
                  <div className="flex flex-wrap gap-1 mt-1">
                    {Object.entries(sh.exec_modes || {}).map(([k, v]) => (
                      <Badge key={k} tone={k === 'block' ? 'red' : k === 'auto' ? 'green' : 'indigo'}>{k}: {String(v)}</Badge>
                    ))}
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 mt-4">
                <div>
                  <div className="text-xs text-gray-400 mb-2">闸门逐条通过率</div>
                  <div className="space-y-1.5">
                    {gates.map((g) => (
                      <div key={g.name} className="flex items-center gap-2 text-xs text-gray-300">
                        <div className="w-28 truncate" title={g.label}>{g.label || g.name}</div>
                        <div className="flex-1 h-2 bg-dark-700 rounded-full overflow-hidden">
                          <div
                            className={`h-full rounded-full ${(g.pass_rate || 0) >= 0.5 ? 'bg-accent-success' : 'bg-accent-warning'}`}
                            style={{ width: `${(g.pass_rate || 0) * 100}%` }}
                          />
                        </div>
                        <div className="w-24 text-right text-gray-400">
                          {g.passed}/{g.total} · {g.pass_rate == null ? '-' : `${(g.pass_rate * 100).toFixed(0)}%`}
                        </div>
                      </div>
                    ))}
                    {gates.length === 0 && <div className="text-xs text-gray-500">暂无闸门数据（先跑 --stage agents）</div>}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-gray-400 mb-2">分歧样本（Agent 建议 vs 投手决策）</div>
                  <div className="space-y-1">
                    {samples.map((s) => (
                      <div key={s.case_id} className="text-xs text-gray-400 flex flex-wrap items-center gap-2 border-t border-dark-700/60 pt-1">
                        <span className="text-gray-500">#{s.case_id}</span>
                        <span className="text-gray-300 truncate max-w-[120px]" title={s.entity_name}>{s.entity_name}</span>
                        <span className="text-red-300">投手 {s.human_action}</span>
                        <span className="text-gray-500">vs</span>
                        <span className="text-accent-primary">Agent {s.agent_action}</span>
                        <Badge tone={verdictTone(s.verdict)}>{s.verdict}</Badge>
                        {s.agent_vindicated && <Badge tone="green">Agent 说对了</Badge>}
                      </div>
                    ))}
                    {samples.length === 0 && <div className="text-xs text-gray-500">暂无分歧样本</div>}
                  </div>
                </div>
              </div>
            </>
          )
        })()}
      </div>

      <div className="bg-dark-800 rounded-2xl p-4 border border-dark-600">
        <div className="text-sm text-gray-200 mb-3">Top 根因分布</div>
        <div className="space-y-2">
          {(data.top_causes || []).map((c: any) => {
            const max = Math.max(...(data.top_causes || []).map((x: any) => x.count), 1)
            return (
              <div key={c.cause} className="flex items-center gap-3 text-xs text-gray-300">
                <div className="w-44 truncate">{c.cause}</div>
                <div className="flex-1 h-2 bg-dark-700 rounded-full overflow-hidden">
                  <div className="h-full bg-accent-primary rounded-full" style={{ width: `${(c.count / max) * 100}%` }} />
                </div>
                <div className="w-10 text-right">{c.count}</div>
              </div>
            )
          })}
        </div>
      </div>
    </div>
  )
}

// ============================================================
// 2. 操作案例列表
// ============================================================
export function AdsCasesView() {
  const [items, setItems] = useState<any[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [q, setQ] = useState('')
  const [reviewStatus, setReviewStatus] = useState('')
  const [verdict, setVerdict] = useState('')
  const [loading, setLoading] = useState(false)
  const [detail, setDetail] = useState<any>(null)
  const [meta, setMeta] = useState<any>(null)
  const [err, setErr] = useState('')

  useEffect(() => {
    getAdsMeta().then(setMeta).catch(() => {})
  }, [])

  const load = useCallback(async () => {
    setLoading(true)
    setErr('')
    try {
      const res = await getAdsCases({
        page,
        page_size: 20,
        q: q || undefined,
        review_status: reviewStatus || undefined,
        verdict: verdict || undefined,
      })
      setItems(res.items || [])
      setTotal(res.total || 0)
    } catch (e: any) {
      setErr(String(e?.message || e))
    } finally {
      setLoading(false)
    }
  }, [page, q, reviewStatus, verdict])

  useEffect(() => { load() }, [load])

  const openDetail = async (id: number) => {
    try {
      setDetail(await getAdsCase(id))
    } catch (e: any) {
      setErr(String(e?.message || e))
    }
  }

  const pages = Math.max(1, Math.ceil(total / 20))

  return (
    <div className="h-full overflow-hidden flex flex-col p-8 gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-bold text-gray-100 mr-4">操作案例</h1>
        <input
          value={q}
          onChange={(e) => { setQ(e.target.value); setPage(1) }}
          placeholder="搜索实体 / 操作码"
          className="bg-dark-800 text-gray-200 rounded-lg px-3 py-1.5 text-sm border border-dark-600 w-56"
        />
        <select value={reviewStatus} onChange={(e) => { setReviewStatus(e.target.value); setPage(1) }} className="bg-dark-800 text-gray-200 rounded-lg px-3 py-1.5 text-sm border border-dark-600">
          <option value="">全部审核状态</option>
          <option value="pending">pending</option>
          <option value="auto_approved">auto_approved</option>
          <option value="approved">approved</option>
          <option value="modified">modified</option>
          <option value="rejected">rejected</option>
        </select>
        <select value={verdict} onChange={(e) => { setVerdict(e.target.value); setPage(1) }} className="bg-dark-800 text-gray-200 rounded-lg px-3 py-1.5 text-sm border border-dark-600">
          <option value="">全部 verdict</option>
          <option value="positive">positive</option>
          <option value="negative">negative</option>
          <option value="neutral">neutral</option>
          <option value="unknown">unknown</option>
        </select>
        <span className="text-xs text-gray-500">共 {total} 条</span>
      </div>

      {err && <div className="text-accent-error text-sm">{err}</div>}

      <div className="flex-1 flex gap-4 overflow-hidden">
        <div className="flex-1 overflow-auto bg-dark-800 rounded-2xl border border-dark-600">
          <table className="w-full text-xs text-gray-300">
            <thead className="sticky top-0 bg-dark-800">
              <tr className="text-gray-500 border-b border-dark-600">
                <th className="text-left px-3 py-2 font-normal">#</th>
                <th className="text-left px-3 py-2 font-normal">日期</th>
                <th className="text-left px-3 py-2 font-normal">实体</th>
                <th className="text-left px-3 py-2 font-normal">操作</th>
                <th className="text-left px-3 py-2 font-normal">根因</th>
                <th className="text-right px-3 py-2 font-normal">conf</th>
                <th className="text-left px-3 py-2 font-normal">verdict</th>
                <th className="text-left px-3 py-2 font-normal">审核</th>
              </tr>
            </thead>
            <tbody>
              {items.map((it) => (
                <tr
                  key={it.id}
                  onClick={() => openDetail(it.id)}
                  className={`cursor-pointer border-b border-dark-700/60 hover:bg-dark-700/40 ${detail?.id === it.id ? 'bg-dark-700/60' : ''}`}
                >
                  <td className="px-3 py-2">{it.id}</td>
                  <td className="px-3 py-2">{it.stat_date}</td>
                  <td className="px-3 py-2 max-w-[220px] truncate" title={it.entity_name}>{it.entity_name || it.entity_id}</td>
                  <td className="px-3 py-2">{it.operation_type_code}</td>
                  <td className="px-3 py-2">{it.primary_cause}</td>
                  <td className="px-3 py-2 text-right">{num(it.label_confidence, 2)}</td>
                  <td className="px-3 py-2"><Badge tone={verdictTone(it.verdict)}>{it.verdict}</Badge></td>
                  <td className="px-3 py-2"><Badge tone={reviewTone(it.review_status)}>{it.review_status}</Badge></td>
                </tr>
              ))}
              {items.length === 0 && !loading && (
                <tr><td colSpan={8} className="px-3 py-8 text-center text-gray-500">暂无数据</td></tr>
              )}
            </tbody>
          </table>
        </div>

        <div className="w-[480px] flex-shrink-0 overflow-auto bg-dark-900 rounded-2xl border border-dark-600 p-4">
          {detail ? (
            <CaseDetail detail={detail} meta={meta} onReviewed={() => { load(); openDetail(detail.id) }} />
          ) : (
            <div className="text-gray-500 text-sm mt-8 text-center">点击左侧案例查看详情</div>
          )}
        </div>
      </div>

      <div className="flex items-center gap-3 text-sm text-gray-400">
        <button disabled={page <= 1} onClick={() => setPage(page - 1)} className="px-3 py-1 rounded-lg bg-dark-700 disabled:opacity-40">上一页</button>
        <span>{page} / {pages}</span>
        <button disabled={page >= pages} onClick={() => setPage(page + 1)} className="px-3 py-1 rounded-lg bg-dark-700 disabled:opacity-40">下一页</button>
      </div>
    </div>
  )
}

// ============================================================
// 3. 单案审核（待审队列）
// ============================================================
export function AdsReviewView() {
  const [queue, setQueue] = useState<any[]>([])
  const [detail, setDetail] = useState<any>(null)
  const [meta, setMeta] = useState<any>(null)
  const [err, setErr] = useState('')

  const loadQueue = useCallback(async () => {
    try {
      const res = await getAdsReviewQueue(50)
      setQueue(res.items || [])
    } catch (e: any) {
      setErr(String(e?.message || e))
    }
  }, [])

  useEffect(() => { loadQueue() }, [loadQueue])

  useEffect(() => {
    getAdsMeta().then(setMeta).catch(() => {})
  }, [])

  const select = async (id: number) => {
    try {
      setDetail(await getAdsCase(id))
    } catch (e: any) {
      setErr(String(e?.message || e))
    }
  }

  const afterReview = async () => {
    await loadQueue()
    if (detail) await select(detail.id)
  }

  return (
    <div className="h-full overflow-hidden flex flex-col p-8 gap-4">
      <div className="flex items-center gap-3">
        <h1 className="text-2xl font-bold text-gray-100">审核队列</h1>
        <span className="text-xs text-gray-500">按优先级（置信度 + 影响面 + 负面结果）排序 · 待审 {queue.length}</span>
      </div>
      {err && <div className="text-accent-error text-sm">{err}</div>}
      <div className="flex-1 flex gap-4 overflow-hidden">
        <div className="w-[380px] flex-shrink-0 overflow-auto space-y-2 pr-1">
          {queue.map((it) => (
            <button
              key={it.id}
              onClick={() => select(it.id)}
              className={`w-full text-left bg-dark-800 rounded-xl p-3 border hover:border-accent-primary/60 transition-colors ${detail?.id === it.id ? 'border-accent-primary' : 'border-dark-600'}`}
            >
              <div className="flex items-center justify-between">
                <span className="text-sm text-gray-100">#{it.id} · {it.stat_date}</span>
                <Badge tone="yellow">P {num(it.review_priority, 0)}</Badge>
              </div>
              <div className="text-xs text-gray-400 mt-1 truncate">{it.entity_name || it.entity_id}</div>
              <div className="text-xs text-gray-500 mt-1">{it.operation_type_code} · {it.primary_cause} · conf {num(it.label_confidence, 2)}</div>
              <div className="mt-1 flex gap-1">
                <Badge tone={verdictTone(it.verdict)}>{it.verdict}</Badge>
                <Badge>{it.label_source}</Badge>
              </div>
            </button>
          ))}
          {queue.length === 0 && <div className="text-gray-500 text-sm mt-8 text-center">队列为空</div>}
        </div>
        <div className="flex-1 overflow-auto bg-dark-900 rounded-2xl border border-dark-600 p-4">
          {detail ? (
            <CaseDetail detail={detail} meta={meta} onReviewed={afterReview} />
          ) : (
            <div className="text-gray-500 text-sm mt-8 text-center">选择左侧待审案例开始审核</div>
          )}
        </div>
      </div>
    </div>
  )
}

// ============================================================
// 4. Agent 评审（提案 + 7 闸门）
// ============================================================
export function AdsAgentView() {
  const [items, setItems] = useState<any[]>([])
  const [status, setStatus] = useState('')
  const [expanded, setExpanded] = useState<number | null>(null)
  const [err, setErr] = useState('')

  const load = useCallback(async () => {
    try {
      const res = await getAdsAgentProposals({ status: status || undefined, limit: 100 })
      setItems(res.items || [])
    } catch (e: any) {
      setErr(String(e?.message || e))
    }
  }, [status])

  useEffect(() => { load() }, [load])

  const feedback = async (id: number, decision: 'accepted' | 'rejected') => {
    try {
      await postAdsProposalFeedback(id, { decision })
      await load()
    } catch (e: any) {
      setErr(String(e?.message || e))
    }
  }

  return (
    <div className="h-full overflow-y-auto p-8 space-y-4">
      <div className="flex items-center gap-3">
        <h1 className="text-2xl font-bold text-gray-100">Agent 评审</h1>
        <select value={status} onChange={(e) => setStatus(e.target.value)} className="bg-dark-800 text-gray-200 rounded-lg px-3 py-1.5 text-sm border border-dark-600">
          <option value="">全部状态</option>
          <option value="shadow">shadow</option>
          <option value="blocked">blocked</option>
          <option value="proposed">proposed</option>
          <option value="approved">approved</option>
          <option value="rejected">rejected</option>
        </select>
        <span className="text-xs text-gray-500">{items.length} 条</span>
      </div>
      {err && <div className="text-accent-error text-sm">{err}</div>}

      <div className="space-y-2">
        {items.map((p) => {
          const gr = p.gate_result || {}
          const open = expanded === p.id
          return (
            <div key={p.id} className="bg-dark-800 rounded-xl border border-dark-600">
              <div className="flex items-center gap-3 p-3 cursor-pointer" onClick={() => setExpanded(open ? null : p.id)}>
                <span className="text-sm text-gray-100">#{p.id}</span>
                <Badge tone={p.status === 'shadow' ? 'indigo' : p.status === 'blocked' ? 'red' : p.status === 'approved' ? 'green' : 'gray'}>{p.status}</Badge>
                {gr.exec_mode && (
                  <Badge tone={gr.exec_mode === 'block' ? 'red' : gr.exec_mode === 'auto' ? 'green' : 'indigo'}>
                    {gr.exec_mode} · risk {gr.risk}
                  </Badge>
                )}
                <span className="text-xs text-gray-400">case #{p.case_id} · {p.case?.entity_name || p.case?.entity_id}</span>
                <span className="text-xs text-gray-300">action: {p.action?.action_type}</span>
                <span className="text-xs text-gray-500">cause: {p.diagnosis?.primary_cause}</span>
                <span className="ml-auto text-xs text-gray-400">gates {gr.passed_count ?? '-'}/{gr.total ?? '-'} · conf {num(p.confidence, 2)}</span>
              </div>
              {open && (
                <div className="border-t border-dark-600 p-4 space-y-3 text-xs">
                  <div>
                    <div className="text-gray-400 mb-1">动作</div>
                    <pre className="bg-dark-900 rounded-lg p-2 text-gray-300 overflow-auto">{JSON.stringify(p.action, null, 2)}</pre>
                  </div>
                  <div>
                    <div className="text-gray-400 mb-1">7 条闸门</div>
                    <div className="space-y-1">
                      {(gr.gates || []).map((g: any) => (
                        <div key={g.name} className="flex items-center gap-2">
                          <Badge tone={g.passed ? 'green' : 'red'}>{g.passed ? 'PASS' : 'FAIL'}</Badge>
                          <span className="text-gray-200 w-36">{g.name}</span>
                          <span className="text-gray-500">{g.reason}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                  <div>
                    <div className="text-gray-400 mb-1">缺失信息</div>
                    <div className="flex flex-wrap gap-1">
                      {(p.missing_info || []).map((m: string, i: number) => <Badge key={i} tone="yellow">{m}</Badge>)}
                      {(p.missing_info || []).length === 0 && <span className="text-gray-500">无</span>}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <button onClick={() => feedback(p.id, 'accepted')} className="px-3 py-1 rounded-lg bg-accent-success/20 text-accent-success">接受</button>
                    <button onClick={() => feedback(p.id, 'rejected')} className="px-3 py-1 rounded-lg bg-accent-error/20 text-accent-error">拒绝</button>
                    <span className="text-gray-500">feedback: {p.feedback_decision || '-'}</span>
                  </div>
                </div>
              )}
            </div>
          )
        })}
        {items.length === 0 && <div className="text-gray-500 text-sm">暂无提案（先运行 run_pipeline.py --stage agents）</div>}
      </div>
    </div>
  )
}

// ============================================================
// 5. 学习曲线
// ============================================================
const METRIC_COLORS: Record<string, string> = {
  accuracy: '#6366F1',
  precision: '#10B981',
  recall: '#F59E0B',
  f1: '#EF4444',
}

function CurveChart({ rounds }: { rounds: any[] }) {
  const metrics = ['accuracy', 'precision', 'recall', 'f1']
  const width = 760
  const height = 280
  const padL = 44
  const padR = 20
  const padT = 20
  const padB = 30
  const n = rounds.length
  const x = (i: number) => padL + (n <= 1 ? 0 : (i * (width - padL - padR)) / (n - 1))
  const y = (v: number) => height - padB - v * (height - padT - padB)
  return (
    <div>
      <svg viewBox={`0 0 ${width} ${height}`} className="w-full bg-dark-900 rounded-xl border border-dark-600">
        {[0, 0.2, 0.4, 0.6, 0.8, 1].map((g) => (
          <g key={g}>
            <line x1={padL} x2={width - padR} y1={y(g)} y2={y(g)} stroke="#252530" strokeWidth={1} />
            <text x={6} y={y(g) + 4} fill="#9ca3af" fontSize={10}>{g.toFixed(1)}</text>
          </g>
        ))}
        {metrics.map((m) => (
          <polyline
            key={m}
            fill="none"
            stroke={METRIC_COLORS[m]}
            strokeWidth={2}
            points={rounds.map((r, i) => `${x(i)},${y(Number(r.metrics?.[m] ?? 0))}`).join(' ')}
          />
        ))}
        {rounds.map((r, i) => (
          <g key={r.round_no}>
            <circle cx={x(i)} cy={height - padB} r={2} fill="#4A4A65" />
            <text x={x(i)} y={height - 8} fill="#9ca3af" fontSize={10} textAnchor="middle">R{r.round_no}</text>
          </g>
        ))}
      </svg>
      <div className="flex gap-4 mt-2 text-xs">
        {metrics.map((m) => (
          <span key={m} className="flex items-center gap-1 text-gray-300">
            <span className="inline-block w-3 h-0.5" style={{ background: METRIC_COLORS[m] }} />
            {m}
          </span>
        ))}
      </div>
    </div>
  )
}

export function AdsEvalView() {
  const [curves, setCurves] = useState<any>(null)
  const [err, setErr] = useState('')

  useEffect(() => {
    getAdsEvalCurves().then(setCurves).catch((e) => setErr(String(e?.message || e)))
  }, [])

  if (err) return <div className="p-8 text-accent-error">加载失败：{err}</div>
  if (!curves) return <div className="p-8 text-gray-400">加载中...</div>
  const rounds = curves.rounds || []

  return (
    <div className="h-full overflow-y-auto p-8 space-y-5">
      <div>
        <h1 className="text-2xl font-bold text-gray-100">学习曲线</h1>
        <p className="text-sm text-gray-400 mt-1">
          golden set：{curves.golden_set ? `${curves.golden_set.name} · n=${curves.golden_set.sample_size}` : '未创建'} · 每轮：审核员纠错 → 写理由库 → 重跑打标 → 4 指标
        </p>
      </div>

      {rounds.length === 0 ? (
        <div className="text-gray-500 text-sm">暂无评测轮次（先运行 run_pipeline.py --stage eval,curve）</div>
      ) : (
        <>
          <div className="bg-dark-800 rounded-2xl p-4 border border-dark-600">
            <CurveChart rounds={rounds} />
          </div>
          <div className="bg-dark-800 rounded-2xl border border-dark-600 overflow-auto">
            <table className="w-full text-xs text-gray-300">
              <thead>
                <tr className="text-gray-500 border-b border-dark-600">
                  <th className="text-left px-3 py-2 font-normal">round</th>
                  <th className="text-right px-3 py-2 font-normal">accuracy</th>
                  <th className="text-right px-3 py-2 font-normal">precision</th>
                  <th className="text-right px-3 py-2 font-normal">recall</th>
                  <th className="text-right px-3 py-2 font-normal">f1</th>
                </tr>
              </thead>
              <tbody>
                {rounds.map((r: any) => (
                  <tr key={r.run_id} className="border-b border-dark-700/60">
                    <td className="px-3 py-2">R{r.round_no}</td>
                    <td className="text-right px-3 py-2">{num(r.metrics?.accuracy, 4)}</td>
                    <td className="text-right px-3 py-2">{num(r.metrics?.precision, 4)}</td>
                    <td className="text-right px-3 py-2">{num(r.metrics?.recall, 4)}</td>
                    <td className="text-right px-3 py-2">{num(r.metrics?.f1, 4)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  )
}
