import { useCallback, useEffect, useMemo, useState } from 'react'
import { CalendarDays, MessageSquare, Search, Sparkles, Users2 } from 'lucide-react'
import { getAnalysisSession, getAnalysisSessions } from '../adsApi'

const TYPE_LABEL: Record<string, string> = {
  daily_chat: '日常对话',
  weekly_meeting: '周会纪要',
}

const ROLE_STYLE: Record<string, { label: string; bubble: string }> = {
  assistant: { label: 'AI 助手', bubble: 'bg-accent-primary/15 border-accent-primary/30 text-gray-100' },
  advertiser: { label: '投手', bubble: 'bg-dark-700 border-dark-600 text-gray-200' },
  manager: { label: '主管', bubble: 'bg-purple-500/10 border-purple-400/30 text-gray-100' },
  analyst: { label: '数据分析师', bubble: 'bg-emerald-500/10 border-emerald-400/30 text-gray-100' },
  system: { label: '系统', bubble: 'bg-dark-700 border-dark-600 text-gray-400' },
}

function TypeBadge({ type }: { type: string }) {
  const cls = type === 'weekly_meeting' ? 'bg-purple-500/20 text-purple-300' : 'bg-blue-500/20 text-blue-300'
  return <span className={`inline-flex items-center px-2 py-0.5 rounded-md text-[11px] ${cls}`}>{TYPE_LABEL[type] || type}</span>
}

function ParticipantChips({ participants }: { participants: any[] }) {
  if (!participants?.length) return null
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {participants.map((p, i) => (
        <span key={i} className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-dark-700 text-[11px] text-gray-300">
          {p.name}
          <span className="text-gray-500">{p.role === 'assistant' ? 'AI' : p.role}</span>
        </span>
      ))}
    </div>
  )
}

function RefsBlock({ refs }: { refs: any }) {
  if (!refs || Object.keys(refs).length === 0) return null
  return (
    <div className="mt-2 flex flex-wrap gap-1.5">
      {Object.entries(refs).map(([k, v]) => {
        let text = ''
        if (Array.isArray(v)) text = `${k}: ${v.length} 项`
        else if (v && typeof v === 'object') text = `${k}: ${JSON.stringify(v).slice(0, 60)}${JSON.stringify(v).length > 60 ? '…' : ''}`
        else text = `${k}: ${String(v)}`
        return (
          <span key={k} className="px-2 py-0.5 rounded bg-dark-800 border border-dark-600 text-[11px] text-gray-400" title={JSON.stringify(v)}>
            {text}
          </span>
        )
      })}
    </div>
  )
}

export default function AdsAnalysisView() {
  const [type, setType] = useState<string>('')
  const [q, setQ] = useState('')
  const [loading, setLoading] = useState(false)
  const [sessions, setSessions] = useState<any[]>([])
  const [total, setTotal] = useState(0)
  const [byType, setByType] = useState<Record<string, number>>({})
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [detail, setDetail] = useState<any>(null)
  const [detailLoading, setDetailLoading] = useState(false)

  const loadSessions = useCallback(async () => {
    setLoading(true)
    try {
      const data = await getAnalysisSessions({ session_type: type || undefined, q: q || undefined, page_size: 100 })
      setSessions(data.items || [])
      setTotal(data.total || 0)
      setByType(data.by_type || {})
      setSelectedId((prev) => {
        if (prev && (data.items || []).some((s: any) => s.id === prev)) return prev
        return data.items?.length ? data.items[0].id : null
      })
    } finally {
      setLoading(false)
    }
  }, [q, type])

  useEffect(() => {
    loadSessions()
  }, [loadSessions])

  useEffect(() => {
    if (selectedId == null) {
      setDetail(null)
      return
    }
    let cancelled = false
    setDetailLoading(true)
    getAnalysisSession(selectedId)
      .then((data) => {
        if (!cancelled) setDetail(data)
      })
      .catch(() => {
        if (!cancelled) setDetail(null)
      })
      .finally(() => {
        if (!cancelled) setDetailLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [selectedId])

  const typeChips = useMemo(
    () => [
      { key: '', label: '全部', count: total },
      { key: 'daily_chat', label: '日常对话', count: byType.daily_chat || 0 },
      { key: 'weekly_meeting', label: '周会纪要', count: byType.weekly_meeting || 0 },
    ],
    [byType, total],
  )

  return (
    <div className="flex h-full w-full overflow-hidden">
      {/* 左：分析会话列表 */}
      <aside className="w-[360px] flex-shrink-0 border-r border-dark-600 bg-dark-900 flex flex-col overflow-hidden">
        <div className="p-4 border-b border-dark-600">
          <div className="flex items-center justify-between mb-3">
            <h1 className="text-lg font-semibold bg-gradient-to-r from-accent-primary to-accent-secondary bg-clip-text text-transparent">
              广告分析对话
            </h1>
            <span className="text-xs text-gray-500">{total} 条</span>
          </div>
          <div className="relative mb-3">
            <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-500" />
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="搜索产品 / 结论…"
              className="w-full bg-dark-800 border border-dark-600 rounded-lg pl-9 pr-3 py-2 text-sm text-gray-200 placeholder:text-gray-500 focus:outline-none focus:border-accent-primary/50"
            />
          </div>
          <div className="flex items-center gap-2">
            {typeChips.map((c) => (
              <button
                key={c.key}
                onClick={() => setType(c.key)}
                className={`px-2.5 py-1 rounded-md text-xs transition ${
                  type === c.key ? 'bg-accent-primary/20 text-accent-primary' : 'bg-dark-800 text-gray-400 hover:text-gray-200'
                }`}
              >
                {c.label} {c.count}
              </button>
            ))}
          </div>
        </div>

        <div className="flex-1 overflow-y-auto">
          {loading && <div className="p-4 text-sm text-gray-500">加载中…</div>}
          {!loading && sessions.length === 0 && <div className="p-4 text-sm text-gray-500">暂无数据</div>}
          {sessions.map((s) => (
            <button
              key={s.id}
              onClick={() => setSelectedId(s.id)}
              className={`w-full text-left px-4 py-3 border-b border-dark-700 transition ${
                selectedId === s.id ? 'bg-accent-primary/10' : 'hover:bg-dark-800/60'
              }`}
            >
              <div className="flex items-center justify-between gap-2 mb-1">
                <div className="flex items-center gap-1.5 min-w-0">
                  <TypeBadge type={s.session_type} />
                  <span className="text-sm text-gray-200 truncate">{s.product_name}</span>
                </div>
                <span className="text-[11px] text-gray-500 flex-shrink-0">{s.analysis_date}</span>
              </div>
              <div className="text-xs text-gray-400 line-clamp-2">{s.conclusion}</div>
              <div className="mt-1.5 flex items-center gap-2 text-[11px] text-gray-500">
                <span>{s.sku}</span>
                <span>·</span>
                <span>{s.account_name}</span>
                <span>·</span>
                <span>{s.message_count} 条消息</span>
              </div>
            </button>
          ))}
        </div>
      </aside>

      {/* 右：会话详情 */}
      <main className="flex-1 min-w-0 flex flex-col overflow-hidden bg-dark-950">
        {!detail && !detailLoading && (
          <div className="flex-1 flex items-center justify-center text-sm text-gray-500">← 选择左侧一条分析记录查看详情</div>
        )}
        {detailLoading && <div className="p-6 text-sm text-gray-500">加载中…</div>}
        {detail && (
          <>
            <header className="px-6 py-4 border-b border-dark-600 bg-dark-900/60">
              <div className="flex items-start justify-between gap-4">
                <div className="min-w-0">
                  <div className="flex items-center gap-2 mb-1">
                    <TypeBadge type={detail.session_type} />
                    <h2 className="text-lg font-semibold text-white truncate">{detail.title}</h2>
                  </div>
                  <div className="flex flex-wrap items-center gap-3 text-xs text-gray-400">
                    <span className="inline-flex items-center gap-1">
                      <CalendarDays size={13} /> {detail.analysis_date}
                    </span>
                    <span className="inline-flex items-center gap-1">
                      <Users2 size={13} /> {detail.account_name}
                    </span>
                    <span className="inline-flex items-center gap-1">
                      <MessageSquare size={13} /> {detail.messages?.length ?? 0} 条消息
                    </span>
                    <span>{detail.sku}</span>
                  </div>
                  <div className="mt-2 flex flex-wrap items-center gap-1.5">
                    {(detail.tags || []).map((t: string, i: number) => (
                      <span key={i} className="px-2 py-0.5 rounded bg-dark-700 text-[11px] text-gray-300">
                        {t}
                      </span>
                    ))}
                  </div>
                </div>
                <div className="text-right flex-shrink-0">
                  <div className="text-[11px] text-gray-500 mb-1">参与人</div>
                  <ParticipantChips participants={detail.participants || []} />
                </div>
              </div>
            </header>

            <div className="px-6 py-4 border-b border-dark-600 bg-dark-900/30">
              <div className="flex items-start gap-2">
                <Sparkles size={16} className="text-accent-primary mt-0.5 flex-shrink-0" />
                <div>
                  <div className="text-xs text-gray-500 mb-1">会话结论</div>
                  <div className="text-sm text-gray-200 leading-relaxed">{detail.conclusion}</div>
                  {detail.product_analysis && (
                    <div className="mt-2 text-xs text-gray-400">
                      关联产品分析 #{detail.product_analysis.id} · 审核状态 {detail.product_analysis.review_status}
                      {detail.product_analysis.correctness ? ` · 正确性 ${detail.product_analysis.correctness}` : ''}
                    </div>
                  )}
                </div>
              </div>
            </div>

            <div className="flex-1 overflow-y-auto px-6 py-4 space-y-4">
              {(detail.messages || []).map((m: any) => {
                const style = ROLE_STYLE[m.role] || ROLE_STYLE.system
                const isAssistant = m.role === 'assistant'
                return (
                  <div key={m.id ?? m.seq} className={`flex ${isAssistant ? '' : 'justify-end'}`}>
                    <div className={`max-w-[78%] rounded-xl border px-4 py-3 ${style.bubble}`}>
                      <div className="text-[11px] text-gray-400 mb-1">
                        {m.speaker} · {style.label}
                      </div>
                      <div className="text-sm leading-relaxed whitespace-pre-wrap">{m.content}</div>
                      <RefsBlock refs={m.refs} />
                    </div>
                  </div>
                )
              })}
            </div>
          </>
        )}
      </main>
    </div>
  )
}
