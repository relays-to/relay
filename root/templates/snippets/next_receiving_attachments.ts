// app/api/email/route.ts
import PostalMime from "postal-mime"
import { Webhook } from "standardwebhooks"

const webhook = new Webhook(process.env.WEBHOOK_SIGNING_SECRET!)

export async function POST(request: Request) {
  const rawBody = await request.text()
  webhook.verify(rawBody, Object.fromEntries(request.headers))
  const event = JSON.parse(rawBody) // type == email.received
  const messageBody = await fetch(event.body_url).then((response) =>
    response.arrayBuffer(),
  )
  const email = await PostalMime.parse(messageBody)
  const invoice = email.attachments.find(
    (attachment) => attachment.mimeType === "application/pdf",
  )
  return new Response(null, { status: 204 })
}
