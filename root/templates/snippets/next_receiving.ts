// app/api/email/route.ts
import { Webhook } from "standardwebhooks"

export async function POST(request: Request) {
  const rawBody = await request.text()
  new Webhook("<whsec_...>").verify(rawBody, Object.fromEntries(request.headers))
  const event = JSON.parse(rawBody) // type == email.received
  // download event.body_url
  return new Response(null, { status: 204 })
}
