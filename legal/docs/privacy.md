---
modified_at: 2026-12-07
---

# Privacy Policy

Last updated: {{ last_updated }}

{{ site_name }} is communication infrastructure for developers. This policy explains four things:

- Which personal data we process
- Why we process it
- How long we keep it
- Who receives it

This policy applies to our website, dashboard, API, SMTP service, MCP server, and documentation.

## 1. Controller and contact

The controller under Article 4(7) GDPR[^gdpr] is:

<address style="font-style: normal">
  <strong>Johannes Maron</strong><br>
  Lennéstr. 19<br>
  14469 Potsdam<br>
  Germany
</address>

Email: <a href="mailto:{{ contact_email }}">{{ contact_email }}</a><br>Phone: [+49 151 14455910](tel:+4915114455910)

We do not have a data protection officer. Send privacy questions to the contact above.

## 2. Your role and our role

### 2.1 relay as controller

We are the controller for personal data that we collect from visitors, account holders, organization members, and people who contact us. This covers account data, organization data, domain data, credentials, support messages, and error reports.

### 2.2 relay as processor

When your organization sends or receives email through relay, your organization is the controller and relay is the processor. We process message content, headers, envelope data, delivery logs, and reputation reports only on your documented instructions.

We can sign a data processing agreement under Article 28 GDPR[^dpa] for this processing. Contact us to sign it. After you sign the agreement, it applies to the processing.

If you received an email through relay and want to exercise your rights, contact the organization that sent the email. That organization is responsible for the message. We support our customers with requests under Chapter III GDPR.

### 2.3 Independent controllers

GitHub is an independent controller when you sign in. The browser-side services in section 5.2 are also independent. Their privacy policies apply to their processing.

## 3. Data we process

### 3.1 Website visits and server logs

When you visit our website, our servers receive the data that your browser sends. This data includes your IP address, the requested URL, the date and time, the HTTP status code, and the amount of data transferred. It also includes the referring page, your browser, and your operating system.

We use this data to deliver the website, to keep it secure and stable, and to investigate attacks and abuse. We keep server logs for up to 30 days. We do not use them for advertising or profiling.

Legal basis: Article 6(1)(f) GDPR. Our legitimate interest is the secure and reliable operation of our service.

### 3.2 Accounts and sign-in

You sign in with GitHub OAuth. We request the `user:email` scope only. We do not access your repositories.

We receive your GitHub user ID, username, display name, email address, and profile image URL from GitHub. We store your account, your memberships, and your language and time zone preferences.

We use this data to create and secure your account, to authenticate you, and to provide the service. We keep account data while your account exists.

Legal basis: Article 6(1)(b) GDPR.

### 3.3 Organizations, members, and domains

We process organization names and slugs, member roles, domain names, DNS records, verification results, and deliverability check results. We use this data to operate your organization, to configure your domains, and to show you the state of your DNS and email setup.

We keep this data while your organization exists.

Legal basis: Article 6(1)(b) GDPR. The legal basis for security checks and abuse prevention is Article 6(1)(f) GDPR.

### 3.4 Credentials and API keys

When you create an SMTP credential or API key, we store a label and the first four characters. We also store a one-way hash and the last use time. We never store the plaintext key. The plaintext appears once at creation.

We keep credentials until you revoke them or delete your organization.

Legal basis: Article 6(1)(b) GDPR.

### 3.5 Sending and receiving email

When your organization uses relay to send or receive email, we process the following data as a processor:

- Envelope sender and recipient addresses
- Message headers, including the subject and Message-ID
- The raw message body and attachments
- The SMTP transcript and remote server responses
- Spam and virus scores, actions, and detected malware names
- Delivery status, timestamps, and webhook delivery records

We use this data to send, receive, filter, and report on your email. We also use it to bill for the service and to protect the service from abuse.

We keep raw message bodies and attachments for 30 days. Then we delete the stored files. We keep message records for billing and reporting while your organization exists. Message records include envelope data, headers, the subject, SMTP transcripts, webhook delivery records, and parsed DMARC, TLS, and FBL reports. We delete these records when you delete your organization, unless a legal retention duty applies.

Legal basis: your organization's instructions. Your organization must have a legal basis for the processing. For technical delivery, the legal basis is usually Article 6(1)(b) GDPR. Message content can contain special categories of personal data under Article 9 GDPR. Your organization must make sure that it has a legal basis under Article 9(2) GDPR for that content.

### 3.6 Spam and malware filtering

We scan every message with our own rspamd and ClamAV instances. The filters can add a header, rewrite the subject, hold, reject, or drop a message. We do not send message content to an external filtering provider.

We keep filter results with the message record.

Legal basis: Article 6(1)(b) GDPR for the service, and Article 6(1)(f) GDPR for the security of our systems and for the protection of recipients.

### 3.7 Reputation reports

We receive and process DMARC aggregate reports, DMARC forensic reports, TLS reports, and feedback loop reports for your domains. These reports come from mailbox providers and other mail systems. They can contain IP addresses, domain names, message identifiers, and authentication results. Forensic reports can also contain message headers and content. We use them to show deliverability and sender reputation.

We keep parsed reports for reporting while your organization exists.

Legal basis: Article 6(1)(b) GDPR and your organization's instructions.

### 3.8 Webhooks and MCP

If you configure a webhook, we store the endpoint URL, an encrypted signing secret, delivery attempts, HTTP status codes, and truncated responses. If you connect an MCP client, we store the client registration, redirect URIs, OAuth tokens, and consent records.

We use this data to deliver webhooks and to authorize MCP clients. We keep webhook delivery records with the message record. We keep OAuth tokens until they expire or you revoke them.

Legal basis: Article 6(1)(b) GDPR. The legal basis for security and abuse prevention is Article 6(1)(f) GDPR.

### 3.9 Support, feedback, and contact

If you contact us or submit feedback, we process your name, email address, the content of your message, and technical details that you include. We use this data to answer your request and to fix problems.

We keep support and feedback data until we resolve the request, and then for up to 90 days.

Legal basis: Article 6(1)(b) GDPR for account and service requests, and Article 6(1)(a) GDPR for voluntary feedback.

### 3.10 Error monitoring

We use Sentry to detect, diagnose, and fix errors. Sentry receives error events, stack traces, session data, the release version, the server name, the URL without query parameters, and a pseudonymous user ID. We configure Sentry not to collect request bodies, cookies, query parameters, and SQL parameters. We also configure Sentry not to collect queue message bodies, MCP inputs or outputs, and AI model inputs or outputs.

The browser SDK can send the name and email address from your account when you submit feedback through the Sentry feedback widget. If you do not submit feedback, the widget does not send these fields.

Sentry stores error events in the EU region in Frankfurt, Germany. Sentry can process account and organization metadata in the United States. See section 6.

Legal basis: Article 6(1)(f) GDPR for error diagnosis and service stability, and Article 6(1)(a) GDPR for feedback that you submit.

### 3.11 Billing

We use message records to calculate usage for billing. We do not process payment data at this time. The service is free during the pre-launch period. If we introduce paid plans, we will update this policy before we collect payment data.

### 3.12 Cookies and local storage

We use cookies and local storage to keep you signed in, protect forms, and remember your preferences. See section 8.

## 4. Legal bases at a glance

| Processing                                              | Legal basis                                |
| ------------------------------------------------------- | ------------------------------------------ |
| Account, organization, domain, and credential data      | Article 6(1)(b) GDPR                       |
| Email delivery, message processing, and billing         | Article 6(1)(b) GDPR and your instructions |
| Security, abuse prevention, spam filtering, server logs | Article 6(1)(f) GDPR                       |
| Error monitoring                                        | Article 6(1)(f) GDPR                       |
| Voluntary feedback                                      | Article 6(1)(a) GDPR                       |
| Legal claims and statutory duties                       | Article 6(1)(c) and Article 6(1)(f) GDPR   |

## 5. Recipients

### 5.1 Processors

We use the processors listed in Appendix I. They process personal data only on our documented instructions and under a data processing agreement.

### 5.2 Independent controllers and third parties

| Recipient                                                                                                                  | Data                                                                         | Purpose                                                                  | Safeguards                                                                 |
| -------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------- | ------------------------------------------------------------------------ | -------------------------------------------------------------------------- |
| [GitHub, Inc.](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement), USA              | GitHub user ID, username, display name, email address, and profile image URL | Sign-in and account creation                                             | EU-US Data Privacy Framework                                               |
| Recipients' email providers                                                                                                | Message content, headers, and envelope data                                  | Email delivery                                                           | Independent controllers. The transfer is necessary to deliver the message. |
| Mailbox providers and report senders                                                                                       | DMARC, TLS, and FBL reports                                                  | Sender reputation                                                        | Independent controllers                                                    |
| [Cloudflare](https://www.cloudflare.com/privacypolicy/) (1.1.1.1) and [Quad9](https://quad9.net/privacy/policy/) (9.9.9.9) | Domain names                                                                 | Public DNS lookups for MX, SPF, DKIM, DMARC, MTA-STS, and TLS-RPT checks | Public resolvers. See their privacy policies.                              |
| [Automattic Inc. (Gravatar)](https://automattic.com/privacy/)                                                              | MD5 hash of a member's email address and your IP address                     | Avatar images                                                            | See the Gravatar privacy policy.                                           |
| [ipwho.is](https://ipwhois.io/privacy) (ipwhois.io)                                                                        | The IP address you look up and your own IP address                           | Approximate location in the dashboard                                    | See the ipwho.is privacy policy.                                           |
| [OpenFreeMap](https://openfreemap.org/privacy/)                                                                            | Your IP address and map tile coordinates                                     | Map display in the dashboard                                             | See the OpenFreeMap privacy policy.                                        |
| [Flagpedia.net](https://flagpedia.net/privacy-policy) (flagcdn.com, hosted on Cloudflare)                                  | Your IP address and the requested country code                               | Country flags in the domain check                                        | See the Flagpedia privacy policy.                                          |
| [Vemetric](https://vemetric.com/legal/privacy-policy) (favicon.vemetric.com)                                               | Your IP address and the requested domain name                                | Domain icons in the domain check                                         | See the Vemetric privacy policy.                                           |

The location, map, flag, icon, and avatar requests run in your browser. relay does not proxy them and does not store the result. These providers can set their own cookies or process data outside the EU/EEA. See their privacy policies.

### 5.3 Authorities

We disclose personal data to courts, law enforcement, and supervisory authorities only if the law requires it. We also disclose personal data if we need it to establish, exercise, or defend legal claims. We will tell you about a request unless the law prohibits it.

### 5.4 Sale and advertising

We do not sell personal data. We do not share personal data for cross-context behavioral advertising. We do not use personal data to train AI models.

## 6. International transfers

relay hosts its application, database, and message storage in Germany. We do not transfer message content to our processors outside the EU/EEA. Message content leaves the EU/EEA in two cases. The first case is delivery to the recipient's mail server. The second case is a webhook or MCP client outside the EU/EEA that your organization configures.

The recipient's provider can be outside the EU/EEA. This transfer is necessary to deliver the email that your organization requested. Your organization is responsible for the legal basis for these transfers. It is also responsible for the transfer mechanism.

GitHub operates from the United States. It holds certification under the EU-US Data Privacy Framework[^transfers]. Sentry stores error events in Frankfurt, Germany. Sentry can process account metadata in the United States. Sentry relies on the EU-US Data Privacy Framework and the Standard Contractual Clauses.

The browser-side services in section 5.2 can process data outside the EU/EEA. Your browser contacts them directly. See their privacy policies for their safeguards.

## 7. Retention

| Data                                                                      | Retention                                                                                                                                           |
| ------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| Account, organization, membership, and preference data                    | While your account exists. If you ask us to delete your account, we delete it within 30 days, unless a legal retention duty applies.                |
| Domain and DNS data                                                       | While the domain exists. We delete it with the organization.                                                                                        |
| SMTP credentials and API keys                                             | Until you revoke them or delete the organization. We store them as a hash.                                                                          |
| Raw message bodies and attachments                                        | 30 days. Then we delete the stored files.                                                                                                           |
| Message metadata, headers, SMTP transcripts, and webhook delivery records | While your organization exists, for billing and reporting. We delete them when you delete your organization, unless a legal retention duty applies. |
| DMARC, TLS, and FBL reports                                               | While your organization exists, for reporting. We delete them when you delete your organization, unless a legal retention duty applies.             |
| Suppression list hashes                                                   | Until you remove the entry. We keep a bounce hash from another organization for 30 days.                                                            |
| Server logs                                                               | Up to 30 days                                                                                                                                       |
| Sentry error events                                                       | Up to 90 days                                                                                                                                       |
| Support and feedback                                                      | Until we resolve the request, then up to 90 days                                                                                                    |
| OAuth tokens and consent records                                          | Until expiry or revocation                                                                                                                          |

When a retention period ends, we delete or anonymize the data. If a legal retention duty applies, we restrict the data to the purpose of that duty.

## 8. Cookies and local storage

| Name                   | Type          | Purpose                                              | Duration           |
| ---------------------- | ------------- | ---------------------------------------------------- | ------------------ |
| `sessionid`            | Cookie        | Keeps you signed in                                  | 2 weeks            |
| `csrftoken`            | Cookie        | Protects forms against cross-site request forgery    | 1 year             |
| `django_language`      | Cookie        | Stores your language choice, if set                  | 1 year             |
| `message-preview-mode` | Local storage | Remembers whether you view a message as HTML or text | Until you clear it |

We do not use analytics, advertising, or social media cookies. The session, CSRF, and language cookies are necessary to provide the service you request. Under § 25(2) TDDDG[^tdddg], the law does not require consent for them. The Sentry SDK sends error and session data to Sentry, but it does not store session data in your browser.

You can delete cookies and local storage in your browser at any time. If you block the session cookie, you cannot sign in.

## 9. Your rights

You have the following rights under the GDPR[^rights]:

- Access to your personal data (Article 15 GDPR)
- Rectification of inaccurate data (Article 16 GDPR)
- Erasure of your data (Article 17 GDPR)
- Restriction of processing (Article 18 GDPR)
- Data portability (Article 20 GDPR)
- Objection to processing based on legitimate interests (Article 21 GDPR)
- Withdrawal of consent (Article 7(3) GDPR)
- Complaint to a supervisory authority (Article 77 GDPR)

Consent is voluntary. You can withdraw consent at any time. The withdrawal does not affect the lawfulness of processing before the withdrawal.

To exercise your rights, email us at {{ contact_email }}. We answer within one month. We can ask you to confirm your identity. We do not charge a fee unless a request is manifestly unfounded or excessive.

If you object to processing based on Article 6(1)(f), we will stop the processing. We will stop only if we can show compelling legitimate grounds that override your interests. We will also continue if we need the processing for legal claims.

If you believe that we process your data unlawfully, you can complain to the supervisory authority for our location:

<address style="font-style: normal">
  Die Landesbeauftragte für den Datenschutz und für das Recht auf Akteneinsicht Brandenburg<br>
  Stahnsdorfer Damm 77<br>
  14532 Kleinmachnow<br>
  Germany
</address>

Email: [poststelle@lda.brandenburg.de](mailto:poststelle@lda.brandenburg.de)<br>Phone: +49 33203 356-0<br>Website: [lda.brandenburg.de](https://www.lda.brandenburg.de/)

You can also complain to the supervisory authority in your country.

## 10. Automated decisions and spam filtering

We use automated filters to score spam and detect malware. A filter can hold, reject, or drop a message. This decision affects delivery, not your legal rights. We do not make automated decisions within the meaning of Article 22 GDPR. We do not build profiles of you or your recipients.

If a filter rejected a legitimate message, contact us. We will review the decision.

## 11. Obligation to provide data

You do not have to provide personal data. If you do not provide account data, you cannot create an account. If you do not provide message data, we cannot deliver the message. The law requires some data, for example for tax records. We will tell you when a legal duty applies.

## 12. Children

The service does not target children. We do not knowingly collect personal data from children under 16. If you believe that a child gave us personal data, contact us. We will delete it.

## 13. Security

We protect personal data with technical and organizational measures. These include TLS for data in transit, encryption at rest where supported, one-way hashing of credentials and API keys, access controls, and logging. Our hosting provider holds ISO/IEC 27001:2022 certification.

No method of transmission or storage is completely secure. If a data breach affects your rights, we will notify you and the supervisory authority as required by Articles 33 and 34 GDPR[^breach].

## 14. Changes

We update this policy when our processing changes. The date at the top shows the current version. If a change materially affects your rights, we will announce it on this page and, where required, by email.

## 15. Contact

For privacy questions, contact:

<address style="font-style: normal">
  <strong>Johannes Maron</strong><br>
  Lennéstr. 19<br>
  14469 Potsdam<br>
  Germany
</address>

Email: <a href="mailto:{{ contact_email }}">{{ contact_email }}</a>

## Appendix I: Subprocessors

This table lists the processors that handle personal data on our behalf under Article 28 GDPR. It covers our own processing and the processing that we do for our customers.

| Provider                                                               | Address                                                    | Service and purpose                                                                                                             | Data location                                                                                             | Safeguards                                                                                            |
| ---------------------------------------------------------------------- | ---------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| [Hetzner Online GmbH](https://www.hetzner.com/legal/privacy-policy/)   | Industriestr. 25, 91710 Gunzenhausen, Germany              | Hosting and operation of relay, including cloud servers, the PostgreSQL database, Redis, object storage, and backups            | Falkenstein, Germany                                                                                      | ISO/IEC 27001:2022, Article 28 GDPR data processing agreement                                         |
| [Functional Software, Inc. d/b/a Sentry](https://sentry.io/legal/dpa/) | 45 Fremont Street, 8th Floor, San Francisco, CA 94105, USA | Error and performance monitoring, crash reporting, and the feedback widget for error diagnosis, service stability, and feedback | EU region, Frankfurt, Germany. Sentry can process account and organization metadata in the United States. | EU-US Data Privacy Framework, Standard Contractual Clauses, Article 28 GDPR data processing agreement |

Sentry's EU representative is Sentry Software Netherlands B.V., Schiphol Boulevard 359, 1118 BJ Amsterdam Schiphol, Netherlands. You can contact the representative at compliance@sentry.io.

Sentry uses its own subprocessors. See [Sentry subprocessors](https://sentry.io/legal/subprocessors/) for the current list.

We do not list GitHub in this table because GitHub acts as an independent controller for sign-in. See section 5.2.

We update this table before we add a processor that handles personal data. Customers can object to a change under their data processing agreement.

[^gdpr]: Regulation (EU) 2016/679 of the European Parliament and of the Council of 27 April 2016 (General Data Protection Regulation). See https://eur-lex.europa.eu/eli/reg/2016/679/oj.

[^dpa]: Article 28 GDPR sets out the rules for processors. See https://eur-lex.europa.eu/eli/reg/2016/679/oj.

[^transfers]: The European Commission adopted the EU-US Data Privacy Framework adequacy decision on 10 July 2023. Sentry also relies on the Standard Contractual Clauses in Commission Implementing Decision (EU) 2021/914. See https://www.dataprivacyframework.gov/ and https://eur-lex.europa.eu/eli/dec_impl/2021/914/oj.

[^tdddg]: Telekommunikation-Digitale-Dienste-Datenschutz-Gesetz (TDDDG), § 25. See https://www.gesetze-im-internet.de/ttdsg/__25.html.

[^rights]: Chapter III GDPR sets out these rights. Article 77 GDPR covers complaints to a supervisory authority. See https://eur-lex.europa.eu/eli/reg/2016/679/oj.

[^breach]: Articles 33 and 34 GDPR set out the rules for personal data breaches. See https://eur-lex.europa.eu/eli/reg/2016/679/oj.
