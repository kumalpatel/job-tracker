# Automatic master list of companies: the plan

Agreed with Kumal on Dec 26, 2026. The daily run finds companies itself (big ones, startups and new ones), keeps the list growing, reads their jobs through the normal filters, and says which companies it can't read. SPEC.md holds the rules for what's already built; this file holds the plan and the company lists.

**Checked** means read from the database, the logs or the live site on the date given. **Estimated** means worked out from checked numbers.

## Phases

| Phase | What | Companies after it | Status |
|---|---|---|---|
| 1 | robots.txt reader, and the big companies the app can already read | 373 | **Done** (Dec 26, 2026) |
| 2 | Faster runs, daily or weekly checks, and the rest of the Workday sites | about 442 | Not started |
| 3 | The Companies page, and ways in for companies the app can't read | the same | Not started |
| 4 | Growing by itself | about 1,500 after 4–6 weeks (estimated) | Not started |
| 5 | Oracle Recruiting reader | +10 (estimated) | Not started |
| 6 | Sitemap reader | +20 (estimated) | Not started |

The 7:00 run adds the phase 1 companies to the database the first time it runs after they're in `data/companies.yaml`. Companies found through Indeed keep coming in on top of these counts.

## Decisions (Kumal, Dec 26, 2026)

1. **Workday companies can be added automatically** (from phase 4), after a robots.txt check, at most 5 a day. Until then they're only added by hand.
2. **Amazon: on hold.** Its robots.txt allows reading and its public search answers, but the careers site's own terms haven't been found or read.
3. **Google: decide after phase 6.** Only the first results page (20 jobs) of a few narrow searches could ever be read, and it needs its own reader.
4. **Y Combinator's company list: skipped**, because of its terms.
5. **Run time goal: 15 minutes** (it was about 10). Anything left over is checked the next day (from phase 2).
6. **The Companies page opens from Settings**, built straight into the approved design with no mockup round.
7. **Turning a company off is a terminal command**, so the page stays read-only. A company that's off stays off, on every job system.

Rules that hold in every phase: follow robots.txt and each site's terms, stop at a block, never get around bot detection, no logins, nothing logs into or reads LinkedIn. The address allow-list grows only by exact hosts that were checked. No job alert sign-ups.

## Phase 1: big companies the app can already read (done)

- robots.txt is read the standard way: the most specific rule wins, allow wins a tie, `*` and `$` work. It moved here from phase 2, before any company was added. Checked against all 291 companies: no answer changed.
- 82 companies added to `data/companies.yaml` (listed below). No database change.
- The daily run gets longer until phase 2: about 25 minutes (estimated from the timed reads on the copy; it was 14 min 56 s on Dec 26, 2026).
- Every one of the 82 was read once on a copy of the database, and all were read to the end, so none needed the `category` option (NVIDIA 593 nearby or remote jobs, Accenture 608). If a site is ever read only in part, that run closes none of its jobs.

## Phase 2: faster runs

- Read the job systems side by side. Each system still gets one request at a time, a second apart, and Workday stays in a single line.
- Check likely companies daily and the rest weekly. "Likely" means a nearby, remote or Worth moving for match so far. A board that wasn't checked never closes a job.
- A 15-minute limit: what's left over is checked the next day, and the log says so.
- Store new jobs that aren't tech roles by title only. Nothing already stored is deleted.
- Add the other 69 Workday sites below, each rechecked with the robots.txt reader first.
- Database: new columns for how often a company is checked and when it's next due.
- Test: one request at a time per system, skipped boards close nothing, timing on a copy.
- Risk: it changes the core of the run.

## Phase 3: the Companies page, and the ones the app can't read

- **A read-only page, opened from Settings → Where jobs come from:** how many companies are covered, which were added in the last 7 days and where each was found, and which big ones can't be read, each with a plain reason and the date it was checked. No add button.
- **Paste a results page:** after a run, list the companies it couldn't read, each with a link to its careers page, already searched for my roles where the site allows that. I open it, copy the whole results page and paste it into the tracker, which picks out the jobs, filters and scores them. The tracker never opens the blocked site itself.
- **Indeed by company name:** daily Indeed searches by company name for those companies, as a backup.
- **Add one job by its link,** for jobs other people send me. It reads the title, company, location and description, scores the job, and always keeps it visible even if my filters would hide it. No duplicates. If the site blocks reading, or it's LinkedIn, I paste the job text instead.
- **No job alert sign-ups.**
- Database: a table for the big companies and why each can't be read, and a mark for jobs added by hand.
- Before building: SPEC.md says the dashboard has no way to add a job or company, and that the feed only asks the job boards' own addresses. Adding a job by its link needs both changed.

## Phase 4: growing by itself

- **Find:** open lists of job boards weekly, Hacker News "Who is hiring" and Common Crawl monthly, Indeed daily. Finds go into a waiting list first.
- **Check:** up to 40 a day get one small look with the link checker's code. The board must answer and have a job. Workday sites need a robots.txt check, at most 5 added a day.
- **No duplicates:** by board address, then by company name. A second board for a known company waits instead of being added (Reddit has one on Greenhouse and one on Ashby).
- **Off stays off,** for the whole company, on every job system.
- **Dead boards:** "not found" on 3 checks over at least 7 days moves a board to a monthly recheck. That never closes its jobs. Blocks, timeouts and server errors don't count.
- Database: the waiting list.

| Source (checked Dec 26, 2026) | Adds | Freshness | Allowed? |
|---|---|---|---|
| [ats-career-boards](https://github.com/7bshiup/ats-career-boards) and [ats-company-slugs](https://github.com/datakit457/ats-company-slugs) | 1,005 boards not in the database | Nov 2026 | Yes: CC BY 4.0 (needs credit) and CC0 |
| Indeed's apply links | 9–22 a day over 3 days | daily | already in use |
| Workday links on Indeed jobs | 156 sites seen, roughly 115 not tested (estimated) | daily | each needs its own robots.txt check |
| Hacker News "Who is hiring" (official API) | 28 boards in December's thread | monthly | robots.txt allows it |
| Common Crawl's index | 74 boards on 1 of 5 Greenhouse pages | about monthly | yes, slowly, one request at a time |
| Y Combinator's list | not used | | no, see Decisions |
| Web search (`duckduckgo_search`) | not used | | no: it depends on a library that imitates a browser |

## Phases 5 and 6: two new readers

- One **Oracle Recruiting** reader, then one **sitemap** reader for SuccessFactors, Phenom and Radancy sites. The companies are listed under "Needs a new reader".
- Each host joins the allow-list one by one, after its robots.txt and its terms have been read. Some companies may drop out there.
- Database: the job systems move out of a fixed list in two tables, with a backup first.

# The companies

## Covered

### Already in the database before phase 1 (291, checked Dec 26, 2026)

**Greenhouse (165):** 6sense, Accenture Federal Services, Affirm, Afresh, Airlock Digital, Airtable, Align, Alpha Financial Markets Consulting, AMAROK, Appian, Appspace, ASSYST, Inc., Atomic Industries, Inc., Axle, Axon, Beacon Biosignals, BetterHelp, BeyondTrust, Bitfocus, Blend Labs, Bluestone Physician Services, Braeburn, C-4 Analytics, C5MI Insight, Cadence Solutions, Cadwell, CareDx, Carvana, CI Azumano, Coforge, Coinbase, Conga, Cordance, Coretelligent, Cybersheath, Databricks, Datadog, DataDome, DeepIntent, Definium Therapeutics, Discord, DistroKid, Doma Technology, DoorDash, Dropbox, Duetto Research, ecoATM LLC, Electrosoft Services Inc, EnergyHub, Everpure, EVERWAY, Evolve vacation rentals, Fairlife, LLC, Fanatics, Fanatics, Fanatics, Figure, First Due, Fivetran, Flex, Flexport, Forge Biologics, FWI (FedWriters, Inc.), GHX, GitLab, GoDaddy, Gradient AI, Grafana Labs, Grove Collaborative, Grüns, Gusto, Health-eCommerce.com, Higher Logic, Horizon Industries Ltd, HUDL, Hungryroot, Huntress Labs, Illumia, Impiricus, Industrial Electric Mfg., Innodata, Instacart, Integrated Specialty Coverages, IPSY, ISPOT, Juno, Justworks, kaléo, Kapitus, Kargo AI, Karman Space & Defense, KEYFACTOR, LaunchDarkly, Litify, Loenbro, Lucid Motors, Machinify, May Mobility, Medallion, Medical Informatics Engineering, Midi Health, Mozilla Corporation, Natera, Neo4j, New Era Technology, Newsela, Newsweek, Nextiva, Nom Nom, Octave, Oddball, Okta, Olsson, ONENERGY, ooma, Opportunity Financial, LLC, Pathward, Patriot Growth Insurance Services, Peak Credit Union, PerfectServe, Ping Identity, Pinterest, Plexus Worldwide, Prendio - BioProcure, PrizePicks, Pyramid Healthcare, RapidSOS, RE Build, Recorded Future, Red Cell Partners, Reddit, Referral Board, Riva Solutions Inc, Roadie, Robots & Pencils, Rocket Lab USA, Samsara, Sigma Computing, Sphinx Defense, Starburst, Steer, Strategic Mission Critical, Stripe, Tebra, Terzo, Toast, Trace3, Transcend Inc., Trase Systems, Treeline Biosciences, TubeScience, tubi, Twilio, Vailexa, Vercel, Verkada, Voyager Technologies, Inc., Waymo, Wikimedia Foundation, WorldStrides, You.com, ZenBusiness, Zeta Global, ZipRecruiter, Zscaler

**Lever (38):** Agile Defense, Agiloft, Ahead, Aledade, Alimentiv, Banner Bank, Clear Capital, CompassX Group, Digital Matter, Distro, Forbright Bank, Gabb Wireless, GoodLeap, Grant Street Group, HHAeXchange, InductiveHealth, Innovative Solutions, Kyverna Therapeutics, Metabase, mo, Model N, Olo, OpenX, PENROD, Planned Parenthood, PointClickCare, Protective, RainFocus, Ro, Seven Starling, Sysdig, True Zero Technologies, TTEC Digital, UltraViolet Cyber, Wealthfront, Woodard & Curran, Xsolla, Zoox

**Ashby (76):** AeroVect, Aevius Labs, Airbyte, Alterra Labs, Apollo Information Systems, ASHBY, Bay AI, Canvas Medical, Checkly, CLERA, ClickHouse, COGENT SECURITY, DDN, Delinea, Flosports, FLOW ENGINEERING, Formation Bio, GameChanger, Gen Digital Inc., Hadrian Automation, Hamsa, Harmonic Security, HARVEY, Headway (NY), Hex, HiveMQ, hudu, Iambic Therapeutics, Inc, IntusCare, Kin Insurance, Latacora, Lazer, Lean Techniques, Linear, LiveKit, Mariana Minerals, Megazone Cloud US, MeridianLink, Neural Earth, Notable, Notion, Onebrief, OpenAI, PAR Technology, Parabolic Surf, Pearl Health, Peek, Perplexity, Plaid, PostHog, Qumulo, Ramp, render, Replit, Revecore, RevenueCat, Sardine, Scan.com, Sentry, SEON, ServiceTitan, Shield, Slide, Spring Health, Supabase, The Voleon Group, Transfr, TRM Labs, van den Boom & Associates, Vanta, Veho, VibeIQ, Virta Health, within, Workhuman, XNRGY Climate Systems

**Workable (3):** Hugging Face, Netguru, RemoFirst

**Workday (9):** Banner Health, Boeing, Intel, Microchip, Northrop Grumman, Republic Services, USAA, Vanguard, Wells Fargo

### Added in phase 1 (82, checked Dec 26, 2026)

Each Greenhouse, Lever and Ashby board was confirmed to belong to the company by its own company name, job links and job texts.

**Greenhouse (48):** Airbnb (`airbnb`), Lyft (`lyft`), Robinhood (`robinhood`), SoFi (`sofi`), Chime (`chime`), Cloudflare (`cloudflare`), MongoDB (`mongodb`), Elastic (`elastic`), Roblox (`roblox`), Figma (`figma`), Asana (`asana`), Anthropic (`anthropic`), SpaceX (`spacex`), Anduril (`andurilindustries`), Scale AI (`scaleai`), HubSpot (`hubspotjobs`), Duolingo (`duolingo`), Squarespace (`squarespace`), Block (`block`), Brex (`brex`), Epic Games (`epicgames`), Riot Games (`riotgames`), Esri (`esri`), Rubrik (`rubrik`), Klaviyo (`klaviyo`), OfferUp (`offerup`), Carta (`carta`), Oscar Health (`oscar`), Upstart (`upstart`), The Trade Desk (`thetradedesk`), Checkr (`checkr`), Lattice (`lattice`), Betterment (`betterment`), Braze (`braze`), Twitch (`twitch`), Peloton (`peloton`), Gemini (`gemini`), FanDuel (`fanduel`), Calm (`calm`), C3 AI (`c3iot`), Intercom (`intercom`), Tripadvisor (`tripadvisor`), CoreWeave (`coreweave`), Neuralink (`neuralink`), Vast (`vast`), StockX (`stockx`), Oura (`oura`), Faire (`faire`)

**Lever (3):** Palantir (`palantir`), Veeva (`veeva`), Outreach (`outreach`)

**Ashby (16):** Snowflake (`snowflake`), Cohere (`cohere`), ElevenLabs (`elevenlabs`), Decagon (`decagon`), Sierra (`sierra`), Lovable (`lovable`), Zapier (`zapier`), 1Password (`1password`), Benchling (`benchling`), Quora (`quora`), Crusoe (`crusoe`), Astronomer (`astronomer`), Docker (`docker`), Lambda (`lambda`), Modal (`modal`), Airwallex (`airwallex`)

**Workday (15):** NVIDIA (`nvidia.wd5/NVIDIAExternalCareerSite`), Accenture (`accenture.wd103/AccentureCareers`), RTX (`globalhr.wd5/REC_RTX_Ext_Gateway`), Leidos (`leidos.wd5/External`), Salesforce (`salesforce.wd12/External_Career_Site`), CrowdStrike (`crowdstrike.wd5/crowdstrikecareers`), Cisco (`cisco.wd5/Cisco_Careers`), Zillow (`zillow.wd5/Zillow_Group_External`), General Dynamics Information Technology (`gdit.wd5/External_Career_Site`), Western Alliance Bank (`westernalliancebank.wd5/WAB`), PayPal (`paypal.wd1/jobs`), Early Warning Services (`earlywarning.wd5/earlywarningcareers`), Capital One (`capitalone.wd12/Capital_One`), Avnet (`avnet.wd1/External`), Choice Hotels (`choicehotels.wd5/External`)

## Readable now, for phase 2 (69 Workday sites, checked Dec 26, 2026)

Each answered one small look, and its robots.txt allowed it.

Adobe (`adobe.wd5/external_experienced`), Mastercard (`mastercard.wd1/CorporateCareers`), Visa (`visa.wd5/Visa`), Target (`target.wd5/targetcareers`), Workday (`workday.wd5/Workday`), HPE (`hpe.wd5/Jobsathpe`), Micron (`micron.wd1/External`), Broadcom (`broadcom.wd1/External_Career`), Applied Materials (`amat.wd1/External`), Booz Allen (`bah.wd1/BAH_Jobs`), AT&T (`att.wd1/ATTGeneral`), Warner Bros. Discovery (`warnerbros.wd5/global`), Fidelity (`fmr.wd1/FidelityCareers`), Morgan Stanley (`ms.wd5/External`), U.S. Bank (`usbank.wd1/US_Bank_Careers`), PNC (`pnc.wd5/External`), Truist (`truist.wd1/Careers`), Bank of America (`ghr.wd1/Lateral-US`), Allstate (`allstate.wd5/allstate_careers`), Travelers (`travelers.wd5/External`), Nationwide (`nationwide.wd1/Nationwide_Career`), GEICO (`geico.wd1/External`), The Hartford (`thehartford.wd5/Careers_External`), CVS Health (`cvshealth.wd1/CVS_Health_Careers`), Cigna (`cigna.wd5/cignacareers`), Elevance Health (`elevancehealth.wd1/ANT`), Humana (`humana.wd5/Humana_External_Career_Site`), Centene (`centene.wd5/Centene_External`), McKesson (`mckesson.wd3/External_Careers`), Pfizer (`pfizer.wd1/PfizerCareers`), Merck (`msd.wd5/SearchJobs`), Abbott (`abbott.wd5/abbottcareers`), Medtronic (`medtronic.wd1/MedtronicCareers`), Stryker (`stryker.wd1/StrykerCareers`), Gilead (`gilead.wd1/gileadcareers`), Amgen (`amgen.wd1/Careers`), 3M (`3m.wd1/Search`), GE Aerospace (`geaerospace.wd5/GE_ExternalSite`), GE HealthCare (`gehc.wd5/GEHC_ExternalSite`), GE Vernova (`gevernova.wd5/Vernova_ExternalSite`), General Motors (`generalmotors.wd5/Careers_GM`), Nordstrom (`nordstrom.wd501/nordstrom_careers`), Motorola Solutions (`motorolasolutions.wd5/Careers`), Marvell (`marvell.wd1/MarvellCareers`), DriveTime (`drivetime.wd1/DriveTime`), HonorHealth (`honorhealth.wd12/HonorHealth_careers`), Cable One (`cableone.wd1/cable_one_external_careers`), Maricopa County (`maricopa.wd1/MC_External`), Shift4 (`shift4payments.wd108/Shift4_External_CareerSite`), Trimble (`trimble.wd1/TrimbleCareers`), Thomson Reuters (`thomsonreuters.wd5/External_Career_Site`), Cardinal Health (`cardinalhealth.wd1/EXT`), KeyBank (`keybank.wd5/External_Career_Site`), M&T Bank (`mtb.wd5/MTB`), Fifth Third (`fifththird.wd5/53careers`), Optiv (`optiv.wd5/Optiv_Careers`), Guidehouse (`guidehouse.wd1/External`), Illumina (`illumina.wd1/illumina-careers`), Genesys (`genesys.wd1/Genesys`), PTC (`ptc.wd1/PTC`), Mass General Brigham (`massgeneralbrigham.wd1/MGBExternal`), PulteGroup (`pultegroup.wd1/PGI`), Tokyo Electron (`tel.wd3/TEL-Careers`), First American (`firstam.wd1/firstamericancareers`), Concentrix (`cnx.wd1/external_global`), Otis (`otis.wd504/REC_Ext_Gateway`), Taylor Morrison (`taylormorrison.wd1/TaylorMorrisonCareers`), Johnson & Johnson (`jj.wd5/JJ`), FIS (`fis.wd5/SearchJobs`)

## Needs a new reader (checked Dec 26, 2026)

| Reader | Companies | Notes |
|---|---|---|
| Oracle Recruiting (phase 5) | Oracle, Texas Instruments, Honeywell, JPMorgan Chase, American Express, Mayo Clinic, Marriott, Hilton, Kroger, onsemi | Oracle's public search answered with no login. JPMorgan's robots.txt gave a redirect, so it may be skipped. onsemi's site asks for 10 seconds between requests |
| Sitemap (phase 6) | SuccessFactors: APS, SRP, American Airlines, EY, Freeport-McMoRan. Phenom: BAE Systems, Southwest, United, UPS, Sprouts, Fiserv. Radancy: Charles Schwab, Progressive, UnitedHealth, CommonSpirit (Dignity Health), L3Harris, Charter, Intuit, Ford, Synchrony | One site of each kind was tried (APS, Cisco, Intuit): a public sitemap of job pages with structured data |
| Own reader (undecided) | Google, Amazon, Qualcomm | See Decisions. Qualcomm's robots.txt allows its public job search, and it answered |
| Avature (not planned) | Deloitte, ServiceNow, Siemens, TSMC, Electronic Arts | No public feed tested |

## Can't be read, and why (checked Dec 26, 2026)

| Why | Companies |
|---|---|
| Their terms don't allow it | Apple ("robot", "spider" or "other automatic device"), Meta (needs written permission) |
| The site refused the one request | Microsoft (429), Netflix (403; its streaming service's terms also bar robots), Tesla (403), eBay (403), Uber (406) |
| Workday site, robots.txt doesn't allow it | Home Depot, Lowe's, Citi, T-Mobile, CACI, Caterpillar, Zoom, Palo Alto Networks, Nike, Arizona State University |
| The job system's robots.txt doesn't allow it (SmartRecruiters) | SAP, Bosch |
| robots.txt couldn't be read at the Workday address tried | Walmart, Dell, Comcast, Eli Lilly (422 each; the address was a guess and may be wrong), U-Haul (500), NXP (checked Dec 23, 2026) |
| No Arizona or remote filter on the site | Autodesk, HP, Disney, BlackRock, Expedia (some of these addresses may not be the main careers site) |
| No location filter at all | KLA |
| The board is empty, so nothing confirms it's theirs | Spotify (`lever/spotify`), Confluent (`ashby/confluent`) |
| No reader for the system | Best Buy (BrassRing), Starbucks (Eightfold) |

## Not worked out yet (tried once on Dec 26, 2026)

- **No answer:** AMD, State Farm, PwC, Delta, Costco, PetSmart, Amkor, Blue Cross Blue Shield of Arizona, Paychex, S&P Global, NCR Atleos.
- **System unclear, or not matched to a reader:** IBM, Goldman Sachs, Liberty Mutual, Lockheed Martin, SAIC, Peraton, Verizon, Cox, Lumen, KPMG, Cognizant, Infosys, FedEx, ADP, Deere, Insight Enterprises, Benchmark Electronics, Knight-Swift, Desert Financial, State of Arizona, City of Phoenix, University of Arizona, Phoenix Children's, PlayStation, TikTok.
