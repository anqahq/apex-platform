"""Synthetic corpus: each document is a list of chunks; a chunk key is ``source#chunk_index``."""

CORPUS: dict[str, list[str]] = {
    "hr_leave_policy.md": [
        "Policy HR-114 Annual Leave: full-time employees accrue 25 days of paid leave per calendar year. Unused days, up to 5, may be carried over into March.",
        "Policy HR-115 Parental Leave: the primary caregiver receives 18 weeks of fully paid leave; the second caregiver receives 6 weeks.",
        "Sick leave: staff who are unwell must notify their manager before 9:30 on the first day of absence. A medical certificate is required after 3 consecutive days.",
    ],
    "expenses_policy.md": [
        "Policy FIN-207 Travel Expenses: flights must be booked in economy class for trips under 6 hours. Hotel stays are reimbursed up to 140 euros per night.",
        "Policy FIN-208 Meals: the daily meal allowance is 45 euros. Alcohol is never reimbursed.",
        "Expense reports must be submitted within 30 days of the purchase through the Ledgerly portal, or the claim expires.",
    ],
    "security_policy.md": [
        "Policy SEC-301 Passwords: passwords need at least 14 characters and must be rotated every 180 days. Reuse of the last 12 passwords is blocked.",
        "Policy SEC-310 Laptop loss: if a company laptop is lost or stolen, report it to the security desk within 2 hours so the disk can be wiped remotely.",
        "Multi-factor authentication is mandatory for the VPN and the admin console. Hardware keys are issued by the IT helpdesk.",
    ],
    "product_zx900.md": [
        "The Zenith ZX-900 is a 27-inch monitor with a 4K IPS panel and a 144 Hz refresh rate. Its model number is ZX-900-B.",
        "ZX-900 warranty: three years on the panel, one year on the stand and cables. Dead pixel replacement requires at least 5 faulty pixels.",
        "Troubleshooting the ZX-900: if the screen flickers, switch to a DisplayPort cable of version 1.4 and reset the on-screen menu to factory settings.",
    ],
    "product_kv20.md": [
        "The Kestrel KV-20 is a foldable camera drone weighing 249 grams, so it needs no pilot licence in most countries. Flight time is 34 minutes.",
        "KV-20 battery care: store the battery at 60 percent charge and never charge it below 5 degrees Celsius. The battery part number is BAT-KV20-2S.",
        "The KV-20 returns home automatically when the battery drops to 20 percent or when the radio link is lost for more than 8 seconds.",
    ],
    "onboarding.md": [
        "New hires receive their laptop and badge on the first Monday. Maria Okafor from People Operations leads the welcome session at 10:00.",
        "During the first week each newcomer is paired with a buddy, an experienced colleague who answers questions about tools and team habits.",
        "After 30 days the new hire meets their manager for a check-in about goals, and a 90-day review follows.",
    ],
    "incident_response.md": [
        "Severity levels: SEV1 means the service is fully down for customers, SEV2 means a major feature is degraded, SEV3 means a minor defect with a workaround.",
        "For a SEV1 the on-call engineer opens an incident channel and pages the incident commander. Daniel Reyes is the incident commander for the Atlas platform.",
        "A postmortem document must be published within 5 working days after every SEV1 or SEV2 incident. Postmortems are blameless.",
    ],
    "billing_faq.md": [
        "Invoices are issued on the 1st of each month and are payable within 14 days. Late payments incur a 2 percent fee.",
        "Customers can cancel the subscription at any time; access continues until the end of the paid period and no refund is given for partial months.",
        "Plan Pro costs 49 euros per user per month. Plan Team costs 29 euros per user per month with a minimum of 5 seats.",
    ],
    "data_retention.md": [
        "Policy LEG-405 Data retention: customer logs are kept for 90 days and then deleted automatically. Backups are kept for 35 days.",
        "Deletion requests from customers under GDPR are processed within 30 days. The privacy officer, Priya Raman, confirms completion by email.",
        "Audit trails of administrator actions are retained for 7 years to meet regulatory obligations.",
    ],
    "api_guide.md": [
        "The REST API uses bearer tokens. Create a token in the settings page and send it in the Authorization header.",
        "Rate limits: 600 requests per minute per token. When exceeded, the API answers with status 429 and a Retry-After header.",
        "Webhooks are signed with HMAC SHA-256. Verify the X-Atlas-Signature header before trusting a payload. Failed deliveries are retried 5 times with exponential backoff.",
    ],
    "office_faq.md": [
        "The Lisbon office is open from 8:00 to 19:00. Visitors must register at the front desk and wear a guest badge.",
        "Bicycle parking is in the basement garage, level -1. Showers are next to the garage entrance.",
        "The kitchen on the third floor has free coffee and tea. Please label food in the fridge; unlabelled items are thrown away every Friday.",
    ],
    "release_notes.md": [
        "Version 4.2.0 introduced dark mode and single sign-on through SAML. The export to CSV was also sped up.",
        "Version 4.2.1 fixes a crash when uploading files larger than 2 GB, tracked as ticket BUG-7781.",
        "Version 5.0.0 removes the legacy v1 API. Clients must migrate to v2 before upgrading.",
    ],
}
