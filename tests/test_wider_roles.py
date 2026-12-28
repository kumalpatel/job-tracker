"""Every kind of tech job (wider_roles.py, docs/TECH_ROLES_PLAN.md): real titles from the feed, both sides."""

import pytest

from job_tracker.filters import evaluate, role_family, too_senior

IN = {
    "security": [
        "Malware Analyst", "Security Control Assessor II", "Attack Sensing & Warning Analyst", "Information System Security Officer (ISSO)",
        "GRC Analyst", "Governance, Risk & Compliance Analyst", "Identity and Access Management Analyst", "IT Auditor",
        "Junior Cyber Investigator", "Digital Forensics Engineer", "MDR Tier 1 Analyst", "Data Privacy Analyst",
        "Network Security Administrator", "OT Security Engineer, Physical Security and Building Systems",
        "Microsoft Identity EntraID Consultant", "Embedded Software Security Engineer II",
    ],
    "hardware": [
        "Embedded Software Engineer, Manufacturing", "Firmware Engineer - Medical Devices", "Embedded Software Engineer", "Firmware Engineer, Robotics", "FPGA Engineer", "RF Engineer II", "PCB Designer (Starship)",
        "ASIC/SOC DFT Engineer (Silicon Engineering)", "Avionics Test Engineer", "Electronics Technician (Falcon Test)",
        "Hardware Reliability Engineer (Starlink)", "Data Center Hardware Technician", "Digital Design Engineer II",
        "Electrical Engineer, PCB (Starlink/Starmind)", "Engineer I, PCB - New Grad (R6065)", "Server Test Engineer",
    ],
    "networks": [
        "Network Installation Specialist - Journeyman", "Data Center Operations Technician", "Data Center Technician",
        "Engineering Operations Technician, InfraOps AG", "Telecommunications Technician (Night Shift)", "VOIP Technician",
        "Fiber Operations Technician", "Network Observability Engineer", "IT Network Infrastructure Technician", "Network Administrator",
        "Information & Communications Technology (ICT) Designer", "OSP Field Engineer", "DC Tech L2",
    ],
    "analysis_projects": [
        "Business Analyst - Insurance", "SAP Consultant", "SAP Payroll Tester", "Business Analyst", "ServiceNow Business Analyst", "Technical Business Requirements Analyst", "HRIS Analyst", "Scrum Master",
        "Digital Product Owner", "IT Project Coordinator", "PMO Analyst", "SAP EWM Techno-Functional Consultant",
        "Application Analyst", "Interface Analyst", "Technology Controls Analyst",
    ],
    "ux_writing": [
        "Product Designer, Marketing Systems", "Technical Writer - Medical Devices", "Product Designer, New Grad", "UX Designer II", "UI/UX Designer", "Technical Writer (CBP)", "Content Designer", "Web Designer, Editorial",
        "Documentation Engineer", "Scientific & Technical Editor", "ServiceNow Designer", "Technical Writer, Defense Hardware & Systems",
    ],
    "data": [
        "Data Entry Specialist", "Data Annotator / Geospatial Annotation Specialist", "Data Governance Analyst", "Oracle Database Admin",
        "GIS Developer", "Data II Analyst", "Clinical Database Programmer", "Clinical Statistical Programmer", "SAP Data Migration Consultant",
    ],
    "ai_ml": ["Agent Engineer - US Remote", "AI Quality and Evals Analyst", "Perception Engineer - Dot", "Forward-Deployed AI Accelerator (FDA)"],
    "devops_cloud": ["OpenShift Engineer", "Cloud Support Specialist", "CloudOps Engineer", "Virtual Machine Engineer", "Microsoft Azure Infrastructure"],
    "qa": ["ServiceNow Tester", "User Acceptance Testing Analyst", "QA Coordinator", "Middleware Integration & Test Engineer"],
    "web": ["Magento Developer", "UI/UX Developer", "Web Coordinator/Analyst"],
    "mobile": ["Mobile SDK Engineer", "Android/IOS Reverse Engineer"],
    "software": [
        "New Graduate Engineer, Software (Starship)", "Engineer I, Software - New Grad - 6531", "Founding Engineer", "Pega Developer",
        "EDI Developer", "AS400 RPG Developer", "COBOL Programmer", "Blockchain Engineer", "Automation Engineer", "Power Apps SME", "Computer Scientist", "BMC Remedy/Helix Developer", "Appian BPM Operations Developer",
    ],
    "it_systems": [
        "IT Generalist", "ServiceNow Administrator", "SAP Basis Administrator", "Service Desk Administrator", "Computer Operator", "AV Technician - MN",
        "Mobile Device Management Specialist", "Enterprise RunMyJobs Administrator", "IT Modernization Consultant", "Support Tech II",
        "Citrix System Administration (Remote)", "Systems Configuration Specialist", "IT Operations Technician (OT)",
    ],
    "solutions_support": [
        "Pre-Sales Consultant", "Sales Engineer", "Pre-Sales Systems Engineer, Commercial - Columbus", "Presales Solution Consultant", "Solutions Consultant, Banking",
        "Technical Consultant - Utilities", "Developer Advocate", "Deployment Strategist, New Grad", "GTM Engineer", "Customer Engineer",
        "Technical Support Agent", "Associate Application Engineer (2027 Graduates)", "GIS Solution Engineer - Defense",
        "Level 2 & 3 Support Analyst", "Associate Consultant - Entry-Level Technology Consulting", "Deployment Strategist - Palantir Foundry",
    ],
}  # fmt: skip

OUT = [
    # Technician
    "Auto Body Repair Technician (2nd Shift)", "Brake and Tire Technician", "HVAC Technician", "Pharmacy Technician",
    "Behavioral Health Technician (BHT)", "Maintenance Technician", "Propulsion Technician", "Data Center Facilities Technician",
    "Engineering Operations Technician (Electrical/Mechanical)", "PCB Technician (Starlink)", "Avionics Wire Harness Technician (Starship)",
    # Engineer
    "Civil Engineer", "Mechanical Engineer", "Manufacturing Engineer", "Propulsion Engineer", "Electrical Engineer", "Electrical Engineer II",
    "New Graduate Engineer, Electrical (Starship)", "New Graduate Engineer, Infrastructure", "Build Reliability Engineer (Starship)",
    "Datacenter Reliability Engineer", "Data Center Mechanical Cooling Engineer", "Data Center Controls Engineer, Deployment",
    "Automation Engineer, Blades and Vanes Foundry", "Defense Systems Integration Engineer", "BESS Solutions Engineer", "Platform Engineer, Radar",
    "Flight Test Engineer", "Process Integration and Yield Engineer",
    # Too vague to place (listed for Kumal, Dec 2026)
    "Test Engineer", "Field Engineer", "Project Engineer", "Operations Engineer", "Technical Operations Engineer", "Application Engineer",
    "Engineer II", "Technical Specialist", "Support Specialist", "Analyst",
    # Analyst
    "Financial Analyst", "Tax Analyst", "Payroll Analyst", "Sales Operations Analyst", "Intelligence Analyst", "Compliance Analyst",
    "Eligibility and Enrollment Analyst (Business Analyst, PHIEA)", "Fraud Monitoring Analyst",
    # Network and security
    "Join Our Talent Network!", "Provider Network Data Integrity Analyst", "Security Officer 3", "Security Guard", "Winter Security Associate",
    "Industrial Security Analyst", "Physical Security Specialist", "Security Administrator", "Security Technology Deployment Specialist",
    # Selling, office, creative and part-time
    "Account Executive, Cloud and Data Services", "Technical Account Manager", "Sales Development Representative", "Customer Support Representative",
    "Graphic Designer", "Interior Designer", "Compliance Specialist", "Medical Coder", "CNC Programmer", "Machine Operator",
    "Generative AI Associate - Flexible Hours", "Distinguished Engineer Software", "Technical Recruiter, Data Center Operations",
    "Network Nurse Specialist", "Network Contracting Specialist", "Door Hardware Specialist", "Fiber Laser Operator", "Rail Network Operator",
    "Technical Services Engineer - Roofing", "Identity Theft Specialist", "Cloud Kitchen Specialist", "Mobile Home Developer", "Product Designer - Furniture",
    "Business Developer II", "Growth Business Developer", "Course Developer II", "Training Developer II", "Product Design Engineer, Mechanisms",
    "Silicon Valley Client Specialist", "Circuit Court Specialist", "Wireless Retail Specialist", "Voice Over Specialist", "OT Technician",
    "Kitchen Support Tech", "Store Support Technician", "Cybersecurity Insurance Underwriter", "Cybersecurity Instructor",
    "Business Banking Analyst", "Business Credit Analyst", "Security Engineer, Building Systems",
    "Cleared IT, Cybersecurity, Engineering, Data, and Program Support Professionals",
    # Not testing software, and selling machines or lab tests (Kumal, Dec 28, 2026)
    "Robotics Data Collection Tester", "Data Collection Tester II", "AI Data Collection Tester (Remote)",
    "Machining Systems Sales Engineer, Turning & Automation", "CNC Sales Engineer", "Sales Engineer - Machine Tools",
    "Applications Engineer, CNC Machining", "Packaging Machinery Sales Engineer", "Sales Engineer, Milling Machines",
    "Diagnostics Solutions Consultant", "Solutions Consultant, Animal Health", "Veterinary Diagnostics Sales Consultant",
]  # fmt: skip


@pytest.mark.parametrize(("family", "title"), [(f, t) for f, titles in IN.items() for t in titles])
def test_a_tech_title_gets_its_role_type(family, title):
    assert role_family(title) == family


@pytest.mark.parametrize("title", OUT)
def test_other_titles_stay_out(title):
    assert role_family(title) is None


@pytest.mark.parametrize("title", ["Scrum Master III", "UX Designer IV", "Technical Writer 3", "Product Owner (Level 4)", "Customer Support Representative III (Tech Support 1)"])
def test_level_numbers_count_after_the_new_job_words(title):
    assert too_senior(title) is not None


@pytest.mark.parametrize("title", ["Technical Writer II", "Scrum Master", "Product Designer, 3D", "IT Project Coordinator (6 Month Contract)", "UX Designer (3 Openings)", "Level 2 & 3 Support Analyst"])
def test_lower_levels_stay(title):
    assert too_senior(title) is None


@pytest.mark.parametrize("title", ["Software Engineer, Customer Support Representative III", "IT Specialist / Technologist IV"])
def test_the_new_level_words_dont_hide_a_title_known_before(title):
    assert too_senior(title) is None


@pytest.mark.parametrize(
    ("title", "family"),
    [
        ("Full Stack Engineer, Embedded Payments", "software"),
        ("Data Analyst, Embedded Finance", "data"),
        ("Site Reliability Engineer, Embedded Finance", "devops_cloud"),
        ("Software Engineer, Embedded Systems", "hardware"),
    ],
)
def test_embedded_in_an_app_isnt_hardware(title, family):
    assert role_family(title) == family


@pytest.mark.parametrize(
    ("title", "family"),
    [
        ("Sales Engineer, Industrial Machinery Software", "solutions_support"), ("Sales Engineer - CNC Software", "solutions_support"),
        ("Machine Learning Sales Engineer", "ai_ml"), ("Solutions Engineer, Observability & Diagnostics", "solutions_support"),
        ("Solutions Consultant - Diagnostics Data Platform", "solutions_support"), ("Technical Solutions Consultant", "solutions_support"),
        ("Salesforce Solutions Consultant, Animal Health", "solutions_support"), ("Solutions Engineer - Diagnostics", "solutions_support"),
        ("Technical Support Engineer – Clinical Diagnostics (Remote)", "solutions_support"), ("Software Test Engineer", "qa"),
        ("Test Automation Engineer", "qa"), ("Game Tester", "qa"), ("Software Tester, Data Collection", "qa"), ("Machine Vision Engineer", "ai_ml"),
        ("Build Engineer, Large Scale Machining", "devops_cloud"), ("AV Technician", "it_systems"), ("Visual Designer", "ux_writing"),
    ],
)  # fmt: skip
def test_the_rules_for_testers_machines_and_diagnostics_stay_narrow(title, family):
    assert role_family(title) == family


def test_the_other_filters_still_apply_to_the_new_types():
    def reason(title, where="Phoenix, AZ", kind="full_time"):
        return evaluate(title=title, employment_type=kind, locations=[where], remote=False, description="").excluded_reason

    assert reason("Firmware Engineer") is None
    assert reason("Senior Firmware Engineer").startswith("level")
    assert reason("Solutions Architect", "Phoenix, AZ") is not None
    assert reason("Business Analyst", kind="contract").startswith("not full-time")
    assert reason("Technical Writer", "Paris, France") is not None
