---
name: MTA-STS
description: Enforce TLS for incoming mail connections
author: Johannes Maron
modified_at: 2026-12-09
---

# MTA-STS

> **TL;DR**: MTA-STS tells sending mail servers to use TLS when they connect to your mail server. It prevents downgrade attacks and man-in-the-middle interception.

## What is MTA-STS?

MTA-STS (SMTP MTA Strict Transport Security) is a standard that lets a receiving mail server declare its support for TLS encryption. Sending mail servers read the MTA-STS policy and refuse to deliver over an unencrypted connection when the policy mode is `enforce`.

MTA-STS is defined in [RFC 8461][rfc-8461].

## Why MTA-STS matters

SMTP supports the `STARTTLS` command to upgrade a plain-text connection to TLS. However, `STARTTLS` is opportunistic. The connection starts in plain text, and the upgrade is optional. An attacker can block the `STARTTLS` command and force the servers to communicate in plain text. This attack is called a downgrade or STARTTLS stripping attack.

MTA-STS solves this problem. A sending server that has seen the MTA-STS policy knows that the receiving server supports TLS. If the sending server cannot establish a TLS connection, it refuses to deliver the message instead of falling back to plain text.

MTA-STS is the email equivalent of HTTP Strict Transport Security (HSTS).[^hsts] HSTS tells browsers to always use HTTPS. MTA-STS tells mail servers to always use TLS.

## How MTA-STS works

MTA-STS has three components. A DNS TXT record at `_mta-sts.<domain>` holds a policy ID. When you change the policy, you update this ID so senders fetch the new file. The record may instead be a CNAME to the provider that maintains it. A policy file, served over HTTPS at `https://mta-sts.<domain>/.well-known/mta-sts.txt`, sets the TLS mode and the valid MX hosts. A CNAME record for `mta-sts.<domain>` points to the host that serves that file.

### The policy file

The policy file is a plain-text file with key-value pairs. It contains these fields:

| Field     | Purpose                          | Example                         |
| --------- | -------------------------------- | ------------------------------- |
| `version` | Protocol version                 | `STSv1`                         |
| `mode`    | Enforcement mode                 | `enforce`, `testing`, or `none` |
| `mx`      | Allowed MX host pattern          | `*.example.com`                 |
| `max_age` | Policy cache duration in seconds | `604800` (7 days)               |

### Policy modes

The `mode` field takes three values. In `testing`, the sending server records TLS failures but still delivers the message. Use this mode to monitor problems before you enforce the policy. In `enforce`, the server refuses to deliver over an unencrypted or untrusted connection, queues the message, and retries later. In `none`, the policy is disabled, senders clear their cache, and delivery falls back to opportunistic `STARTTLS`.

### Policy caching

Sending servers cache the MTA-STS policy for the duration specified in `max_age`. When a sender first connects to your mail server, it fetches the policy file over HTTPS and stores it. On subsequent connections, the sender uses the cached policy without fetching the file again.

When you change the policy, you update the `id=` tag in the DNS TXT record.[^policy-id] The sender sees the new ID on the next DNS lookup and fetches the new policy file.

### Certificate validation

In `enforce` mode, the sending server validates the TLS certificate of the receiving mail server. The certificate must be issued by a trusted certificate authority, and the hostname must match the MX record.[^dane-alternative] This prevents man-in-the-middle attacks where an attacker presents a self-signed certificate.

## How an MTA-STS check works

A conformance check reads the DNS record, the policy file, and the TLS handshake. The record must validate and the policy must be reachable. Every MX host must complete a TLS 1.3 handshake with a hybrid post-quantum group and a certificate chain with P-384 or stronger keys. Only that combination earns the full score.

### The STARTTLS probe

The check connects to port 25 on every MX host, up to five, and sends the `STARTTLS` command. It validates the certificate against the MX hostname and then records the protocol version, the key exchange group, and the key of every certificate in the chain. The probe reports one of these findings for that host:

- `MX address`: The host has no global address. A failed DNS lookup skips this finding.
- `MX connection`: The host refuses the connection, or the probe times out before the handshake starts.
- `SMTP greeting`: The host does not answer with SMTP code 220.
- `STARTTLS`: The host does not offer `STARTTLS` or answers the command with an SMTP error.
- `TLS`: The host does not negotiate TLS 1.3, the key exchange is not hybrid ML-KEM, or the handshake fails. This finding fails the MTA-STS check.
- `Certificate`: The certificate is invalid, or a key in the chain is below the P-384 baseline. This finding fails the MTA-STS check.

The check reports each finding once. The detail lists every MX host that fails the finding.

MTA-STS is only a promise. A host that cannot complete a TLS handshake breaks that promise, so the check fails and lowers the domain grade. A successful `TLS` finding shows the protocol and key exchange, for example `mx1.example.com: TLSv1.3, X25519MLKEM768 (post-quantum)`. A successful `Certificate` finding shows the leaf key and identity, for example `mx1.example.com: ECDSA secp384r1 (O=Example Org, CN=mx1.example.com)`. A failed finding shows only the broken value.

### The TLS 1.3 requirement

MTA-STS requires TLS 1.2 or later in [RFC 8461][rfc-8461] Section 7.2. A secure connection requires TLS 1.3. A TLS 1.2 handshake cannot use the standardized hybrid groups such as `X25519MLKEM768`, because those groups are defined for TLS 1.3 only. A host that negotiates TLS 1.2 or older fails the `TLS` finding. TLS 1.0 and TLS 1.1 also fail the probe.

### Post-quantum grading

A classical key exchange protects the connection today, but a future quantum computer can derive the same key from recorded traffic. The check needs a hybrid post-quantum key exchange such as `X25519MLKEM768`.[^mlkem]

A host that negotiates a classical group such as `X25519` or `secp256r1` finishes the handshake, but it fails the `TLS` finding. A group with only ML-KEM, without a classical component, is not hybrid and also fails. The MTA-STS check then fails, and the domain loses a full tier. A domain cannot reach the top tier without a hybrid post-quantum group on every MX host.

### The certificate key

The check reads every certificate in the verified chain, from the leaf to the root. Each key must meet the P-384 baseline: ECDSA P-384 or stronger, RSA 3072 or stronger, ML-DSA-65 or stronger, or Ed448. A P-256 or RSA 2048 key anywhere in the chain fails the `Certificate` finding. The detail lists each weak certificate as a bullet with the MX host in bold, then the role, position, key type, organization, and common name, for example `weak intermediate certificate (2 of 4): RSA 2048 (O=Example CA, CN=Example Intermediate)`. When every key is secure, it names the leaf. Post-quantum certificates currently use ML-DSA.

## How to set up MTA-STS

1. Create a policy file that lists your valid MX hosts and the enforcement mode.
2. Serve the policy file over HTTPS at `mta-sts.<domain>/.well-known/mta-sts.txt`.
3. Publish a TXT record at `_mta-sts.<domain>` with a unique policy ID, or publish a CNAME to the provider's `_mta-sts` record and let the provider maintain the ID.
4. Publish a CNAME record for `mta-sts.<domain>` that points to the host that serves the policy file.
5. Enable `STARTTLS` on every MX host with a certificate chain valid for its name. Require TLS 1.3. Use a hybrid post-quantum key exchange such as `X25519MLKEM768` and keys at or above the P-384 baseline for the full score.

RFC 8461 Section 8.2 calls the CNAME approach policy delegation. It lets the provider update the policy ID without an edit in your zone. A CNAME cannot coexist with a TXT record at the same name, so delete an existing TXT before you add the CNAME.

Start with `mode: testing` and monitor the reports. Then switch to `mode: enforce` once you confirm that all senders can connect with TLS.

## Further reading

- [RFC 8461][rfc-8461]: SMTP MTA Strict Transport Security (MTA-STS)
- [RFC 8461][rfc-8461] Section 3.2: Policy file format
- [RFC 8461][rfc-8461] Section 7.2: Minimum TLS version support
- [RFC 8996][rfc-8996]: Deprecating TLS 1.0 and TLS 1.1
- [CNSA 2.0 suite](https://www.nsa.gov/resources/cnsa-suite/): Commercial National Security Algorithm Suite
- <a href="{% url 'know_how:detail' slug='tls-rpt' %}">TLS-RPT</a>: TLS Reporting
- <a href="{% url 'know_how:detail' slug='mx' %}">MX</a>: Mail Exchange records

[^hsts]: HSTS is defined in [RFC 6797][rfc-6797]. The analogy is not exact because HSTS is enforced by browsers and MTA-STS is enforced by mail transfer agents.

[^policy-id]: The policy ID can be any unique string. A common practice is to use a short random token or a version number. Update the ID whenever you change the policy file so that senders fetch the new version.

[^dane-alternative]: DANE (DNS-Based Authentication of Named Entities) is an alternative approach to SMTP TLS that uses DNSSEC instead of certificate authorities. DANE is defined in [RFC 7672][rfc-7672]. MTA-STS and DANE can coexist, but MTA-STS is simpler to deploy because it does not require DNSSEC.

[^mlkem]: ML-KEM is the key encapsulation mechanism standardized in FIPS 203. A hybrid group combines it with a classical exchange, so the key stays secure if either algorithm holds.

[rfc-6797]: https://www.rfc-editor.org/info/rfc6797/
[rfc-7672]: https://www.rfc-editor.org/info/rfc7672/
[rfc-8461]: https://www.rfc-editor.org/info/rfc8461/
[rfc-8996]: https://www.rfc-editor.org/info/rfc8996/
