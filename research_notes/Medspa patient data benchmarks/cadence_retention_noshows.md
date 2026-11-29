# Medspa Patient Revisit Cadence, Retention, Churn, LTV and No-Shows (US/Canada)

Research date: 2026-11-29. Confidence labels: **[High]** = trade association, peer-reviewed, or large disclosed dataset; **[Med]** = vendor benchmark built on platform data (large, but methodology/sample not fully disclosed; North America); **[Low]** = vendor/consultant blog figure with no cited data (marketing claim).

Main finding: there is almost no independent, peer-reviewed data on medspa retention. Most numbers come from software vendors. The most data-backed are Zenoti's 2026 Beauty & Wellness Benchmark Report (Medspa Edition, CY2025 data, "thousands of medspa locations in North America"), AmSpa's State of the Industry reports (2022 and 2024 editions), and Mangomint's aggregate of 100+ medspas. Figures from Prospyr, OptiMantra and similar blogs are uncited "benchmarks" and should be treated as priors, not facts.

## Q1. Typical revisit interval per treatment

### Takeaway
Revisit timing follows how long each treatment lasts. Neurotoxin is about every 3-4 months (outreach at 10-12 weeks). Filler is 6-18 months depending on product. Laser hair removal, microneedling and peels come as series spaced 2-8 weeks apart, followed by much less frequent maintenance. Facials and HydraFacial are about every 4-8 weeks. IV therapy is weekly while loading, then monthly. Interval data comes from clinical and practice guidance rather than measured revisit data. No source reported *observed* median revisit intervals from medspa patient data.

### Cited Findings
- **Neurotoxin (Botox/Dysport):** results last 3-4 months; recommended reminder at 10-11 weeks (10-12 weeks in Zenoti's automation table) [Low/guidance] — [Zenoti, injectable retention (2026)](https://www.zenoti.com/thecheckin/injectable-patient-retention)
- Neurotoxin cycle 12-14 weeks; outreach around week 10; ">90 days since last Botox" is a medium-risk churn trigger [Low] — [Prospyr churn metrics (Jul 2026)](https://prospyrmed.com/blog/post/churn-metrics-med-spas-retain-clients)
- **Filler:** results last 6-18 months; Juvederm Ultra reminder around 9 months; **Sculptra** reminder at 18-24 months; 14-day post-treatment check-in [Low/guidance] — [Zenoti, injectable retention (2026)](https://www.zenoti.com/thecheckin/injectable-patient-retention)
- Filler cycle 6-12 months, with check-ins at about 6 and 11 months [Low] — [Prospyr (2026)](https://prospyrmed.com/blog/post/churn-metrics-med-spas-retain-clients)
- **Laser hair removal:** initial series of 6-8 sessions spaced 4-6 weeks apart; later gaps stretch to 6-8 weeks on the body and 3-4 weeks on the face; touch-ups every 6-12 months, if needed at all [Low/clinic guidance] — [Time Shopping, laser hair removal frequency](https://time.com/shopping/article/how-often-should-you-get-laser-hair-removal); [LaserAway FAQ](https://www.laseraway.com/faqs/hair-removal/how-many-laser-hair-removal-sessions-will-i-need/); clinical guideline reference: [Guidelines for laser hair removal (PubMed 18330795)](https://pubmed.ncbi.nlm.nih.gov/18330795/)
- **Microneedling:** series of 3-6 sessions spaced 4-6 weeks apart; maintenance every 3-6 months [Low/clinic guidance] — [Time / LaserAway search results](https://www.laseraway.com/?p=19285); [Bustle downtime guide](https://www.bustle.com/style/beauty-treatment-downtimes-recovery-times)
- **Chemical peels:** superficial peels every couple of weeks (typically a series); medium peels every few months; deep peels once or twice a year at most [Low/guidance] — [AEDIT touch-up guide](https://aedit.com/aedition/how-frequently-to-get-non-surgical-cosmetic-procedures-like-dermal-filler-botox-chemical-peel) (as quoted in search snippet; page fetch was rate-limited)
- **Facials / peels / laser (generic):** 4-8 week cycle; nudge at 4-6 weeks [Low] — [Prospyr (2026)](https://prospyrmed.com/blog/post/churn-metrics-med-spas-retain-clients)
- **IV therapy:** loading phase of weekly sessions for 2-4 weeks, then maintenance monthly (some clinics say every 2 weeks; every 6 weeks also cited); athletes weekly or biweekly; acute dehydration or illness usually one-off [Low, clinic marketing] — [AZ IV Medics blog](https://www.azivmedics.com/blogs/iv-therapy/how-often-should-you-get-iv-therapy)
- **GLP-1 (semaglutide/tirzepatide) programs — persistence rather than cadence:** in a Cleveland Clinic cohort of about 1,900 patients, the share still on anti-obesity medication was 44% at 3 months, 33% at 6 months and 19% at 12 months; semaglutide specifically was 63% at 3 months and 40% at 1 year [High] — [Cleveland Clinic ConsultQD](https://consultqd.clevelandclinic.org/cleveland-clinic-study-identifies-factors-associated-with-long-term-use-of-fda-approved-anti-obesity-medications)
- GLP-1: in a US commercially insured cohort, 1-year discontinuation rose from 41% in the lowest copay quintile ($1-54/month) to 51% in the highest ($161-1,460/month) [High] — [PubMed 40464214](https://pubmed.ncbi.nlm.nih.gov/40464214/)
- GLP-1: about half of Danish adults who start semaglutide for weight loss stop within a year (n = 77,310; non-North-American comparator) [High] — [Drugs.com news](https://www.drugs.com/news/discontinue-semaglutide-weight-loss-within-one-year-126705.html)
- Most adults prescribed obesity drugs stop by 3 months (US claims data, 2023) [High] — [Healio (Dec 2023)](https://www.healio.com/news/endocrinology/20231227/most-adults-prescribed-obesity-drugs-discontinue-use-at-3-months)

### Inferences
- Suggested generator defaults (my synthesis, not measured data):
  - Neurotoxin: about 105 days (sd about 25; 4-6 months is common for lapsing patients).
  - HA filler: about 270 days (range 180-540).
  - Biostimulators (Sculptra): about 600 days.
  - Laser hair removal: 6-8 sessions at 35-50 days, then about 0-2 touch-ups per year.
  - Microneedling: 3-6 sessions at 28-42 days, then every 90-180 days.
  - Superficial peel: series of 3-6 at 14-28 days.
  - Facial/HydraFacial: 28-56 days.
  - IV: weekly x 2-4, then 30 days.
  - GLP-1: weekly injections at home, with clinic or refill check-ins every 4 weeks; about 55-65% of patients remain at 3 months, about 30-35% at 6 months and about 20-40% at 12 months.
- Real-world neurotoxin intervals are likely longer than the 3-4 month label, because many patients come 2-3 times a year rather than 4. This is consistent with Prospyr treating ">90 days" as only a *medium* risk flag.
- GLP-1 persistence is probably worse at cash-pay medspas than at insured clinics, because higher out-of-pocket cost is associated with more discontinuation (see the copay-quintile finding).

### Gaps
- No source gives *observed* median days between repeat neurotoxin or filler visits from medspa EMR/POS data. All interval figures are label or guidance values.
- No reliable HydraFacial-specific interval source was retrieved (a "monthly" norm is widely repeated but unverified here).
- No medspa-specific GLP-1 program retention data, and no data on check-in cadence.
- No Canadian-specific cadence data. Clinical intervals should transfer, but this is unverified.

## Q2. First-to-second-visit return, never-return share, annual retention, churn/dormancy

### Takeaway
The second visit is the critical threshold. Zenoti's data shows first rebooks cancel at 37%, but cancellation falls to 4% once a patient has completed a second rebook. Uncited vendor benchmarks put 40-50% of new patients as never returning, 90-day return at about 40%, and annual retention at about 50-60% (top performers 70-80%). AmSpa (2024) says about 73% of visits come from repeat patients. Membership is the strongest retention signal reported (members about 95% vs non-members about 60% retention in one 2026 cohort).

### Cited Findings
- **Cancellation by rebooking stage (Zenoti, CY2025):**

  | Stage | Share of bookings | Cancellation rate |
  |---|---|---|
  | Not rebooked | 43% | 21% |
  | 1st rebook | 24% | 37% |
  | 2nd rebook onward | 33% | 4% |

  [Med] — [Zenoti medspa cancellation rate (2026 report)](https://www.zenoti.com/thecheckin/medspa-cancellation-rate)
- Medspa locations with rebooking rates above 30% see 52% of those appointments fail to become completed visits [Med; year unclear] — [Zenoti](https://www.zenoti.com/thecheckin/medspa-cancellation-rate)
- Medspa visits fell in 2025 year over year: new-guest visits down 11% and existing-guest visits down 2% (same-location basis) [Med] — [Zenoti injectable retention (2026)](https://www.zenoti.com/thecheckin/injectable-patient-retention); [Zenoti medspa trends 2026](https://zenoti.com/thecheckin/medspa-trends-2026)
- **About 73% of medspa patients are repeat patients** (AmSpa 2024 State of the Industry; some secondary sources label the same figure as 2023) [High] — [AmSpa 2024 report recap](https://www.americanmedspa.org/blog/2024-medical-spa-state-of-the-industry-executive-report); secondary: [Webtonic](https://www.webtonic.io/blog/med-spa-aesthetics-lifecycle-and-retention-marketing-statistics)
- 73% of revenue comes from repeat patients at a typical practice [Med, marketing-agency survey] — Growth99, *2026 State of Aesthetic & Elective Wellness Marketing* report, via [Webtonic](https://www.webtonic.io/blog/med-spa-aesthetics-lifecycle-and-retention-marketing-statistics); [Growth99 PDF](https://go.growth99.com/hubfs/Sales%20Content/Report/The%202026%20State%20of%20Aesthetic%20and%20Elective%20Wellness%20Marketing%20Benchmark%20Report_2026.pdf)
- **Retention by membership status (2026):**
  - Multi-location chain: members 94.8% vs non-members 59.6%.
  - Single-site brand: members 73%.
  - Members retain about 35 percentage points better than non-members.

  [Med, analytics vendor cohort] — CorralData via AmSpa, cited by [Webtonic](https://www.webtonic.io/blog/med-spa-aesthetics-lifecycle-and-retention-marketing-statistics)
- Medspa membership sales grew 13% in 2025 [Med] — [Zenoti (2026)](https://www.zenoti.com/thecheckin/injectable-patient-retention)
- **Never-return share:** about 40-50% of new clients never return after their first treatment; a client who has not returned within 90 days of a first visit has a 60% chance of never returning [Low, uncited] — [Prospyr (Jul 2026)](https://prospyrmed.com/blog/post/churn-metrics-med-spas-retain-clients)
- **Return and retention benchmarks (Prospyr):**
  - 90-day first-visit return rate: average 40%, high performers 60%+.
  - Client retention rate: average 50-60%, high performers 70-80%.
  - VIP retention: average 60-70%, high performers 85-95%.

  [Low] — [Prospyr (2026)](https://prospyrmed.com/blog/post/churn-metrics-med-spas-retain-clients)
- **Churn (Prospyr):**
  - Monthly churn: average 5-6%, high performers under 3%.
  - Annual churn: members 15-20% vs non-members up to 55%.

  [Low] — [Prospyr (2026)](https://prospyrmed.com/blog/post/churn-metrics-med-spas-retain-clients)
- **Dormancy definitions in use:** recency buckets of 3, 6, 12 and 18+ months; "lapsed/dormant" means 12-18 months since the last visit [Low] — [Prospyr (2026)](https://prospyrmed.com/blog/post/churn-metrics-med-spas-retain-clients)
- Retention rate of 50-70% for most practices; below 50% signals a problem [Low, uncited] — [OptiMantra benchmarks 2026 (Apr 2026)](https://optimantra.com/blog/med-spa-benchmarks-2026-revenue-retention-utilization-rates)
- Top-performer medspa retention benchmark of 70-80% (metric not defined) [Low] — [Zenoti retention strategies blog](https://www.zenoti.com/thecheckin/client-retention-strategies-for-med-spa-owner)
- One consultant recommends tracking the share of first-visit patients who return within 12 months, and prioritising retention if it is below 35% (rule of thumb) [Low] — surfaced in search results for [Foster Web Marketing](https://www.fosterwebmarketing.com/library/how-top-med-spas-increase-patient-retention.cfm) / [Moxie](https://www.joinmoxie.com/post/aesthetic-treatment-plans-patient-retention) (attribution to a specific page not verified)
- A 5% retention lift raises profit by more than 25%; acquiring a patient costs about 8x more than retaining one (AmSpa contributor, 2019; underlying research not named) [Low] — [AmSpa, "The Power of Patient Retention" (2019)](https://www.americanmedspa.org/news/the-power-of-patient-retention/)

### Inferences
- Suggested generator parameters (my synthesis):
  - P(second visit within 12 months | first visit) is about 0.50-0.60, which implies 40-50% one-and-done.
  - P(return within 90 days) is about 0.40.
  - Once a patient has 3+ completed visits, annual retention is about 0.75-0.85.
  - Overall annual active-patient retention is about 0.55.
  - Members retain at about 0.90-0.95 vs non-members at about 0.55-0.60.
  - Define "at risk" as more than 1.5x the treatment interval since the last visit, "lapsed" as more than 6 months with no visit, and "dormant/churned" as more than 12 months.
- "73% repeat patients" (a share of *visits*) is consistent with about 50% first-visit drop-off. Retained patients visit several times a year, so they dominate visit counts even when half of all new patients never return.
- Zenoti's finding that first rebooks cancel at 37%, higher than unrebooked bookings at 21%, means the generator should model the first rebooked appointment as especially fragile.

### Gaps
- Zenoti's full report has a "client retention rate" section, but it is gated, so the actual retention percentages were not retrieved.
- There is no published, measured first-to-second-visit conversion rate. The 40-50% never-return figure is uncited.
- No published share of the patient base inactive for more than 6 or 12 months.
- No Canadian-specific retention data.

## Q3. Visits per patient per year, LTV, annual spend

### Takeaway
AmSpa puts spend at about $527 per visit (2024 report; $536 in 2022), and Zenoti puts the median ticket at about $216 (it includes non-injectable services). Uncited vendor benchmarks put active patients at 3-6 visits a year, annual revenue per patient at $800-$2,000, and LTV at $1,500-$5,000+. Members spend about 2.5x what non-members spend.

### Cited Findings
- Average spend per medspa visit: $527 (AmSpa 2024 report) and $536 (2022, including aesthetician services) [High] — [AmSpa 2024 recap](https://www.americanmedspa.org/blog/2024-medical-spa-state-of-the-industry-executive-report); [AmSpa 2022 summary](https://americanmedspa.org/blog/the-2022-medical-spa-state-of-the-industry-executive-summary-in-context)
- Average medspa patient visits per month (per location): 245 (2024 report) and 283 (2022) [High]. **Conflict:** one secondary source reports "$245 average monthly spend per patient" from the AmSpa 2023 executive summary, which appears to be a misreading of the visit-count figure — [AmSpa 2024 recap](https://www.americanmedspa.org/blog/2024-medical-spa-state-of-the-industry-executive-report) vs [Webtonic](https://www.webtonic.io/blog/med-spa-aesthetics-lifecycle-and-retention-marketing-statistics)
- Zenoti average ticket: median $216, 75th percentile $346, 90th percentile $484 (2025; up from $454 in 2024) [Med] — [Webtonic citing Zenoti](https://www.webtonic.io/blog/med-spa-aesthetics-lifecycle-and-retention-marketing-statistics); [Zenoti medspa cancellation rate](https://www.zenoti.com/thecheckin/medspa-cancellation-rate)
- Members spend 2.5x more than non-members; at one single-site brand, half-year spend was $1,957 for members vs $600 for non-members (2026) [Med] — CorralData via [Webtonic](https://www.webtonic.io/blog/med-spa-aesthetics-lifecycle-and-retention-marketing-statistics)
- 3-6 visits per year per active patient; annual revenue per patient $800-$2,000; 40-60%+ of patients convert to treatment plans or packages [Low, uncited] — [OptiMantra (Apr 2026)](https://optimantra.com/blog/med-spa-benchmarks-2026-revenue-retention-utilization-rates)
- Patient LTV $1,500-$5,000+ [Low] — [Prospyr KPI benchmarks](https://prospyrmed.com/blog/post/med-spa-kpis-to-track-benchmark-formulas) (via search summary)
- CLV formula used in the industry: average ticket x annual visit frequency x average lifespan in years; average services per client 1.5-2.0 (high performers 2.5+) [Low] — [Prospyr (2026)](https://prospyrmed.com/blog/post/churn-metrics-med-spas-retain-clients)

### Inferences
- A consistency check: $400-500 per visit x 3-4 visits/year gives about $1,200-2,000 per active patient per year. Over a 2-3 year average lifespan, that gives an LTV of about $2,500-5,000, consistent with the vendor ranges.
- For one-and-done patients, LTV is roughly the first-visit ticket (about $300-600).
- Suggested generator mixture:
  - About 45% one-visit patients.
  - About 35% "occasional" patients (2-3 visits/year, 1-3 years).
  - About 20% "loyal/member" patients (5-10 visits/year, 3-6+ years, about 2.5x spend).
- Neurotoxin-only loyal patients: about 3 visits/year x about $400-600.

### Gaps
- No independently measured visits-per-patient-per-year figure for medspas.
- No measured LTV distribution; the vendor ranges are uncited.
- AmSpa per-patient annual spend is not public (the full report is paywalled).
- No Canadian (CAD) spend benchmarks found.

## Q4. No-show and late-cancellation rates

### Takeaway
The best medspa data (Zenoti, North America) shows no-shows at 4% in 2025 (5% in 2024) and cancellations at 14% (16% in 2024). Mangomint's typical-practice cancellation rate is 13.6%. Uncited blogs claim no-shows of 5-10% or even 15-20%, which conflicts with platform data. General outpatient healthcare averages about 23% no-show globally. Deposits are widely recommended. The "95% reduction" claim is vendor marketing.

### Cited Findings
- Medspa no-show rate: 5% (2024) to 4% (2025); cancellation rate 16% (2024) to 14% (2025). All-vertical ranges are 1-4% for no-shows and 4-18% for cancellations in 2025 [Med] — [Zenoti medspa cancellation rate (2026 report, CY2025)](https://www.zenoti.com/thecheckin/medspa-cancellation-rate)
- Medspa average company cancellation rate: 13.59% (average of each business's own rate, 100+ medspas; published Oct 2026, data period unstated). Comparators: skincare 13.45%, beauty & wellness 12.08% [Med] — [Mangomint med spa booking statistics](https://www.mangomint.com/blog/med-spa-booking-statistics/)
- Uncited blog figures:
  - No-show/cancellation combined is "typically 5-10%" [Low] — [OptiMantra (2026)](https://optimantra.com/blog/med-spa-benchmarks-2026-revenue-retention-utilization-rates)
  - No-show rate is 15-20% on average and 8-12% for high performers [Low; conflicts with Zenoti's 4%] — [Prospyr (2026)](https://prospyrmed.com/blog/post/churn-metrics-med-spas-retain-clients)
- One source states that no published study reports a medspa-specific no-show rate [Low] — surfaced via [Keragon blog](https://www.keragon.com/blog/med-spa-no-show-reduction) (search summary)
- **Deposits:** Zenoti claims a 95% reduction in no-shows and cancellations for operators using booking deposits (no year or sample; placed under its payments product) [Low, vendor marketing] — [Zenoti](https://www.zenoti.com/thecheckin/medspa-cancellation-rate)
- **Typical policy parameters (guidance):**

  | Parameter | Standard services | High-ticket (injectables/laser) |
  |---|---|---|
  | Deposit | $25-50 | $100-200 or full prepayment |
  | Cancellation window | 24 hours | 48-72 hours |
  | Late-cancel fee | 25-50% of treatment cost | 50-100% |

  Zenoti's injectable article suggests a $50-100 deposit for high-ticket rebooks [Low/guidance] — [Zenoti](https://www.zenoti.com/thecheckin/medspa-cancellation-rate); [Zenoti injectable retention](https://www.zenoti.com/thecheckin/injectable-patient-retention)
- **Reminders:** a common sequence is 48 hours and 24 hours before the appointment (SMS vendor guidance) [Low] — [Webtonic SMS stats](https://www.webtonic.io/blog/med-spa-aesthetics-sms-marketing-statistics); [Boulevard reminders blog](https://www.joinblvd.com/blog/patient-appointment-reminders)
- **Healthcare comparison:** the global average outpatient no-show rate is about 23% (highest in Africa at 43.0%, lowest in Oceania at 13.2%; 2018 systematic review of 105 studies) [High] — [Dantas et al. 2018, PubMed 29482948](https://www.pubmed.gov/29482948/). Individual studies range from 12% to 42% [High] — [Open-access scheduling systematic review 2024 (PubMed 38983686)](https://pubmed.ncbi.nlm.nih.gov/38983686/)

### Inferences
- Medspa no-show rates (about 4-5%) are far below general outpatient healthcare (about 20%+). This is plausible because visits are elective, self-paid, and often deposit-backed or card-on-file.
- Suggested generator parameters:
  - Base no-show: 4% (range 2-8% by clinic).
  - Cancellation (any): 14%. Of cancellations, assume about 30-40% are "late" (<24-48 hours); this split is a guess, not sourced.
  - Cancellation by rebook stage: 21% unrebooked, 37% first rebook, 4% after the second rebook.
  - Clinics without deposits or reminders: no-show multiplier of about 1.5-2x (unsourced; the 95% deposit claim is not credible as a point estimate).
  - New patients should have higher no-show rates than established ones.

### Gaps
- No source separates late cancellation from early cancellation for medspas.
- No controlled, non-vendor data on the effect of deposits or reminders in medspas (healthcare reminder literature not retrieved within the tool budget).
- No Canadian-specific no-show data.

## Q5. Booking lead time and rebook-at-checkout share

### Takeaway
No source found publishes medspa booking lead time. Rebook-at-checkout is about 40-50% on average (60-70% for top performers) per one uncited vendor. Zenoti's booking mix implies about 57% of bookings are rebooks (first or later) rather than fresh bookings. Online self-booking is a minority of bookings (13-18%).

### Cited Findings
- Rebook rate at exit/checkout: average 40-50%, high performers 60-70%, act if below 50% [Low, uncited] — [Prospyr (2026)](https://prospyrmed.com/blog/post/churn-metrics-med-spas-retain-clients)
- Booking mix: 43% not rebooked, 24% first rebook, 33% second rebook onward (CY2025) [Med] — [Zenoti](https://www.zenoti.com/thecheckin/medspa-cancellation-rate)
- Online booking share: 18% (17.56%) of medspa appointments, vs 36% for skincare and 40% for massage [Med] — [Mangomint](https://www.mangomint.com/blog/med-spa-booking-statistics/). Zenoti: 13% at the median and 32% for the top 10% [Med] — [Zenoti medspa trends 2026](https://zenoti.com/thecheckin/medspa-trends-2026) (via search summary)
- Day-of-week distribution of medspa appointments: Fri 18.5%, Thu 17.8%, Tue 17.5%, Wed 17.5%, Mon 13.9%, Sat 11.6%, Sun 3.2% [Med] — [Mangomint](https://www.mangomint.com/blog/med-spa-booking-statistics/)
- Start-time distribution: the busiest hour is 10am (13.9%), then 11am 12.9%, noon 11.9%, 1pm 11.4%, 2pm 11.0%, 3pm 10.1%, 9am 8.9%, 4pm 8.9%, 5pm 5.7% [Med] — [Mangomint](https://www.mangomint.com/blog/med-spa-booking-statistics/)
- Automated rebooking reminders sent 1-2 weeks before a treatment is due reportedly capture 40-60% more bookings [Low, uncited] — [Prospyr (2026)](https://prospyrmed.com/blog/post/churn-metrics-med-spas-retain-clients)

### Inferences
- Lead time must be modelled from booking type (my assumption, not sourced):
  - Rebook-at-checkout appointments: lead time is roughly the treatment interval (e.g. about 90-110 days for toxin, 28-42 days for series sessions).
  - Fresh bookings by phone or online: probably skewed short (median a few days to about 2 weeks).
  - New-patient consults: probably about 1-3 weeks.
- Rebooked appointments with long lead times are the ones with the 37% first-rebook cancellation rate. Longer lead time probably means higher cancellation risk.

### Gaps
- No published medspa booking lead-time distribution (days from booking to appointment) found from AmSpa, Zenoti, Mangomint, Boulevard or Vagaro.
- No Boulevard, Vagaro or Aesthetic Record benchmark reports surfaced in searches.
- The rebook-at-checkout rate comes from one uncited vendor; Zenoti's gated report may contain a measured figure.
