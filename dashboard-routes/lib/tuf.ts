import 'server-only'
import { readFile } from 'node:fs/promises'

const noStore = { 'Cache-Control': 'no-store' }

export function errorResponse(message: string, status: number) {
  return Response.json({ error: message }, { status, headers: noStore })
}

// These routes are for a dashboard listening on 127.0.0.1 on this PC.
export function localRequest(request: Request) {
  const host = request.headers.get('host')?.toLowerCase()
  if (!host || !/^(127\.0\.0\.1|localhost)(:\d+)?$/.test(host)) return false
  if (request.headers.get('sec-fetch-site') === 'cross-site') return false
  const origin = request.headers.get('origin')
  if (!origin && request.method === 'GET') return true
  return origin === 'http://' + host
}

async function agentToken() {
  let token = process.env.TUF_TOKEN
  if (!token) {
    const file = process.env.TUF_AGENT_ENV_FILE ?? `${process.env.LOCALAPPDATA}\\TUF\\private\\agent.env`
    token = /^TUF_TOKEN=([a-f0-9]{64})$/.exec((await readFile(file, 'utf8')).trim())?.[1]
  }
  if (!token || !/^[a-f0-9]{64}$/.test(token)) throw new Error('Missing local agent credential')
  return token
}

export async function agentRequest(path: 'status' | 'chat', prompt?: string) {
  let token: string
  try {
    token = await agentToken()
  } catch {
    return errorResponse('Configure the server-side TUF agent credential.', 503)
  }
  try {
    const response = await fetch('http://127.0.0.1:8765/' + path, {
      method: path === 'status' ? 'GET' : 'POST',
      cache: 'no-store',
      redirect: 'error',
      headers: { 'X-Tuf-Token': token, 'Content-Type': 'application/json' },
      body: path === 'chat' ? JSON.stringify({ prompt }) : undefined,
      signal: AbortSignal.timeout(path === 'chat' ? 185_000 : 5_000),
    })
    if (!response.ok) {
      const detail = response.status === 401 ? 'Check the server-side TUF credential.'
        : path === 'chat' ? 'Local inference failed. Check Ollama and the installed model.'
        : 'The local agent could not read system status.'
      return errorResponse(detail, 502)
    }
    const data = await response.json()
    return Response.json(path === 'status'
      ? { online: data.online, cpu: data.cpu, ram: data.ram }
      : { model: data.model, answer: data.answer }, { headers: noStore })
  } catch {
    return errorResponse('The local TUF agent is unavailable or timed out.', 503)
  }
}
