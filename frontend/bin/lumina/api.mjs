// Talking to the Lumina server. Every failure becomes an ApiError with a
// message that says what to do next.

export class ApiError extends Error {
  constructor(message, status = 0, hint = '') {
    super(message)
    this.status = status
    this.hint = hint
  }
}

const HINTS = {
  401: 'Your token is invalid, expired or revoked. Run `lumina login` to add a new one.',
  403: 'Your role in this workspace may not allow this (reviews need the editor role).',
  409: 'Ask a workspace owner to set up a model in Settings → AI models, or review offline with --local.',
  413: 'Review fewer files at a time, or narrow the paths.',
  429: 'You hit a rate limit. Wait a minute and try again.',
}

export function client(config, { timeoutMs = 300_000 } = {}) {
  const base = config.server

  async function request(method, path, body) {
    const headers = { Accept: 'application/json', 'User-Agent': 'lumina-cli/3' }
    if (config.token) headers.Authorization = `Bearer ${config.token}`
    if (body !== undefined) headers['Content-Type'] = 'application/json'
    let res
    try {
      res = await fetch(base + path, {
        method, headers, body: body === undefined ? undefined : JSON.stringify(body),
        signal: AbortSignal.timeout(timeoutMs),
      })
    } catch (err) {
      if (err?.name === 'TimeoutError') throw new ApiError(`The server did not answer within ${timeoutMs / 1000}s.`)
      throw new ApiError(`Can't reach the Lumina server at ${base}.`, 0,
        'Is the backend running? Change the address with `lumina config set server <url>`.')
    }
    if (res.status === 204) return null
    const text = await res.text()
    let data = null
    try {
      data = text ? JSON.parse(text) : null
    } catch {
      data = null
    }
    if (!res.ok) {
      const detail = typeof data?.detail === 'string' ? data.detail
        : Array.isArray(data?.detail) ? data.detail.map(d => d.msg).join('; ')
        : text.slice(0, 200) || res.statusText
      throw new ApiError(detail, res.status, HINTS[res.status] || '')
    }
    return data
  }

  return {
    base,
    health: () => request('GET', '/api/py/health'),
    status: () => request('GET', '/api/v1/review/status'),
    workspace: () => request('GET', '/api/py/workspaces/current'),
    startReview: body => request('POST', '/api/v1/review/cli', body),
    sendToolResults: (sessionId, results) =>
      request('POST', '/api/v1/review/tool_result', { session_id: sessionId, results }),
    history: limit => request('GET', `/api/v1/review/history?limit=${limit}`),
    historyItem: id => request('GET', `/api/v1/review/history/${encodeURIComponent(id)}`),
    revokeCurrent: () => request('DELETE', '/api/py/tokens/current'),
  }
}
