ROLE_CATALOG = [
    {
        "name": "Owner / Director",
        "department": "Executive",
        "job_title": "Owner / Director",
        "order": 1,
    },
    {
        "name": "General Manager",
        "department": "Management",
        "job_title": "General Manager",
        "order": 2,
    },
    {
        "name": "Finance Manager",
        "department": "Finance",
        "job_title": "Finance Manager",
        "order": 3,
    },
    {
        "name": "Operations Manager",
        "department": "Operations",
        "job_title": "Operations Manager",
        "order": 4,
    },
    {
        "name": "Inventory Manager",
        "department": "Inventory",
        "job_title": "Inventory Manager",
        "order": 5,
    },
    {
        "name": "Sales Manager",
        "department": "Sales",
        "job_title": "Sales Manager",
        "order": 6,
    },
    {
        "name": "Customer Service Manager",
        "department": "Customer Service",
        "job_title": "Customer Service Manager",
        "order": 7,
    },
    {
        "name": "Procurement Officer",
        "department": "Procurement",
        "job_title": "Procurement Officer",
        "order": 8,
    },
    {
        "name": "Accountant",
        "department": "Finance",
        "job_title": "Accountant",
        "order": 9,
    },
    {
        "name": "Warehouse Manager",
        "department": "Warehouse",
        "job_title": "Warehouse Manager",
        "order": 10,
    },
    {
        "name": "Branch Manager",
        "department": "Branch Operations",
        "job_title": "Branch Manager",
        "order": 11,
    },
    {
        "name": "Sales Officer",
        "department": "Sales",
        "job_title": "Sales Officer",
        "order": 12,
    },
    {
        "name": "Customer Service Officer",
        "department": "Customer Service",
        "job_title": "Customer Service Officer",
        "order": 13,
    },
    {
        "name": "Stock Officer",
        "department": "Inventory",
        "job_title": "Stock Officer",
        "order": 14,
    },
    {
        "name": "Technology Room",
        "department": "Technology",
        "job_title": "Technology Room",
        "order": 16,
    },
    {
        "name": "Driver / Rider",
        "department": "Logistics",
        "job_title": "Driver / Rider",
        "order": 15,
    },
]

ROLE_CONFIG = {
    role["name"]: role
    for role in ROLE_CATALOG
}

ROLE_NAMES = list(ROLE_CONFIG.keys())