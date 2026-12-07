---
name: Alternative to Amazon SES
description: Amazon SES is cheap at high volume, but outbound only. relay adds inbound mail, monitoring, and managed DNS.
author: Johannes Maron
modified_at: 2026-12-07
---

{% load abstract %}

# Alternative to Amazon SES

> Amazon SES is the cheap way to send a lot of outbound email. relay adds inbound mail, reputation monitoring, and EU hosting in one service.

<div class="not-prose my-6 rounded-lg border border-border bg-card p-4 text-sm">
  <p class="m-0 mb-2">
    {% tabler name="circle-check" class="text-primary align-middle" %}
    <strong>Best for high-volume outbound only:</strong> Amazon SES
  </p>
  <p class="m-0">
    {% tabler name="circle-check" class="text-primary align-middle" %}
    <strong>Best for inbound mail, monitoring, and managed DNS:</strong> relay
  </p>
</div>

## Quick comparison

| Feature                                                                                                                                                                                                    | relay                                                                          | Amazon SES                                                                                   |
| ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------- |
| SPF <a href="{% url 'know_how:detail' slug='spf' %}" target="_blank" rel="noopener" aria-label="SPF. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>                         | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-dashed" class="text-muted-foreground" %} Manual record                |
| DKIM <a href="{% url 'know_how:detail' slug='dkim' %}" target="_blank" rel="noopener" aria-label="DKIM. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>                      | {% tabler name="circle-check" class="text-primary" %} RSA-2048, Ed25519        | {% tabler name="circle-dashed" class="text-muted-foreground" %} RSA only                     |
| DMARC <a href="{% url 'know_how:detail' slug='dmarc' %}" target="_blank" rel="noopener" aria-label="DMARC. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>                   | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-dashed" class="text-muted-foreground" %} Manual record                |
| MTA-STS <a href="{% url 'know_how:detail' slug='mta-sts' %}" target="_blank" rel="noopener" aria-label="MTA-STS. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>             | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-dashed" class="text-muted-foreground" %} Self-hosted                  |
| TLS-RPT <a href="{% url 'know_how:detail' slug='tls-rpt' %}" target="_blank" rel="noopener" aria-label="TLS-RPT. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a>             | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-dashed" class="text-muted-foreground" %} Manual record                |
| Return-Path <a href="{% url 'know_how:detail' slug='return-path' %}" target="_blank" rel="noopener" aria-label="Return-Path. Know how">{% tabler name="info-circle" size="3.5" class="align-middle" %}</a> | {% tabler name="circle-check" class="text-primary" %} Auto-served              | {% tabler name="circle-dashed" class="text-muted-foreground" %} Manual CNAME                 |
| Reputation monitoring                                                                                                                                                                                      | {% tabler name="circle-check" class="text-primary" %} DMARC + TLS-RPT parsed   | {% tabler name="circle-dashed" class="text-muted-foreground" %} Forwarded, no UI             |
| Incoming mail                                                                                                                                                                                              | {% tabler name="circle-check" class="text-primary" %} MX + webhooks            | {% tabler name="circle-x" class="text-destructive" %} Not available                          |
| EU data sovereignty                                                                                                                                                                                        | {% tabler name="circle-check" class="text-primary" %} EU, GDPR                 | {% tabler name="circle-x" class="text-destructive" %} US-owned                               |
| Free test domain                                                                                                                                                                                           | {% tabler name="circle-check" class="text-primary" %} Yes                      | {% tabler name="circle-x" class="text-destructive" %} No                                     |
| Sandbox                                                                                                                                                                                                    | {% tabler name="circle-check" class="text-primary" %} Credentials, no delivery | {% tabler name="circle-dashed" class="text-muted-foreground" %} Sandbox, verified recipients |
| Pricing                                                                                                                                                                                                    | Flat per message                                                               | Per message + AWS infra                                                                      |

## What Amazon SES does well

SES is cheap at high volume, and it is reliable. Teams already running DNS on Route 53 get one AWS account for everything. At very high volume, few outbound relays cost less.

Scope is the catch. SES sends and does little else. You bring DNS, rotate DKIM by hand, and find somewhere else for inbound mail and report analysis.

## Where relay is different

### Reports still need a parser

SES can send aggregate and forensic DMARC reports to an address you pick. Parsing them is your job. relay takes DMARC and TLS-RPT itself and turns them into reputation and failure trends on a dashboard.

### One delegation, then nothing

With SES you publish SPF, DKIM, and DMARC yourself. relay needs one NS delegation and one DMARC record. Its nameserver serves the rest: MX, SPF, DKIM, Return-Path, PTR, and TLS-RPT. Mail is signed with RSA-2048 and Ed25519, and MTA-STS comes over HTTPS. There is nothing to revisit afterward.

### SES cannot receive

SES does not receive mail at all. Inbound means another service, or Lambda plus S3. relay runs an MX server. Each message goes to your webhook with an HMAC-SHA256 signature, following the Standard Webhooks spec. You check it with the signing secret.

### US law follows the region

AWS is American, so US law reaches the data even in a European region. relay is hosted in the EU under the GDPR and has no US data path.

### Free sending before verification

SES makes you verify a domain before the first send. relay gives you a free sender domain first. Deliverability and integrations can be tested before your real domain is touched.

## When Amazon SES makes sense

- DNS already lives on Route 53.
- The per-message price is the deciding number.
- Your team already handles DKIM rotation and DMARC parsing.

## The bottom line

SES is a good outbound relay and little more. relay covers inbound mail and reputation monitoring too, with DNS handled and hosting in the EU.

## Migrating from Amazon SES to relay

1. Add the domain and delegate NS to relay's nameservers.
2. Publish the DMARC record relay provides.
3. Point the app at relay with a per-org credential.
4. Add webhooks for inbound mail that used to go through S3 or Lambda.
