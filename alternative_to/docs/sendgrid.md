---
name: Alternative to SendGrid
description: SendGrid is strong on marketing and integrations. relay covers inbound mail, report parsing, and EU hosting.
author: Johannes Maron
modified_at: 2026-12-07
---

{% load abstract %}

# Alternative to SendGrid

> SendGrid is a popular email API with a marketing suite attached. relay handles sending, receiving, and reputation monitoring from one EU-hosted service.

<div class="not-prose my-6 rounded-lg border border-border bg-card p-4 text-sm">
  <p class="m-0 mb-2">
    {% tabler name="circle-check" class="text-primary align-middle" %}
    <strong>Best for marketing campaigns and a large integration ecosystem:</strong> SendGrid
  </p>
  <p class="m-0">
    {% tabler name="circle-check" class="text-primary align-middle" %}
    <strong>Best for inbound mail, report parsing, and EU hosting:</strong> relay
  </p>
</div>

## Quick comparison

| Feature                                                                                                                                                                                                    | relay                                                                          | SendGrid                                                                                     |
| ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------- |
| SPF <a href="{% url 'know_how:detail' slug='spf' %}" target="_blank" rel="noopener" aria-label="SPF. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>                         | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-dashed" class="text-muted-foreground" %} Manual record                |
| DKIM <a href="{% url 'know_how:detail' slug='dkim' %}" target="_blank" rel="noopener" aria-label="DKIM. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>                      | {% tabler name="circle-check" class="text-primary" %} RSA-2048, Ed25519        | {% tabler name="circle-dashed" class="text-muted-foreground" %} RSA only                     |
| DMARC <a href="{% url 'know_how:detail' slug='dmarc' %}" target="_blank" rel="noopener" aria-label="DMARC. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>                   | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-dashed" class="text-muted-foreground" %} Manual record                |
| MTA-STS <a href="{% url 'know_how:detail' slug='mta-sts' %}" target="_blank" rel="noopener" aria-label="MTA-STS. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>             | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-dashed" class="text-muted-foreground" %} Self-hosted                  |
| TLS-RPT <a href="{% url 'know_how:detail' slug='tls-rpt' %}" target="_blank" rel="noopener" aria-label="TLS-RPT. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>             | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-dashed" class="text-muted-foreground" %} Manual record                |
| Return-Path <a href="{% url 'know_how:detail' slug='return-path' %}" target="_blank" rel="noopener" aria-label="Return-Path. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a> | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-dashed" class="text-muted-foreground" %} Manual CNAME                 |
| Reputation monitoring                                                                                                                                                                                      | {% tabler name="circle-check" class="text-primary" %} DMARC + TLS-RPT parsed   | {% tabler name="circle-dashed" class="text-muted-foreground" %} Separate product             |
| Incoming mail                                                                                                                                                                                              | {% tabler name="circle-check" class="text-primary" %} MX + webhooks            | {% tabler name="circle-dashed" class="text-muted-foreground" %} Inbound Parse (add-on)       |
| EU data sovereignty                                                                                                                                                                                        | {% tabler name="circle-check" class="text-primary" %} EU, GDPR                 | {% tabler name="circle-x" class="text-destructive" %} US-owned (EU on higher tiers)          |
| Free test domain                                                                                                                                                                                           | {% tabler name="circle-check" class="text-primary" %} Yes                      | {% tabler name="circle-x" class="text-destructive" %} No                                     |
| Sandbox                                                                                                                                                                                                    | {% tabler name="circle-check" class="text-primary" %} Credentials, no delivery | {% tabler name="circle-dashed" class="text-muted-foreground" %} Sandbox mode, validates only |
| Pricing                                                                                                                                                                                                    | Flat per message                                                               | Tiered plans                                                                                 |

## What SendGrid does well

Twilio owns SendGrid, and the product covers marketing campaigns and transactional mail through one API. The integration catalog and SDK list are among the largest in the market. Templates and contact tools have been around long enough to feel finished.

Infrastructure is where you pay in work. DNS authentication is manual. Inbound mail costs extra. DKIM keys are yours to rotate. Reputation analytics sit in a separate deliverability product.

## Where relay is different

### Monitoring without a second product

SendGrid's own deliverability view is thin. DMARC analytics live in another product. relay takes DMARC and TLS-RPT reports directly and parses them. Reputation and failures end up on one dashboard.

### One visit to your DNS provider

SendGrid gives you SPF, DKIM, and DMARC records for your DNS provider. DKIM rotation stays with you. relay flips that around. Delegate NS, set the one DMARC record, and its nameserver publishes MX, SPF, DKIM, Return-Path, PTR, and TLS-RPT. DKIM uses RSA-2048 and Ed25519, and MTA-STS is served over HTTPS. You visit the DNS dashboard once.

### Parsing inbound mail

Inbound Parse forwards mail to a URL you supply. Inbound DKIM and SPF are your problem. relay runs its own MX with STARTTLS, keeps the raw body in S3, and sends webhook events signed with HMAC-SHA256.

### Where the data sits

Twilio is American, and SendGrid data sits mostly in the US. EU residency exists, but only on the higher tiers. relay runs in the EU under the GDPR and keeps the US out of the data path.

### Try before the migration

relay hands you a free sender domain, so deliverability tests can start before your real domain is delegated. SendGrid wants a verified sender first.

## When SendGrid makes sense

- Campaign templates and contact lists are part of the job.
- An existing SendGrid integration or SDK is hard to replace.
- One Twilio bill for SMS and email is convenient.

## The bottom line

SendGrid handles marketing and transactional mail. Inbound mail, reputation monitoring, and EU hosting are extra work or extra products. relay puts all three in one place and handles the DNS.

## Migrating from SendGrid to relay

1. Add the domain in relay and delegate NS to its nameservers.
2. Publish the DMARC record relay provides.
3. Move API calls to a per-org relay credential.
4. Send inbound webhooks to relay in place of Inbound Parse.
