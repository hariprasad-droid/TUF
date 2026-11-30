import { agentRequest, errorResponse, localRequest } from '../../../../lib/tuf'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(request: Request) {
  if (!localRequest(request)) return errorResponse('Local dashboard access required.', 403)
  return agentRequest('status')
}
