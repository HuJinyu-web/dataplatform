import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  createImportConnection,
  deleteImportConnection,
  getImportAccounts,
  getImportConnections,
  getImportOverview,
  getImportRecords,
  syncImportConnection,
} from '../adsApi'

type Platform = 'amazon_ads' | 'google_ads'

const PLATFORM_LABEL: Record<string, string> = {
  amazon_ads: '亚马逊广告 API',
  google_ads: 'Google Ads API',
}

const CREDENTIAL_FIELDS: Record<Platform, { key: string; label: string; placeholder: string; secret?: boolean }[]> = {
  amazon_ads: [
    { key: 'client_id', label: 'Client ID', placeholder: 'amzn1.application-oa2-client.xxxx' },
    { key: 'client_secret', label: 'Client Secret', placeholder: 'amzn1.oa2-cs.v1.xxxx', secret: true },
    { key: 'refresh_token', label: 'Refresh Token', placeholder: 'Atzr|xxxx', secret: true },
  ],
  google_ads: [
    { key: 'developer_token', label: 'Developer Token', placeholder: '开发者令牌', secret: true },
    { key: 'client_id', label: 'Client ID', placeholder: 'xxxx.apps.googleusercontent.com' },
    { key: 'client_secret', label: 'Client Secret', placeholder: 'GOCSPX-xxxx', secret: true },
    { key: 'refresh_token', label: 'Refresh Token', placeholder: '1//xxxx', secret: true },
    { key: 'login_customer_id', label: 'Login Customer ID', placeholder: '1234567890' },
  ],
}

const REGION_OPTIONS: Record<Platform, string[]> = {
  amazon_ads: ['NA', 'EU', 'FE'],
  google_ads: ['US', 'UK', 'DE', 'JP'],
}

const num = (v: any, d = 2) => (v == null ? '-' : Number(v).toFixed(d))

function verdictColor(v: string) {
  if (v === 'positive') return '#10B981'
  if (v === 'negative') return '#EF4444'
  if (v === 'neutral') return '#F59E0B'
  return '#6B7280'
}

function barList(data: { label: string; value: number; color?: string }[], maxBars = 8) {
  const max = Math.max(1, ...data.map((d) => d.value))
  return data.slice(0, maxBars).map((d) => ({ ...d, pct: (d.value / max) * 100 }))
}

function DailyChart({ data }: { data: { date: string; count: number }[] }) {
  if (!data.length) return <div className="text-xs text-gray-500">暂无数据</div>
  const w = 720
  const h = 200
  const padL = 34
  const padB = 26
  const padT = 12
  const padR = 12
  const max = Math.max(1, ...data.map((d) => d.count))
  const n = data.length
  const x = (i: number) => padL + (n <= 1 ? 0 : (i * (w - padL - padR)) / (n - 1))
  const y = (v: number) => h - padB - (v / max) * (h - padT - padB)
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="w-full bg-dark-900 rounded-xl border border-dark-600">
      {[0, 0.5, 1].map((g) => (
        <line key={g} x1={padL} x2={w - padR} y1={y(max * g)} y2={y(max * g)} stroke="#252530" strokeWidth={1} />
      ))}
      <polyline
        fill="none"
        stroke="#6366F1"
        strokeWidth={2}
        points={data.map((d, i) => `${x(i)},${y(d.count)}`).join(' ')}
      />
      {data.map((d, i) => (
        <circle key={d.date} cx={x(i)} cy={y(d.count)} r={2} fill="#6366F1" />
      ))}
      {data.map((d, i) =>
        i % Math.max(1, Math.ceil(n / 8)) === 0 ? (
          <text key={`t-${d.date}`} x={x(i)} y={h - 8} fill="#9ca3af" fontSize={9} textAnchor="middle">
            {d.date?.slice(5)}
          </text>
        ) : null,
      )}
      <text x={4} y={y(max) + 4} fill="#9ca3af" fontSize={9}>{max}</text>
      <text x={4} y={y(0) + 4} fill="#9ca3af" fontSize={9}>0</text>
    </svg>
  )
}

function Bars({ items }: { items: { label: string; value: number; color?: string }[] }) {
  const bars = barList(items)
  if (!bars.length) return <div className="text-xs text-gray-500">暂无数据</div>
  return (
    <div className="space-y-1.5">
      {bars.map((b) => (
        <div key={b.label} className="flex items-center gap-2 text-xs text-gray-300">
          <div className="w-28 truncate" title={b.label}>{b.label || '-'}</div>
          <div className="flex-1 h-2 bg-dark-700 rounded-full overflow-hidden">
            <div className="h-full rounded-full" style={{ width: `${b.pct}%`, background: b.color || '#6366F1' }} />
          </div>
          <div className="w-10 text-right text-gray-400">{b.value}</div>
        </div>
      ))}
    </div>
  )
}

export function AdsImportView() {
  const [connections, setConnections] = useState<any[]>([])
  const [accounts, setAccounts] = useState<any[]>([])
  const [activeId, setActiveId] = useState<number | null>(null)
  const [overview, setOverview] = useState<any>(null)
  const [records, setRecords] = useState<any[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [family, setFamily] = useState('')
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  const [showForm, setShowForm] = useState(true)

  // 表单状态
  const [platform, setPlatform] = useState<Platform>('amazon_ads')
  const [label, setLabel] = useState('')
  const [accountId, setAccountId] = useState('')
  const [region, setRegion] = useState('NA')
  const [customerId, setCustomerId] = useState('')
  const [days, setDays] = useState(30)
  const [creds, setCreds] = useState<Record<string, string>>({})

  const fields = CREDENTIAL_FIELDS[platform]

  const loadConnections = useCallback(async () => {
    try {
      const rows = await getImportConnections()
      setConnections(rows || [])
      if (activeId == null && rows?.length) setActiveId(rows[0].id)
    } catch (e: any) {
      setErr(String(e?.response?.data?.detail || e?.message || e))
    }
  }, [activeId])

  const loadData = useCallback(async () => {
    try {
      const [ov, rec] = await Promise.all([
        getImportOverview(activeId ?? undefined),
        getImportRecords({ connection_id: activeId ?? undefined, family: family || undefined, page, page_size: 20 }),
      ])
      setOverview(ov)
      setRecords(rec.items || [])
      setTotal(rec.total || 0)
    } catch (e: any) {
      setErr(String(e?.response?.data?.detail || e?.message || e))
    }
  }, [activeId, family, page])

  useEffect(() => {
    loadConnections()
    getImportAccounts().then((r) => setAccounts(r || [])).catch(() => {})
  }, [loadConnections])

  useEffect(() => {
    loadData()
  }, [loadData])

  const submit = async () => {
    if (!label.trim()) { setMsg('请填写账户备注'); return }
    setBusy(true)
    setMsg('')
    setErr('')
    try {
      const conn = await createImportConnection({
        platform,
        label: label.trim(),
        account_id: accountId || undefined,
        region: region || undefined,
        credentials: creds,
        customer_id: customerId || undefined,
      })
      setMsg('授权已保存（凭证脱敏存储），正在拉取操作记录…')
      await syncImportConnection(conn.id, { mode: 'demo', days })
      setLabel('')
      setAccountId('')
      setCreds({})
      await loadConnections()
      setActiveId(conn.id)
      await loadData()
      setMsg('拉取完成，图表已更新')
      setShowForm(false)
    } catch (e: any) {
      setMsg('失败：' + String(e?.response?.data?.detail || e?.message || e))
    } finally {
      setBusy(false)
    }
  }

  const sync = async (id: number) => {
    setBusy(true)
    setMsg('')
    try {
      const res = await syncImportConnection(id, { mode: 'demo', days })
      setMsg(`拉取完成：新增 ${res.records} 条操作记录（近 ${res.days} 天）`)
      setActiveId(id)
      await loadConnections()
      await loadData()
    } catch (e: any) {
      setMsg('拉取失败：' + String(e?.response?.data?.detail || e?.message || e))
    } finally {
      setBusy(false)
    }
  }

  const remove = async (id: number) => {
    setBusy(true)
    try {
      await deleteImportConnection(id)
      if (activeId === id) setActiveId(null)
      await loadConnections()
      setOverview(null)
      setRecords([])
      setTotal(0)
    } catch (e: any) {
      setErr(String(e?.response?.data?.detail || e?.message || e))
    } finally {
      setBusy(false)
    }
  }

  const familyOptions = useMemo(() => (overview?.by_family || []).map((f: any) => f.family), [overview])
  const pages = Math.max(1, Math.ceil(total / 20))

  return (
    <div className="h-full overflow-y-auto p-8 space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-bold text-gray-100">接口导入</h1>
        <span className="text-xs text-gray-500">
          填写商家后台授权 → 拉取操作记录 → 图表查看（凭证脱敏存储，不保存明文密钥）
        </span>
        <button
          onClick={() => setShowForm((v) => !v)}
          className="ml-auto px-3 py-1.5 text-sm rounded-lg bg-dark-700 text-gray-200 border border-dark-600"
        >
          {showForm ? '收起授权表单' : '新增授权账号'}
        </button>
      </div>

      {err && <div className="text-accent-error text-sm">{err}</div>}
      {msg && <div className="text-sm text-accent-primary">{msg}</div>}

      {showForm && (
        <div className="bg-dark-800 rounded-2xl p-5 border border-dark-600 space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <label className="text-xs text-gray-400 space-y-1">
              <div>接口平台</div>
              <select
                value={platform}
                onChange={(e) => { setPlatform(e.target.value as Platform); setRegion(REGION_OPTIONS[e.target.value as Platform][0]); setCreds({}) }}
                className="w-full bg-dark-700 text-gray-200 rounded-lg px-3 py-2 border border-dark-600 text-sm"
              >
                <option value="amazon_ads">亚马逊广告 API（Amazon Ads）</option>
                <option value="google_ads">Google Ads API</option>
              </select>
            </label>
            <label className="text-xs text-gray-400 space-y-1">
              <div>账户备注</div>
              <input
                value={label}
                onChange={(e) => setLabel(e.target.value)}
                placeholder="例如 NorthStar US 主账号"
                className="w-full bg-dark-700 text-gray-200 rounded-lg px-3 py-2 border border-dark-600 text-sm"
              />
            </label>
            <label className="text-xs text-gray-400 space-y-1">
              <div>{platform === 'amazon_ads' ? 'Profile ID' : '客户 ID'}</div>
              <input
                value={accountId}
                onChange={(e) => setAccountId(e.target.value)}
                placeholder={platform === 'amazon_ads' ? '亚马逊广告 Profile ID' : '1234567890'}
                className="w-full bg-dark-700 text-gray-200 rounded-lg px-3 py-2 border border-dark-600 text-sm"
              />
            </label>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {fields.map((f) => (
              <label key={f.key} className="text-xs text-gray-400 space-y-1">
                <div>{f.label}</div>
                <input
                  type={f.secret ? 'password' : 'text'}
                  value={creds[f.key] || ''}
                  onChange={(e) => setCreds((prev) => ({ ...prev, [f.key]: e.target.value }))}
                  placeholder={f.placeholder}
                  className="w-full bg-dark-700 text-gray-200 rounded-lg px-3 py-2 border border-dark-600 text-sm"
                />
              </label>
            ))}
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <label className="text-xs text-gray-400 space-y-1">
              <div>区域</div>
              <select
                value={region}
                onChange={(e) => setRegion(e.target.value)}
                className="w-full bg-dark-700 text-gray-200 rounded-lg px-3 py-2 border border-dark-600 text-sm"
              >
                {REGION_OPTIONS[platform].map((r) => <option key={r} value={r}>{r}</option>)}
              </select>
            </label>
            <label className="text-xs text-gray-400 space-y-1">
              <div>绑定本地账户（演示模式拉取用）</div>
              <select
                value={customerId}
                onChange={(e) => setCustomerId(e.target.value)}
                className="w-full bg-dark-700 text-gray-200 rounded-lg px-3 py-2 border border-dark-600 text-sm"
              >
                <option value="">不绑定</option>
                {accounts.map((a) => (
                  <option key={a.customer_id} value={a.customer_id}>{a.name}（{a.customer_id}）</option>
                ))}
              </select>
            </label>
            <label className="text-xs text-gray-400 space-y-1">
              <div>拉取最近天数</div>
              <input
                type="number"
                min={1}
                max={180}
                value={days}
                onChange={(e) => setDays(Number(e.target.value) || 30)}
                className="w-full bg-dark-700 text-gray-200 rounded-lg px-3 py-2 border border-dark-600 text-sm"
              />
            </label>
          </div>

          <div className="flex items-center gap-3">
            <button
              onClick={submit}
              disabled={busy}
              className="px-4 py-1.5 rounded-lg bg-accent-primary text-white text-sm disabled:opacity-50"
            >
              {busy ? '处理中…' : '保存授权并拉取'}
            </button>
            <span className="text-xs text-gray-500">
              演示模式：未接入真实凭证时，会从已绑定的本地账户抽取同构操作记录；真实接入需实现对应平台连接器。
            </span>
          </div>
        </div>
      )}

      {/* 连接列表 */}
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
        {(connections || []).map((c) => (
          <div
            key={c.id}
            className={`bg-dark-800 rounded-2xl p-4 border ${activeId === c.id ? 'border-accent-primary' : 'border-dark-600'}`}
          >
            <div className="flex items-center gap-2">
              <span className="text-sm text-gray-100 font-medium truncate" title={c.label}>{c.label}</span>
              <span className={`text-[10px] px-2 py-0.5 rounded-md ${c.status === 'connected' ? 'bg-accent-success/20 text-accent-success' : c.status === 'error' ? 'bg-accent-error/20 text-accent-error' : 'bg-dark-600 text-gray-300'}`}>
                {c.status}
              </span>
            </div>
            <div className="text-xs text-gray-400 mt-1">{PLATFORM_LABEL[c.platform] || c.platform} · {c.region || '-'} · {c.account_id || '-'}</div>
            <div className="text-xs text-gray-500 mt-1 truncate">
              {Object.entries(c.credentials_masked || {}).map(([k, v]) => `${k}: ${v}`).join(' · ') || '未填写凭证'}
            </div>
            <div className="text-xs text-gray-500 mt-1">
              绑定账户 {c.customer_id || '-'} · 拉取 {c.stats?.records ?? 0} 条 · 次 {c.sync_count ?? 0}
            </div>
            <div className="text-[11px] text-gray-600 mt-1">上次同步 {c.last_sync_at ? c.last_sync_at.replace('T', ' ').slice(0, 19) : '从未'}</div>
            <div className="flex items-center gap-2 mt-3">
              <button onClick={() => sync(c.id)} disabled={busy} className="px-3 py-1 rounded-lg bg-accent-primary/20 text-accent-primary text-xs disabled:opacity-50">
                拉取数据
              </button>
              <button onClick={() => { setActiveId(c.id); setPage(1) }} className="px-3 py-1 rounded-lg bg-dark-700 text-gray-300 text-xs">
                查看图表
              </button>
              <button onClick={() => remove(c.id)} disabled={busy} className="ml-auto px-3 py-1 rounded-lg bg-accent-error/20 text-accent-error text-xs disabled:opacity-50">
                删除
              </button>
            </div>
          </div>
        ))}
        {connections.length === 0 && (
          <div className="text-sm text-gray-500">还没有授权账号，先在上方填写商家后台授权信息。</div>
        )}
      </div>

      {/* 图表 */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="bg-dark-800 rounded-2xl p-4 border border-dark-600">
          <div className="text-sm text-gray-200 mb-2">每日操作数 {activeId ? `（连接 #${activeId}）` : '（全部连接）'}</div>
          <DailyChart data={overview?.by_day || []} />
        </div>
        <div className="bg-dark-800 rounded-2xl p-4 border border-dark-600 grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <div className="text-sm text-gray-200 mb-2">动作族分布</div>
            <Bars items={(overview?.by_family || []).map((f: any) => ({ label: f.family, value: f.count }))} />
          </div>
          <div>
            <div className="text-sm text-gray-200 mb-2">方向分布</div>
            <Bars items={(overview?.by_direction || []).map((d: any) => ({ label: d.direction, value: d.count }))} />
          </div>
          <div>
            <div className="text-sm text-gray-200 mb-2">效果 verdict</div>
            <Bars items={(overview?.by_verdict || []).map((v: any) => ({ label: v.verdict, value: v.count, color: verdictColor(v.verdict) }))} />
          </div>
          <div>
            <div className="text-sm text-gray-200 mb-2">账户分布</div>
            <Bars items={(overview?.by_account || []).map((a: any) => ({ label: a.account, value: a.count }))} />
          </div>
        </div>
      </div>

      {/* 记录表 */}
      <div className="bg-dark-800 rounded-2xl border border-dark-600">
        <div className="flex flex-wrap items-center gap-3 p-4">
          <div className="text-sm text-gray-200">拉取到的操作记录</div>
          <span className="text-xs text-gray-500">共 {total} 条</span>
          <select
            value={family}
            onChange={(e) => { setFamily(e.target.value); setPage(1) }}
            className="bg-dark-700 text-gray-200 rounded-lg px-3 py-1.5 text-sm border border-dark-600"
          >
            <option value="">全部动作族</option>
            {familyOptions.map((f: string) => <option key={f} value={f}>{f}</option>)}
          </select>
        </div>
        <div className="overflow-auto">
          <table className="w-full text-xs text-gray-300">
            <thead>
              <tr className="text-gray-500 border-y border-dark-600">
                <th className="text-left px-3 py-2 font-normal">日期</th>
                <th className="text-left px-3 py-2 font-normal">账户</th>
                <th className="text-left px-3 py-2 font-normal">实体</th>
                <th className="text-left px-3 py-2 font-normal">操作</th>
                <th className="text-left px-3 py-2 font-normal">动作族/方向</th>
                <th className="text-left px-3 py-2 font-normal">变更</th>
                <th className="text-left px-3 py-2 font-normal">verdict</th>
              </tr>
            </thead>
            <tbody>
              {records.map((r) => (
                <tr key={r.id} className="border-b border-dark-700/60">
                  <td className="px-3 py-2">{r.stat_date}</td>
                  <td className="px-3 py-2 max-w-[140px] truncate" title={r.account_name}>{r.account_name || r.account_id}</td>
                  <td className="px-3 py-2 max-w-[200px] truncate" title={r.entity_name}>{r.entity_name || r.entity_id}</td>
                  <td className="px-3 py-2">{r.operation_type_code}</td>
                  <td className="px-3 py-2">{r.op_family} / {r.op_direction}</td>
                  <td className="px-3 py-2 max-w-[240px] truncate" title={r.change_summary}>{r.change_summary}</td>
                  <td className="px-3 py-2" style={{ color: verdictColor(r.verdict) }}>{r.verdict}</td>
                </tr>
              ))}
              {records.length === 0 && (
                <tr><td colSpan={7} className="px-3 py-8 text-center text-gray-500">暂无记录，先填写授权并点击「拉取数据」</td></tr>
              )}
            </tbody>
          </table>
        </div>
        <div className="flex items-center gap-3 text-sm text-gray-400 p-3">
          <button disabled={page <= 1} onClick={() => setPage(page - 1)} className="px-3 py-1 rounded-lg bg-dark-700 disabled:opacity-40">上一页</button>
          <span>{page} / {pages}</span>
          <button disabled={page >= pages} onClick={() => setPage(page + 1)} className="px-3 py-1 rounded-lg bg-dark-700 disabled:opacity-40">下一页</button>
          <span className="ml-auto text-xs text-gray-500">花费影响（已导入记录）：{num(overview?.cost_delta_usd, 2)} USD</span>
        </div>
      </div>
    </div>
  )
}

export default AdsImportView
