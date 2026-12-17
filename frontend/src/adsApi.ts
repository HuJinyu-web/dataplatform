import axios from 'axios'

const adsApi = axios.create({ baseURL: '/api', timeout: 60000 })

adsApi.interceptors.request.use((config: any) => {
  const token = localStorage.getItem('access_token')
  if (token) {
    config.headers = { ...(config.headers || {}), Authorization: `Bearer ${token}` }
  }
  return config
})

export async function getAdsMeta(): Promise<any> {
  const { data } = await adsApi.get('/ads/meta')
  return data
}

export async function getAdsOverview(): Promise<any> {
  const { data } = await adsApi.get('/ads/overview')
  return data
}

export async function getAdsCases(params: {
  page?: number
  page_size?: number
  review_status?: string
  verdict?: string
  cause?: string
  q?: string
}): Promise<any> {
  const { data } = await adsApi.get('/ads/cases', { params })
  return data
}

export async function getAdsCase(id: number): Promise<any> {
  const { data } = await adsApi.get(`/ads/cases/${id}`)
  return data
}

export async function getAdsReviewQueue(limit = 30): Promise<any> {
  const { data } = await adsApi.get('/ads/review/queue', { params: { limit } })
  return data
}

export async function submitAdsReview(id: number, payload: any): Promise<any> {
  const { data } = await adsApi.post(`/ads/cases/${id}/review`, payload)
  return data
}

export async function getAdsAgentProposals(params?: { status?: string; limit?: number }): Promise<any> {
  const { data } = await adsApi.get('/ads/agent/proposals', { params })
  return data
}

export async function postAdsProposalFeedback(id: number, payload: any): Promise<any> {
  const { data } = await adsApi.post(`/ads/agent/proposals/${id}/feedback`, payload)
  return data
}

export async function getAdsEvalCurves(): Promise<any> {
  const { data } = await adsApi.get('/ads/eval/curves')
  return data
}

export async function getAdsShadowSummary(sampleLimit = 20): Promise<any> {
  const { data } = await adsApi.get('/ads/shadow/summary', { params: { sample_limit: sampleLimit } })
  return data
}

export async function getAdsPlaybooks(): Promise<any> {
  const { data } = await adsApi.get('/ads/playbooks')
  return data
}

// ---------------- 接口导入（商家后台授权 → 拉取操作记录 → 图表） ----------------

export async function getImportConnections(): Promise<any> {
  const { data } = await adsApi.get('/ads/import/connections')
  return data
}

export async function createImportConnection(payload: {
  platform: string
  label: string
  account_id?: string
  region?: string
  credentials?: Record<string, string>
  customer_id?: string
}): Promise<any> {
  const { data } = await adsApi.post('/ads/import/connections', payload)
  return data
}

export async function deleteImportConnection(id: number): Promise<any> {
  const { data } = await adsApi.delete(`/ads/import/connections/${id}`)
  return data
}

export async function getImportAccounts(): Promise<any> {
  const { data } = await adsApi.get('/ads/import/accounts')
  return data
}

export async function syncImportConnection(id: number, payload?: { mode?: string; days?: number }): Promise<any> {
  const { data } = await adsApi.post(`/ads/import/connections/${id}/sync`, payload || { mode: 'demo', days: 30 })
  return data
}

export async function getImportOverview(connectionId?: number): Promise<any> {
  const { data } = await adsApi.get('/ads/import/overview', {
    params: connectionId ? { connection_id: connectionId } : undefined,
  })
  return data
}

export async function getImportRecords(params?: {
  connection_id?: number
  family?: string
  direction?: string
  verdict?: string
  page?: number
  page_size?: number
}): Promise<any> {
  const { data } = await adsApi.get('/ads/import/records', { params })
  return data
}

// ---------------- AI 广告投放助手 · 分析会话 / 产品分析审核 / 会议记录 ----------------

export async function getAnalysisSessions(params?: {
  session_type?: string
  sku?: string
  q?: string
  page?: number
  page_size?: number
}): Promise<any> {
  const { data } = await adsApi.get('/ads/analysis/sessions', { params })
  return data
}

export async function getAnalysisSession(id: number): Promise<any> {
  const { data } = await adsApi.get(`/ads/analysis/sessions/${id}`)
  return data
}

export async function getProductAnalyses(params?: {
  review_status?: string
  correctness?: string
  value_rating?: string
  q?: string
  page?: number
  page_size?: number
}): Promise<any> {
  const { data } = await adsApi.get('/ads/product-analyses', { params })
  return data
}

export async function getProductAnalysis(id: number): Promise<any> {
  const { data } = await adsApi.get(`/ads/product-analyses/${id}`)
  return data
}

export async function getProductAnalysisSummary(): Promise<any> {
  const { data } = await adsApi.get('/ads/product-analyses/summary')
  return data
}

export async function submitProductAnalysisReview(id: number, payload: any): Promise<any> {
  const { data } = await adsApi.post(`/ads/product-analyses/${id}/review`, payload)
  return data
}

export async function getMeetingRecords(): Promise<any> {
  const { data } = await adsApi.get('/ads/meeting-records')
  return data
}

export async function getMeetingRecord(id: number): Promise<any> {
  const { data } = await adsApi.get(`/ads/meeting-records/${id}`)
  return data
}

export async function uploadMeetingRecord(form: FormData): Promise<any> {
  const { data } = await adsApi.post('/ads/meeting-records', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return data
}

export async function deleteMeetingRecord(id: number): Promise<any> {
  const { data } = await adsApi.delete(`/ads/meeting-records/${id}`)
  return data
}
