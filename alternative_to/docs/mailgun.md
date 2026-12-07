---
name: Alternative to Mailgun
description: Mailgun handles inbound routes. relay automates the DNS and parses the reports for you.
author: Johannes Maron
modified_at: 2026-12-07
---

{% load abstract %}

# Alternative to Mailgun

> Mailgun is an SMTP and API provider with inbound routes and a long developer following. relay goes after the same developers with automated DNS, report parsing, and hosting in Germany.

<div class="not-prose my-6 rounded-lg border border-border bg-card p-4 text-sm">
  <p class="m-0 mb-2">
    {% tabler name="circle-check" class="text-primary align-middle" %}
    <strong>Best for a developer SMTP/API relay with EU data residency:</strong> Mailgun
  </p>
  <p class="m-0">
    {% tabler name="circle-check" class="text-primary align-middle" %}
    <strong>Best for sending, receiving, and monitoring with automated DNS:</strong> relay
  </p>
</div>

## Quick comparison

| Feature                                                                                                                                                                                                    | relay                                                                          | Mailgun                                                                                      |
| ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------- |
| SPF <a href="{% url 'know_how:detail' slug='spf' %}" target="_blank" rel="noopener" aria-label="SPF. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>                         | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-dashed" class="text-muted-foreground" %} Manual record                |
| DKIM <a href="{% url 'know_how:detail' slug='dkim' %}" target="_blank" rel="noopener" aria-label="DKIM. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>                      | {% tabler name="circle-check" class="text-primary" %} RSA-2048, Ed25519        | {% tabler name="circle-dashed" class="text-muted-foreground" %} RSA only                     |
| DMARC <a href="{% url 'know_how:detail' slug='dmarc' %}" target="_blank" rel="noopener" aria-label="DMARC. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>                   | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-dashed" class="text-muted-foreground" %} Manual record                |
| MTA-STS <a href="{% url 'know_how:detail' slug='mta-sts' %}" target="_blank" rel="noopener" aria-label="MTA-STS. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>             | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-dashed" class="text-muted-foreground" %} Self-hosted                  |
| TLS-RPT <a href="{% url 'know_how:detail' slug='tls-rpt' %}" target="_blank" rel="noopener" aria-label="TLS-RPT. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>             | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-dashed" class="text-muted-foreground" %} Manual record                |
| Return-Path <a href="{% url 'know_how:detail' slug='return-path' %}" target="_blank" rel="noopener" aria-label="Return-Path. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a> | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-dashed" class="text-muted-foreground" %} Manual CNAME                 |
| Reputation monitoring                                                                                                                                                                                      | {% tabler name="circle-check" class="text-primary" %} DMARC + TLS-RPT parsed   | {% tabler name="circle-dashed" class="text-muted-foreground" %} Separate product             |
| Incoming mail                                                                                                                                                                                              | {% tabler name="circle-check" class="text-primary" %} MX + webhooks            | {% tabler name="circle-dashed" class="text-muted-foreground" %} Routes (URL or storage)      |
| EU data sovereignty                                                                                                                                                                                        | {% tabler name="circle-check" class="text-primary" %} EU (Germany), GDPR       | {% tabler name="circle-check" class="text-primary" %} EU (Sinch, Sweden)                     |
| Free test domain                                                                                                                                                                                           | {% tabler name="circle-check" class="text-primary" %} Yes                      | {% tabler name="circle-dashed" class="text-muted-foreground" %} Sandbox, restricted          |
| Sandbox                                                                                                                                                                                                    | {% tabler name="circle-check" class="text-primary" %} Credentials, no delivery | {% tabler name="circle-dashed" class="text-muted-foreground" %} Sandbox domain, 5 recipients |
| Pricing                                                                                                                                                                                                    | Flat per message                                                               | Tiered, feature-gated                                                                        |

## What Mailgun does well

Sinch, a Swedish company, owns Mailgun. Developers like it for the API and SMTP relay. Both outbound and inbound are covered, and there is an email validation API on the side. EU ownership brings EU data residency.

The manual work is the catch. DNS records are copy and paste. DKIM rotation is yours. DMARC analytics require a separate deliverability product.

## Where relay is different

### DMARC without the side product

DMARC analytics are a separate Mailgun product. In relay, DMARC and TLS-RPT are first-class data. It parses both and puts reputation and failures on the same dashboard.

### Records you never paste

Mailgun generates SPF, DKIM, and tracking CNAMEs for you to paste into your own DNS. Rotating DKIM keys is still your job. relay takes the NS delegation and one DMARC record. Its nameserver then publishes MX, SPF, DKIM, Return-Path, PTR, and TLS-RPT. Mail is signed with RSA-2048 and Ed25519, and MTA-STS is served over HTTPS. One visit to your DNS provider, then done.

### Routes and webhooks

Routes push inbound mail to a URL or into storage. Mailgun handles inbound DKIM and SPF for you. relay gives you an MX server under your control. Raw bodies go to your own S3. Deliveries arrive as Standard Webhooks signed with HMAC-SHA256, and the signing secret is all you need to verify them.

### EU hosting, compared

Sinch is Swedish and Mailgun offers EU residency. Both are EU-based and GDPR-aligned. relay runs its stack in Germany, adds local support, and avoids a US data path.

### Sandbox limits

relay starts you on a free sender domain, so you can test deliverability before a real domain is delegated. Mailgun offers a sandbox, but sending stays restricted until a domain is verified.

## When Mailgun makes sense

- You need a high-volume SMTP relay and EU residency.
- The email validation API is already in your stack.
- One Sinch account for SMS and email sounds simpler than two.

## The bottom line

Mailgun is a capable developer API, and its inbound routes work. relay bundles the reputation data, DNS automation, and German hosting.

## Migrating from Mailgun to relay

1. Add the domain and delegate NS to relay's nameservers.
2. Publish the DMARC record relay provides.
3. Point SMTP or API calls at relay with a per-org credential.
4. Swap Mailgun Routes for relay webhook subscriptions.
