import pytest

from job_tracker import filters
from job_tracker.filters import evaluate, location_problem, role_family, too_senior, years_flag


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
        (["Remote - New York, USA"], False, True),
        (["Remote - AZ", "Remote - CA"], False, True),
        (["Chandler"], False, True),  # bare metro names unique to Arizona
        (["Scottsdale, Onsite"], False, True),
        (["Glendale"], False, False),  # also in CA: needs the state
        (["Chandler, TX"], False, False),
        (["New York, NY"], True, True),  # the source's remote flag, US-based
        (["Toronto, ON, Canada"], True, False),
        ([], True, True),
        ([], False, False),
    ],
)
def test_location(locations, remote, ok):
    assert (location_problem(locations, remote) is None) is ok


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
        ("Data Engineer", "full_time", ["Denver, CO"], "not in Phoenix metro"),
    ],
)
def test_evaluate_reasons(title, etype, locations, reason_starts):
    r = evaluate(title=title, employment_type=etype, locations=locations, remote=False, description="")
    assert r.excluded_reason.startswith(reason_starts)
