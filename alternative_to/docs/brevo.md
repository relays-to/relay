---
name: Alternative to Brevo
description: Brevo bundles marketing, SMS, and email. relay keeps the developer email parts and adds reputation monitoring.
author: Johannes Maron
modified_at: 2026-12-07
---

{% load abstract %}

# Alternative to Brevo

> Brevo bundles marketing, SMS, and email in one platform. relay covers developer email: sending, receiving, and reputation monitoring, hosted in the EU.

<div class="not-prose my-6 rounded-lg border border-border bg-card p-4 text-sm">
  <p class="m-0 mb-2">
    {% tabler name="circle-check" class="text-primary align-middle" %}
    <strong>Best for all-in-one marketing, SMS, and email:</strong> Brevo
  </p>
  <p class="m-0">
    {% tabler name="circle-check" class="text-primary align-middle" %}
    <strong>Best for developer email with monitoring and EU hosting:</strong> relay
  </p>
</div>

## Quick comparison

| Feature                                                                                                                                                                                                    | relay                                                                          | Brevo                                                                                          |
| ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------- |
| SPF <a href="{% url 'know_how:detail' slug='spf' %}" target="_blank" rel="noopener" aria-label="SPF. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>                         | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-dashed" class="text-muted-foreground" %} Manual record                  |
| DKIM <a href="{% url 'know_how:detail' slug='dkim' %}" target="_blank" rel="noopener" aria-label="DKIM. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>                      | {% tabler name="circle-check" class="text-primary" %} RSA-2048, Ed25519        | {% tabler name="circle-dashed" class="text-muted-foreground" %} RSA only                       |
| DMARC <a href="{% url 'know_how:detail' slug='dmarc' %}" target="_blank" rel="noopener" aria-label="DMARC. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>                   | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-dashed" class="text-muted-foreground" %} Manual record                  |
| MTA-STS <a href="{% url 'know_how:detail' slug='mta-sts' %}" target="_blank" rel="noopener" aria-label="MTA-STS. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>             | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-dashed" class="text-muted-foreground" %} Self-hosted                    |
| TLS-RPT <a href="{% url 'know_how:detail' slug='tls-rpt' %}" target="_blank" rel="noopener" aria-label="TLS-RPT. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>             | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-dashed" class="text-muted-foreground" %} Manual record                  |
| Return-Path <a href="{% url 'know_how:detail' slug='return-path' %}" target="_blank" rel="noopener" aria-label="Return-Path. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a> | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-dashed" class="text-muted-foreground" %} Manual CNAME                   |
| Reputation monitoring                                                                                                                                                                                      | {% tabler name="circle-check" class="text-primary" %} DMARC + TLS-RPT parsed   | {% tabler name="circle-x" class="text-destructive" %} Not available                            |
| Incoming mail                                                                                                                                                                                              | {% tabler name="circle-check" class="text-primary" %} MX + webhooks            | {% tabler name="circle-x" class="text-destructive" %} Limited                                  |
| EU data sovereignty                                                                                                                                                                                        | {% tabler name="circle-check" class="text-primary" %} EU (Germany), GDPR       | {% tabler name="circle-check" class="text-primary" %} EU (France)                              |
| Free test domain                                                                                                                                                                                           | {% tabler name="circle-check" class="text-primary" %} Yes                      | {% tabler name="circle-x" class="text-destructive" %} No                                       |
| Sandbox                                                                                                                                                                                                    | {% tabler name="circle-check" class="text-primary" %} Credentials, no delivery | {% tabler name="circle-dashed" class="text-muted-foreground" %} Sandbox header, validates only |
| Pricing                                                                                                                                                                                                    | Flat per message                                                               | Tiered, contact-based                                                                          |

## What Brevo does well

Brevo, formerly Sendinblue, is French and widely used in Germany and France. Marketing automation, SMS, WhatsApp, and transactional email all live in one product. The campaign builder and contact segmentation have had years of work.

The developer side gets less attention. You paste DNS records in yourself. Inbound mail is limited. DMARC and TLS-RPT reports are not ingested.

## Where relay is different

### Reports in one place

Brevo does not read DMARC or TLS-RPT reports. relay does. It parses RUA, RUF, and TLS-RPT and plots reputation and failure trends on a dashboard. Abuse and deliverability stay in one view.

### The nameserver does the work

Brevo hands you SPF and DKIM records and leaves the copying to you. Key rotation is yours too. With relay you delegate NS and set one DMARC record. Its nameserver then serves MX, SPF, DKIM, Return-Path, PTR, and TLS-RPT. Mail goes out signed with RSA-2048 and Ed25519 keys. The MTA-STS policy comes over HTTPS. After that first delegation, the DNS dashboard stays closed.

### Inbound mail

Brevo is built for outbound. Inbound support is thin. relay runs its own MX server with STARTTLS and sends each message to your webhook, signed with HMAC-SHA256 as the Standard Webhooks spec describes. Verify each delivery with the signing secret.

### Both services sit in the EU

Brevo is French, hosted in the EU, and GDPR-aligned. relay is hosted in Germany. On jurisdiction the two are level. relay adds local support and keeps US infrastructure out of the path.

### Test sending first

relay gives you a free sender domain, enough to test deliverability and wire up an integration. Brevo wants a verified sender before the first message.

## When Brevo makes sense

- You need campaign automation, not an email API.
- SMS and WhatsApp matter as much as email.
- You want one EU vendor for the whole marketing stack.

## The bottom line

Brevo is a good marketing suite. If you need inbound mail, reputation monitoring, and DNS that runs itself, relay covers all three from the EU.

## Migrating from Brevo to relay

1. Add the domain in relay and delegate NS to its nameservers.
2. Publish the DMARC record relay gives you.
3. Move transactional SMTP or API traffic to a per-org relay credential.
4. Add relay webhooks for the inbound mail you need.
