# Marketing Consent and Contact-Data Norms for Medspa / Aesthetic Clinic Patients (US & Canada)

Research date: 2026-11-29. Most of the benchmark sources are vendors (Textus, Klaviyo, Mailchimp, MailerLite, NeverBounce, Sakari). None of them gives a medspa-specific dataset with a disclosed sample. Treat every number below as a planning parameter for synthetic data, not as ground truth.

## 1. SMS and email marketing opt-in rates, and share of records missing email or mobile

### Takeaway
I found no credible published figure for the share of medspa, salon or spa clients who opt in to marketing SMS or email, or for the share of client records missing an email or mobile number. Medspa platforms (SalonIQ, Boulevard, Kitomba) ship "missing contact details" reports and mandatory-field settings. That shows incomplete contact data is a recognized problem, but none of them publishes the rate. Any opt-in or missing-field rates in the generator have to be assumptions, labelled as such.

### Cited Findings
- Retailers' SMS lists are typically about 2% to 10% the size of their email lists. This comes from an older study (the URL indicates 2020), in retail rather than healthcare. — [Tatango](https://www.tatango.com/blog/2020-sms-marketing-statistics/)
- The average opt-in conversion rate for email sign-up forms is about 3.2%. This measures form conversion, not the share of a client base, so it is not directly applicable. — [Stripo](https://stripo.email/blog/opt-in-email-marketing-statistics-benchmarks-and-what-they-mean/)
- Webtonic (2026) cautions against reading a UK self-reported survey figure of "97%" as meaning that 97% of email subscribers also join SMS. — [Webtonic](https://www.webtonic.io/blog/sms-marketing-statistics)
- Medspa compliance guides say appointment-reminder consent and marketing-SMS consent should be separate opt-ins, and that the TCPA requires written consent for marketing texts. — [AesthetixCRM](https://aesthetixcrm.com/the-complete-guide-to-opt-in-text-messaging-laws-strategies/); [AesthetixCRM help: SMS and TCPA compliance](https://help.aesthetixcrm.com/en/articles/1397-sms-and-tcpa-compliance)
- Vendor medspa SMS pages describe point-of-sale or QR opt-in with a first-visit discount as the usual way clients get onto the list. None gives an opt-in percentage. — [EZ Texting med spa](https://www.eztexting.com/use-cases/healthcare/med-spa)
- SalonIQ has a "Client Missing details" report (Menu > Reports > Appointments) and recommends running it daily or weekly. — [SalonIQ: Your Data is Key](https://www.saloniq.com/article/your-data-is-key/)
- Boulevard's Client Records Report exports client email and mobile phone so clinics can audit how complete their contact data is. — [Boulevard help: Client Records Report](https://intercom.help/joinboulevard/en/articles/15591080-client-records-report)
- Kitomba lets salons make the phone number a mandatory Client Card field. — [Kitomba blog](https://www.kitomba.com/blog/?p=6018)

### Inferences
- Medspas book by phone or online, so a mobile number is effectively required for reminders. The share of records missing a phone number should therefore be low (low single-digit %), and email should be missing more often. This is my assumption; no source gives these rates.
- Medspas collect marketing consent on intake forms, separately from reminder (transactional/health-care) consent. A realistic generator should therefore model `sms_marketing_opt_in` independently of `sms_transactional_ok`, with marketing opt-in well below 100% of records that have a phone number. These are suggested placeholder ranges, not sourced: SMS marketing opt-in about 40-70% of records with a mobile number, and email marketing opt-in about 50-80% of records with an email.
- The retail ratio of SMS to email list size (2-10%) almost certainly understates opt-in for appointment-based clinics, where a phone number is collected at every booking. Do not use it directly.

### Gaps
- I found no Zenoti, Boulevard, Vagaro, Mangomint or AmSpa report giving aggregate marketing opt-in rates or contact-completeness rates. These platforms may hold the data but did not publish it in anything I found.
- I found no healthcare-specific (US or Canada) survey of patient opt-in rates for marketing SMS or email.

## 2. SMS and email engagement benchmarks in aesthetics and health

### Takeaway
For SMS, use about 98% open (of delivered messages), about 10-16% click, about 0.6-1.3% opt-out per send, and about 30-40% reply rate for two-way health and wellness messaging (Textus, published Dec 2025). For email, use about 32-38% open (inflated by Apple Mail Privacy Protection), about 1-2.6% click and about 0.2% unsubscribe (Mailchimp all-industry data from Dec 2023, plus 2025-2026 beauty comparisons).

### Cited Findings
**SMS, from Textus "Health & Wellness" benchmarks** (published Dec 1, 2025; data period and sample size not disclosed). All rates are calculated against delivered messages. — [Textus Health & Wellness](https://textus.com/sms-benchmarks/sms-benchmarks-for-health-wellness)
- Open rate: 98%
- Response (reply) rate: 30-40%
- Click-through rate: 10-12%
- Opt-out rate: 0.6-1.3%
- Conversion rate: 1.5-2.0%
- Delivery rate: 98-99%
- Bounce rate: 1-2%
- Average time to read: about 3 minutes
- Average reply time: about 90 seconds

**Other SMS figures**
- Textus beauty and cosmetics SMS click rate: 11-16%. Beauty and personal care: 11-13%. Personal care and services: 10-18%. — [Textus Beauty & Cosmetics](https://textus.com/sms-benchmarks/sms-benchmarks-for-beauty-and-cosmetics); [Textus Beauty & Personal Care](https://textus.com/sms-benchmarks/sms-benchmarks-for-beauty-personal-care); [Textus Personal Care & Services](https://textus.com/sms-benchmarks/sms-benchmarks-for-personal-care-and-services)
- Klaviyo 2026 SMS benchmarks (ecommerce-wide, more than 183,000 customers): click rate 5.6% for campaigns and 9.65% for automated flows, with the top 10% at 10.44% and 16.6%; order rate 0.27% for campaigns and 1.9% for flows. Health and beauty revenue per recipient was $0.32 for campaigns and $2.09 for flows. — [Klaviyo SMS benchmarks](https://klaviyo.com/marketing-resources/sms-benchmarks-by-industry)
- Sakari's generic healthcare SMS unsubscribe rate is 1-2%. It also gives a cross-industry click range of 19-36%, which is much higher than Textus or Klaviyo, probably because it uses different definitions. — [Sakari 2025](https://sakari.io/blog/sms-marketing-benchmarks-2025-performance-metrics-and-industry-insights)
- The 98% SMS open rate is a delivered-message figure that keeps getting repeated, and Mobile Text Alerts puts a more conservative average at about 55%. — [Mobile Text Alerts](https://mobile-text-alerts.com/articles/sms-marketing-benchmarks)
- One med spa SMS vendor suggests an opt-out rate under 2% as a KPI target, without saying where it comes from. — [Textline med spa texting](https://www.textline.com/blog/med-spa-texting)

**Email**
- Mailchimp's all-industry figures are 35.63% open, 2.62% click and 0.22% unsubscribe, with data last updated December 2023. Mailchimp notes that Apple Mail Privacy Protection affects the accuracy of open rates. Its public page has no beauty or healthcare row. — [Mailchimp benchmarks](https://mailchimp.com/resources/email-marketing-benchmarks/)
- NeverBounce's 2025 comparison of beauty and personal care email gives Mailchimp 31.89% open and 1.3% click, Constant Contact 38.72% open and Brevo 25.20% open, with an all-vendor average of 34.32% open. — [NeverBounce 2025 report](https://www.neverbounce.com/blog/2025-email-benchmark-report)
- MailerLite's report (2026, per search summary) puts beauty and personal care at 38.4% open and 0.95% click, the second-lowest click rate of any industry. — [MailerLite benchmarks](https://www.mailerlite.com/blog/email-marketing-benchmarks)

### Inferences
- Suggested per-campaign parameters for synthetic engagement events:
  - SMS: delivered 98-99%, click 8-14%, reply 5-15% on marketing blasts, opt-out (STOP) 0.6-1.5%.
  - Email: open 30-38%, click 1-2.5%, unsubscribe 0.15-0.3%, bounce 1-2%.
- The 30-40% SMS reply rate from Textus likely reflects conversational, two-way messaging such as appointment confirmations. Marketing blasts will draw fewer replies. The 5-15% marketing reply range above is my assumption.

### Gaps
- I found no medspa-specific engagement benchmark with a disclosed methodology. AmSpa and Zenoti did not publish SMS or email engagement numbers in anything I found.
- The Mailchimp industry rows for beauty and personal care and for healthcare were not on its public page.
- I found no Canadian-specific engagement benchmarks.

## 3. Legal basis: US TCPA and Canada CASL, and how they affect the share of patients who can be messaged

### Takeaway
In the US, marketing texts sent with automated systems need prior express written consent under the TCPA. Health-care messages from HIPAA covered entities, such as appointment reminders, fall under a separate, lighter consent exemption. The one-to-one consent rule was vacated in January 2025 and formally removed in 2025. Revocation must be honored by "any reasonable means" within 10 business days.

In Canada, CASL covers both email and SMS. Express consent lasts until withdrawn. Implied consent from an existing business relationship lasts 2 years after a purchase, or 6 months after an inquiry. Unsubscribes must be processed within 10 business days.

For synthetic data, a Canadian patient without express consent becomes un-messageable for marketing 2 years after their last purchase. A US patient without written SMS consent is never messageable by marketing SMS.

### Cited Findings
**US TCPA**
- 47 CFR 64.1200(a)(2) requires "the prior express written consent of the called party" for autodialed or prerecorded calls that include an advertisement or constitute telemarketing to wireless numbers, which covers texts. — [47 CFR 64.1200 (Cornell LII)](https://www.law.cornell.edu/cfr/text/47/64.1200)
- 64.1200(f)(9) defines prior express written consent as a signed written agreement. It must clearly authorize the seller to send such messages and state that consent is not a condition of purchase. — [47 CFR 64.1200 (Cornell LII)](https://www.law.cornell.edu/cfr/text/47/64.1200)
- 64.1200(a)(2) exempts calls that deliver a "health care" message made by or on behalf of a HIPAA "covered entity" or business associate from the written-consent requirement. — [47 CFR 64.1200 (Cornell LII)](https://www.law.cornell.edu/cfr/text/47/64.1200)
- 64.1200(a)(10) lets a consumer revoke consent by any reasonable method, including replying with opt-out keywords, and requires the revocation to be honored within 10 business days. Under 64.1200(a)(12), a single confirmation text with no marketing content is permitted. I could not confirm the effective dates of these paragraphs from the LII page; it lists amendments through 91 FR 67219 (Oct 26, 2026). — [47 CFR 64.1200 (Cornell LII)](https://www.law.cornell.edu/cfr/text/47/64.1200)
- The Eleventh Circuit vacated the FCC's "one-to-one consent" rule on January 24, 2025 (Insurance Marketing Coalition v. FCC). — [Morrison Foerster](https://www.mofo.com/resources/insights/250130-eleventh-circuit-vacates-fcc-s-tcpa-one-to-one-consent-rule); [Kelley Drye](https://www.kelleydrye.com/viewpoints/blogs/ad-law-access/eleventh-circuit-vacates-tcpa-11-consent-rule)
- The FCC then issued a final rule formally removing the one-to-one requirement and restoring the earlier text. — [Goodwin, Sept 2025](https://www.goodwinlaw.com/en/insights/blogs/2025/09/the-fcc-issues-final-rule-formally-eliminating-the-one-to-one-consent-requirement)

**Canada CASL**
- Express consent (verbal or written) has no time limit "unless the recipient withdraws his or her consent." Implied consent is "generally time-limited." Existing-business-relationship implied consent lasts up to 2 years, or 6 months for inquiries and applications. Consent rules apply to messages "such as emails or texts." Unsubscribes must be processed within 10 business days at no cost to the recipient. — [ISED CASL guidance](https://ised-isde.canada.ca/site/canada-anti-spam-legislation/en/node/7)
- CRTC guidance frames the purchase test as whether the recipient made a purchase "within two years immediately before the day on which the message was sent." For subscriptions and memberships, the clock starts when the relationship ends. The onus is on the sender to prove consent. — [CRTC CASL guidance on implied consent](https://crtc.gc.ca/eng/com500/guide.htm) (as quoted in search results; I could not fetch the page directly, HTTP 403)
- The CASL transition period ended July 1, 2017. Relationships created after July 1, 2014 are subject to the statutory implied-consent time limits. — [Gowling WLG](https://gowlingwlg.com/en-ae/insights-resources/articles/2017/casl-three-year-transition-period-ends-on-july-1)
- Conflict: an Intuit QuickBooks help article says implied consent needs a purchase within the last 12 months. This contradicts the 2-year period in the ISED and CRTC guidance, so I would not rely on it. — [Intuit QuickBooks](https://quickbooks.intuit.com/learn-support/en-us/help-article/alerts-notifications/canada-anti-spam-law-casl/L0fJp3GoB_US_en_US)

### Inferences
- Generator logic for Canadian patients: `can_market = express_consent OR (last_purchase_date >= today - 2 years) OR (inquiry_date >= today - 6 months)`, and never if the patient has unsubscribed. Medspas have a high lapse rate, so a meaningful share of a Canadian clinic's historical patients, those with no visit in more than 2 years, will be un-messageable unless they gave express consent.
- Generator logic for US patients: `can_market_sms = written_sms_consent AND NOT revoked`. Email marketing in the US falls under CAN-SPAM, which is opt-out based. I did not research CAN-SPAM in this pass, so email can default to messageable unless the patient has unsubscribed. Appointment-reminder SMS can be modelled as permitted under the health-care exemption, subject to the exemption's conditions.
- Suggested consent fields: `sms_marketing_consent` (bool), `sms_consent_source` (intake_form / web_form / keyword / verbal), `sms_consent_at` (timestamp), `email_marketing_consent`, `casl_consent_type` (express / implied_ebr / none), `unsubscribed_at`. Also derive `marketing_eligible_until` for implied consent in Canada.

### Gaps
- I did not confirm whether the FCC's April 2025 revocation rules took full effect or were partly delayed. Some provisions were reportedly postponed; check the current FCC docket.
- I did not cover state "mini-TCPA" laws (for example Florida, Oklahoma, and Texas SB 140 from 2025) or US state privacy and health-data laws such as Washington's My Health My Data Act.
- I did not cover the CASL penalty amounts or Quebec Law 25 in this pass.

## 4. Safe fictional data conventions: phone numbers, email domains, city and area-code pairs

### Takeaway
Use NANP numbers of the form `(NPA) 555-01XX`, where XX is 00-99. NANPA keeps this block reserved as fictitious, non-working numbers for entertainment and advertising. All other 555 numbers have been returned to the assignable inventory and may be real. For email, use the RFC 2606 reserved domains `example.com`, `example.net` or `example.org`, or the reserved TLDs `.example`, `.test` and `.invalid`. Pair each fictional number with a real metro area code so the data looks realistic.

### Cited Findings
- NANPA says the fictitious, non-working numbers 555-0100 through 555-0199 "will remain reserved for entertainment/advertising." — [NANPA 555 line numbers](https://nanpa.com/numbering/555-line-numbers) (quoted via search result; I could not fetch the page directly, HTTP 403)
- Only 555-0100 through 555-0199 are now specifically reserved for fictional use. Other 555 numbers have been returned for actual assignment. The 100-number reservation was formalized in 1994. — [Wikipedia: 555 (telephone number)](https://en.wikipedia.org/wiki/555_(telephone_number)); [computer.rip history](https://computer.rip/2021-02-20-555-500-710-etc.html)
- As of September 2016, all 555 numbers except 555-1212 (directory assistance) and 555-4334 had been returned to NANPA inventory. — [Wikipedia: 555 (telephone number)](https://en.wikipedia.org/wiki/555_(telephone_number))
- RFC 2606 reserves the TLDs `.test` (testing), `.example` (documentation and examples), `.invalid` (obviously invalid names) and `.localhost` (loopback). It reserves the second-level domains `example.com`, `example.net` and `example.org` for use as examples. RFC 6761 later updated it. — [RFC 2606](https://www.rfc-editor.org/rfc/rfc2606)
- Toronto: 416 is the original area code, 647 was overlaid in March 2001, and 437 is a further overlay. The 905/289/365 overlay complex covers the surrounding GTA. — [Wikipedia: Telephone numbers in Canada](https://en.wikipedia.org/wiki/Telephone_numbers_in_Canada); [CNA NPA History](https://cnac.ca/npa_codes/NPA_History.pdf)
- Vancouver: 604/778/236/672. The 672 overlay was added in 2019. — [CNA NPA History](https://cnac.ca/npa_codes/NPA_History.pdf); [CNA area code map](https://cnac.ca/npa_codes/npa_map.htm)

### Inferences
- Safe phone format: `+1 NPA 555 01XX`, for example `+1 416 555 0142` or `+1 212 555 0187`. This gives only 100 line numbers per area code. For more than about 100 patients per metro, rotate across the metro's overlay codes (for example 416/647/437 for Toronto) or accept duplicate numbers. Never generate numbers outside 555-01XX.
- Mobile-number validators such as libphonenumber may flag 555-01XX numbers as invalid or fictional. Expect that if the application validates numbers.
- Safe email format: `firstname.lastname{n}@example.com`, or a clinic-scoped `@example.org`. Do not use free webmail domains such as gmail.com, because those may be real addresses.
- Metro and area-code pairs: Toronto and Vancouver are sourced above. The following pairs come from my own knowledge and were not checked against NANPA or CNA in this session, so verify them before use:
  - US: New York 212/646/332 (Manhattan), Los Angeles 213/323/310, Miami 305/786, Dallas 214/469/972, Houston 713/281/832, Chicago 312/872, Scottsdale/Phoenix 480/602, Atlanta 404/470/678, San Francisco 415/628, Austin 512/737
  - Canada: Montreal 514/438, Calgary 403/587/825, Edmonton 780/587/825, Ottawa 613/343, Winnipeg 204/431, Halifax 902/782

### Gaps
- I could not fetch the NANPA page or the FCC document DA-26-321A1 (a 2026 FCC PDF that came up in a search on 555 numbers) in this session. I did not confirm whether any 2026 FCC action changed the status of the 555-01XX block. The NANPA statement quoted via search says the block remains reserved.
- I did not verify the US metro area codes and the Canadian metros other than Toronto and Vancouver against a primary source (NANPA NPA reports or the CNA exchange listing).
