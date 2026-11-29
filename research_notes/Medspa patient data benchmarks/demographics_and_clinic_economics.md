# Medspa Patient Demographics and Single-Location Clinic Economics (US and Canada)

Research date: 2026-11-29. All figures are aggregate industry statistics. AmSpa's State of the Industry report comes out about every two years. The latest edition found is the **2024 report** (survey Sept 2023 to Mar 2024, data year 2023). I found no 2025 or 2026 AmSpa edition in search. Vendor benchmarks (Zenoti, etc.) cover only their own customers, so they are biased toward software-using, often larger operators.

### Quick generator parameter table (recommended defaults)

| Parameter | Recommended default | Range / notes | Basis |
|---|---|---|---|
| % female patients | 89% | 87-90% | AmSpa 2024 (89%), 2022 (88%) |
| % male patients | 11% | 6% (ASPS neuromodulator) to 13% | AmSpa 2017-2024 series; ASPS 2024 |
| Age (female): 18-34 / 35-54 / 55+ | 22% / 54% / 24% | 2022: 26/52/21 | AmSpa 2024 |
| Age (male): 18-34 share | ~24% | rest split 35-54 > 55+ (assumed) | AmSpa 2022 |
| Repeat-patient share of patients | 73% | 65% (2022) to 73% (2023) | AmSpa 2024 |
| Annual revenue, single-location | ~$1.4M mean; skewed | median of small clinics likely <$1M; Zenoti median $1.86M/location | AmSpa 2024; Zenoti 2026; Growth99 |
| Visits per month | 245 | 283 (2022) | AmSpa 2024 / 2022 |
| Visits per day | ~10-12 | 245 / ~22-26 open days | Inference |
| Avg spend per visit | $527 (AmSpa) | Zenoti median ticket $216, P75 $346, P90 $484 | AmSpa 2024; Zenoti 2026 |
| Employees, single-location | 8 | all staff, not only injectors | AmSpa 2024 |
| Injectors/providers | 2-4 | not directly sourced | Inference |
| Active unique patients/year | ~1,000-1,500 | derived | Inference (see below) |
| Packages share of client spend | 29% (2024) | 21% (2023) | Zenoti 2025 |
| Membership penetration of active patients | 5-15% | some practices <3% | Partly inferred; AmSpa/Zenoti |
| Membership monthly price | $99-$199 typical | $50-$200 | Blog-level sources only |
| Canada neuromodulator price | CAD $10-$15/unit | $9-$18 | Clinic and guide pages |

---

## 1. Patient demographics: gender, age, new vs returning, trends

### Takeaway
US medspa patients are about 89% female. Among women, 35-54 is the core bracket at 54%, and 55+ (24%) has overtaken 18-34 (22%). About 73% of patients are repeat patients. The male share has stayed flat to slightly down at 11-13% despite years of "male boom" predictions. The male under-35 segment is growing.

### Cited Findings
- 89% of medspa patients are female (2023 data, 2024 report) — [AmSpa 2024 SOTI recap](https://www.americanmedspa.org/blog/2024-medical-spa-state-of-the-industry-executive-report)
- Female patients by age (2023): 35-54 = 54% (52% in 2022); 55+ = 24% (21% in 2022); 18-34 = 22% (26% in 2022) — [AmSpa 2024 SOTI recap](https://www.americanmedspa.org/blog/2024-medical-spa-state-of-the-industry-executive-report)
- 73% of patients are repeat patients, up from 65% in 2022 — [AmSpa 2024 SOTI recap](https://www.americanmedspa.org/blog/2024-medical-spa-state-of-the-industry-executive-report)
- Female share: 87% (2019) to 88% (2022). Male share: 15% (2017), 13% (2019), 12% (2022). Women 18-34 rose from 24% to 26% of female patients between 2019 and 2022. Men 18-34 rose from 18% to 24% of male patients between 2019 and 2022, the largest gain of any male age group — [AmSpa "Youth Movement", Jan 2023](https://www.americanmedspa.org/news/youth-movement/)
- AmSpa notes men have long been predicted to reach about 18-20% of the market. That has not materialized in its survey data — [AmSpa search summary / Youth Movement](https://www.americanmedspa.org/news/youth-movement/)
- ASPS 2024: about 9.88M neuromodulator procedures, of which about 594k (6%) were on men — [ASPS 2024 Cosmetic Procedures – Men](https://www.plasticsurgery.org/documents/news/statistics/2024/cosmetic-procedures-men-2024.pdf)
- ASPS 2024 share of neuromodulator procedures by age: 20-29 about 1%; 30-39 about 18%; 40-54 about 57%; 55-69 about 23%; 70+ not reported. Caveat: the age and gender tables reflect ASPS member surgeons only, not medspas — [ASPS 2024 age tables (20-29)](https://www.plasticsurgery.org/documents/news/statistics/2024/cosmetic-procedures-ages-20-29-2024.pdf), [30-39](https://www.plasticsurgery.org/documents/news/statistics/2024/cosmetic-procedures-ages-30-39-2024.pdf), [40-54](https://www.plasticsurgery.org/documents/news/statistics/2024/cosmetic-procedures-ages-40-54-2024.pdf), [55-69](https://www.plasticsurgery.org/documents/news/statistics/2024/cosmetic-procedures-ages-55-69-2024.pdf)
- Skytale/Guidepoint Qsight (2024) projects the aesthetic patient base shifting from about 95% to about 90% female. This is a projection, not a count — [Skytale & Qsight, Evolution in Aesthetics, 2024](https://qsight.guidepoint.com/wp-content/uploads/2024/09/Skytale-and-Qsight-Present-Evolution-in-Aesthetics_web.pdf)
- Conflicting figure: ZipDo claims a "2023 AMSA survey" showing 68% women and 32% men. It is unverified and inconsistent with AmSpa's primary data, so I treat it as unreliable — [ZipDo](https://zipdo.co/medical-spa-industry-statistics/)
- Zenoti 2025 (North America medspas on platform): new-guest visits fell 11% and existing-guest visits fell 2% year over year — [Zenoti 2026 Benchmark, Medspa Edition](https://www.zenoti.com/thecheckin/the-2026-beauty-and-wellness-benchmark-report-medspa-edition)
- Zenoti: "42% of loyal guests drive 80% of total revenue" (2025 report). Another Zenoti statistic says 11% of guests (6+ visits) generate 43% of revenue. The two use different definitions — [Zenoti 4 key medspa trends 2025](https://www.zenoti.com/thecheckin/the-4-key-medspa-trends-driving-revenue-growth-in-2025)
- One brand in a 2026 multi-brand study: single-visit clients averaged $355 of H1 spend vs $1,681 for returning clients. Median new-patient growth across 100+ brands was 1.2% — [AmSpa / 100+ medspa brands research, 2026](https://www.americanmedspa.org/news/what-research-from-100-medspa-brands-reveals-about-growth-in-2026/)

### Inferences
- For a generator, use the female age split 22/54/24 (18-34/35-54/55+). To get the requested brackets, one approach is: 18-29 about 10%, 30-39 about 22%, 40-54 about 44%, 55+ about 24%. This split is an inference. It is anchored to ASPS showing 30-39 at about 18% and 40-54 at about 57% of neuromodulator procedures, adjusted toward AmSpa's younger medspa mix.
- Male patients: about 11%, skewed younger than women (about 24% under 35).
- "73% repeat" is a patient-share metric. In a given year, the share of visits by returning patients will be higher, around 85-90%, because repeat patients visit more often (inference).
- "Prejuvenation" is widely discussed, but AmSpa's under-35 female share actually fell between 2022 and 2023. Model it as a modest trend, not a surge.

### Gaps
- No AmSpa 2025 or 2026 SOTI edition was found, so the newest primary demographic data is the 2023 data year.
- No sourced 18-29 vs 30-39 split specific to medspas.
- No Canadian patient demographic data was found (no StatCan series on medspa patients).
- No primary sourced statistic for new-patient share of visits per year.

## 2. Single-location clinic size and economics

### Takeaway
AmSpa's average medspa revenue is about $1.4M (2023), with about 245 visits a month at about $527 average spend and 8 employees per single location. Revenue is highly skewed. A marketing survey found 60% of practices under $500k. Zenoti's software-user median is $1.86M per location, with a median ticket of $216.

### Cited Findings
- Average annual medspa revenue: $1,398,833 (2023), up from $1,307,587 (2022) — [AmSpa 2024 SOTI recap](https://www.americanmedspa.org/blog/2024-medical-spa-state-of-the-industry-executive-report)
- Average 245 patient visits/month. Average spend per visit $527 (down from $536 in 2022) — [AmSpa 2024 SOTI recap](https://www.americanmedspa.org/blog/2024-medical-spa-state-of-the-industry-executive-report)
- 2022 SOTI: 283 visits/month — [AmSpa 2022 SOTI in context](https://www.americanmedspa.org/?p=1093)
- 81% of medspas are single-location. Single-location practices average 8 employees. Multi-location chains average 9 locations — [AmSpa 2024 SOTI recap](https://www.americanmedspa.org/blog/2024-medical-spa-state-of-the-industry-executive-report)
- US medspa count: 8,899 (2022) to 10,488 (2023). Industry above $17B and growing by more than $1B a year — [AmSpa 2024 SOTI recap](https://www.americanmedspa.org/blog/2024-medical-spa-state-of-the-industry-executive-report); [AmSpa Research](https://www.americanmedspa.org/med-spa-statistics)
- Zenoti 2025 data year (North America): revenue per location P90 $4.25M / P75 $2.34M / median $1.86M; average ticket P90 $484 / P75 $346 / median $216; staff utilization P90 80% / P75 56% / median 38%; online booking median 13%; cancellation rate 14% (from 16%); same-store growth +2% — [Zenoti 2026 Benchmark, Medspa Edition](https://www.zenoti.com/thecheckin/the-2026-beauty-and-wellness-benchmark-report-medspa-edition)
- Zenoti: medspa no-show rate about 5% — [Zenoti 4 key medspa trends 2025](https://www.zenoti.com/thecheckin/the-4-key-medspa-trends-driving-revenue-growth-in-2025)
- Growth99 2025 survey: 60% of practices generate under $500k a year — [Growth99 via AmSpa search results](https://americanmedspa.org/blog/new-research-reveals-critical-gaps-in-aesthetic-practice-marketing-strategy-77-of-practices-struggle-with-differentiation)
- Profit margin: average 20-25%, top performers 30-40% (attributed to AmSpa, year unstated) — [Boulevard blog](https://joinblvd.com/blog/average-medical-spa-revenue)
- Injector productivity: 8-14 syringes/day for an experienced RN injector, 4-7 while ramping. Revenue per injector hour $375-$525. Vendor-style source, unverified — [Pulse RevOps med spa KPIs](https://pulserevops.com/industry-kpis/ik0409)

### Inferences
- 245 visits × $527 × 12 is about $1.55M, which is slightly above AmSpa's $1.40M mean. The figures do not perfectly reconcile, but they are in the same order of magnitude.
- Visits per day: about 245/month over 22-26 open days gives about 10-12 visits/day.
- Active unique patients per year: about 2,940 visits/year divided by about 2.0-3.0 visits per patient per year gives about 1,000-1,500 unique patients. A neuromodulator cadence of every 3-4 months gives 3-4 visits for loyal patients, while single-visit patients pull the mean down.
- Providers: 8 employees typically means about 2-4 injectors/providers (RN/NP/PA), 1-2 aestheticians, 1-2 front desk, plus a part-time or contracted medical director. This is not directly sourced.
- Ticket discrepancy: AmSpa's $527 is a self-reported average spend per visit. Zenoti's $216 median ticket includes low-ticket services (facials, follow-ups) and every invoice. For a generator, use a right-skewed (lognormal) distribution with median about $250-$350 and mean about $450-$550.

### Gaps
- No primary source for injector headcount per location or visits per provider per day.
- No sourced revenue distribution (percentiles) from AmSpa. Only Zenoti percentiles, which are biased toward larger operators.

## 3. Memberships and prepaid packages

### Takeaway
Packages are large, at 29% of medspa client spend in 2024 per Zenoti. Membership sales are growing fast (+24% in 2024, +13% in 2025). Membership penetration of active patients is usually low, under 3% at some practices. Members spend about 2.5x more and retain far better. No reliable source gives the share of medspas that offer memberships.

### Cited Findings
- Packages: $29 of every $100 medspa clients spent in 2024, up from $21 (2023) — [Zenoti 4 key medspa trends 2025](https://www.zenoti.com/thecheckin/the-4-key-medspa-trends-driving-revenue-growth-in-2025)
- Membership sales grew 24% in 2024 — [Zenoti 4 key medspa trends 2025](https://www.zenoti.com/thecheckin/the-4-key-medspa-trends-driving-revenue-growth-in-2025) — and 13% in 2025 — [Zenoti 2026 medspa trends](https://www.zenoti.com/thecheckin/medspa-trends-2026)
- Medspas with memberships earned 22% more revenue (Zenoti 2023 benchmark). Members visit 2.9x more often and spend 35% more per visit — [Zenoti membership articles via search](https://www.zenoti.com/thecheckin/how-to-grow-medspa-revenue-with-gift-cards-memberships-and-packages)
- 2026 multi-brand study: members spend about 2.5x non-members and retain about 35 points better. One chain had 94.8% member retention vs 59.6% for non-members. A single-site brand had members spending $1,957 vs $600 in H1 with 73% member retention. Some practices have membership penetration under 3% of active patients — [AmSpa / 100+ brands research 2026](https://www.americanmedspa.org/news/what-research-from-100-medspa-brands-reveals-about-growth-in-2026/)
- Membership price range $50-$200/month, with top medspas around $150 per member/month. Memberships are about 14% of US spa revenue. These are blog figures with no clear primary source — [Dojo Business](https://dojobusiness.com/blogs/news/wellness-spa-membership-revenue)
- Dallas medspa case: members were on track to spend $1,196 more per year than before joining — [Dermatology Times](https://dermatologytimes.com/view/med-spa-subscription-model)

### Inferences
- Generator defaults: about 60-70% of single-location medspas offer a membership (inference; no source found). Among those, 5-15% of active patients are members. Price tiers are about $99, $149 and $199/month, usually credited toward neuromodulator or facials.
- Packages (laser hair removal, microneedling, facial series) at about 20-30% of revenue. Membership dues at about 5-15% of revenue.

### Gaps
- No primary statistic for the % of medspas offering memberships or the median membership price.
- Zenoti's package share is a spend share across its platform, not single-location specific.

## 4. Canada-specific differences

### Takeaway
Canada's medspa and medical aesthetics market is roughly USD 0.8-1.2B (market research estimates, inconsistent). Neuromodulator prices are about CAD $10-$15/unit. Injector scope is set provincially: RNs generally inject under a physician or NP order or directive, and Ontario is reviewing its rules as of 2026. Cosmetic treatments carry GST/HST.

### Cited Findings
- Canada medical aesthetics market: USD 826M (2024, 12.2% CAGR to 2032) per Data Bridge. About USD 1,196M (2025) per MarketsandMarkets. Canada medical spa market about USD 1.1B (2026) per Mobility Foresights. Definitions vary widely — [Data Bridge](https://www.databridgemarketresearch.com/nucleus/canada-medical-aesthetics-market); [MarketsandMarkets](https://www.marketsandmarkets.com/Market-Reports/geography/medical-aesthetics-market/canada); [Mobility Foresights](https://mobilityforesights.com/product/canada-medical-spa-market)
- Zenoti reports medspa revenue grew 10% and locations grew 15% in 2024 across the US and Canada combined (no split) — [Zenoti 4 key medspa trends 2025](https://www.zenoti.com/thecheckin/the-4-key-medspa-trends-driving-revenue-growth-in-2025)
- Regulation is provincial with no national standard. In BC, neuromodulators and fillers are within nursing scope, and physicians either inject or order a BCCNM-licensed nurse to do so after assessment — [CPSBC practice standard](https://www.cpsbc.ca/files/pdf/CPSBC-PS-Injection-Botox-Dermal-Fillers-Sclerotherapy.pdf); [BCCNM RN aesthetics](https://bccnm.ca/RN/learning/aesthetics/Pages/Default.aspx)
- Alberta: RNs are authorized under the Health Professions Restricted Activity Regulation, with practice advice for injectables — [CRNA practice advice](https://www.nurses.ab.ca/media/aigjwpod/injectable-cosmetic-therapies-practice-advice-for-rns.pdf); LPNs — [CLPNA practice advice](https://crpna.ab.ca/wp-content/uploads/2025/02/Injectable-Aesthetic-Therapies-Practice-Advice-RB3.pdf)
- Ontario: nurses need an order or directive to administer Botox. The CPSO permits delegation to nurse injectors with conditions. A 2026 proposal would change how nurses are authorized — [CNO FAQ](https://www.cno.org/standards-learning/practice-support/practice-support-faqs/administering-botox); [Fasken, Sept 2026](https://www.fasken.com/en/knowledge/2026/09/more-than-skin-deep-ontario-considers-a-makeover-of-cosmetic-injection-rules) (page blocked to fetch; summary from search snippet only)
- Neuromodulator price: CAD $9-$18/unit nationally. Toronto $10-$17. Vancouver about $10-$15 ($11-$13 at one clinic). Session $200-$900 — [iFinance Canada 2026 guide](https://ifinancecanada.com/botox-in-canada-costs-results-treatment-areas-financing-options-2026-guide/); [Promethean Clinic Vancouver](https://prometheanclinic.ca/?p=41481); [North Forty News](https://northfortynews.com/category/how-to/everything-canadians-need-to-know-about-botox-injections-safety-cost-and-clinic-guidance/)
- Filler: Toronto listings CAD $325-$650/syringe. National guide gives lips CAD $600-$1,200/syringe, with higher prices in Toronto, Vancouver, Montreal and Calgary — [Lifetimes Canada 2026](https://lifetimescanada.com/blog/aesthetics/dermal-fillers-cost-in-canada-2026-lips-cheeks-and-jawline); [Narcity Toronto](https://www.narcity.com/toronto/a-plastic-surgeon-on-the-most-common-botox-procedures-she-does-in-toronto-what-they-cost)
- Purely cosmetic treatments are subject to GST/HST (up to 15% depending on province) — [LawyerInfo guide](https://lawyerinfo.ca/guides/money-taxes-ip/tax-rules-for-medical-spas-in-canada-when-to-charge-gst-hst-on-botox/)

### Inferences
- The Canadian market is roughly 1/10 to 1/15 of the US $17B, which is consistent with population (about 1/9) and lower per-capita spend. Canadian clinic revenue is probably about CAD $0.8-1.5M for a typical single location. That is not sourced. Scale the US model by an FX rate of about 1.35-1.40 and a lower visit volume.
- Injector mix in Canada is RN-heavy under physician or NP orders. Physician-owned "medical aesthetics clinics" are more common branding than "medspa".
- For generator pricing in CAD: neuromodulator at about $12/unit (US commonly about $12-$16 USD/unit, not researched here) and filler at about $600-$800/syringe.

### Gaps
- No Statistics Canada or Canadian association data on clinic counts, revenue, or patient demographics.
- No Canadian membership or package adoption data.
- Quebec and other provinces' rules were not verified.
