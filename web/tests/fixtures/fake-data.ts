/**
 * Test fixtures: the fake data the app shell was built with. The page and store tests render it
 * directly; tests/fixtures/db.ts loads it into a throwaway SQLite file for the data-module tests.
 * "Today" is fixed at FAKE_TODAY so every date below means the same thing on every run.
 */
import type { Job, Resume, RunInfo, Settings, SourceInfo } from "@/lib/types"

export const FAKE_TODAY = "2026-12-18"

export const FAKE_RUN: RunInfo = { date: FAKE_TODAY, time: "7:00 AM" }

export const FAKE_SETTINGS: Settings = {
  aging: { olderAfterDays: 3, hideAfterDays: 14 },
  cutoff: 60,
  filters: { maxRequiredYears: null, places: { phoenix_metro: true, tucson: true, prescott: true, casa_grande_maricopa: true }, remote: true, worthMoving: true },
  passing: 142,
  movingPassing: 40,
  salesHidden: [
    { id: "9001", title: "Presales Systems Engineer", company: "Mesa Grid" },
    { id: "9002", title: "Sales Engineer - Commercial - East", company: "Fleetline" },
  ],
  filtersPending: false,
}

export const FAKE_SOURCES: SourceInfo[] = [
  { key: "greenhouse", name: "Greenhouse", boards: 61, what: "61 company job boards", enabled: true, found: 58, check: { state: "ok", checked: 61 } },
  { key: "lever", name: "Lever", boards: 34, what: "34 company job boards", enabled: true, found: 31, check: { state: "ok", checked: 34 } },
  { key: "ashby", name: "Ashby", boards: 22, what: "22 company job boards", enabled: true, found: 19, check: { state: "ok", checked: 22 } },
  { key: "workable", name: "Workable", boards: 25, what: "25 company job boards", enabled: true, found: 12, check: { state: "partial", checked: 25, failed: 2, problems: [{ name: "Northwind", error: "HTTP 503" }, { name: "Arroyo Health", error: "timed out" }] } },
  { key: "workday", name: "Workday", boards: 9, what: "9 company career sites · Arizona and remote jobs only", enabled: true, found: 640, check: { state: "ok", checked: 9 } },
  { key: "indeed", name: "Indeed", boards: null, what: "Search: software or data, Phoenix Metro", enabled: false, found: 0, check: { state: "unchecked" } },
]

export const FAKE_RESUME: Resume = {
  fileName: "resume.md",
  uploadedOn: "2026-12-12",
  pages: 1,
  skills: ["Python", "SQL", "React", "TypeScript", "FastAPI", "PostgreSQL", "dbt", "Tableau", "pandas", "Tailwind", "Git"],
}

export const FAKE_JOBS: Job[] = [
  {
    "id": "gen-28",
    "title": "Web Application Developer",
    "company": "Mesa Verde Logistics",
    "location": "Scottsdale, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "software",
    "score": 96,
    "foundOn": "2026-12-18",
    "salary": [
      112,
      132
    ],
    "reasons": [
      "TypeScript and React both named in the posting",
      "Title fits, but the experience ask is high",
      "Scottsdale, inside your Phoenix-metro filter"
    ],
    "flags": [
      "Asks for 5+ years of professional experience"
    ],
    "about": "Mesa Verde Logistics is hiring for its engineering team.",
    "does": [
      "Build and ship features with TypeScript and React.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "TypeScript.",
      "Some React.",
      "5+ years of professional experience."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-28"
  },
  {
    "id": "cinder-fullstack",
    "title": "Software Engineer, Full-Stack",
    "company": "Cinder Labs",
    "location": "Remote (US)",
    "remote": true,
    "source": "Greenhouse",
    "family": "software",
    "score": 95,
    "foundOn": "2026-12-18",
    "salary": [
      110,
      135
    ],
    "reasons": [
      "Python + React stack matches 9 of your 11 listed skills",
      "Asks for 1–3 years, right where you are",
      "Remote across US time zones, salary listed"
    ],
    "flags": [],
    "about": "Cinder Labs builds scheduling software for wildfire crews and county emergency teams.",
    "does": [
      "Ship features end to end across a FastAPI backend and a React + TypeScript front end.",
      "Own small projects from design doc to release, with a senior engineer as your partner.",
      "Help keep the test suite fast and the deploy pipeline green."
    ],
    "wants": [
      "1–3 years building web apps professionally, or equivalent project work.",
      "Comfort with SQL, REST APIs and Git-based review.",
      "Clear writing; the team works mostly async."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/cinder-fullstack"
  },
  {
    "id": "gen-16",
    "title": "Full-Stack Developer",
    "company": "Estrella Retail Group",
    "location": "Remote (US)",
    "remote": true,
    "source": "Ashby",
    "family": "software",
    "score": 95,
    "foundOn": "2026-12-18",
    "reasons": [
      "Postgres and Tailwind both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Remote within the US"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Estrella Retail Group is hiring for its engineering team.",
    "does": [
      "Build and ship features with Postgres and Tailwind.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Postgres.",
      "Some Tailwind.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-16"
  },
  {
    "id": "gen-31",
    "title": "Associate Web Developer",
    "company": "Coronado Cyber",
    "location": "Peoria, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "software",
    "score": 95,
    "foundOn": "2026-12-18",
    "salary": [
      90,
      103
    ],
    "reasons": [
      "Node and Django both named in the posting",
      "Title fits, but the experience ask is high",
      "Peoria, inside your Phoenix-metro filter"
    ],
    "flags": [
      "Asks for 5+ years of professional experience"
    ],
    "about": "Coronado Cyber is hiring for its engineering team.",
    "does": [
      "Build and ship features with Node and Django.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Node.",
      "Some Django.",
      "5+ years of professional experience."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-31"
  },
  {
    "id": "gen-37",
    "title": "React Engineer, Design Systems",
    "company": "Camelback Health Partners",
    "location": "Peoria, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "software",
    "score": 95,
    "foundOn": "2026-12-17",
    "reasons": [
      "Django and Tailwind both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Peoria, inside your Phoenix-metro filter"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Camelback Health Partners is hiring for its engineering team.",
    "does": [
      "Build and ship features with Django and Tailwind.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Django.",
      "Some Tailwind.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-17"
      }
    ],
    "url": "https://example.com/jobs/gen-37"
  },
  {
    "id": "gen-4",
    "title": "Associate Web Developer",
    "company": "Desert Bloom Credit Union",
    "location": "Remote (US)",
    "remote": true,
    "source": "Ashby",
    "family": "software",
    "score": 94,
    "foundOn": "2026-12-18",
    "salary": [
      108,
      119
    ],
    "reasons": [
      "FastAPI and TypeScript both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Remote within the US"
    ],
    "flags": [],
    "about": "Desert Bloom Credit Union is hiring for its engineering team.",
    "does": [
      "Build and ship features with FastAPI and TypeScript.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "FastAPI.",
      "Some TypeScript.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-4"
  },
  {
    "id": "gen-68",
    "title": "Junior Full-Stack Engineer, Customer Experience Platform",
    "company": "Lowell Observatory Research Computing",
    "location": "Tucson, AZ",
    "remote": false,
    "source": "Indeed",
    "family": "software",
    "score": 94,
    "foundOn": "2026-11-24",
    "salary": [
      97,
      116
    ],
    "reasons": [
      "Node and FastAPI both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Tucson, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Lowell Observatory Research Computing is hiring for its engineering team.",
    "does": [
      "Build and ship features with Node and FastAPI.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Node.",
      "Some FastAPI.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "interviewing",
    "history": [
      {
        "status": "new",
        "date": "2026-11-24"
      },
      {
        "status": "saved",
        "date": "2026-11-26"
      },
      {
        "status": "applied",
        "date": "2026-11-28"
      },
      {
        "status": "interviewing",
        "date": "2026-12-07"
      }
    ],
    "next": "Take-home due Wed, Dec 23",
    "url": "https://example.com/jobs/gen-68"
  },
  {
    "id": "gen-45",
    "title": "Web Application Developer",
    "company": "Hohokam Freight & Warehousing Cooperative",
    "location": "Phoenix, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "software",
    "score": 93,
    "foundOn": "2026-12-17",
    "reasons": [
      "Node and Python both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Phoenix, inside your Phoenix-metro filter"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Hohokam Freight & Warehousing Cooperative is hiring for its engineering team.",
    "does": [
      "Build and ship features with Node and Python.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Node.",
      "Some Python.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-17"
      }
    ],
    "url": "https://example.com/jobs/gen-45"
  },
  {
    "id": "gen-49",
    "title": "Web Application Developer",
    "company": "Lowell Observatory Research Computing",
    "location": "Remote (US)",
    "remote": true,
    "source": "Workable",
    "family": "software",
    "score": 93,
    "foundOn": "2026-12-14",
    "reasons": [
      "Python and Node both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Remote within the US"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Lowell Observatory Research Computing is hiring for its engineering team.",
    "does": [
      "Build and ship features with Python and Node.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Python.",
      "Some Node.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-14"
      }
    ],
    "url": "https://example.com/jobs/gen-49"
  },
  {
    "id": "gen-61",
    "title": "Data Engineer, Early Career",
    "company": "Lowell Observatory Research Computing",
    "location": "Scottsdale, AZ",
    "remote": false,
    "source": "Ashby",
    "family": "data",
    "score": 93,
    "foundOn": "2026-12-13",
    "reasons": [
      "dbt and Tableau both named in the posting",
      "Title fits, but the experience ask is high",
      "Scottsdale, inside your Phoenix-metro filter"
    ],
    "flags": [
      "Asks for 5+ years of professional experience",
      "No salary listed"
    ],
    "about": "Lowell Observatory Research Computing is hiring for its data team.",
    "does": [
      "Answer business questions with dbt and Tableau.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "dbt.",
      "Some Tableau.",
      "5+ years of professional experience."
    ],
    "status": "saved",
    "history": [
      {
        "status": "new",
        "date": "2026-12-13"
      },
      {
        "status": "saved",
        "date": "2026-12-15"
      }
    ],
    "next": "Tailor resume, then apply",
    "url": "https://example.com/jobs/gen-61"
  },
  {
    "id": "gen-23",
    "title": "Reporting & Insights Analyst",
    "company": "Coronado Cyber",
    "location": "Glendale, AZ",
    "remote": false,
    "source": "Workable",
    "family": "data",
    "score": 92,
    "foundOn": "2026-12-18",
    "salary": [
      84,
      94
    ],
    "reasons": [
      "Power BI and Airflow both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Glendale, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Coronado Cyber is hiring for its data team.",
    "does": [
      "Answer business questions with Power BI and Airflow.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Power BI.",
      "Some Airflow.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-23"
  },
  {
    "id": "gen-3",
    "title": "Operations Analyst (SQL / Tableau)",
    "company": "Mojave Metrics",
    "location": "Prescott, AZ",
    "remote": false,
    "source": "Indeed",
    "family": "data",
    "score": 91,
    "foundOn": "2026-12-18",
    "reasons": [
      "dbt and Snowflake both named in the posting",
      "Title fits, but the experience ask is high",
      "Prescott, inside your Phoenix-metro filter"
    ],
    "flags": [
      "Asks for 5+ years of professional experience",
      "No salary listed"
    ],
    "about": "Mojave Metrics is hiring for its data team.",
    "does": [
      "Answer business questions with dbt and Snowflake.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "dbt.",
      "Some Snowflake.",
      "5+ years of professional experience."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-3"
  },
  {
    "id": "gen-18",
    "title": "Data Analyst II, Revenue Cycle Operations and Patient Financial Services",
    "company": "Camelback Health Partners",
    "location": "Peoria, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "data",
    "score": 91,
    "foundOn": "2026-12-18",
    "salary": [
      91,
      104
    ],
    "reasons": [
      "Tableau and SQL both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Peoria, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Camelback Health Partners is hiring for its data team.",
    "does": [
      "Answer business questions with Tableau and SQL.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Tableau.",
      "Some SQL.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-18"
  },
  {
    "id": "gen-48",
    "title": "Associate Software Engineer",
    "company": "Superstition Systems",
    "location": "Phoenix, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "software",
    "score": 91,
    "foundOn": "2026-12-16",
    "reasons": [
      "TypeScript and Node both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Phoenix, inside your Phoenix-metro filter"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Superstition Systems is hiring for its engineering team.",
    "does": [
      "Build and ship features with TypeScript and Node.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "TypeScript.",
      "Some Node.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-16"
      }
    ],
    "url": "https://example.com/jobs/gen-48"
  },
  {
    "id": "gen-57",
    "title": "Software Engineer, Internal Tools & Developer Productivity",
    "company": "Tonto Cloud",
    "location": "Remote (US)",
    "remote": true,
    "source": "Greenhouse",
    "family": "software",
    "score": 91,
    "foundOn": "2026-12-01",
    "reasons": [
      "React and TypeScript both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Remote within the US"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Tonto Cloud is hiring for its engineering team.",
    "does": [
      "Build and ship features with React and TypeScript.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "React.",
      "Some TypeScript.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-01"
      }
    ],
    "url": "https://example.com/jobs/gen-57"
  },
  {
    "id": "arroyo-analyst",
    "title": "Data Analyst",
    "company": "Arroyo Health",
    "location": "Tempe, AZ",
    "remote": false,
    "source": "Lever",
    "family": "data",
    "score": 90,
    "foundOn": "2026-12-18",
    "salary": [
      68,
      82
    ],
    "reasons": [
      "SQL, Tableau and Python all named in the posting",
      "Healthcare reporting matches your clinic dashboard project",
      "Tempe office, 20 minutes from you"
    ],
    "flags": [],
    "about": "Arroyo Health runs 14 community clinics across the East Valley.",
    "does": [
      "Build and maintain Tableau dashboards for clinic operations.",
      "Write SQL against the patient-visit warehouse to answer weekly questions.",
      "Partner with nurse managers to define the metrics that matter."
    ],
    "wants": [
      "0–2 years in an analyst role, internships count.",
      "Strong SQL; Python or R is a plus.",
      "Able to explain numbers to people who don't love numbers."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/arroyo-analyst"
  },
  {
    "id": "kiva-web",
    "title": "Web Engineer",
    "company": "Kiva Pay",
    "location": "Remote (US)",
    "remote": true,
    "source": "Lever",
    "family": "software",
    "score": 90,
    "foundOn": "2026-10-27",
    "salary": [
      92,
      105
    ],
    "reasons": [
      "React, TypeScript and Node",
      "Payments front end",
      "Remote, salary listed"
    ],
    "flags": [],
    "about": "Kiva Pay builds checkout pages for small online shops.",
    "does": [
      "Build checkout UI.",
      "Own front-end performance.",
      "Work with the API team."
    ],
    "wants": [
      "1–3 years.",
      "React.",
      "Attention to detail."
    ],
    "status": "offer",
    "history": [
      {
        "status": "new",
        "date": "2026-10-27"
      },
      {
        "status": "saved",
        "date": "2026-10-28"
      },
      {
        "status": "applied",
        "date": "2026-10-30"
      },
      {
        "status": "interviewing",
        "date": "2026-11-12"
      },
      {
        "status": "offer",
        "date": "2026-12-14"
      }
    ],
    "next": "$98k offer, reply by Tue, Dec 22",
    "url": "https://example.com/jobs/kiva-web"
  },
  {
    "id": "gen-15",
    "title": "Data Engineer, Early Career",
    "company": "Camelback Health Partners",
    "location": "Scottsdale, AZ",
    "remote": false,
    "source": "Lever",
    "family": "data",
    "score": 90,
    "foundOn": "2026-12-18",
    "salary": [
      84,
      96
    ],
    "reasons": [
      "Airflow and Excel both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Scottsdale, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Camelback Health Partners is hiring for its data team.",
    "does": [
      "Answer business questions with Airflow and Excel.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Airflow.",
      "Some Excel.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-15"
  },
  {
    "id": "ocotillo-data-eng",
    "title": "Data Engineer I",
    "company": "Ocotillo Water",
    "location": "Remote (US)",
    "remote": true,
    "source": "Lever",
    "family": "data",
    "score": 89,
    "foundOn": "2026-12-18",
    "salary": [
      92,
      110
    ],
    "reasons": [
      "Python, SQL and Airflow are the whole stack",
      "“Engineer I” level, 0–2 years",
      "Remote, salary listed"
    ],
    "flags": [],
    "about": "Ocotillo Water runs meter and usage analytics for 30 Arizona water districts.",
    "does": [
      "Build Airflow pipelines that load meter readings every 15 minutes.",
      "Write data-quality checks so leak alerts don't fire falsely.",
      "Pair with analysts on new reporting tables."
    ],
    "wants": [
      "0–2 years with Python and SQL.",
      "Some cloud (AWS or GCP).",
      "Interest in public utilities."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/ocotillo-data-eng"
  },
  {
    "id": "gen-24",
    "title": "Software Developer, Early Career (Remote, US Time Zones Only)",
    "company": "Pinnacle Peak Insurance",
    "location": "Phoenix, AZ",
    "remote": false,
    "source": "Indeed",
    "family": "software",
    "score": 89,
    "foundOn": "2026-12-18",
    "salary": [
      97,
      119
    ],
    "reasons": [
      "Django and Postgres both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Phoenix, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Pinnacle Peak Insurance is hiring for its engineering team.",
    "does": [
      "Build and ship features with Django and Postgres.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Django.",
      "Some Postgres.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-24"
  },
  {
    "id": "basalt-analytics-eng",
    "title": "Analytics Engineer",
    "company": "Basalt & Pine",
    "location": "Phoenix, AZ",
    "remote": false,
    "source": "Ashby",
    "family": "data",
    "score": 88,
    "foundOn": "2026-12-12",
    "salary": [
      95,
      115
    ],
    "reasons": [
      "dbt and Snowflake match your capstone pipeline",
      "Team explicitly hires early-career analytics engineers",
      "Hybrid in Phoenix, two days a week"
    ],
    "flags": [
      "Posted 6 days ago; strong roles like this often close within two weeks"
    ],
    "about": "Basalt & Pine is a home-goods retailer with 40 stores and a fast-growing online shop.",
    "does": [
      "Model raw order and inventory data into clean dbt marts.",
      "Write tests and docs so analysts can trust every table.",
      "Pair with the data platform team on Snowflake cost and performance."
    ],
    "wants": [
      "1–3 years with SQL and a modern data stack.",
      "Some Python.",
      "Curiosity about retail."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-12"
      }
    ],
    "url": "https://example.com/jobs/basalt-analytics-eng"
  },
  {
    "id": "palo-verde-swe",
    "title": "Software Engineer",
    "company": "Palo Verde Labs",
    "location": "Remote (US)",
    "remote": true,
    "source": "Ashby",
    "family": "software",
    "score": 88,
    "foundOn": "2026-12-16",
    "salary": [
      105,
      125
    ],
    "reasons": [
      "Python + React, your two strongest skills",
      "1–3 years asked",
      "Remote, salary listed"
    ],
    "flags": ["Requires a master's degree"],
    "degree": { "label": "Requires a master's degree", "sentence": "Master’s degree in Computer Science or a related field" },
    "about": "Palo Verde Labs builds lab-scheduling tools for university research groups.",
    "does": [
      "Ship full-stack features.",
      "Talk to researchers about what's slow.",
      "Keep CI fast."
    ],
    "wants": [
      "1–3 years of web development.",
      "Python and TypeScript.",
      "Good written communication."
    ],
    "status": "saved",
    "history": [
      {
        "status": "new",
        "date": "2026-12-16"
      },
      {
        "status": "saved",
        "date": "2026-12-17"
      }
    ],
    "next": "Apply before the weekend",
    "url": "https://example.com/jobs/palo-verde-swe"
  },
  {
    "id": "larkspur-swe1",
    "title": "Software Engineer I",
    "company": "Larkspur Transit",
    "location": "Remote (US)",
    "remote": true,
    "source": "Ashby",
    "family": "software",
    "score": 87,
    "foundOn": "2026-11-19",
    "salary": [
      100,
      118
    ],
    "reasons": [
      "Python + React",
      "Engineer I level",
      "Remote, salary listed"
    ],
    "flags": [],
    "about": "Larkspur Transit builds rider apps and dispatch tools for city bus systems.",
    "does": [
      "Build rider-facing features.",
      "Improve real-time arrival accuracy.",
      "Join design reviews."
    ],
    "wants": [
      "0–2 years.",
      "Python or TypeScript.",
      "Care for riders."
    ],
    "status": "interviewing",
    "history": [
      {
        "status": "new",
        "date": "2026-11-19"
      },
      {
        "status": "saved",
        "date": "2026-11-20"
      },
      {
        "status": "applied",
        "date": "2026-11-24"
      },
      {
        "status": "interviewing",
        "date": "2026-12-08"
      }
    ],
    "next": "Tech screen Mon, Dec 21 at 10:00",
    "url": "https://example.com/jobs/larkspur-swe1"
  },
  {
    "id": "gen-32",
    "title": "Reporting & Insights Analyst",
    "company": "Rillito Robotics",
    "location": "Chandler, AZ",
    "remote": false,
    "source": "Lever",
    "family": "data",
    "score": 87,
    "foundOn": "2026-12-18",
    "salary": [
      91,
      105
    ],
    "reasons": [
      "Python and Tableau both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Chandler, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Rillito Robotics is hiring for its data team.",
    "does": [
      "Answer business questions with Python and Tableau.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Python.",
      "Some Tableau.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-32"
  },
  {
    "id": "gen-52",
    "title": "Frontend Engineer",
    "company": "Juniper & Juniper",
    "location": "Phoenix, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "software",
    "score": 87,
    "foundOn": "2026-12-09",
    "salary": [
      77,
      99
    ],
    "reasons": [
      "Tailwind and Postgres both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Phoenix, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Juniper & Juniper is hiring for its engineering team.",
    "does": [
      "Build and ship features with Tailwind and Postgres.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Tailwind.",
      "Some Postgres.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-09"
      }
    ],
    "url": "https://example.com/jobs/gen-52"
  },
  {
    "id": "lumen-frontend",
    "title": "Frontend Engineer (React + TypeScript)",
    "company": "Lumen Ledger",
    "location": "Remote (US)",
    "remote": true,
    "source": "Ashby",
    "family": "software",
    "score": 86,
    "foundOn": "2026-12-18",
    "salary": [
      100,
      125
    ],
    "reasons": [
      "React, TypeScript and Tailwind are the core stack",
      "Accessibility focus matches your portfolio work",
      "Fully remote with a published salary band"
    ],
    "flags": [
      "Asks for 5+ years of professional experience"
    ],
    "about": "Lumen Ledger makes bookkeeping software for independent contractors.",
    "does": [
      "Build accessible, fast interfaces in React and TypeScript.",
      "Turn Figma designs into reusable components in the design system.",
      "Review pull requests and help set front-end standards."
    ],
    "wants": [
      "5+ years of professional front-end experience.",
      "Deep knowledge of accessibility and performance.",
      "Experience with a component library at scale."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/lumen-frontend"
  },
  {
    "id": "gen-29",
    "title": "Application Developer II — Member Portal Modernization (React / .NET)",
    "company": "Chuparosa",
    "location": "Mesa, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "software",
    "score": 86,
    "foundOn": "2026-12-18",
    "salary": [
      80,
      100
    ],
    "reasons": [
      "FastAPI and Django both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Mesa, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Chuparosa is hiring for its engineering team.",
    "does": [
      "Build and ship features with FastAPI and Django.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "FastAPI.",
      "Some Django.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-29"
  },
  {
    "id": "gen-38",
    "title": "Backend Developer (Python)",
    "company": "Desert Bloom Credit Union",
    "location": "Remote (US)",
    "remote": true,
    "source": "Indeed",
    "family": "software",
    "score": 86,
    "foundOn": "2026-12-16",
    "salary": [
      78,
      98
    ],
    "reasons": [
      "Postgres and Python both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Remote within the US"
    ],
    "flags": [],
    "about": "Desert Bloom Credit Union is hiring for its engineering team.",
    "does": [
      "Build and ship features with Postgres and Python.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Postgres.",
      "Some Python.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-16"
      }
    ],
    "url": "https://example.com/jobs/gen-38"
  },
  {
    "id": "gen-58",
    "title": "Software Engineer — Payments, Billing & Revenue Recognition Systems",
    "company": "Southwest Regional Behavioral Health Partners, LLC",
    "location": "Tucson, AZ",
    "remote": false,
    "source": "Workable",
    "family": "software",
    "score": 86,
    "foundOn": "2026-11-29",
    "reasons": [
      "Node and Tailwind both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Tucson, inside your Phoenix-metro filter"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Southwest Regional Behavioral Health Partners, LLC is hiring for its engineering team.",
    "does": [
      "Build and ship features with Node and Tailwind.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Node.",
      "Some Tailwind.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-11-29"
      }
    ],
    "url": "https://example.com/jobs/gen-58"
  },
  {
    "id": "mirage-frontend",
    "title": "Frontend Developer",
    "company": "Mirage Studio",
    "location": "Remote (US)",
    "remote": true,
    "source": "Lever",
    "family": "software",
    "score": 85,
    "foundOn": "2026-12-15",
    "salary": [
      95,
      115
    ],
    "reasons": [
      "React and TypeScript",
      "Design-system work matches your portfolio",
      "Remote"
    ],
    "flags": [],
    "about": "Mirage Studio builds booking sites for independent hotels.",
    "does": [
      "Build React components.",
      "Work closely with two designers.",
      "Improve page speed."
    ],
    "wants": [
      "React.",
      "CSS you're proud of.",
      "1–3 years."
    ],
    "status": "saved",
    "history": [
      {
        "status": "new",
        "date": "2026-12-15"
      },
      {
        "status": "saved",
        "date": "2026-12-16"
      }
    ],
    "next": "Apply before the weekend",
    "url": "https://example.com/jobs/mirage-frontend"
  },
  {
    "id": "gen-12",
    "title": "React Engineer, Design Systems",
    "company": "Arcosanti Design Collective",
    "location": "Tempe, AZ",
    "remote": false,
    "source": "Indeed",
    "family": "software",
    "score": 85,
    "foundOn": "2026-12-18",
    "reasons": [
      "Django and TypeScript both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Tempe, inside your Phoenix-metro filter"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Arcosanti Design Collective is hiring for its engineering team.",
    "does": [
      "Build and ship features with Django and TypeScript.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Django.",
      "Some TypeScript.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-12"
  },
  {
    "id": "gen-67",
    "title": "Junior Data Analyst",
    "company": "The Greater Phoenix Regional Transportation & Mobility Authority",
    "location": "Scottsdale, AZ",
    "remote": false,
    "source": "Lever",
    "family": "data",
    "score": 85,
    "foundOn": "2026-11-18",
    "salary": [
      64,
      74
    ],
    "reasons": [
      "Tableau and Power BI both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Scottsdale, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "The Greater Phoenix Regional Transportation & Mobility Authority is hiring for its data team.",
    "does": [
      "Answer business questions with Tableau and Power BI.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Tableau.",
      "Some Power BI.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "interviewing",
    "history": [
      {
        "status": "new",
        "date": "2026-11-18"
      },
      {
        "status": "saved",
        "date": "2026-11-19"
      },
      {
        "status": "applied",
        "date": "2026-11-22"
      },
      {
        "status": "interviewing",
        "date": "2026-12-02"
      }
    ],
    "next": "Recruiter call done; waiting on next step",
    "url": "https://example.com/jobs/gen-67"
  },
  {
    "id": "saltriver-swe1",
    "title": "Software Engineer I, Full-Stack (Python / React) — Patient Scheduling & Care Coordination Platform",
    "company": "Saltriver Medical Group",
    "location": "Chandler, AZ",
    "remote": false,
    "source": "Workable",
    "family": "software",
    "score": 84,
    "foundOn": "2026-12-18",
    "salary": [
      85,
      100
    ],
    "reasons": [
      "Python and React both required, your two strongest skills",
      "“Engineer I” level is a direct fit for 0–3 years",
      "Chandler on-site, inside your Phoenix Metro filter"
    ],
    "flags": [],
    "about": "Saltriver Medical Group is a physician-owned network with 60 locations in Arizona.",
    "does": [
      "Build scheduling features used by 1,200 front-desk staff.",
      "Work in a Django + React codebase with good test coverage.",
      "Join on-call once the team decides you're ready (not before six months)."
    ],
    "wants": [
      "A CS degree, bootcamp or equivalent projects.",
      "Python and JavaScript.",
      "Care for the people using the software."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/saltriver-swe1"
  },
  {
    "id": "halcyon-analytics",
    "title": "Analytics Engineer",
    "company": "Halcyon Foods",
    "location": "Chandler, AZ",
    "remote": false,
    "source": "Ashby",
    "family": "data",
    "score": 84,
    "foundOn": "2026-11-30",
    "salary": [
      90,
      108
    ],
    "reasons": [
      "dbt and Snowflake",
      "Early-career friendly",
      "Chandler, inside your filter"
    ],
    "flags": [],
    "about": "Halcyon Foods makes frozen meals sold in 3,000 grocery stores.",
    "does": [
      "Model sales data in dbt.",
      "Build supply-chain dashboards.",
      "Document every table."
    ],
    "wants": [
      "SQL.",
      "dbt.",
      "1–3 years."
    ],
    "status": "applied",
    "history": [
      {
        "status": "new",
        "date": "2026-11-30"
      },
      {
        "status": "saved",
        "date": "2026-12-01"
      },
      {
        "status": "applied",
        "date": "2026-12-03"
      }
    ],
    "next": "Follow up Monday, Dec 21",
    "url": "https://example.com/jobs/halcyon-analytics"
  },
  {
    "id": "gen-26",
    "title": "Application Developer II — Member Portal Modernization (React / .NET)",
    "company": "Rillito Robotics",
    "location": "Chandler, AZ",
    "remote": false,
    "source": "Indeed",
    "family": "software",
    "score": 84,
    "foundOn": "2026-12-18",
    "salary": [
      87,
      108
    ],
    "reasons": [
      "Django and Python both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Chandler, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Rillito Robotics is hiring for its engineering team.",
    "does": [
      "Build and ship features with Django and Python.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Django.",
      "Some Python.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-26"
  },
  {
    "id": "gen-36",
    "title": "Product Data Analyst",
    "company": "Bluebonnet Analytics",
    "location": "Chandler, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "data",
    "score": 84,
    "foundOn": "2026-12-18",
    "salary": [
      91,
      106
    ],
    "reasons": [
      "dbt and Airflow both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Chandler, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Bluebonnet Analytics is hiring for its data team.",
    "does": [
      "Answer business questions with dbt and Airflow.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "dbt.",
      "Some Airflow.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-36"
  },
  {
    "id": "fernway-backend-repost",
    "title": "Backend Engineer, Python",
    "company": "Fernway Payments",
    "location": "Remote (US)",
    "remote": true,
    "source": "Greenhouse",
    "family": "software",
    "score": 82,
    "foundOn": "2026-12-15",
    "salary": [
      120,
      140
    ],
    "reasons": [
      "FastAPI and Postgres match your backend project",
      "Payments domain overlaps your Stripe integration work",
      "Remote, salary listed"
    ],
    "flags": [],
    "repostOf": {
      "jobId": "fernway-backend",
      "kind": "applied",
      "on": "2026-10-06"
    },
    "about": "Fernway Payments moves money for small property managers.",
    "does": [
      "Build reliable payment APIs in Python.",
      "Improve observability on money-moving jobs.",
      "Write clear incident notes."
    ],
    "wants": [
      "1–3 years of backend experience.",
      "Postgres.",
      "Calm under pressure."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-15"
      }
    ],
    "url": "https://example.com/jobs/fernway-backend-repost"
  },
  {
    "id": "gen-56",
    "title": "Software Engineer I",
    "company": "Arcosanti Design Collective",
    "location": "Scottsdale, AZ",
    "remote": false,
    "source": "Indeed",
    "family": "software",
    "score": 82,
    "foundOn": "2026-12-02",
    "reasons": [
      "TypeScript and Node both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Scottsdale, inside your Phoenix-metro filter"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Arcosanti Design Collective is hiring for its engineering team.",
    "does": [
      "Build and ship features with TypeScript and Node.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "TypeScript.",
      "Some Node.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-02"
      }
    ],
    "url": "https://example.com/jobs/gen-56"
  },
  {
    "id": "ironwood-jr-swe",
    "title": "Junior Software Engineer",
    "company": "Ironwood Utilities",
    "location": "Phoenix, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "software",
    "score": 81,
    "foundOn": "2026-12-18",
    "salary": [
      78,
      92
    ],
    "reasons": [
      "TypeScript and Node match your API project",
      "Junior title, mentorship named in the posting",
      "Phoenix, hybrid three days a week"
    ],
    "flags": [],
    "about": "Ironwood Utilities builds billing and outage-map software for electric co-ops.",
    "does": [
      "Build features in a Node + React app.",
      "Fix bugs reported by co-op staff.",
      "Write tests with the team."
    ],
    "wants": [
      "Some professional or project experience with JavaScript.",
      "Git.",
      "Willingness to learn the domain."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/ironwood-jr-swe"
  },
  {
    "id": "fernway-backend",
    "title": "Backend Engineer, Python",
    "company": "Fernway Payments",
    "location": "Remote (US)",
    "remote": true,
    "source": "Greenhouse",
    "family": "software",
    "score": 81,
    "foundOn": "2026-10-03",
    "salary": [
      120,
      140
    ],
    "reasons": [
      "FastAPI and Postgres",
      "Payments domain",
      "Remote, salary listed"
    ],
    "flags": [],
    "about": "Fernway Payments moves money for small property managers.",
    "does": [
      "Build reliable payment APIs in Python.",
      "Improve observability.",
      "Write clear incident notes."
    ],
    "wants": [
      "1–3 years of backend experience.",
      "Postgres.",
      "Calm under pressure."
    ],
    "status": "applied",
    "history": [
      {
        "status": "new",
        "date": "2026-10-03"
      },
      {
        "status": "saved",
        "date": "2026-10-04"
      },
      {
        "status": "applied",
        "date": "2026-10-06"
      }
    ],
    "next": "No reply in 10 weeks; they just reposted the role",
    "url": "https://example.com/jobs/fernway-backend"
  },
  {
    "id": "gen-30",
    "title": "Software Developer, Early Career (Remote, US Time Zones Only)",
    "company": "Bluebonnet Analytics",
    "location": "Peoria, AZ",
    "remote": false,
    "source": "Lever",
    "family": "software",
    "score": 81,
    "foundOn": "2026-12-18",
    "reasons": [
      "Postgres and Python both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Peoria, inside your Phoenix-metro filter"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Bluebonnet Analytics is hiring for its engineering team.",
    "does": [
      "Build and ship features with Postgres and Python.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Postgres.",
      "Some Python.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-30"
  },
  {
    "id": "gen-34",
    "title": "Web Application Developer",
    "company": "Yavapai Water Partners",
    "location": "Peoria, AZ",
    "remote": false,
    "source": "Workable",
    "family": "software",
    "score": 81,
    "foundOn": "2026-12-18",
    "reasons": [
      "Postgres and Django both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Peoria, inside your Phoenix-metro filter"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Yavapai Water Partners is hiring for its engineering team.",
    "does": [
      "Build and ship features with Postgres and Django.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Postgres.",
      "Some Django.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-34"
  },
  {
    "id": "gen-50",
    "title": "Junior Data Analyst",
    "company": "Yavapai Water Partners",
    "location": "Mesa, AZ",
    "remote": false,
    "source": "Indeed",
    "family": "data",
    "score": 81,
    "foundOn": "2026-12-12",
    "salary": [
      83,
      105
    ],
    "reasons": [
      "Tableau and SQL both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Mesa, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Yavapai Water Partners is hiring for its data team.",
    "does": [
      "Answer business questions with Tableau and SQL.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Tableau.",
      "Some SQL.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-12"
      }
    ],
    "url": "https://example.com/jobs/gen-50"
  },
  {
    "id": "gen-62",
    "title": "Operations Analyst (SQL / Tableau)",
    "company": "Mesa Verde Logistics",
    "location": "Tucson, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "data",
    "score": 81,
    "foundOn": "2026-12-09",
    "salary": [
      71,
      85
    ],
    "reasons": [
      "Snowflake and Power BI both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Tucson, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Mesa Verde Logistics is hiring for its data team.",
    "does": [
      "Answer business questions with Snowflake and Power BI.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Snowflake.",
      "Some Power BI.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "applied",
    "history": [
      {
        "status": "new",
        "date": "2026-12-09"
      },
      {
        "status": "saved",
        "date": "2026-12-10"
      },
      {
        "status": "applied",
        "date": "2026-12-12"
      }
    ],
    "url": "https://example.com/jobs/gen-62"
  },
  {
    "id": "copperstate-analyst",
    "title": "Data Analyst II",
    "company": "Copper State Bank",
    "location": "Phoenix, AZ",
    "remote": false,
    "source": "Workable",
    "family": "data",
    "score": 80,
    "foundOn": "2026-12-14",
    "salary": [
      72,
      88
    ],
    "reasons": [
      "SQL and Tableau",
      "Banking reporting overlaps your coursework",
      "Phoenix, inside your filter"
    ],
    "flags": [],
    "about": "Copper State Bank is a regional bank with 22 branches in Arizona.",
    "does": [
      "Build branch-performance dashboards.",
      "Write SQL for finance.",
      "Automate monthly reports."
    ],
    "wants": [
      "SQL.",
      "Tableau or Power BI.",
      "1–3 years."
    ],
    "status": "saved",
    "history": [
      {
        "status": "new",
        "date": "2026-12-14"
      },
      {
        "status": "saved",
        "date": "2026-12-15"
      }
    ],
    "url": "https://example.com/jobs/copperstate-analyst"
  },
  {
    "id": "gen-17",
    "title": "SQL Developer, Enterprise Reporting",
    "company": "Camelback Health Partners",
    "location": "Glendale, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "data",
    "score": 80,
    "foundOn": "2026-12-18",
    "salary": [
      88,
      98
    ],
    "reasons": [
      "Power BI and SQL both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Glendale, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Camelback Health Partners is hiring for its data team.",
    "does": [
      "Answer business questions with Power BI and SQL.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Power BI.",
      "Some SQL.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-17"
  },
  {
    "id": "gen-74",
    "title": "Application Developer II — Member Portal Modernization (React / .NET)",
    "company": "Juniper & Juniper",
    "location": "Remote (US)",
    "remote": true,
    "source": "Indeed",
    "family": "software",
    "score": 80,
    "foundOn": "2026-12-10",
    "reasons": [
      "Tailwind and Python both named in the posting",
      "Title fits, but the experience ask is high",
      "Remote within the US"
    ],
    "flags": [
      "Asks for 5+ years of professional experience",
      "No salary listed"
    ],
    "about": "Juniper & Juniper is hiring for its engineering team.",
    "does": [
      "Build and ship features with Tailwind and Python.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Tailwind.",
      "Some Python.",
      "5+ years of professional experience."
    ],
    "status": "skipped",
    "history": [
      {
        "status": "new",
        "date": "2026-12-10"
      },
      {
        "status": "skipped",
        "date": "2026-12-10"
      }
    ],
    "url": "https://example.com/jobs/gen-74"
  },
  {
    "id": "cholla-bi",
    "title": "BI Developer",
    "company": "Cholla Credit Union",
    "location": "Mesa, AZ",
    "remote": false,
    "source": "Indeed",
    "family": "data",
    "score": 79,
    "foundOn": "2026-12-14",
    "reasons": [
      "Power BI and SQL Server named explicitly",
      "Entry-level friendly: “we'll train the right person”",
      "Mesa branch office, inside your filter"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Cholla Credit Union serves 90,000 members across the East Valley.",
    "does": [
      "Build Power BI reports for branch managers.",
      "Maintain SQL Server views.",
      "Automate monthly board reporting."
    ],
    "wants": [
      "SQL.",
      "Some Power BI or Tableau.",
      "Attention to detail."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-14"
      }
    ],
    "url": "https://example.com/jobs/cholla-bi"
  },
  {
    "id": "wildflower-fullstack",
    "title": "Full-Stack Engineer",
    "company": "Wildflower Civic",
    "location": "Remote (US)",
    "remote": true,
    "source": "Greenhouse",
    "family": "software",
    "score": 79,
    "foundOn": "2026-12-08",
    "salary": [
      98,
      118
    ],
    "reasons": [
      "React + Python",
      "Civic-tech mission",
      "Remote"
    ],
    "flags": [],
    "about": "Wildflower Civic builds permit and licensing portals for cities.",
    "does": [
      "Ship features across the stack.",
      "Improve accessibility.",
      "Pair with city staff."
    ],
    "wants": [
      "1–3 years.",
      "React and Python.",
      "Accessibility awareness."
    ],
    "status": "applied",
    "history": [
      {
        "status": "new",
        "date": "2026-12-08"
      },
      {
        "status": "saved",
        "date": "2026-12-09"
      },
      {
        "status": "applied",
        "date": "2026-12-10"
      }
    ],
    "url": "https://example.com/jobs/wildflower-fullstack"
  },
  {
    "id": "gen-9",
    "title": "Software Engineer I",
    "company": "Maricopa County Community College District Information Technology Services",
    "location": "Prescott, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "software",
    "score": 79,
    "foundOn": "2026-12-18",
    "salary": [
      95,
      110
    ],
    "reasons": [
      "Python and React both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Prescott, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Maricopa County Community College District Information Technology Services is hiring for its engineering team.",
    "does": [
      "Build and ship features with Python and React.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Python.",
      "Some React.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-9"
  },
  {
    "id": "gen-55",
    "title": "Analytics Engineer I",
    "company": "Mojave Metrics",
    "location": "Remote (US)",
    "remote": true,
    "source": "Greenhouse",
    "family": "data",
    "score": 79,
    "foundOn": "2026-12-03",
    "reasons": [
      "SQL and Python both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Remote within the US"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Mojave Metrics is hiring for its data team.",
    "does": [
      "Answer business questions with SQL and Python.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "SQL.",
      "Some Python.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-03"
      }
    ],
    "url": "https://example.com/jobs/gen-55"
  },
  {
    "id": "gen-73",
    "title": "Web Application Developer",
    "company": "Bisbee Bytes",
    "location": "Scottsdale, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "software",
    "score": 79,
    "foundOn": "2026-11-13",
    "reasons": [
      "Django and React both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Scottsdale, inside your Phoenix-metro filter"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Bisbee Bytes is hiring for its engineering team.",
    "does": [
      "Build and ship features with Django and React.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Django.",
      "Some React.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "closed",
    "history": [
      {
        "status": "new",
        "date": "2026-11-13"
      },
      {
        "status": "saved",
        "date": "2026-11-14"
      },
      {
        "status": "applied",
        "date": "2026-11-16"
      },
      {
        "status": "closed",
        "date": "2026-12-06"
      }
    ],
    "closedReason": "Posting closed",
    "url": "https://example.com/jobs/gen-73"
  },
  {
    "id": "saguaro-analyst",
    "title": "Data Analyst",
    "company": "Saguaro Insurance",
    "location": "Phoenix, AZ",
    "remote": false,
    "source": "Lever",
    "family": "data",
    "score": 78,
    "foundOn": "2026-12-09",
    "salary": [
      66,
      78
    ],
    "reasons": [
      "SQL and Excel modeling",
      "Entry level",
      "Phoenix, inside your filter"
    ],
    "flags": [],
    "about": "Saguaro Insurance sells home and auto policies across the Southwest.",
    "does": [
      "Build claims reports.",
      "Clean policy data.",
      "Present findings monthly."
    ],
    "wants": [
      "SQL.",
      "Excel.",
      "0–2 years."
    ],
    "status": "applied",
    "history": [
      {
        "status": "new",
        "date": "2026-12-09"
      },
      {
        "status": "saved",
        "date": "2026-12-10"
      },
      {
        "status": "applied",
        "date": "2026-12-11"
      }
    ],
    "url": "https://example.com/jobs/saguaro-analyst"
  },
  {
    "id": "gen-42",
    "title": "Frontend Engineer",
    "company": "Sky Harbor Aviation Services Group International",
    "location": "Chandler, AZ",
    "remote": false,
    "source": "Workable",
    "family": "software",
    "score": 78,
    "foundOn": "2026-12-16",
    "reasons": [
      "Postgres and Tailwind both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Chandler, inside your Phoenix-metro filter"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Sky Harbor Aviation Services Group International is hiring for its engineering team.",
    "does": [
      "Build and ship features with Postgres and Tailwind.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Postgres.",
      "Some Tailwind.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-16"
      }
    ],
    "url": "https://example.com/jobs/gen-42"
  },
  {
    "id": "papago-product-analyst",
    "title": "Product Analyst",
    "company": "Papago Travel",
    "location": "Scottsdale, AZ",
    "remote": false,
    "source": "Ashby",
    "family": "data",
    "score": 77,
    "foundOn": "2026-12-18",
    "salary": [
      70,
      84
    ],
    "reasons": [
      "SQL and product metrics",
      "Early-career analyst team",
      "Scottsdale, inside your filter"
    ],
    "flags": [],
    "about": "Papago Travel sells guided trips across the Southwest.",
    "does": [
      "Define and track booking-funnel metrics.",
      "Run A/B test readouts.",
      "Build Looker dashboards."
    ],
    "wants": [
      "SQL.",
      "Basic statistics.",
      "Clear writing."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/papago-product-analyst"
  },
  {
    "id": "tallgrass-de",
    "title": "Data Engineer",
    "company": "Tallgrass Analytics",
    "location": "Remote (US)",
    "remote": true,
    "source": "Lever",
    "family": "data",
    "score": 76,
    "foundOn": "2026-12-10",
    "salary": [
      100,
      122
    ],
    "reasons": [
      "Airflow and Python pipelines match your experience",
      "Remote-first team",
      "Mentorship program for new hires"
    ],
    "flags": [
      "Posted 8 days ago"
    ],
    "about": "Tallgrass Analytics builds crop-yield forecasts for farm co-ops.",
    "does": [
      "Maintain Airflow DAGs.",
      "Move batch jobs to incremental loads.",
      "On-call one week in six."
    ],
    "wants": [
      "Python and SQL.",
      "Some cloud experience.",
      "Interest in agriculture is a plus."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-10"
      }
    ],
    "url": "https://example.com/jobs/tallgrass-de"
  },
  {
    "id": "gen-41",
    "title": "Associate Software Engineer",
    "company": "Pinnacle Peak Insurance",
    "location": "Peoria, AZ",
    "remote": false,
    "source": "Indeed",
    "family": "software",
    "score": 76,
    "foundOn": "2026-12-17",
    "salary": [
      86,
      96
    ],
    "reasons": [
      "TypeScript and Node both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Peoria, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Pinnacle Peak Insurance is hiring for its engineering team.",
    "does": [
      "Build and ship features with TypeScript and Node.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "TypeScript.",
      "Some Node.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-17"
      }
    ],
    "url": "https://example.com/jobs/gen-41"
  },
  {
    "id": "gen-71",
    "title": "Software Engineer I",
    "company": "Coronado Cyber",
    "location": "Glendale, AZ",
    "remote": false,
    "source": "Indeed",
    "family": "software",
    "score": 76,
    "foundOn": "2026-11-03",
    "salary": [
      105,
      116
    ],
    "reasons": [
      "Tailwind and TypeScript both named in the posting",
      "Title fits, but the experience ask is high",
      "Glendale, inside your Phoenix-metro filter"
    ],
    "flags": [
      "Asks for 5+ years of professional experience"
    ],
    "about": "Coronado Cyber is hiring for its engineering team.",
    "does": [
      "Build and ship features with Tailwind and TypeScript.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Tailwind.",
      "Some TypeScript.",
      "5+ years of professional experience."
    ],
    "status": "closed",
    "history": [
      {
        "status": "new",
        "date": "2026-11-03"
      },
      {
        "status": "saved",
        "date": "2026-11-04"
      },
      {
        "status": "applied",
        "date": "2026-11-06"
      },
      {
        "status": "closed",
        "date": "2026-11-18"
      }
    ],
    "closedReason": "Rejected after screen",
    "url": "https://example.com/jobs/gen-71"
  },
  {
    "id": "gen-71-repost",
    "title": "Software Engineer I",
    "company": "Coronado Cyber",
    "location": "Glendale, AZ",
    "remote": false,
    "source": "Indeed",
    "family": "software",
    "score": 76,
    "foundOn": "2026-12-18",
    "salary": [
      105,
      116
    ],
    "reasons": [
      "Tailwind and TypeScript both named in the posting",
      "Title fits, but the experience ask is high",
      "Glendale, inside your Phoenix-metro filter"
    ],
    "flags": [
      "Asks for 5+ years of professional experience"
    ],
    "about": "Coronado Cyber is hiring for its engineering team.",
    "does": [
      "Build and ship features with Tailwind and TypeScript.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Tailwind.",
      "Some TypeScript.",
      "5+ years of professional experience."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "repostOf": {
      "jobId": "gen-71",
      "kind": "applied",
      "on": "2026-11-06"
    },
    "url": "https://example.com/jobs/gen-71-repost"
  },
  {
    "id": "mesquite-bi",
    "title": "BI Analyst",
    "company": "Mesquite Realty",
    "location": "Mesa, AZ",
    "remote": false,
    "source": "Workable",
    "family": "data",
    "score": 75,
    "foundOn": "2026-11-11",
    "salary": [
      64,
      76
    ],
    "reasons": [
      "Power BI and SQL",
      "Entry level",
      "Mesa, inside your filter"
    ],
    "flags": [],
    "about": "Mesquite Realty manages 4,000 rental homes in the East Valley.",
    "does": [
      "Build leasing dashboards.",
      "Maintain SQL Server views.",
      "Support the finance team."
    ],
    "wants": [
      "SQL.",
      "Power BI.",
      "0–2 years."
    ],
    "status": "interviewing",
    "history": [
      {
        "status": "new",
        "date": "2026-11-11"
      },
      {
        "status": "saved",
        "date": "2026-11-12"
      },
      {
        "status": "applied",
        "date": "2026-11-14"
      },
      {
        "status": "interviewing",
        "date": "2026-12-02"
      }
    ],
    "next": "Panel interview Tue, Dec 29",
    "url": "https://example.com/jobs/mesquite-bi"
  },
  {
    "id": "gen-10",
    "title": "Associate Analytics Engineer — Marketing Attribution & Experimentation",
    "company": "Lowell Observatory Research Computing",
    "location": "Phoenix, AZ",
    "remote": false,
    "source": "Workable",
    "family": "data",
    "score": 75,
    "foundOn": "2026-12-18",
    "reasons": [
      "Python and dbt both named in the posting",
      "Title fits, but the experience ask is high",
      "Phoenix, inside your Phoenix-metro filter"
    ],
    "flags": [
      "Asks for 5+ years of professional experience",
      "No salary listed"
    ],
    "about": "Lowell Observatory Research Computing is hiring for its data team.",
    "does": [
      "Answer business questions with Python and dbt.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Python.",
      "Some dbt.",
      "5+ years of professional experience."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-10"
  },
  {
    "id": "gen-59",
    "title": "Junior Data Analyst",
    "company": "Chuparosa",
    "location": "Tucson, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "data",
    "score": 75,
    "foundOn": "2026-11-28",
    "salary": [
      94,
      109
    ],
    "reasons": [
      "Tableau and Power BI both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Tucson, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Chuparosa is hiring for its data team.",
    "does": [
      "Answer business questions with Tableau and Power BI.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Tableau.",
      "Some Power BI.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-11-28"
      }
    ],
    "url": "https://example.com/jobs/gen-59"
  },
  {
    "id": "quarry-swe",
    "title": "Software Engineer",
    "company": "Quarry Health",
    "location": "Tempe, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "software",
    "score": 74,
    "foundOn": "2026-12-07",
    "salary": [
      88,
      102
    ],
    "reasons": [
      "Python backend",
      "Healthcare domain",
      "Tempe, inside your filter"
    ],
    "flags": [
      "Saved 10 days ago; postings like this often close within two weeks"
    ],
    "about": "Quarry Health makes intake software for physical-therapy clinics.",
    "does": [
      "Build Django features.",
      "Integrate with insurance APIs.",
      "Fix production bugs."
    ],
    "wants": [
      "Python.",
      "SQL.",
      "Some Django."
    ],
    "status": "saved",
    "history": [
      {
        "status": "new",
        "date": "2026-12-07"
      },
      {
        "status": "saved",
        "date": "2026-12-08"
      }
    ],
    "next": "Waiting 10 days: apply or let it go",
    "url": "https://example.com/jobs/quarry-swe"
  },
  {
    "id": "gen-8",
    "title": "SQL Developer, Enterprise Reporting",
    "company": "Lowell Observatory Research Computing",
    "location": "Phoenix, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "data",
    "score": 74,
    "foundOn": "2026-12-18",
    "reasons": [
      "Airflow and SQL both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Phoenix, inside your Phoenix-metro filter"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Lowell Observatory Research Computing is hiring for its data team.",
    "does": [
      "Answer business questions with Airflow and SQL.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Airflow.",
      "Some SQL.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-8"
  },
  {
    "id": "verde-react",
    "title": "React Developer",
    "company": "Verde Valley Schools",
    "location": "Remote (US)",
    "remote": true,
    "source": "Workable",
    "family": "software",
    "score": 73,
    "foundOn": "2026-12-18",
    "salary": [
      72,
      85
    ],
    "reasons": [
      "React and accessibility work",
      "Small team, broad ownership",
      "Remote, salary listed"
    ],
    "flags": [],
    "about": "Verde Valley Schools makes gradebook and parent-messaging software for rural districts.",
    "does": [
      "Build accessible React screens.",
      "Work with teachers on feedback.",
      "Maintain the component library."
    ],
    "wants": [
      "React.",
      "Some accessibility knowledge.",
      "Patience with legacy code."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/verde-react"
  },
  {
    "id": "gen-2",
    "title": "SQL Developer, Enterprise Reporting",
    "company": "Palisade Health",
    "location": "Phoenix, AZ",
    "remote": false,
    "source": "Lever",
    "family": "data",
    "score": 73,
    "foundOn": "2026-12-18",
    "salary": [
      93,
      114
    ],
    "reasons": [
      "Excel and Tableau both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Phoenix, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Palisade Health is hiring for its data team.",
    "does": [
      "Answer business questions with Excel and Tableau.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Excel.",
      "Some Tableau.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-2"
  },
  {
    "id": "redrock-de",
    "title": "Junior Data Engineer",
    "company": "Red Rock Energy",
    "location": "Scottsdale, AZ",
    "remote": false,
    "source": "Indeed",
    "family": "data",
    "score": 72,
    "foundOn": "2026-12-13",
    "reasons": [
      "Python pipelines",
      "Junior title",
      "Scottsdale, inside your filter"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Red Rock Energy runs solar and battery sites across Arizona.",
    "does": [
      "Maintain ingestion jobs.",
      "Build monitoring dashboards.",
      "Learn the grid domain."
    ],
    "wants": [
      "Python.",
      "SQL.",
      "Curiosity."
    ],
    "status": "applied",
    "history": [
      {
        "status": "new",
        "date": "2026-12-13"
      },
      {
        "status": "saved",
        "date": "2026-12-14"
      },
      {
        "status": "applied",
        "date": "2026-12-15"
      }
    ],
    "url": "https://example.com/jobs/redrock-de"
  },
  {
    "id": "pueblo-web",
    "title": "Web Developer",
    "company": "Old Pueblo Learning",
    "location": "Tucson, AZ",
    "remote": false,
    "source": "Workable",
    "family": "software",
    "score": 71,
    "foundOn": "2026-12-14",
    "salary": [
      62,
      75
    ],
    "reasons": [
      "HTML, CSS and JavaScript fundamentals",
      "Small team, broad ownership",
      "Tucson, inside your filter"
    ],
    "flags": [],
    "about": "Old Pueblo Learning makes reading apps for K–3 classrooms.",
    "does": [
      "Build marketing and lesson pages.",
      "Maintain a WordPress site.",
      "Help teachers with web issues."
    ],
    "wants": [
      "HTML, CSS, JavaScript.",
      "Some PHP.",
      "Patience."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-14"
      }
    ],
    "url": "https://example.com/jobs/pueblo-web"
  },
  {
    "id": "gen-35",
    "title": "Software Developer, Early Career (Remote, US Time Zones Only)",
    "company": "Arcosanti Design Collective",
    "location": "Mesa, AZ",
    "remote": false,
    "source": "Workable",
    "family": "software",
    "score": 71,
    "foundOn": "2026-12-18",
    "salary": [
      105,
      117
    ],
    "reasons": [
      "TypeScript and Tailwind both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Mesa, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Arcosanti Design Collective is hiring for its engineering team.",
    "does": [
      "Build and ship features with TypeScript and Tailwind.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "TypeScript.",
      "Some Tailwind.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-35"
  },
  {
    "id": "gen-75",
    "title": "Python Developer, Data Integrations",
    "company": "Camelback Health Partners",
    "location": "Remote (US)",
    "remote": true,
    "source": "Workable",
    "family": "software",
    "score": 71,
    "foundOn": "2026-12-07",
    "salary": [
      78,
      98
    ],
    "reasons": [
      "Tailwind and Python both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Remote within the US"
    ],
    "flags": [],
    "about": "Camelback Health Partners is hiring for its engineering team.",
    "does": [
      "Build and ship features with Tailwind and Python.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Tailwind.",
      "Some Python.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "skipped",
    "history": [
      {
        "status": "new",
        "date": "2026-12-07"
      },
      {
        "status": "skipped",
        "date": "2026-12-08"
      }
    ],
    "url": "https://example.com/jobs/gen-75"
  },
  {
    "id": "gen-53",
    "title": "Software Engineer, Internal Tools & Developer Productivity",
    "company": "Estrella Retail Group",
    "location": "Remote (US)",
    "remote": true,
    "source": "Greenhouse",
    "family": "software",
    "score": 70,
    "foundOn": "2026-12-06",
    "reasons": [
      "Python and Django both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Remote within the US"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Estrella Retail Group is hiring for its engineering team.",
    "does": [
      "Build and ship features with Python and Django.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Python.",
      "Some Django.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-06"
      }
    ],
    "url": "https://example.com/jobs/gen-53"
  },
  {
    "id": "gen-70",
    "title": "Associate Software Engineer",
    "company": "Arcosanti Design Collective",
    "location": "Chandler, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "software",
    "score": 70,
    "foundOn": "2026-10-24",
    "salary": [
      90,
      109
    ],
    "reasons": [
      "Python and TypeScript both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Chandler, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Arcosanti Design Collective is hiring for its engineering team.",
    "does": [
      "Build and ship features with Python and TypeScript.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Python.",
      "Some TypeScript.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "offer",
    "history": [
      {
        "status": "new",
        "date": "2026-10-24"
      },
      {
        "status": "saved",
        "date": "2026-10-25"
      },
      {
        "status": "applied",
        "date": "2026-10-28"
      },
      {
        "status": "interviewing",
        "date": "2026-11-11"
      },
      {
        "status": "offer",
        "date": "2026-12-06"
      }
    ],
    "next": "Verbal offer; written offer expected next week",
    "url": "https://example.com/jobs/gen-70"
  },
  {
    "id": "gen-33",
    "title": "Data Engineer, Early Career",
    "company": "Encanto Media",
    "location": "Tucson, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "data",
    "score": 69,
    "foundOn": "2026-12-18",
    "salary": [
      79,
      89
    ],
    "reasons": [
      "Snowflake and Airflow both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Tucson, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Encanto Media is hiring for its data team.",
    "does": [
      "Answer business questions with Snowflake and Airflow.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Snowflake.",
      "Some Airflow.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-33"
  },
  {
    "id": "gen-69",
    "title": "Web Application Developer",
    "company": "Camelback Health Partners",
    "location": "Chandler, AZ",
    "remote": false,
    "source": "Ashby",
    "family": "software",
    "score": 69,
    "foundOn": "2026-11-08",
    "salary": [
      98,
      114
    ],
    "reasons": [
      "Python and React both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Chandler, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Camelback Health Partners is hiring for its engineering team.",
    "does": [
      "Build and ship features with Python and React.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Python.",
      "Some React.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "interviewing",
    "history": [
      {
        "status": "new",
        "date": "2026-11-08"
      },
      {
        "status": "saved",
        "date": "2026-11-09"
      },
      {
        "status": "applied",
        "date": "2026-11-13"
      },
      {
        "status": "interviewing",
        "date": "2026-12-03"
      }
    ],
    "next": "Final round Mon, Jan 4",
    "url": "https://example.com/jobs/gen-69"
  },
  {
    "id": "sonoran-python",
    "title": "Python Developer",
    "company": "Sonoran Grid",
    "location": "Tempe, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "software",
    "score": 68,
    "foundOn": "2026-12-18",
    "salary": [
      80,
      95
    ],
    "reasons": [
      "Python is the main language",
      "Tempe, inside your filter",
      "Salary listed"
    ],
    "flags": [
      "Asks for 4+ years with energy-trading systems"
    ],
    "about": "Sonoran Grid forecasts solar output for utility-scale farms.",
    "does": [
      "Maintain forecasting services in Python.",
      "Improve test coverage.",
      "Support the trading desk."
    ],
    "wants": [
      "4+ years of Python.",
      "Pandas.",
      "Energy-market knowledge a plus."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/sonoran-python"
  },
  {
    "id": "yarrow-analyst",
    "title": "Data Analyst",
    "company": "Yarrow Transit",
    "location": "Tucson, AZ",
    "remote": false,
    "source": "Indeed",
    "family": "data",
    "score": 68,
    "foundOn": "2026-10-07",
    "reasons": [
      "SQL reporting",
      "Entry level",
      "Tucson, inside your filter"
    ],
    "flags": [],
    "about": "Yarrow Transit runs regional shuttle routes around Tucson.",
    "does": [
      "Ridership reports.",
      "Route analysis.",
      "Excel models."
    ],
    "wants": [
      "SQL.",
      "Excel.",
      "Reliability."
    ],
    "status": "closed",
    "history": [
      {
        "status": "new",
        "date": "2026-10-07"
      },
      {
        "status": "saved",
        "date": "2026-10-08"
      },
      {
        "status": "applied",
        "date": "2026-10-10"
      },
      {
        "status": "closed",
        "date": "2026-11-02"
      }
    ],
    "closedReason": "Rejected",
    "url": "https://example.com/jobs/yarrow-analyst"
  },
  {
    "id": "gen-6",
    "title": "Data Analyst II, Revenue Cycle Operations and Patient Financial Services",
    "company": "Mesa Verde Logistics",
    "location": "Phoenix, AZ",
    "remote": false,
    "source": "Lever",
    "family": "data",
    "score": 68,
    "foundOn": "2026-12-18",
    "salary": [
      59,
      72
    ],
    "reasons": [
      "Snowflake and Airflow both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Phoenix, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Mesa Verde Logistics is hiring for its data team.",
    "does": [
      "Answer business questions with Snowflake and Airflow.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Snowflake.",
      "Some Airflow.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-6"
  },
  {
    "id": "gen-11",
    "title": "Software Engineer — Payments, Billing & Revenue Recognition Systems",
    "company": "Juniper & Juniper",
    "location": "Remote (US)",
    "remote": true,
    "source": "Lever",
    "family": "software",
    "score": 68,
    "foundOn": "2026-12-18",
    "salary": [
      104,
      120
    ],
    "reasons": [
      "React and Postgres both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Remote within the US"
    ],
    "flags": [],
    "about": "Juniper & Juniper is hiring for its engineering team.",
    "does": [
      "Build and ship features with React and Postgres.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "React.",
      "Some Postgres.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-11"
  },
  {
    "id": "gen-20",
    "title": "SQL Developer, Enterprise Reporting",
    "company": "Chuparosa",
    "location": "Phoenix, AZ",
    "remote": false,
    "source": "Lever",
    "family": "data",
    "score": 68,
    "foundOn": "2026-12-18",
    "salary": [
      80,
      94
    ],
    "reasons": [
      "dbt and Airflow both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Phoenix, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Chuparosa is hiring for its data team.",
    "does": [
      "Answer business questions with dbt and Airflow.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "dbt.",
      "Some Airflow.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-20"
  },
  {
    "id": "gen-25",
    "title": "Associate Software Engineer",
    "company": "Bluebonnet Analytics",
    "location": "Mesa, AZ",
    "remote": false,
    "source": "Indeed",
    "family": "software",
    "score": 68,
    "foundOn": "2026-12-18",
    "reasons": [
      "TypeScript and Node both named in the posting",
      "Title fits, but the experience ask is high",
      "Mesa, inside your Phoenix-metro filter"
    ],
    "flags": [
      "Asks for 5+ years of professional experience",
      "No salary listed"
    ],
    "about": "Bluebonnet Analytics is hiring for its engineering team.",
    "does": [
      "Build and ship features with TypeScript and Node.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "TypeScript.",
      "Some Node.",
      "5+ years of professional experience."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-25"
  },
  {
    "id": "vermilion-jr-analyst",
    "title": "Junior Data Analyst",
    "company": "Vermilion Logistics",
    "location": "Glendale, AZ",
    "remote": false,
    "source": "Indeed",
    "family": "data",
    "score": 67,
    "foundOn": "2026-12-13",
    "salary": [
      55,
      64
    ],
    "reasons": [
      "Excel and SQL reporting",
      "Junior title",
      "Glendale, inside your filter"
    ],
    "flags": [],
    "about": "Vermilion Logistics runs truck routing for regional grocers.",
    "does": [
      "Build weekly route reports.",
      "Clean shipment data.",
      "Answer ad-hoc questions."
    ],
    "wants": [
      "Excel.",
      "Basic SQL.",
      "Reliability."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-13"
      }
    ],
    "url": "https://example.com/jobs/vermilion-jr-analyst"
  },
  {
    "id": "gen-7",
    "title": "Software Engineer I",
    "company": "Hohokam Freight & Warehousing Cooperative",
    "location": "Mesa, AZ",
    "remote": false,
    "source": "Workable",
    "family": "software",
    "score": 67,
    "foundOn": "2026-12-18",
    "salary": [
      101,
      114
    ],
    "reasons": [
      "React and Tailwind both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Mesa, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Hohokam Freight & Warehousing Cooperative is hiring for its engineering team.",
    "does": [
      "Build and ship features with React and Tailwind.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "React.",
      "Some Tailwind.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-7"
  },
  {
    "id": "gen-14",
    "title": "Software Engineer, Internal Tools & Developer Productivity",
    "company": "Bluebonnet Analytics",
    "location": "Phoenix, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "software",
    "score": 67,
    "foundOn": "2026-12-18",
    "salary": [
      91,
      110
    ],
    "reasons": [
      "React and TypeScript both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Phoenix, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Bluebonnet Analytics is hiring for its engineering team.",
    "does": [
      "Build and ship features with React and TypeScript.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "React.",
      "Some TypeScript.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-14"
  },
  {
    "id": "gen-43",
    "title": "Backend Developer (Python)",
    "company": "Kino Labs",
    "location": "Glendale, AZ",
    "remote": false,
    "source": "Indeed",
    "family": "software",
    "score": 67,
    "foundOn": "2026-12-17",
    "reasons": [
      "TypeScript and Python both named in the posting",
      "Title fits, but the experience ask is high",
      "Glendale, inside your Phoenix-metro filter"
    ],
    "flags": [
      "Asks for 5+ years of professional experience",
      "No salary listed"
    ],
    "about": "Kino Labs is hiring for its engineering team.",
    "does": [
      "Build and ship features with TypeScript and Python.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "TypeScript.",
      "Some Python.",
      "5+ years of professional experience."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-17"
      }
    ],
    "url": "https://example.com/jobs/gen-43"
  },
  {
    "id": "gen-64",
    "title": "Analytics Engineer I",
    "company": "Quartzsite Solar Holdings",
    "location": "Peoria, AZ",
    "remote": false,
    "source": "Lever",
    "family": "data",
    "score": 67,
    "foundOn": "2026-11-28",
    "salary": [
      67,
      86
    ],
    "reasons": [
      "dbt and Airflow both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Peoria, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Quartzsite Solar Holdings is hiring for its data team.",
    "does": [
      "Answer business questions with dbt and Airflow.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "dbt.",
      "Some Airflow.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "applied",
    "history": [
      {
        "status": "new",
        "date": "2026-11-28"
      },
      {
        "status": "saved",
        "date": "2026-11-30"
      },
      {
        "status": "applied",
        "date": "2026-12-03"
      }
    ],
    "next": "No reply in 15 days",
    "url": "https://example.com/jobs/gen-64"
  },
  {
    "id": "gen-72",
    "title": "React Engineer, Design Systems",
    "company": "Juniper & Juniper",
    "location": "Tempe, AZ",
    "remote": false,
    "source": "Ashby",
    "family": "software",
    "score": 67,
    "foundOn": "2026-10-19",
    "salary": [
      87,
      100
    ],
    "reasons": [
      "FastAPI and Node both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Tempe, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Juniper & Juniper is hiring for its engineering team.",
    "does": [
      "Build and ship features with FastAPI and Node.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "FastAPI.",
      "Some Node.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "closed",
    "history": [
      {
        "status": "new",
        "date": "2026-10-19"
      },
      {
        "status": "saved",
        "date": "2026-10-21"
      },
      {
        "status": "applied",
        "date": "2026-10-23"
      },
      {
        "status": "interviewing",
        "date": "2026-11-07"
      },
      {
        "status": "closed",
        "date": "2026-11-17"
      }
    ],
    "closedReason": "Withdrew",
    "url": "https://example.com/jobs/gen-72"
  },
  {
    "id": "gen-64-repost",
    "title": "Analytics Engineer I",
    "company": "Quartzsite Solar Holdings",
    "location": "Peoria, AZ",
    "remote": false,
    "source": "Lever",
    "family": "data",
    "score": 67,
    "foundOn": "2026-12-18",
    "salary": [
      67,
      86
    ],
    "reasons": [
      "dbt and Airflow both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Peoria, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Quartzsite Solar Holdings is hiring for its data team.",
    "does": [
      "Answer business questions with dbt and Airflow.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "dbt.",
      "Some Airflow.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "repostOf": {
      "jobId": "gen-64",
      "kind": "applied",
      "on": "2026-12-03"
    },
    "url": "https://example.com/jobs/gen-64-repost"
  },
  {
    "id": "gen-40",
    "title": "Software Engineer, Internal Tools & Developer Productivity",
    "company": "Salt & Cedar",
    "location": "Remote (US)",
    "remote": true,
    "source": "Greenhouse",
    "family": "software",
    "score": 66,
    "foundOn": "2026-12-16",
    "reasons": [
      "Node and TypeScript both named in the posting",
      "Title fits, but the experience ask is high",
      "Remote within the US"
    ],
    "flags": [
      "Asks for 5+ years of professional experience",
      "No salary listed"
    ],
    "about": "Salt & Cedar is hiring for its engineering team.",
    "does": [
      "Build and ship features with Node and TypeScript.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Node.",
      "Some TypeScript.",
      "5+ years of professional experience."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-16"
      }
    ],
    "url": "https://example.com/jobs/gen-40"
  },
  {
    "id": "gen-44",
    "title": "Junior Data Analyst",
    "company": "Arcosanti Design Collective",
    "location": "Gilbert, AZ",
    "remote": false,
    "source": "Lever",
    "family": "data",
    "score": 65,
    "foundOn": "2026-12-16",
    "reasons": [
      "Excel and Snowflake both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Gilbert, inside your Phoenix-metro filter"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Arcosanti Design Collective is hiring for its data team.",
    "does": [
      "Answer business questions with Excel and Snowflake.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Excel.",
      "Some Snowflake.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-16"
      }
    ],
    "url": "https://example.com/jobs/gen-44"
  },
  {
    "id": "gen-47",
    "title": "Full-Stack Developer",
    "company": "Tonto Cloud",
    "location": "Mesa, AZ",
    "remote": false,
    "source": "Indeed",
    "family": "software",
    "score": 64,
    "foundOn": "2026-12-17",
    "salary": [
      105,
      121
    ],
    "reasons": [
      "Node and Postgres both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Mesa, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Tonto Cloud is hiring for its engineering team.",
    "does": [
      "Build and ship features with Node and Postgres.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Node.",
      "Some Postgres.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-17"
      }
    ],
    "url": "https://example.com/jobs/gen-47"
  },
  {
    "id": "gen-60",
    "title": "Software Engineer — Payments, Billing & Revenue Recognition Systems",
    "company": "Mojave Metrics",
    "location": "Remote (US)",
    "remote": true,
    "source": "Ashby",
    "family": "software",
    "score": 64,
    "foundOn": "2026-12-15",
    "salary": [
      87,
      106
    ],
    "reasons": [
      "Postgres and FastAPI both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Remote within the US"
    ],
    "flags": [],
    "about": "Mojave Metrics is hiring for its engineering team.",
    "does": [
      "Build and ship features with Postgres and FastAPI.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Postgres.",
      "Some FastAPI.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "saved",
    "history": [
      {
        "status": "new",
        "date": "2026-12-15"
      },
      {
        "status": "saved",
        "date": "2026-12-16"
      }
    ],
    "url": "https://example.com/jobs/gen-60"
  },
  {
    "id": "dells-fullstack",
    "title": "Full-Stack Developer",
    "company": "Granite Dells Software",
    "location": "Prescott, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "software",
    "score": 63,
    "foundOn": "2026-12-15",
    "salary": [
      78,
      92
    ],
    "reasons": [
      "Node and React, partial stack match",
      "Mid-level title fits",
      "Prescott, inside your filter"
    ],
    "flags": [],
    "about": "Granite Dells Software makes booking tools for outdoor outfitters.",
    "does": [
      "Build booking flows.",
      "Maintain a Node API.",
      "Talk to customers weekly."
    ],
    "wants": [
      "JavaScript.",
      "Node.",
      "Product sense."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-15"
      }
    ],
    "url": "https://example.com/jobs/dells-fullstack"
  },
  {
    "id": "gen-19",
    "title": "Operations Analyst (SQL / Tableau)",
    "company": "Navajo Trail Outfitters",
    "location": "Phoenix, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "data",
    "score": 63,
    "foundOn": "2026-12-18",
    "salary": [
      70,
      91
    ],
    "reasons": [
      "dbt and Tableau both named in the posting",
      "Title fits, but the experience ask is high",
      "Phoenix, inside your Phoenix-metro filter"
    ],
    "flags": [
      "Asks for 5+ years of professional experience"
    ],
    "about": "Navajo Trail Outfitters is hiring for its data team.",
    "does": [
      "Answer business questions with dbt and Tableau.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "dbt.",
      "Some Tableau.",
      "5+ years of professional experience."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-19"
  },
  {
    "id": "mogollon-bi",
    "title": "BI Analyst",
    "company": "Mogollon Health",
    "location": "Remote (US)",
    "remote": true,
    "source": "Indeed",
    "family": "data",
    "score": 62,
    "foundOn": "2026-12-18",
    "reasons": [
      "Power BI and SQL",
      "Entry level",
      "Remote"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Mogollon Health runs rural clinics in northern Arizona and New Mexico.",
    "does": [
      "Build Power BI reports.",
      "Maintain SQL views.",
      "Answer ad-hoc questions from clinic leads."
    ],
    "wants": [
      "SQL.",
      "Power BI or Tableau.",
      "Attention to detail."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/mogollon-bi"
  },
  {
    "id": "gen-54",
    "title": "Associate Analytics Engineer — Marketing Attribution & Experimentation",
    "company": "Bluebonnet Analytics",
    "location": "Chandler, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "data",
    "score": 62,
    "foundOn": "2026-12-04",
    "reasons": [
      "dbt and Excel both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Chandler, inside your Phoenix-metro filter"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Bluebonnet Analytics is hiring for its data team.",
    "does": [
      "Answer business questions with dbt and Excel.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "dbt.",
      "Some Excel.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-04"
      }
    ],
    "url": "https://example.com/jobs/gen-54"
  },
  {
    "id": "gen-65",
    "title": "Frontend Engineer",
    "company": "Agave Software",
    "location": "Phoenix, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "software",
    "score": 62,
    "foundOn": "2026-11-20",
    "reasons": [
      "TypeScript and Tailwind both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Phoenix, inside your Phoenix-metro filter"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Agave Software is hiring for its engineering team.",
    "does": [
      "Build and ship features with TypeScript and Tailwind.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "TypeScript.",
      "Some Tailwind.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "applied",
    "history": [
      {
        "status": "new",
        "date": "2026-11-20"
      },
      {
        "status": "saved",
        "date": "2026-11-21"
      },
      {
        "status": "applied",
        "date": "2026-11-23"
      }
    ],
    "next": "No reply in 3 weeks: follow up or let it go",
    "url": "https://example.com/jobs/gen-65"
  },
  {
    "id": "gen-65-repost",
    "title": "Frontend Engineer",
    "company": "Agave Software",
    "location": "Phoenix, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "software",
    "score": 62,
    "foundOn": "2026-12-17",
    "reasons": [
      "TypeScript and Tailwind both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Phoenix, inside your Phoenix-metro filter"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Agave Software is hiring for its engineering team.",
    "does": [
      "Build and ship features with TypeScript and Tailwind.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "TypeScript.",
      "Some Tailwind.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-17"
      }
    ],
    "repostOf": {
      "jobId": "gen-65",
      "kind": "applied",
      "on": "2026-11-23"
    },
    "url": "https://example.com/jobs/gen-65-repost"
  },
  {
    "id": "gila-python",
    "title": "Python Engineer",
    "company": "Gila Robotics",
    "location": "Gilbert, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "software",
    "score": 61,
    "foundOn": "2026-10-12",
    "salary": [
      80,
      95
    ],
    "reasons": [
      "Python",
      "Gilbert, inside your filter",
      "Salary listed"
    ],
    "flags": [],
    "about": "Gila Robotics builds warehouse-picking robots.",
    "does": [
      "Write Python control services.",
      "Test on hardware.",
      "Log results."
    ],
    "wants": [
      "Python.",
      "Linux.",
      "Some robotics."
    ],
    "status": "closed",
    "history": [
      {
        "status": "new",
        "date": "2026-10-12"
      },
      {
        "status": "saved",
        "date": "2026-10-13"
      },
      {
        "status": "applied",
        "date": "2026-10-15"
      },
      {
        "status": "interviewing",
        "date": "2026-11-03"
      },
      {
        "status": "closed",
        "date": "2026-11-20"
      }
    ],
    "closedReason": "Posting closed",
    "url": "https://example.com/jobs/gila-python"
  },
  {
    "id": "gen-21",
    "title": "Software Engineer, Internal Tools & Developer Productivity",
    "company": "Encanto Media",
    "location": "Scottsdale, AZ",
    "remote": false,
    "source": "Workable",
    "family": "software",
    "score": 59,
    "foundOn": "2026-12-18",
    "salary": [
      86,
      108
    ],
    "reasons": [
      "Node and TypeScript both named in the posting",
      "Title fits, but the experience ask is high",
      "Scottsdale, inside your Phoenix-metro filter"
    ],
    "flags": [
      "Asks for 5+ years of professional experience"
    ],
    "about": "Encanto Media is hiring for its engineering team.",
    "does": [
      "Build and ship features with Node and TypeScript.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Node.",
      "Some TypeScript.",
      "5+ years of professional experience."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-21"
  },
  {
    "id": "gen-22",
    "title": "Application Developer II — Member Portal Modernization (React / .NET)",
    "company": "Lowell Observatory Research Computing",
    "location": "Phoenix, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "software",
    "score": 59,
    "foundOn": "2026-12-18",
    "salary": [
      87,
      103
    ],
    "reasons": [
      "React and Node both named in the posting",
      "Title fits, but the experience ask is high",
      "Phoenix, inside your Phoenix-metro filter"
    ],
    "flags": [
      "Asks for 5+ years of professional experience"
    ],
    "about": "Lowell Observatory Research Computing is hiring for its engineering team.",
    "does": [
      "Build and ship features with React and Node.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "React.",
      "Some Node.",
      "5+ years of professional experience."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-22"
  },
  {
    "id": "gen-46",
    "title": "Python Developer, Data Integrations",
    "company": "Mojave Metrics",
    "location": "Phoenix, AZ",
    "remote": false,
    "source": "Lever",
    "family": "software",
    "score": 59,
    "foundOn": "2026-12-16",
    "reasons": [
      "React and Postgres both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Phoenix, inside your Phoenix-metro filter"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Mojave Metrics is hiring for its engineering team.",
    "does": [
      "Build and ship features with React and Postgres.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "React.",
      "Some Postgres.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-16"
      }
    ],
    "url": "https://example.com/jobs/gen-46"
  },
  {
    "id": "gen-63",
    "title": "Software Engineer I",
    "company": "Paloma Pay",
    "location": "Chandler, AZ",
    "remote": false,
    "source": "Workable",
    "family": "software",
    "score": 59,
    "foundOn": "2026-12-06",
    "reasons": [
      "React and FastAPI both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Chandler, inside your Phoenix-metro filter"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Paloma Pay is hiring for its engineering team.",
    "does": [
      "Build and ship features with React and FastAPI.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "React.",
      "Some FastAPI.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "applied",
    "history": [
      {
        "status": "new",
        "date": "2026-12-06"
      },
      {
        "status": "saved",
        "date": "2026-12-07"
      },
      {
        "status": "applied",
        "date": "2026-12-08"
      }
    ],
    "url": "https://example.com/jobs/gen-63"
  },
  {
    "id": "gen-5",
    "title": "Business Intelligence Developer",
    "company": "Lowell Observatory Research Computing",
    "location": "Prescott, AZ",
    "remote": false,
    "source": "Lever",
    "family": "data",
    "score": 58,
    "foundOn": "2026-12-18",
    "reasons": [
      "Python and Tableau both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Prescott, inside your Phoenix-metro filter"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Lowell Observatory Research Computing is hiring for its data team.",
    "does": [
      "Answer business questions with Python and Tableau.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Python.",
      "Some Tableau.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-5"
  },
  {
    "id": "gen-39",
    "title": "Associate Web Developer",
    "company": "Camelback Health Partners",
    "location": "Tempe, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "software",
    "score": 58,
    "foundOn": "2026-12-17",
    "reasons": [
      "Node and FastAPI both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Tempe, inside your Phoenix-metro filter"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Camelback Health Partners is hiring for its engineering team.",
    "does": [
      "Build and ship features with Node and FastAPI.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Node.",
      "Some FastAPI.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-17"
      }
    ],
    "url": "https://example.com/jobs/gen-39"
  },
  {
    "id": "gen-51",
    "title": "Analytics Engineer I",
    "company": "Maricopa County Community College District Information Technology Services",
    "location": "Gilbert, AZ",
    "remote": false,
    "source": "Workable",
    "family": "data",
    "score": 58,
    "foundOn": "2026-12-11",
    "reasons": [
      "Snowflake and dbt both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Gilbert, inside your Phoenix-metro filter"
    ],
    "flags": [
      "No salary listed"
    ],
    "about": "Maricopa County Community College District Information Technology Services is hiring for its data team.",
    "does": [
      "Answer business questions with Snowflake and dbt.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Snowflake.",
      "Some dbt.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-11"
      }
    ],
    "url": "https://example.com/jobs/gen-51"
  },
  {
    "id": "gen-66",
    "title": "Backend Developer (Python)",
    "company": "Maricopa County Community College District Information Technology Services",
    "location": "Tempe, AZ",
    "remote": false,
    "source": "Greenhouse",
    "family": "software",
    "score": 58,
    "foundOn": "2026-12-12",
    "salary": [
      68,
      79
    ],
    "reasons": [
      "FastAPI and Django both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Tempe, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Maricopa County Community College District Information Technology Services is hiring for its engineering team.",
    "does": [
      "Build and ship features with FastAPI and Django.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "FastAPI.",
      "Some Django.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "applied",
    "history": [
      {
        "status": "new",
        "date": "2026-12-12"
      },
      {
        "status": "saved",
        "date": "2026-12-13"
      },
      {
        "status": "applied",
        "date": "2026-12-14"
      }
    ],
    "url": "https://example.com/jobs/gen-66"
  },
  {
    "id": "sagebrush-reporting",
    "title": "Reporting Analyst",
    "company": "Sagebrush Senior Living",
    "location": "Peoria, AZ",
    "remote": false,
    "source": "Indeed",
    "family": "data",
    "score": 57,
    "foundOn": "2026-12-07",
    "salary": [
      52,
      60
    ],
    "reasons": [
      "SQL reporting and Excel",
      "Entry level",
      "Peoria, inside your filter"
    ],
    "flags": [
      "Posted 11 days ago"
    ],
    "about": "Sagebrush runs 12 senior-living communities.",
    "does": [
      "Monthly occupancy reports.",
      "Excel models.",
      "Data entry cleanup."
    ],
    "wants": [
      "Excel.",
      "Some SQL.",
      "Organization."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-07"
      }
    ],
    "url": "https://example.com/jobs/sagebrush-reporting"
  },
  {
    "id": "gen-27",
    "title": "SQL Developer, Enterprise Reporting",
    "company": "Bisbee Bytes",
    "location": "Phoenix, AZ",
    "remote": false,
    "source": "Indeed",
    "family": "data",
    "score": 57,
    "foundOn": "2026-12-18",
    "salary": [
      56,
      69
    ],
    "reasons": [
      "Snowflake and Excel both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Phoenix, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Bisbee Bytes is hiring for its data team.",
    "does": [
      "Answer business questions with Snowflake and Excel.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Snowflake.",
      "Some Excel.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-27"
  },
  {
    "id": "gen-13",
    "title": "Backend Developer (Python)",
    "company": "Coronado Cyber",
    "location": "Phoenix, AZ",
    "remote": false,
    "source": "Lever",
    "family": "software",
    "score": 55,
    "foundOn": "2026-12-18",
    "salary": [
      71,
      86
    ],
    "reasons": [
      "Django and Tailwind both named in the posting",
      "Title fits, but the experience ask is high",
      "Phoenix, inside your Phoenix-metro filter"
    ],
    "flags": [
      "Asks for 5+ years of professional experience"
    ],
    "about": "Coronado Cyber is hiring for its engineering team.",
    "does": [
      "Build and ship features with Django and Tailwind.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Django.",
      "Some Tailwind.",
      "5+ years of professional experience."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-13"
  },
  {
    "id": "gen-1",
    "title": "Data Analyst II, Revenue Cycle Operations and Patient Financial Services",
    "company": "Agave Software",
    "location": "Glendale, AZ",
    "remote": false,
    "source": "Ashby",
    "family": "data",
    "score": 53,
    "foundOn": "2026-12-18",
    "salary": [
      55,
      77
    ],
    "reasons": [
      "Power BI and dbt both named in the posting",
      "Junior-to-mid level, inside your 0–3 years",
      "Glendale, inside your Phoenix-metro filter"
    ],
    "flags": [],
    "about": "Agave Software is hiring for its data team.",
    "does": [
      "Answer business questions with Power BI and dbt.",
      "Work with a small team and a clear review process.",
      "Write things down so the next person can pick it up."
    ],
    "wants": [
      "Power BI.",
      "Some dbt.",
      "0–3 years of experience, or equivalent projects."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/gen-1"
  },
  {
    "id": "northlight-platform",
    "title": "Software Engineer, Platform",
    "company": "Northlight Freight",
    "location": "Scottsdale, AZ",
    "remote": false,
    "source": "Ashby",
    "family": "software",
    "score": 52,
    "foundOn": "2026-12-18",
    "salary": [
      95,
      110
    ],
    "reasons": [
      "Python tooling and CI",
      "Scottsdale, inside your filter",
      "Salary listed"
    ],
    "flags": [
      "Asks for 5+ years with Kubernetes",
      "On-call every third week"
    ],
    "about": "Northlight Freight builds load-matching software for trucking fleets.",
    "does": [
      "Run Kubernetes clusters.",
      "Own CI/CD.",
      "Join on-call rotation."
    ],
    "wants": [
      "5+ years with Kubernetes.",
      "Terraform.",
      "Python or Go."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/northlight-platform"
  },
  {
    "id": "cactus-wordpress",
    "title": "WordPress Developer",
    "company": "Cactus Creative",
    "location": "Tucson, AZ",
    "remote": false,
    "source": "Workable",
    "family": "software",
    "score": 51,
    "foundOn": "2026-12-12",
    "salary": [
      48,
      55
    ],
    "reasons": [
      "HTML and CSS",
      "Tucson, inside your filter"
    ],
    "flags": [
      "Mostly theme edits, no JavaScript framework"
    ],
    "about": "Cactus Creative builds sites for local restaurants.",
    "does": [
      "Edit WordPress themes.",
      "Update client content.",
      "Fix plugins."
    ],
    "wants": [
      "PHP.",
      "WordPress.",
      "Speed."
    ],
    "status": "skipped",
    "history": [
      {
        "status": "new",
        "date": "2026-12-12"
      },
      {
        "status": "skipped",
        "date": "2026-12-13"
      }
    ],
    "url": "https://example.com/jobs/cactus-wordpress"
  },
  {
    "id": "kestrel-python",
    "title": "Junior Python Developer",
    "company": "Kestrel Robotics",
    "location": "Gilbert, AZ",
    "remote": false,
    "source": "Indeed",
    "family": "software",
    "score": 48,
    "foundOn": "2026-12-18",
    "salary": [
      60,
      72
    ],
    "reasons": [
      "Python is the main language",
      "Junior title",
      "Gilbert, inside your filter"
    ],
    "flags": [
      "Mostly embedded C and hardware testing; Python is a side tool",
      "On-site 5 days in a lab"
    ],
    "about": "Kestrel Robotics builds sorting arms for recycling plants.",
    "does": [
      "Write Python test harnesses for robot firmware.",
      "Debug hardware in the lab.",
      "Log results."
    ],
    "wants": [
      "Python.",
      "Comfort with C.",
      "Electronics hobby a plus."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-18"
      }
    ],
    "url": "https://example.com/jobs/kestrel-python"
  },
  {
    "id": "dune-sales-eng",
    "title": "Sales Engineer",
    "company": "Dune Analytics Co.",
    "location": "Phoenix, AZ",
    "remote": false,
    "source": "Indeed",
    "family": "software",
    "score": 46,
    "foundOn": "2026-12-10",
    "reasons": [
      "Some SQL",
      "Phoenix, inside your filter"
    ],
    "flags": [
      "Mostly sales quota, little engineering"
    ],
    "about": "Dune Analytics Co. sells inventory software to restaurants.",
    "does": [
      "Run product demos.",
      "Support sales calls.",
      "Travel 40%."
    ],
    "wants": [
      "Sales experience.",
      "Some SQL.",
      "Travel."
    ],
    "status": "skipped",
    "history": [
      {
        "status": "new",
        "date": "2026-12-10"
      },
      {
        "status": "skipped",
        "date": "2026-12-10"
      }
    ],
    "url": "https://example.com/jobs/dune-sales-eng"
  },
  {
    "id": "coyote-marketing",
    "title": "Data Analyst, Marketing",
    "company": "Coyote Pass Outdoor",
    "location": "Remote (US)",
    "remote": true,
    "source": "Lever",
    "family": "data",
    "score": 43,
    "foundOn": "2026-12-05",
    "salary": [
      58,
      66
    ],
    "reasons": [
      "SQL and Google Analytics",
      "Remote",
      "Entry level"
    ],
    "flags": [
      "Mostly paid-ads reporting, little SQL",
      "Posted 13 days ago"
    ],
    "about": "Coyote Pass sells camping gear online.",
    "does": [
      "Report on ad spend.",
      "Build GA4 dashboards.",
      "Weekly marketing review."
    ],
    "wants": [
      "Google Analytics.",
      "Excel.",
      "Some SQL."
    ],
    "status": "new",
    "history": [
      {
        "status": "new",
        "date": "2026-12-05"
      }
    ],
    "url": "https://example.com/jobs/coyote-marketing"
  }
]
