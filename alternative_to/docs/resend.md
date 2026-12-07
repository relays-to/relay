---
name: Alternative to Resend
description: Resend ships official SDKs for most stacks and a polished API. relay handles DNS, DMARC reports, and EU-only storage.
author: Johannes Maron
modified_at: 2026-12-07
---

{% load abstract %}

# Alternative to Resend

> Resend is the API developers point to when they talk about polish: official SDKs, React Email, inbound receiving on every plan. relay aims at the same developer experience and adds automated DNS, DMARC and TLS-RPT monitoring, and EU-only storage.

<div class="not-prose my-6 rounded-lg border border-border bg-card p-4 text-sm">
  <p class="m-0 mb-2">
    {% tabler name="circle-check" class="text-primary align-middle" %}
    <strong>Best for a polished email API with SDKs for most stacks:</strong> Resend
  </p>
  <p class="m-0">
    {% tabler name="circle-check" class="text-primary align-middle" %}
    <strong>Best for automated DNS, reputation monitoring, and EU-only storage:</strong> relay
  </p>
</div>

## Quick comparison

| Feature                                                                                                                                                                                                    | relay                                                                          | Resend                                                                                        |
| ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------- |
| SPF <a href="{% url 'know_how:detail' slug='spf' %}" target="_blank" rel="noopener" aria-label="SPF. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>                         | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-dashed" class="text-muted-foreground" %} Manual record                 |
| DKIM <a href="{% url 'know_how:detail' slug='dkim' %}" target="_blank" rel="noopener" aria-label="DKIM. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>                      | {% tabler name="circle-check" class="text-primary" %} RSA-2048, Ed25519        | {% tabler name="circle-dashed" class="text-muted-foreground" %} RSA-1024 only                 |
| DMARC <a href="{% url 'know_how:detail' slug='dmarc' %}" target="_blank" rel="noopener" aria-label="DMARC. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>                   | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-dashed" class="text-muted-foreground" %} Manual record                 |
| MTA-STS <a href="{% url 'know_how:detail' slug='mta-sts' %}" target="_blank" rel="noopener" aria-label="MTA-STS. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>             | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-x" class="text-destructive" %} Not offered                             |
| TLS-RPT <a href="{% url 'know_how:detail' slug='tls-rpt' %}" target="_blank" rel="noopener" aria-label="TLS-RPT. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>             | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-x" class="text-destructive" %} Not offered                             |
| Return-Path <a href="{% url 'know_how:detail' slug='return-path' %}" target="_blank" rel="noopener" aria-label="Return-Path. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a> | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-dashed" class="text-muted-foreground" %} Manual CNAME                  |
| Reputation monitoring                                                                                                                                                                                      | {% tabler name="circle-check" class="text-primary" %} DMARC + TLS-RPT parsed   | {% tabler name="circle-dashed" class="text-muted-foreground" %} Insights, DMARC tool separate |
| Incoming mail                                                                                                                                                                                              | {% tabler name="circle-check" class="text-primary" %} MX + webhooks            | {% tabler name="circle-check" class="text-primary" %} MX + parsed webhooks                    |
| EU data sovereignty                                                                                                                                                                                        | {% tabler name="circle-check" class="text-primary" %} EU (Germany), GDPR       | {% tabler name="circle-x" class="text-destructive" %} US-owned, US storage                    |
| Free test domain                                                                                                                                                                                           | {% tabler name="circle-check" class="text-primary" %} Yes                      | {% tabler name="circle-dashed" class="text-muted-foreground" %} Own address only              |
| Sandbox                                                                                                                                                                                                    | {% tabler name="circle-check" class="text-primary" %} Credentials, no delivery | {% tabler name="circle-dashed" class="text-muted-foreground" %} Test addresses for events     |
| Pricing                                                                                                                                                                                                    | Flat per message                                                               | Tiered plans                                                                                  |

## What Resend does well

Plus Five Five, Inc., a US company, runs Resend. Official SDKs cover most stacks, and there is React Email, a CLI, and an MCP server. Receiving works from the free tier, which includes 3,000 messages a month. SOC 2 Type II is listed on every plan.

Infrastructure is the weak side. DNS records are copied by hand. DKIM is one RSA-1024 key per domain, and Resend says 2048-bit keys are unsupported. There is no MTA-STS policy and no TLS-RPT intake. DMARC reports go to an address you choose. Reading them means pasting them into the open-source analyzer or hosting it yourself.

## Where relay is different

### Monitoring beyond content checks

Resend checks message content for deliverability problems and charts your sending. It does not read DMARC or TLS-RPT. relay does, and it puts reputation and failure trends on the same dashboard. Abuse and deliverability, one place, no add-on.

### No DNS dashboard after setup

Resend gives you DKIM and SPF records, plus MX or CNAME records for the Return-Path. All of it goes into your DNS provider by hand. relay needs one NS delegation and one DMARC record. Its nameserver handles MX, SPF, DKIM, Return-Path, PTR, and TLS-RPT, with RSA-2048 and Ed25519 signatures and MTA-STS over HTTPS. After that, no DNS dashboard.

### ARC and webhooks

Both receive over MX and hand messages to webhooks. Resend parses bodies and attachments and exposes them through its API. relay runs its own MX with STARTTLS, checks the sender's DMARC, seals the result with ARC, and sends each message to your webhooks with an HMAC-SHA256 signature under the Standard Webhooks spec. Verify with the signing secret.

### US storage, Irish sending

Resend can send from Ireland, but the company is American. Account records, message content, delivery logs, and webhook payloads sit in the US, and transfers rely on Standard Contractual Clauses. relay is hosted in Germany under the GDPR, with no US data path.

### Sending stops at one inbox

`onboarding@resend.dev` only reaches your own account address. Anyone else needs a verified domain. relay gives every organization a managed sender domain, verified and DKIM-signed at signup, so sending works before DNS does.

## When Resend makes sense

- An official SDK in your language matters.
- React Email templates are already in production.
- Managing DNS yourself is fine and US storage is not a problem.

## The bottom line

Resend is a good developer API, and inbound receiving on every plan is a real advantage. relay handles DNS, reputation monitoring, and EU hosting together.

## Migrating from Resend to relay

1. Add the domain and delegate NS to relay's nameservers.
2. Publish the DMARC record relay provides.
3. Point the app at relay's SMTP submission with a per-org credential.
4. Swap the `email.received` webhook for a relay webhook subscription.
