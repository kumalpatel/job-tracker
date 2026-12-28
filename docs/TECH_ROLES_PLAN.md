# Every kind of tech job: the plan

Planned and agreed on Dec 27, 2026. The goal: consider every kind of tech job at Kumal's level, not only software roles. Level, location, years and the other filters stay as they are.

Counts in this file are from the plan's draft rules, run on a copy of the database on Dec 27, 2026. "Near" is New matches (nearby or remote); "move" is Worth moving for. The finished rules' counts are under Results, at the end.

## Role types

| Role type | Key | Before, near / move | Draft adds | What's new |
|---|---|---|---|---|
| Software | `software` | 253 / 968 | 34 / 113 | Founding, automation, Pega, Appian and Oracle developers; "New Graduate Engineer, Software" |
| Web | `web` | 28 / 22 | 1 / 3 | Webflow, Magento, web SDK |
| Mobile | `mobile` | 7 / 20 | 2 / 0 | Mobile SDK |
| AI & ML | `ai_ml` | 109 / 242 | 7 / 10 | Agent engineer, AI analyst |
| Data | `data` | 134 / 155 | 26 / 44 | Data entry, annotation, governance, GIS, database analyst |
| DevOps & cloud | `devops_cloud` | 70 / 170 | 9 / 19 | OpenShift, cloud support, cloud operations |
| QA & testing | `qa` | 39 / 33 | 8 / 7 | Acceptance and functional testers |
| Security | `security` | 112 / 171 | 53 / 74 | Compliance (GRC), identity, forensics, ISSO |
| IT & systems | `it_systems` | 139 / 249 | 40 / 56 | Service desk, ServiceNow, SAP and Workday admins |
| Solutions & support | `solutions_support` | 107 / 203 | 114 / 208 | Sales engineer, solutions consultant, developer relations |
| Product & platform | `product_platform` | 23 / 38 | 0 / 0 | No change |
| **New:** Networks, telecom & data center | `networks` | in IT & systems | 12 / 41 | Plus 81 jobs moved over from IT & systems |
| **New:** Hardware & electronics | `hardware` | excluded | 25 / 243 | Embedded, firmware, FPGA, RF, circuit boards, avionics electronics |
| **New:** Business analysis & projects | `analysis_projects` | none | 65 / 75 | Business and systems analysts, scrum master, product owner, IT project coordinator |
| **New:** UX & technical writing | `ux_writing` | none | 16 / 69 | Product and UX designers, technical writers |

## Left out, and why

- **Not computing work:** mechanical, civil, manufacturing, propulsion, chip factory process, HVAC and building power.
- **Too vague by title:** plain "Test Engineer", "Field Engineer" or "Project Engineer". Kumal decides later from a list with counts and examples (decided the same day: see Vague titles, at the end).
- **Pure selling:** account executive, account manager, sales development.
- **"AI … Flexible Hours" jobs:** 104 stored from one company. The descriptions that were read say part-time and project-based.
- **Plain Electrical Engineer:** most of the ones seen are power or aerospace work. Electronics, RF and circuit board titles come in.

## How tech is told from non-tech

Today's title rules run first, so jobs already covered stay. The new rules need a tech word next to the job word, and a list of trade and aerospace words blocks the rest.

| Word | In | Out |
|---|---|---|
| Technician | IT Operations, Telecommunications, Avionics Test | Auto, HVAC, Pharmacy |
| Engineer | FPGA, Network Observability, Deployment | Civil, Mechanical, Manufacturing |
| Analyst | HRIS, Identity and Access, Application | Financial, Tax, Payroll |
| Network | Network Security Administrator | "Join Our Talent Network", Provider Network Data Integrity Analyst |
| Security | Information System Security Officer | Security Guard, Industrial Security Analyst |

## Decisions (Kumal, Dec 27, 2026)

1. Four new role types, so the list can be narrowed.
2. UX and product design are included.
3. Plain Electrical Engineer is left out.
4. Technical Account Manager stays hidden.
5. The new Indeed searches take turns, reviewed after a week.
6. Senior and architect jobs stay hidden, even the ones that ask for 3 years or less.
7. The Role menu picks one role type at a time.
8. Master list step 8 (Workday care: don't reopen stored postings) comes right after this feature.

Added with the go:

- Also cover titles the draft missed, such as "Security Control Assessor" and "Network Installation Specialist".
- "Engineering Operations Technician" and similar titles come in if the stored descriptions show data center or IT work.
- Vague titles stay out for now and are listed for Kumal with counts and examples (since decided: see Vague titles, at the end).
- Jobs whose title names a place outside the US ("Partner Engineer, Spain") must not count as nearby or remote. Fix the cause, in a commit of its own.
- Review at least 200 random Worth moving for titles as closely as the nearby ones, and tighten the rules where non-tech jobs get in.
- No job that passes today may disappear, except as a duplicate or because of the overseas fix.

## Indeed: the days

The 29 terms searched before stay daily. 30 new ones take turns, 10 a day, each in Phoenix Metro and Remote (US): 20 more searches a day. Every search covers the last 7 days, so a 3-day turn misses little unless it hits the 50-result cap. One search at a time, the 4-second pause between them, and stop on errors.

- **Day A:** technical business analyst, data operations (business analyst and data entry until Dec 28, 2026; those jobs still pass the filters), solutions consultant, embedded software engineer, technical writer, network technician, IT support specialist, GRC analyst, test automation engineer, data center technician
- **Day B:** sales engineer, UX designer, firmware engineer, database administrator, application support analyst, scrum master, telecommunications technician, information security analyst, Salesforce administrator, cloud administrator
- **Day C:** implementation specialist, business systems analyst, hardware engineer, electronics technician, IT project coordinator, desktop support technician, NOC technician, ERP analyst, software tester, information system security officer

No live search was run while planning, so what each new term finds is unknown until its first turn.

## Scoring

- The formula doesn't change, and no role type gets a bonus.
- Half the score is the rank inside a role type, so the best jobs of a small type can score high, and jobs whose skill words the scorer doesn't know can score low (security compliance, data entry, networks).
- Step 5 teaches the scorer those skill words.

## Tailoring

- A new role type goes through the same path and checks: skills and claims must come from the library, a separate fact check stops the resume if something isn't backed, and gaps become questions.
- Known limits: past job titles aren't reworded, and skills only an excluded entry shows stay off. Postings under 200 characters, or with no usable keywords, give an error instead of a resume.
- Step 6 makes the wording neutral ("a junior software engineer's job search"). The library isn't touched.

## Build steps

Built and tested in a separate copy, then moved in together, between email checks and with no run going.

| # | Step | What could go wrong |
|---|---|---|
| 1 | The dashboard learns the four new types | Must be in place with the Python side, or new types show as "Software" |
| 2 | Narrow the sales rule: sales engineers and presales engineers and consultants come back | A selling job slips in |
| 3 | Wider titles for the existing types | Non-tech jobs get in |
| 4 | The four new types | Aerospace and factory jobs get in |
| 5 | Skill words for the new types | Existing scores shift |
| 6 | Neutral tailoring wording | Software resumes change slightly |
| 7 | Indeed searches in turns | Blocks, or few useful results |
| 8 | STATUS.md and the other docs | |
| + | Jobs whose title names a place outside the US | A US job with a foreign word in its title disappears |

## Time (estimated while planning)

The daily run took 25 min 16 s on Dec 27 (checked). With this feature: about 2.5 minutes more for Workday, which opens about 151 more postings a day, and about 1.5 for Indeed. The first run also scores the added jobs once, about 1 minute.

## Results (Dec 27, 2026)

Checked on a copy of the database from that day, sorted and scored with the old and the finished rules. Untouched, open jobs with no duplicates.

| | Near before | Near after | Move before | Move after |
|---|---|---|---|---|
| Pass the filters | 1,021 | 1,447 | 2,271 | 3,220 |
| Score 60 or more | 201 | 273 | 324 | 454 |

| Role type | Near before → after | Move before → after |
|---|---|---|
| Software | 253 → 289 | 968 → 1,070 |
| Web | 28 → 29 | 22 → 26 |
| Mobile | 7 → 9 | 20 → 20 |
| AI & ML | 109 → 118 | 242 → 250 |
| Data | 134 → 162 | 155 → 200 |
| DevOps & cloud | 70 → 78 | 170 → 181 |
| QA & testing | 39 → 49 | 33 → 40 |
| Security | 112 → 170 | 171 → 251 |
| IT & systems | 139 → 161 | 249 → 243 |
| Networks, telecom & data center | 0 → 36 | 0 → 96 |
| Hardware & electronics | 0 → 27 | 0 → 238 |
| Solutions & support | 107 → 212 | 203 → 417 |
| Business analysis & projects | 0 → 68 | 0 → 75 |
| UX & technical writing | 0 → 16 | 0 → 75 |
| Product & platform | 23 → 23 | 38 → 38 |

Three jobs that passed before don't now: two outside the US (one says Dubai, one APAC) and one duplicate. No title lost its role type.

What differs from the plan:

- "Engineering Operations Technician" comes in only when the title names data center work ("InfraOps"). The other one stored repairs industrial cooling.
- "Build Reliability Engineer" stays out: the descriptions are factory quality work.
- The level rule also reads "III" and up after the new job words ("Scrum Master III"), only on titles the wider rules let in.

Vague titles left out in this step (decided below). Jobs that pass every other filter, all / near:

| Title | All | Near |
|---|---|---|
| Electrical Engineer | 79 | 12 |
| Engineer, Engineer I or II | 45 | 6 |
| Operations Engineer | 43 | 0 |
| Test Engineer | 42 | 6 |
| Field Engineer, field service | 33 | 6 |
| Project Engineer | 33 | 6 |
| Test Technician or Specialist | 27 | 1 |
| Research Scientist | 27 | 8 |
| Integration & Test Engineer | 24 | 1 |
| Reliability, Validation or Quality Engineer | 23 | 2 |
| Integration Technician or Specialist | 20 | 0 |
| Technical Operations Engineer | 18 | 0 |
| Analyst | 16 | 8 |
| Support Specialist or Representative | 15 | 9 |
| Design Engineer | 12 | 4 |
| Systems Engineer (hardware-sounding) | 12 | 1 |
| Technical Specialist | 10 | 0 |
| Technical Trainer | 9 | 2 |
| Application Engineer | 8 | 4 |
| Product Engineer II (mapping software) | 6 | 1 |
| Compliance Analyst | 5 | 2 |
| Security Specialist or Associate | 5 | 2 |

## Vague titles (decided Dec 27, 2026)

Kumal's decision: let these in only when the posting's own description shows software, IT, data, networking or electronics work, in the role type that fits. Plain Electrical Engineer, and mechanical, civil, manufacturing, building power, finance and guard jobs stay out. The rule is `job_tracker/vague_roles.py` and is described in SPEC.md, Vague titles.

On a copy of the database, before and after:

| | Near | Worth moving for |
|---|---|---|
| Jobs that got in | 24 | 78 |
| Of those, scoring 60 or more | 5 | 11 |

- No job that passed before was lost, and no score that was already there moved: vague-title jobs are ranked against the others without joining them.
- When in doubt, a job stays out. Some borderline ones do: a bank's compliance technology analyst, a trainer for security cameras, support for a ticketing app, and two consumer support teams that mostly answer tickets.
- A job with a vague title and no description stays hidden until a read brings one. On the copy that's about 20 jobs, nearly all on Workday.
- Tightened on Dec 28, 2026: data collection testers, and sales engineers and solutions consultants for factory machines, lab diagnostics or animal health, stay out. On a copy of the database, three jobs stopped passing.
- Workday opens about 18 more postings a run, an estimated half a minute (not timed on a real run).
