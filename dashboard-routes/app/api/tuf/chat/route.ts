import { agentRequest, errorResponse, localRequest } from '../../../../lib/tuf'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function POST(request: Request) {
  if (!localRequest(request)) return errorResponse('Local dashboard access required.', 403)
  if (request.headers.get('content-type')?.split(';')[0].trim() !== 'application/json') {
    return errorResponse('Send a JSON object with a prompt.', 415)
  }
  let body
  try {
    body = await request.json()
  } catch {
    return errorResponse('Invalid JSON.', 400)
  }
  if (typeof body?.prompt !== 'string' || !body.prompt.trim() || body.prompt.trim().length > 8000) {
    return errorResponse('Use a prompt between 1 and 8000 characters.', 400)
  }
  return agentRequest('chat', body.prompt.trim())
}
