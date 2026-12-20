import pytest

from job_tracker import filters
from job_tracker.targeting import Targeting
from job_tracker.filters import evaluate, location_problem, role_family, too_senior, years_asked, years_asks, years_flag


@pytest.mark.parametrize(
    "title, family",
    [
        ("Software Engineer", "software"),
        ("Software Development Engineer II", "software"),
        ("Full-Stack Developer", "software"),
        ("Fullstack Engineer", "software"),
        ("Back-end Engineer, Payments", "software"),
        ("Python Developer", "software"),
        ("Application Developer", "software"),
        ("Java Developer", "software"),
        (".NET Developer", "software"),
        ("Golang Developer", "software"),
        ("Ruby on Rails Developer", "software"),
        ("Node.js Engineer", "software"),
        ("SDE I", "software"),
        ("Programmer Analyst", "software"),
        ("Salesforce Developer", "software"),
        ("Software Engineer, Data Platform", "software"),  # the head decides
        ("Software Engineer, Security", "software"),
        ("Front End Engineer", "web"),
        ("Frontend Developer (React)", "web"),
        ("Web Developer", "web"),
        ("React Developer", "web"),
        ("UI Engineer", "web"),
        ("iOS Engineer", "mobile"),
        ("Android Developer", "mobile"),
        ("Mobile Software Engineer", "mobile"),
        ("React Native Developer", "mobile"),
        ("Swift Developer", "mobile"),
        ("Machine Learning Engineer", "ai_ml"),
        ("Engineer - Machine Learning", "ai_ml"),  # the head names nothing, so the whole title counts
        ("AI Engineer", "ai_ml"),
        ("MLOps Engineer", "ai_ml"),
        ("Data Analyst", "data"),
        ("Data Engineer", "data"),
        ("Data Scientist", "data"),
        ("Analytics Engineer", "data"),
        ("Data Analytics Engineer", "data"),
        ("Business Intelligence Developer", "data"),
        ("Power BI Developer", "data"),
        ("BI Analyst", "data"),
        ("SQL Developer", "data"),
        ("ETL Developer", "data"),
        ("Tableau Developer", "data"),
        ("Data Platform Engineer", "data"),
        ("DevOps Engineer", "devops_cloud"),
        ("Site Reliability Engineer", "devops_cloud"),
        ("SRE", "devops_cloud"),
        ("Cloud Engineer", "devops_cloud"),
        ("Cloud Platform Engineer", "devops_cloud"),
        ("AWS Engineer", "devops_cloud"),
        ("QA Engineer", "qa"),
        ("QA Analyst", "qa"),
        ("Software Development Engineer in Test", "qa"),
        ("SDET", "qa"),
        ("Mobile QA Engineer", "qa"),
        ("Test Automation Engineer", "qa"),
        ("Security Engineer", "security"),
        ("Security Engineer - Cloud", "security"),
        ("Security Analyst", "security"),
        ("Information Security Analyst", "security"),
        ("SOC Analyst I", "security"),
        ("Cybersecurity Analyst", "security"),
        ("IT Specialist", "it_systems"),
        ("IT Analyst", "it_systems"),
        ("IT Technician", "it_systems"),
        ("IT Support Specialist", "it_systems"),
        ("Help Desk Technician", "it_systems"),
        ("Service Desk Analyst", "it_systems"),
        ("Desktop Support Technician", "it_systems"),
        ("Systems Administrator", "it_systems"),
        ("Network Engineer", "it_systems"),
        ("Systems Engineer", "it_systems"),
        ("Solutions Engineer", "solutions_support"),
        ("Sales Engineer", "solutions_support"),
        ("Technical Support Engineer", "solutions_support"),
        ("Implementation Engineer", "solutions_support"),
        ("Forward Deployed Engineer", "solutions_support"),
        ("Product Engineer", "product_platform"),
        ("Platform Engineer", "product_platform"),
        # Not tracked
        ("Embedded Software Engineer", None),
        ("Firmware Engineer", None),
        ("Embedded Linux Developer", None),
        ("Account Executive", None),
        ("Mechanical Engineer", None),
        ("Applications Engineer", None),  # often a hardware / field role
        ("Product Manager", None),
        ("Security Officer", None),
        ("Production Engineer", None),  # usually manufacturing
        ("Field Technician", None),
        ("Water Tester", None),
        ("Manufacturing Test Engineer II", None),  # hardware testing, not QA
        ("Electrical Engineer II, RF Test Engineer", None),
        ("Software Test Engineer", "qa"),
        ("Database Reliability Engineer", "devops_cloud"),
        ("Database Administrator", "it_systems"),
        ("AI Research Engineer", "ai_ml"),
        ("Escalation Engineer", "solutions_support"),
        ("Technical Escalations Engineer 2 (Web Platform)", "solutions_support"),
        # Hardware / factory titles that share words with tech families
        ("Mechanical Systems Engineer", None),
        ("Electrical Systems Engineer", None),
        ("Systems Engineer I (Avionics)", None),
        ("Systems Engineer - Missiles", None),
        ("Lean Systems Engineer", None),
        ("Systems Engineer, Motion Safety", None),
        ("Product Engineer (Mechanical)", None),
        ("Product Engineer - Injection Molding", None),
        ("Product Engineer - Semiconductor Test", None),
        ("Platform Engineer - Railcar", None),
        ("Design Release Engineer, Interior Trim", None),
        ("HV Battery Integration Engineer II", None),
        ("BESS Solutions Engineer", None),
        ("Sales Engineer - HVAC", None),
        ("Field Support Engineer - Semiconductor Equipment", None),
        ("Software Engineer, Manufacturing Systems", "software"),  # the guard is only for prone families
        # Retail "front end", warehouse "backend"
        ("Front End Associate", None),
        ("Front End Cashier", None),
        ("Front End Supervisor", None),
        ("Backend Loader Operator", None),
        ("Engineer, Frontend", "web"),
        # Precedence
        ("AI Systems Engineer, Codex Agents", "ai_ml"),
        ("AI Platform Engineer", "ai_ml"),
        ("Software Systems Engineer", "software"),
        ("Software Systems Engineer / Database Engineer", "data"),  # Data is checked before Software
        ("IT Support Engineer", "it_systems"),
        ("Desktop Support Engineer", "it_systems"),
        ("Backend Kotlin Engineer", "software"),
        ("Kotlin Developer", "software"),
        ("Android Platform Engineer", "mobile"),
        ("Full Stack React Developer", "software"),
        ("Full-Stack .NET / React Developer", "software"),
        # Bare help desk titles
        ("Help Desk", "it_systems"),
        ("Helpdesk", "it_systems"),
        ("Service Desk", "it_systems"),
        ("Help Desk Tier II", "it_systems"),
        ("Help Desk - Tier 1", "it_systems"),
        ("Customer Service Representative - Help Desk", None),
        # Tech titles that were left out
        ("Database Engineer", "data"),
        ("Database Developer", "data"),
        ("Developer", "software"),
        ("Junior Developer", "software"),
        ("Programmer", "software"),
        ("Python Automation Developer", "software"),
        ("Integration Developer - Mid", "software"),
        ("Dynamics CRM Developer", "software"),
        ("Workday System Developer", None),  # "system developer" is too vague to call
        ("Appian Developer", "software"),
        ("Data Quality Engineer", "data"),
        ("Data Migration Engineer", "data"),
        ("Data Ops Engineer", "data"),
        ("AI Automation Engineer", "ai_ml"),
        ("AI Operations Engineer", "ai_ml"),
        ("RAG Engineer", "ai_ml"),
        ("SecOps Engineer", "security"),
        ("Cyber Defense & Response Engineer", "security"),
        ("Security Operations Center Analyst", "security"),
        ("Security Operations Analyst", "security"),
        ("Cyber Analyst", "security"),
        ("Information Technology Specialist", "it_systems"),
        ("Computer Support Specialist", "it_systems"),
        ("Network Operations Center Technician", "it_systems"),
        ("IT Operations Engineer", "it_systems"),
        ("Network Operations Engineer", "it_systems"),
        ("Kubernetes Administrator", "devops_cloud"),
        ("Real Estate Developer", None),
        ("Business Developer", None),
        ("Quality Assurance Technician", None),
        ("QA Inspector", None),
        ("Security Specialist - Loss Prevention", None),
        ("Infrastructure Engineer - Civil", None),
        ("Marketing Analyst", None),
        # Second review: non-tech titles that got in
        ("Help Desk Receptionist", None),
        ("Helpdesk Coordinator", None),
        ("Service Desk Coordinator", None),
        ("Machine Learning Recruiter", None),
        ("Machine Learning Annotator", None),
        ("Generative AI Writing Evaluator", None),
        ("Artificial Intelligence Tutor", None),
        ("AI Training for Writers - Generative AI", None),
        ("Data Science Recruiter", None),
        ("Business Intelligence Sales", None),
        ("Financial Reporting Analyst", None),
        ("SEC Reporting Analyst", None),
        ("Tax Reporting Analyst", None),
        ("Facilities Support Engineer", None),
        ("Maintenance Support Engineer", None),
        ("Plant Support Engineer", None),
        ("Payroll Implementation Specialist", None),
        ("Benefits Implementation Consultant", None),
        ("Power Systems Engineer", None),
        ("Fire Protection Systems Engineer", None),
        ("Weapons Systems Engineer", None),
        ("Flight Systems Engineer", None),
        ("Satellite Systems Engineer", None),
        ("Systems Engineer, Autonomy", None),
        ("Wireless Systems Engineer", None),
        ("Broadband Network Technician", None),
        ("Physical Security Analyst", None),
        ("Loss Prevention Security Analyst", None),
        # Second review: tech jobs at hardware / defense employers stay in
        ("Desktop Support Technician (Hardware/Software)", "it_systems"),
        ("IT Support Specialist - Hardware", "it_systems"),
        ("IT Technician, Manufacturing", "it_systems"),
        ("Help Desk Technician - Manufacturing Plant", "it_systems"),
        ("IT Specialist - Defense", "it_systems"),
        ("Network Engineer - Defense Programs", "it_systems"),
        ("Network Engineer - RF", "it_systems"),
        ("DevOps Engineer - Defense Programs", "devops_cloud"),
        ("Cloud Engineer (Aerospace & Defense)", "devops_cloud"),
        ("Site Reliability Engineer, Vehicle Platform", "devops_cloud"),
        ("SDET - Vehicle Software", "qa"),
        ("QA Automation Engineer - Automotive Software", "qa"),
        ("Platform Engineer - Vehicle Software", "product_platform"),
        ("Product Software Engineer - Automotive", "product_platform"),
        ("Systems Administrator - Equipment", "it_systems"),
        ("Solutions Engineer - Process Mining", "solutions_support"),
        ("Technical Support Engineer, Controls Software", "solutions_support"),
        ("Customer Support Engineer, Battery Analytics SaaS", "solutions_support"),
        ("Sales Engineer - Solar Software", "solutions_support"),
        ("Forward Deployed Engineer (FDE) - Manufacturing", "solutions_support"),
        ("Cyber Security Analyst - Defense", "security"),
        # Second review: tech titles that were left out
        ("Infrastructure Engineer", "devops_cloud"),
        ("Infrastructure Engineer, Privy", "devops_cloud"),
        ("Network Infrastructure Engineer, Global Network Infra (WAN)", "devops_cloud"),
        ("Research Engineer, Codex", "ai_ml"),
        ("Detection and Response Engineer", "security"),
        ("Threat Research Engineer", "security"),
        ("Security Specialist, SOC", "security"),
        ("Associate Network Operations Center Specialist", "it_systems"),
        ("IT Site Specialist", "it_systems"),
        ("Datacenter Networking Technician", "it_systems"),
        ("API Engineer", "software"),
        ("CI Engineer", "devops_cloud"),
        ("FinOps Engineer", "devops_cloud"),
        ("Performance Engineer", "qa"),
        ("Machine Learning Engineer, Core Engineering", "ai_ml"),
        ("Generative AI Engineer", "ai_ml"),
        ("NLP Scientist", "ai_ml"),
        ("", None),
    ],
)
def test_role_family(title, family):
    assert role_family(title) == family


@pytest.mark.parametrize(
    "title, senior",
    [
        ("Senior Software Engineer", True),
        ("Sr. Software Engineer", True),
        ("Sr Data Analyst", True),
        ("Staff Engineer", True),
        ("Principal Data Engineer", True),
        ("Tech Lead, Frontend", True),
        ("Engineering Manager", True),
        ("Director of Data", True),
        ("Head of Analytics", True),
        ("VP Engineering", True),
        ("Software Architect", True),
        ("Software Engineer III", True),
        ("Data Analyst 4", True),
        ("Software Engineer II", False),
        ("Software Engineer I", False),
        ("Junior Developer", False),
        ("Software Engineer", False),
        ("Leading-edge Web Developer", False),
        ("Web3 Developer", False),
        ("Software Engineer, Ads Manager", False),  # a product name, after the comma
        ("Data Analyst - Lead Generation", False),
        ("Engineering Manager, Payments", True),
        ("Lead Software Engineer", True),
        ("SWE III", True),
        ("Software Engineer Level 3", True),
        ("Tier 3 Support Analyst", True),
        ("IT Support Specialist 3", True),
        ("Systems Administrator III", True),
        ("Network Engineer IV", True),
        ("SOC Analyst III", True),
        ("Help Desk Technician II", False),
        ("Tier 2 Support Engineer", False),
        ("IT Manager", True),
        ("Security Lead", True),
        ("Software Engineer L3", False),  # company levels aren't read: Google L3 is entry level
        ("Data Engineer L4", False),
        ("Software Engineer [Senior]", True),
        ("Software Engineer L2", False),
        ("Software Engineer, Tech Lead, Travel", True),
        ("Software Engineer - Team Lead", True),
        ("Software Engineer (Lead)", True),
        ("Software Engineer [Lead]", True),
        ("Data Analyst - Manager", True),
        ("Snr Software Engineer", True),
        ("Help Desk Supervisor", True),
        ("Data Analyst - Lead Generation", False),
    ],
)
def test_level(title, senior):
    assert (too_senior(title) is not None) is senior


@pytest.mark.parametrize(
    "etype, title, excluded",
    [
        ("full_time", "Software Engineer", False),
        ("unknown", "Software Engineer", False),
        ("contract", "Software Engineer", True),
        ("part_time", "Software Engineer", True),
        ("internship", "Software Engineer", True),
        ("temporary", "Software Engineer", True),
        ("unknown", "Software Engineer Intern", True),
        ("unknown", "Data Analyst (Contract)", True),
        ("unknown", "Web Developer - Contract-to-Hire", True),
        ("unknown", "Part-Time Data Analyst", True),
        ("unknown", "Software Engineer Co-op", True),
        ("unknown", "Internal Tools Engineer", False),
        ("unknown", "International Payments Engineer", False),
    ],
)
def test_full_time_only(etype, title, excluded):
    assert (filters.not_full_time(etype, title) is not None) is excluded


@pytest.mark.parametrize(
    "locations, remote, ok",
    [
        (["Phoenix, AZ"], False, True),
        (["Tempe, Arizona, United States"], False, True),
        (["Scottsdale, AZ", "San Francisco, CA"], False, True),
        (["Tucson, AZ"], False, True),
        (["Prescott, AZ"], False, True),
        (["Glendale, CA"], False, False),  # same name, wrong state
        (["Peoria, IL"], False, False),
        (["San Francisco, CA"], False, False),
        (["Flagstaff, AZ"], False, False),
        (["Remote - US"], False, True),
        (["US-Remote, Chicago, Seattle"], False, True),
        (["Remote"], False, True),
        (["Remote - AZ"], False, True),
        (["Remote, Canada", "Remote, United States"], False, True),
        (["Remote - Canada"], False, False),
        (["Remote - Estonia"], False, False),
        (["Remote, United Kingdom"], False, False),
        (["Remote - EMEA"], False, False),
        (["Remote - US or Canada"], False, True),
        (["Remote - Latin America"], False, False),
        (["Remote-North & South America"], False, False),
        (["Remote - CA"], False, False),  # remote, but only in another state
        (["Remote - Must reside in Texas"], False, False),
        (["Remote - New York, USA"], False, False),  # the country after the state doesn't widen it (Dec 2026)
        (["Remote - Massachusetts, USA", "Remote - New Jersey, USA"], False, False),
        (["Indiana, USA, Remote", "Kentucky, USA, Remote"], False, False),
        (["Remote - Arizona, USA", "Remote - California, USA"], False, True),
        (["San Francisco, New York City, Seattle, Chicago, US-Remote"], False, True),
        (["Seattle, WA, Remote-US"], False, True),
        (["Remote (US) - New York"], False, True),
        (["Remote in US; HQ Austin, TX"], False, True),
        (["Atlanta, GA preferred, Remote"], False, True),
        # Global remote counts as US remote (Kumal, Dec 2026); a region like AMER doesn't.
        (["Remote - Global"], False, True),
        (["Global Remote"], False, True),
        (["Remote, Global"], False, True),
        (["Remote - Worldwide"], False, True),
        (["Remote - Global", "Remote - EMEA"], False, True),
        (["Remote - AZ", "Remote - CA"], False, True),
        (["Chandler"], False, True),  # bare metro names unique to Arizona
        (["Scottsdale, Onsite"], False, True),
        (["Glendale"], False, False),  # also in CA: needs the state
        (["Chandler, TX"], False, False),
        (["New York, NY"], True, False),  # the source's flag alone isn't enough: the posting must say remote
        (["Toronto, ON, Canada"], True, False),
        ([], True, False),
        ([], False, False),
        (["Remote, KSA"], False, False),  # Saudi Arabia
        (["Remote, AMER"], False, False),  # a region that includes the US isn't the US
        (["Americas (EST only)", "EMEA", "APAC"], True, False),
        (["North America"], True, False),
        (["NAMER and LatAm", "Denver"], True, False),
        (["Remote - North America", "Remote - US"], False, True),
        (["Remote - US or North America"], False, True),
    ],
)
def test_location(locations, remote, ok):
    assert (location_problem(locations, remote) is None) is ok


SAYS_REMOTE = "This is a fully remote role. You'll write Python."


@pytest.mark.parametrize(
    "locations, remote, description, ok",
    [
        # The source's remote flag (Indeed, Ashby, Workable) counts when the description says remote too.
        (["New York, NY"], True, SAYS_REMOTE, True),
        ([], True, "Work from home anywhere you like.", True),
        (["Pella, IA, USA"], True, "Remote preferred.", True),  # "preferred" doesn't negate remote
        (["Austin, TX, USA"], True, "Build services in Go.", False),
        (["Austin, TX, USA"], True, "This is not a remote position.", False),
        (["Austin, TX, USA"], True, "Provide remote support and remote desktop troubleshooting.", False),  # IT work
        (["Toronto, ON, Canada"], True, SAYS_REMOTE, False),
        (["Phoenix, AZ"], False, "This role is hybrid, 3 days a week in the office.", True),  # local: hybrid is fine
        # A remote location, but the description ties the role to an office.
        (["San Francisco", "US - Remote"], False, "This role is based in our SF or NYC office.", False),
        (["US - Remote"], False, "We use a hybrid work model of 3 days in the office per week.", False),
        (["Remote"], False, "This role is hybrid, with 2-3 days a week onsite.", False),
        (["Remote - US"], False, "You must commute to our Denver office.", False),
        (["Remote - US"], False, "Two days per week in the office.", False),
        (["Washington, DC, USA"], True, "Remote friendly. This role is hybrid, with on-site work in DC.", False),
        # ... unless it also offers US remote.
        (["San Francisco", "US - Remote"], False, "Work from our SF office on a hybrid schedule or remotely within the United States.", True),
        # Company boilerplate or other uses of "hybrid" don't tie the role to an office.
        (["Remote - US"], False, "We operate as a hybrid workplace. Learn about our hybrid working model.", True),
        (["Remote, USA"], False, "Secure cloud and hybrid environments.", True),
        (["Remote - US"], False, "For Hybrid Roles: if this role is hybrid, expect office days.", True),
        (["Remote - US"], False, "This role is not hybrid.", True),
        (["Remote - US"], False, "Office visits: none. Remote within the US.", True),
        # Review fixes (Dec 2026).
        (["SF"], True, "This role is based in our SF office or remotely within the U.S. if preferred.", True),
        (["Austin, TX, USA"], True, "Remote: No", False),
        (["Austin, TX, USA"], True, "Remote work is not available for this role.", False),
        (["Austin, TX, USA"], True, "This position cannot be remote.", False),
        (["Austin, TX, USA"], True, "Work from home is not an option.", False),
        (["Austin, TX, USA"], True, "Telework eligible Yes. Remote job No Relocation", False),
        (["Palo Alto, CA, USA"], True, "What We Offer Work from anywhere in the US! We're digital-first.", True),
        (["Home, WA, USA"], True, "Relocation Assistance Provided: No #LI-Remote - This is a remote position", True),
        (["Chicago, IL, USA"], True, "Manage Terraform remote state and remote servers.", False),
        (["Chicago, IL, USA"], True, "Support end users onsite and remote.", False),
        (["Chicago, IL, USA"], True, "Provide remote and onsite support.", False),
        (["Remote - US"], False, "Work 2 days a week in our Phoenix office.", True),  # a Phoenix office is local
        (["Remote - US"], False, "Expect 5 days in the office per year for offsites.", True),
        (["Remote - US"], False, "This role is hybrid cloud focused.", True),
        (["Remote - Global"], False, "Roles posted in New York and San Francisco are hybrid positions with 2-3 days per week in our local offices.", True),
        (["Remote - US"], False, "Hybrid (3 days/week in office).", False),
        (["Remote - US"], False, "You'll be required to work onsite 3 days per week.", False),
        (["Remote - US"], False, "The position is hybrid.", False),
        (["Remote - US"], False, "Candidates located in or willing to relocate to the Seattle metro area.", False),
    ],
)
def test_remote_reads_the_description(locations, remote, description, ok):
    assert (location_problem(locations, remote, description) is None) is ok


@pytest.mark.parametrize("title", ["QA Engineer (Remote)", "AI Engineer - Remote", "Solutions Engineer - Work at Home"])
def test_a_remote_title_counts_as_the_posting_saying_remote(title):
    assert location_problem(["Dallas, TX, USA"], True, "Test our web apps.", title=title) is None
    assert location_problem(["Dallas, TX, USA"], False, "Test our web apps.", title=title) is not None  # still needs the flag


@pytest.mark.parametrize(
    "title, description, ok",
    [
        ("Engineer", "Candidates must reside in MA, NH, RI, ME, VT, or CT.", False),
        ("Engineer", "Remote (must reside in VA, DC, MD, DE, PA, or NJ)", False),
        ("Engineer", "This role is open to candidates residing in Washington (WA) or Oregon (OR).", False),
        ("Developer II - Full Stack (Remote From Anywhere In Colorado)", "Build apps.", False),
        ("Engineer", "Must be located in the following states: FL, GA, ID, KS, TX, VA).", False),
        ("Engineer", "Must be located in the following states: AZ, FL, GA.", True),  # includes Arizona
        ("Engineer", "Candidates must reside in the Phoenix area or Texas.", True),
        ("Engineer", "Candidates residing in the US except the SF Bay Metro Area and Washington, D.C. Metro Area.", True),
        ("Engineer", "Candidates must reside within the continental US.", True),
        ("Engineer", "Applicants from anywhere in the U.S. are welcome.", True),
        ("Engineer", "Based in Colorado, Hawaii, Illinois or Vermont: $119,600 - $149,500", True),  # a pay zone
        ("Engineer", "Residing in California: California Applicant Privacy Policy", True),  # a privacy notice
        ("Engineer", "You do not need to reside in Texas.", True),
        ("Engineer", "Our company is based in Atlanta.", True),  # company HQ, not a limit
        ("Engineer", "Candidates residing in the West region of the United States except for New York City Metro.", True),
        ("Engineer", "This role is open to candidates in San Francisco, CA, and to remote candidates in the United States.", True),
        ("Engineer", "The salary range applies only to candidates residing in California, Colorado and New York.", True),
        ("Engineer", "For candidates living within 35 miles of an office (San Francisco, Seattle, New York) we are hybrid.", True),
        ("Engineer", "Candidates residing in the DC Metro Area preferred.", True),
        ("Engineer", "Applicants Residing in California: California Applicant Privacy Policy", True),
        ("Engineer", "This role can be situated anywhere in the Bay Area, Seattle, or New York City.", False),
        ("Engineer", "We're looking for a developer who must reside in Texas or Ohio.", False),
        # Review fixes, round 2.
        ("Engineer", "Must reside in the United States within one of the states listed below: Alabama, Arkansas, Delaware, Wisconsin", False),
        ("Engineer", "Must reside in the US, specifically in Texas or Oklahoma.", False),
        ("Engineer", "Must live in one of the following states:\nCA\nNY\nTX\n\nAbout us", False),
        ("Engineer", "Must live in one of the following states:\n- CA\n- AZ\n- TX", True),
        ("Engineer", "Due to state compensation laws, candidates must reside in Texas.", False),
        ("Engineer", "Must be located in Minneapolis, MN or St. Paul, MN.", False),
        ("Engineer", "CANDIDATES MUST BE BASED IN THE EST OR CST TIME ZONE.", True),
        ("Engineer", "Candidates residing in the following states are highly encouraged to apply: Texas, Ohio.", True),
        ("Engineer", "Candidates located in North Carolina will be given strong consideration.", True),
        ("Engineer", "Candidates residing in Maryland and Washington, DC are also encouraged to apply.", True),
        ("Engineer", "Candidates may live anywhere in MT or PT Time Zone.", True),
        ("Engineer", "We are unable to hire candidates who live in the following states: CA, NY, WA.", True),
        ("Engineer", "Candidates located in New York City will be paid $130,000 - $160,000.", True),
        ("Engineer", "Employees living in CA, NY, or WA are eligible for state-mandated paid leave.", True),
        ("Engineer", "Employees located in Boston and New York offices enjoy free lunch.", True),
        ("Engineer", "Must be located in New York or remote.", True),
        ("Engineer", "Candidates may be located anywhere in the United States with the following exceptions: Hawaii and Alaska.", True),
    ],
)
def test_state_limits_in_the_title_or_description(title, description, ok):
    assert (location_problem(["Remote - US"], False, description, title=title) is None) is ok


def test_remote_problem_names_the_reason():
    assert filters.remote_problem(["Austin, TX, USA"], True, "Go services.") == (
        "remote flag only, the posting never says remote (Austin, TX, USA)"
    )
    assert filters.remote_problem(["US - Remote"], False, "This role is based in our SF office.") == (
        "tied to an office (This role is based in our SF office)"
    )


def test_evaluate_passes_the_description_to_the_location_rule():
    r = evaluate(
        title="Software Engineer", employment_type="full_time", locations=["Austin, TX, USA"], remote=True,
        description="Build services in Go.", targeting=Targeting(worth_moving=False),
    )
    assert r.excluded_reason == (
        "remote flag only, the posting never says remote (Austin, TX, USA) · Worth moving for is off in Settings"
    )


@pytest.mark.parametrize(
    "text, flagged",
    [
        ("Requirements:\n• 5+ years of professional experience with Python.", True),
        ("You have 7 years of experience building APIs.", True),
        ("At least five (5) years of relevant experience.", True),
        ("5-7 years of software experience", True),
        ("3-5 years of experience", False),  # range counts by its low end
        ("2+ years of experience with SQL", False),
        ("1+ years of experience", False),
        ("We have been in business for 20 years.", False),
        ("5 or more years of experience", True),
        ("Requires five (5) or more years of related experience.", True),
        ("Minimum 5 yrs experience", True),
        ("5+ years in software development", True),
        ("Approximately 1.5–2 years of relevant experience", False),
        ("2.5 years of experience", False),
        ("Over the past 5 years our company has grown and we value experience", False),
        ("Founded 10 years ago, we bring experience", False),
        ("Founded 10 years ago, we now serve 5 million users.", False),
        ("", False),
    ],
)
def test_years_flag(text, flagged):
    assert (years_flag(text) is not None) is flagged


def test_years_flag_quotes_the_sentence():
    text = "About us. We build tools.\n• 5+ years of professional software engineering experience\n• Python"
    assert years_flag(text) == "5+ years of professional software engineering experience"


def test_years_flag_picks_the_highest_ask():
    text = "2+ years of experience with SQL. 6+ years of experience with data pipelines."
    assert years_flag(text) == "6+ years of experience with data pipelines"


def test_evaluate_flags_but_does_not_exclude_five_plus_years():
    r = evaluate(
        title="Software Engineer",
        employment_type="full_time",
        locations=["Phoenix, AZ"],
        remote=False,
        description="5+ years of experience required.",
    )
    assert r.excluded_reason is None
    assert r.role_family == "software"
    assert r.flags == ("5+ years of experience required",)


@pytest.mark.parametrize(
    "title, etype, locations, reason_starts",
    [
        ("Account Executive", "full_time", ["Phoenix, AZ"], "not a tech role we track"),
        ("Embedded Software Engineer", "full_time", ["Phoenix, AZ"], "embedded or firmware role"),
        ("Mechanical Systems Engineer", "full_time", ["Phoenix, AZ"], "hardware or non-software role"),
        ("Senior Data Engineer", "full_time", ["Phoenix, AZ"], "level"),
        ("Data Engineer", "contract", ["Phoenix, AZ"], "not full-time"),
        ("Data Engineer", "full_time", ["Denver, CO"], "not in Phoenix Metro"),
    ],
)
def test_evaluate_reasons(title, etype, locations, reason_starts):
    r = evaluate(
        title=title, employment_type=etype, locations=locations, remote=False, description="",
        targeting=Targeting(worth_moving=False),
    )
    assert r.excluded_reason.startswith(reason_starts)


@pytest.mark.parametrize(
    "text, years",
    [
        ("Minimum 3 years required.", 3),
        ("Experience: 3-5 years", 3),
        ("Experience: +6 years", 6),
        ("*Experience:* 3–5 years (Mid-Level)", 3),
        ("You have 4+ years building production ML infrastructure", 4),
        ("10+ years designing production cloud architectures", 10),
        ("5 years or greater as a Sales Engineer", 5),
        ("Worked in Agile utilizing SCRUM (3 years+)", 3),
        ("4+ years minimum in sales engineering", 4),
        ("Bachelor's degree and 3+ years, or Master's and 1+ year.", 3),
        ("At least 2 years of experience; 5 years preferred.", 5),
        ("8+ years in Business Systems Analysis", 8),
        ("What we're looking for\n\n5+ years of experience in support", 5),
        ("in lieu of a degree Experience At least 5-7 years of experience in data analysis", 5),
        ("Equivalent experience may be considered in lieu of a degree.\n\n• Ten (10) years of modeling experience.", 10),
        ("- 6+ years SQL", 6),
        ("For more than 30 years, we've served complex programs", None),
        ("Over the next 3 years, Acme is rebuilding its platform", None),
        ("residing in the UK for the past 5 years", None),
        ("Bachelor's of Science degree from a 4-year accredited university", None),
        ("Relevant PhD can count for up to 2 years of experience", None),
        ("This is a long-term (one year or longer) remote contract position", None),
        ("In lieu of a bachelors degree, coursework and/or experience totaling seven (7) years", None),
        ("Must be 18 years old.", None),
        ("Salary $120,000 per year", None),
        ("Offer valid within 2 years.", None),
    ],
)
def test_years_asked_reads_more_phrasings(text, years):
    got = years_asked(text)
    assert (got[0] if got else None) == years


@pytest.mark.parametrize(
    "text, preferred",
    [
        ("5+ years of experience preferred but not required", True),
        ("5+ years of experience is a plus", True),
        ("Preferred qualifications:\n- 6+ years of Go", True),
        ("Preferred:\n- 5+ years SQL\nRequired:\n- 3+ years of Java", True),
        ("Requirements:\n- 5+ years of experience with Python", False),
        ("5+ years of experience required.", False),
    ],
)
def test_years_preferred(text, preferred):
    assert years_asks(text)[0].preferred is preferred


@pytest.mark.parametrize(
    "text, years",
    [
        # review round 2: not asks
        ("Named a Top Workplace 5 years running.", None),
        ("With 5 years at the company you get a sabbatical", None),
        ("Benefits vest over 4 years", None),
        ("Our team has over 10 years of experience building products", None),
        ("Earn 3 weeks of PTO after 5 years of employment", None),
        ("5 years in a row on the Best Places list", None),
        ("Bachelor's degree (4 years) in Computer Science", None),
        ("Graduate with a 4 year degree in CS", None),
        ("Employees with 5 years of service get extra PTO.", None),
        ("Tuition reimbursement after 2 years of service.", None),
        ("401k match after 1 year of employment.", None),
        ("Vesting over 4 years with a 1 year cliff.", None),
        ("Equity vests over four years.", None),
        ("We often years later look back", None),
        # still asks
        ("Minimum 5 years of work history in IT", 5),
        ("5+ years working within cross-functional teams", 5),
        ("The next hire will have 5+ years of experience", 5),
        ("Minimum of 3+ years of experience coding with Rust", 3),
        ("BS in CS (or 4 years of experience in lieu of a degree) and 5+ years of Python", 5),
        ("20+ years of experience in enterprise architecture", 20),
    ],
)
def test_years_asked_review_cases(text, years):
    got = years_asked(text)
    assert (got[0] if got else None) == years


def test_in_lieu_years_are_dropped_but_the_real_ask_stays():
    asks = years_asks("BS in CS (or 4 years of experience in lieu of a degree) and 5+ years of Python")
    assert [a.years for a in asks] == [5]


@pytest.mark.parametrize(
    "text, preferred",
    [
        ("5+ years of SQL required, Tableau preferred", False),
        ("5+ years of experience in Python, with Go experience a plus", False),
        ("5+ years of experience with Python (Django preferred)", False),
        ("10+ years of experience is a big plus", True),
        ("Ideal candidate has 5+ years of experience", True),
        ("Required and Preferred Qualifications:\n- 5+ years of Java", False),
        ("Requirements:\n- Docker is a plus\n- 5+ years of Python", False),
        ("Required:\n- Familiarity with CI/CD is preferred\n- 6+ years of Go", False),
        ("Preferred qualifications:\n- Must enjoy teamwork\n- 6+ years of Go", True),
        ("REQUIRED SKILLS: Bachelor's and 5+ years of Aerospace experience. PREFERRED SKILLS: TCAS", False),
        ("REQUIRED SKILLS: Bachelor's. PREFERRED SKILLS: 7+ years of TCAS work", True),
    ],
)
def test_years_preferred_review_cases(text, preferred):
    asks = years_asks(text)
    assert asks and asks[-1].preferred is preferred


def test_required_and_preferred_in_one_sentence():
    asks = years_asks("Requires 5+ years of experience, 8+ years preferred.")
    assert [(a.years, a.preferred) for a in asks] == [(5, False), (8, True)]


def test_long_run_on_description_is_fast():
    import time

    text = ("We build great software and value teamwork. " * 300) + "5+ years of Python. " + ("Benefits. " * 500)
    t = time.monotonic()
    assert years_asked(text)[0] == 5
    assert time.monotonic() - t < 0.5


def test_run_on_sentence_keeps_words_around_the_match():
    text = "Requirements " + "word " * 60 + "10+ years of software engineering experience " + "more " * 60
    flag = years_flag(text)
    assert flag.startswith("… ") and "10+ years of software engineering experience" in flag


@pytest.mark.parametrize(
    "text, preferred",
    [
        ("Preferred Qualifications:\n- Go\nQualifications\n• 5–8 years of data engineering", False),
        ("Nice to have:\n- Rust\nWhat You Bring\n• 5+ years of sales engineering", False),
        ("Bachelor's Degree 6-8 years or relative experience Nice to Have: Familiarity with Splunk", False),
        ("Bonus Qualifications\n• 10+ years of total experience", True),
        ("DESIRED CHARACTERISTICS\n\n• 5+ years of backend experience", True),
    ],
)
def test_nearest_heading_decides(text, preferred):
    assert years_asks(text)[0].preferred is preferred


@pytest.mark.parametrize(
    "text, years",
    [
        ("• 6+ years of experience programming in backend coding languages", 6),
        ("What You Need: Scope & Tenure: 10+ years of hands-on experience in SRE", 10),
        ("• At least 2 years of university education, or equivalent work experience", None),
    ],
)
def test_years_real_postings(text, years):
    got = years_asked(text)
    assert (got[0] if got else None) == years


# ---------------- the number after the words ----------------


@pytest.mark.parametrize(
    "text, years, preferred",
    [
        ("Years of Experience: 5+", 5, False),
        ("Experience Required: 3-5 years", 3, False),
        ("YOE: 4+", 4, False),
        ("Total YOE - 7", 7, False),
        ("Minimum Years of Experience: 2", 2, False),
        ("Years of experience required: 3", 3, False),
        ("Experience (years): 5+", 5, False),
        ("Years Experience: 3-5", 3, False),
        ("Years of experience: ten", 10, False),
        ("Minimum Years of Work Experience: 7 Preferred Years of Work Experience: No additional", 7, False),
        ("Preferred Years of Experience: 6", 6, True),
        ("Years of experience preferred: 5+", 5, True),
        ("Preferred qualifications:\n- Years of experience: 6+", 6, True),
        ("Experience: 5+", 5, False),
        ("Experience: 3–5 YOE", 3, False),
        ("This role is for candidates with 0-2 YOE", 0, False),
    ],
)
def test_years_label_first(text, years, preferred):
    asks = years_asks(text)
    assert [(a.years, a.preferred) for a in asks] == [(years, preferred)]


@pytest.mark.parametrize(
    "text",
    [
        "Years of Experience: N/A",
        "Experience: 2 locations",
        "Experience: 3-5 days onsite",
        "Experience: 50%+ travel",
        "A relevant PhD can count for up to 2 YOE.",
        "Years of experience: 10 years ago we started",  # "years" after: read by the main pattern, rejected there
    ],
)
def test_years_label_first_not_asks(text):
    assert years_asks(text) == []


def test_label_and_number_first_are_not_counted_twice():
    assert [a.years for a in years_asks("Years of Experience: 5+ years of Python")] == [5]


def test_asks_come_in_text_order():
    text = "YOE: 2+. Then 5+ years of experience preferred."
    assert [(a.years, a.preferred) for a in years_asks(text)] == [(2, False), (5, True)]


@pytest.mark.parametrize(
    "text, years",
    [
        ("YOE: 3-5 years", 3),
        ("YOE: 5+ years", 5),
        ("YOE - 4 years", 4),
        ("Total YOE: 3-5 years", 3),
        ("Exp: 5+", 5),
        ("YOE 5+", 5),
        ("Experience = 5+", 5),
        ("Experience: 5+ Employment Type: Contract / Full-Time", 5),
        ("Experience: 3-5\nLocation: Remote", 3),
        ("Yrs of exp: 5", 5),
        ("User experience: 4+ designs shipped", None),
        ("Experience: 3+ customers", None),
        ("Experience: 2-3 teams", None),
        ("Guest Experience: 5+ locations", None),
        ("Patient Experience: 2+ hospitals", None),
        ("Customer Experience: 3-5", None),
        ("experience: 4+ stars rating", None),
    ],
)
def test_years_label_first_round_two(text, years):
    got = years_asked(text)
    assert (got[0] if got else None) == years


@pytest.mark.parametrize(
    "text",
    [
        "Years of experience - 2 locations",
        "Years of experience:\n3 offices nationwide",
        "Experience: 3-5 direct reports",
        "Experience: 2+ references required",
        "Experience: 1-2 pages writing sample",
        "Years of experience: 3-5 days onsite",
        "Our engineers average 8 YOE.",
        "Team of 12 engineers with 8 YOE on average",
        "In lieu of a degree, years of experience: 4",
    ],
)
def test_years_label_first_not_asks_round_two(text):
    assert years_asks(text) == []


@pytest.mark.parametrize(
    "text, preferred",
    [
        ("Preferred qualifications:\n- Total years of experience: 6+", True),
        ("Preferred qualifications:\n- Minimum years of experience: 6+", True),
        ("Requirements:\n- Total years of experience: 6+", False),
        ("Preferred qualifications:\n- Years of experience required: 6", False),
    ],
)
def test_label_total_and_minimum_follow_the_heading(text, preferred):
    assert [(a.years, a.preferred) for a in years_asks(text)] == [(6, preferred)]


def test_label_inside_a_longer_posting():
    text = (
        "About the role\nYou will build APIs.\n\nRequirements:\n- Python and SQL\n- Years of Experience: 3+\n\n"
        "Nice to have:\n- Docker\n- Total YOE: 6+\n\nBenefits\n- 401k match after 1 year of employment"
    )
    assert [(a.years, a.preferred) for a in years_asks(text)] == [(3, False), (6, True)]
