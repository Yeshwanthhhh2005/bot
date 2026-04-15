"""
Pre-built integration registry.

INTEGRATIONS dict defines metadata (name, description, auth fields, actions)
visible to the frontend.  get_executor() returns the async callable that
actually performs the API call for a given integration + action pair.
"""
from __future__ import annotations

from typing import Callable, Optional

# ── Integration catalogue ─────────────────────────────────────────────────────

INTEGRATIONS: dict[str, dict] = {

    # ── Helpdesk / Ticketing ────────────────────────────────────────────────

    "zendesk": {
        "name": "Zendesk",
        "description": "Create support tickets and update customer records in Zendesk.",
        "icon": "zendesk",
        "auth_type": "api_key",
        "auth_fields": [
            {"key": "subdomain",  "label": "Zendesk Subdomain",  "placeholder": "yourcompany"},
            {"key": "email",      "label": "Agent Email",         "placeholder": "agent@company.com"},
            {"key": "api_token",  "label": "API Token",           "placeholder": "xxxxx", "secret": True},
        ],
        "actions": {
            "create_ticket": {
                "name": "Create Ticket",
                "description": (
                    "Create a Zendesk support ticket when the user reports an issue, bug, or requests help. "
                    "Collect a subject and description before calling this."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "subject":         {"type": "string", "description": "Ticket subject"},
                        "description":     {"type": "string", "description": "Detailed description of the issue"},
                        "priority":        {"type": "string", "enum": ["low", "normal", "high", "urgent"]},
                        "requester_email": {"type": "string", "description": "Email of the person reporting"},
                    },
                    "required": ["subject", "description"],
                },
            },
        },
    },

    "freshdesk": {
        "name": "Freshdesk",
        "description": "Create support tickets in Freshdesk from chat conversations.",
        "icon": "freshdesk",
        "auth_type": "api_key",
        "auth_fields": [
            {"key": "domain",  "label": "Freshdesk Domain", "placeholder": "yourcompany.freshdesk.com"},
            {"key": "api_key", "label": "API Key",          "secret": True},
        ],
        "actions": {
            "create_ticket": {
                "name": "Create Ticket",
                "description": (
                    "Create a Freshdesk support ticket when the user needs help and provides their email. "
                    "Collect subject, description, and email before calling this."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "subject":     {"type": "string"},
                        "description": {"type": "string"},
                        "email":       {"type": "string"},
                        "priority":    {
                            "type": "integer",
                            "enum": [1, 2, 3, 4],
                            "description": "1=Low, 2=Medium, 3=High, 4=Urgent",
                        },
                    },
                    "required": ["subject", "description", "email"],
                },
            },
        },
    },

    "jira": {
        "name": "Jira",
        "description": "Create issues in Jira for bug reports and feature requests.",
        "icon": "jira",
        "auth_type": "api_key",
        "auth_fields": [
            {"key": "domain",      "label": "Jira Domain",   "placeholder": "yourcompany.atlassian.net"},
            {"key": "email",       "label": "Email"},
            {"key": "api_token",   "label": "API Token",     "secret": True},
            {"key": "project_key", "label": "Project Key",   "placeholder": "PROJ"},
        ],
        "actions": {
            "create_issue": {
                "name": "Create Issue",
                "description": (
                    "Create a Jira issue when a user reports a bug, requests a feature, or raises a task. "
                    "Collect a summary before calling this."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "summary":     {"type": "string"},
                        "description": {"type": "string"},
                        "issue_type":  {"type": "string", "enum": ["Bug", "Task", "Story"]},
                        "priority":    {"type": "string", "enum": ["Lowest", "Low", "Medium", "High", "Highest"]},
                    },
                    "required": ["summary"],
                },
            },
        },
    },

    # ── CRM / Sales ──────────────────────────────────────────────────────────

    "hubspot": {
        "name": "HubSpot",
        "description": "Push leads and contacts to your HubSpot CRM.",
        "icon": "hubspot",
        "auth_type": "api_key",
        "auth_fields": [
            {"key": "api_key", "label": "Private App Token", "secret": True},
        ],
        "actions": {
            "create_contact": {
                "name": "Create Contact",
                "description": (
                    "Add a new contact to HubSpot CRM when someone provides their contact information "
                    "or requests a demo, callback, or newsletter signup."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "email":     {"type": "string"},
                        "firstname": {"type": "string"},
                        "lastname":  {"type": "string"},
                        "phone":     {"type": "string"},
                        "company":   {"type": "string"},
                    },
                    "required": ["email"],
                },
            },
        },
    },

    "pipedrive": {
        "name": "Pipedrive",
        "description": "Qualify leads, create deals, and manage contacts in Pipedrive CRM.",
        "icon": "pipedrive",
        "auth_type": "api_key",
        "auth_fields": [
            {"key": "api_token", "label": "API Token", "secret": True,
             "placeholder": "Get from Pipedrive → Settings → Personal preferences → API"},
        ],
        "actions": {
            "create_person": {
                "name": "Create Person / Lead",
                "description": "Add a new person (lead) to Pipedrive when someone shares their contact details.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name":    {"type": "string", "description": "Full name"},
                        "email":   {"type": "string"},
                        "phone":   {"type": "string"},
                        "org_name":{"type": "string", "description": "Company name"},
                    },
                    "required": ["name"],
                },
            },
            "create_deal": {
                "name": "Create Deal",
                "description": "Create a sales deal in Pipedrive when a prospect is interested in a product or service.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "title":        {"type": "string", "description": "Deal title"},
                        "person_name":  {"type": "string", "description": "Name of the person"},
                        "person_email": {"type": "string"},
                        "value":        {"type": "number", "description": "Deal value"},
                        "currency":     {"type": "string", "description": "Currency code, e.g. USD"},
                    },
                    "required": ["title"],
                },
            },
        },
    },

    "salesforce": {
        "name": "Salesforce",
        "description": "Create leads, cases, and contacts in Salesforce CRM.",
        "icon": "salesforce",
        "auth_type": "api_key",
        "auth_fields": [
            {"key": "instance_url",    "label": "Instance URL",       "placeholder": "https://yourorg.my.salesforce.com"},
            {"key": "access_token",    "label": "Access Token",       "secret": True,
             "placeholder": "OAuth2 Bearer token from Salesforce → Setup → Connected Apps"},
        ],
        "actions": {
            "create_lead": {
                "name": "Create Lead",
                "description": "Create a new lead in Salesforce when someone expresses interest and shares contact info.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "first_name": {"type": "string"},
                        "last_name":  {"type": "string"},
                        "email":      {"type": "string"},
                        "company":    {"type": "string"},
                        "phone":      {"type": "string"},
                        "description":{"type": "string", "description": "Lead source description"},
                    },
                    "required": ["last_name", "company"],
                },
            },
            "create_case": {
                "name": "Create Case",
                "description": "Create a support case in Salesforce for the user's issue.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "subject":     {"type": "string"},
                        "description": {"type": "string"},
                        "priority":    {"type": "string", "enum": ["Low", "Medium", "High"]},
                        "contact_email": {"type": "string"},
                    },
                    "required": ["subject"],
                },
            },
        },
    },

    "intercom": {
        "name": "Intercom",
        "description": "Create contacts, log conversations, and route escalations to Intercom.",
        "icon": "intercom",
        "auth_type": "api_key",
        "auth_fields": [
            {"key": "access_token", "label": "Access Token", "secret": True,
             "placeholder": "Get from Intercom → Settings → Developer Hub → Access Token"},
        ],
        "actions": {
            "create_contact": {
                "name": "Create / Update Contact",
                "description": "Create or update a contact in Intercom when user shares their email.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "email":      {"type": "string"},
                        "name":       {"type": "string"},
                        "phone":      {"type": "string"},
                        "custom_attributes": {
                            "type": "object",
                            "description": "Any extra key-value attributes to store",
                        },
                    },
                    "required": ["email"],
                },
            },
            "create_conversation": {
                "name": "Start Conversation",
                "description": "Open a new Intercom conversation / support ticket on behalf of the user.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "user_email": {"type": "string"},
                        "message":    {"type": "string", "description": "The message body"},
                    },
                    "required": ["user_email", "message"],
                },
            },
        },
    },

    # ── E-commerce ───────────────────────────────────────────────────────────

    "shopify": {
        "name": "Shopify",
        "description": "Look up orders, check inventory, and manage customers in your Shopify store.",
        "icon": "shopify",
        "auth_type": "api_key",
        "auth_fields": [
            {"key": "shop_domain",   "label": "Shop Domain",     "placeholder": "yourstore.myshopify.com"},
            {"key": "access_token",  "label": "Admin API Token",  "secret": True,
             "placeholder": "shpat_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"},
        ],
        "actions": {
            "get_order": {
                "name": "Look Up Order",
                "description": "Look up a Shopify order by order number or email to check status, tracking, and items.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "order_number": {"type": "string", "description": "Order number, e.g. 1001"},
                        "email":        {"type": "string", "description": "Customer email to search by"},
                    },
                    "required": [],
                },
            },
            "get_product": {
                "name": "Look Up Product",
                "description": "Search for a product by title to check availability, price, and variants.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "Product name or keyword"},
                    },
                    "required": ["title"],
                },
            },
            "create_customer": {
                "name": "Create Customer",
                "description": "Register a new customer in the Shopify store.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "email":      {"type": "string"},
                        "first_name": {"type": "string"},
                        "last_name":  {"type": "string"},
                        "phone":      {"type": "string"},
                    },
                    "required": ["email"],
                },
            },
        },
    },

    "woocommerce": {
        "name": "WooCommerce",
        "description": "Look up orders and customers in your WooCommerce WordPress store.",
        "icon": "woocommerce",
        "auth_type": "api_key",
        "auth_fields": [
            {"key": "store_url",        "label": "Store URL",         "placeholder": "https://yourstore.com"},
            {"key": "consumer_key",     "label": "Consumer Key",      "secret": False,
             "placeholder": "ck_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"},
            {"key": "consumer_secret",  "label": "Consumer Secret",   "secret": True,
             "placeholder": "cs_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"},
        ],
        "actions": {
            "get_order": {
                "name": "Look Up Order",
                "description": "Retrieve a WooCommerce order by ID to check status, items, and customer details.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "order_id": {"type": "string", "description": "WooCommerce order ID"},
                        "email":    {"type": "string", "description": "Customer email to find orders"},
                    },
                    "required": [],
                },
            },
            "list_products": {
                "name": "List / Search Products",
                "description": "Search for WooCommerce products by name to check availability and pricing.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "search": {"type": "string", "description": "Product name or keyword"},
                        "limit":  {"type": "integer", "description": "Max results (default 5)"},
                    },
                    "required": [],
                },
            },
        },
    },

    "stripe": {
        "name": "Stripe",
        "description": "Look up customers, invoices, and subscription status in Stripe.",
        "icon": "stripe",
        "auth_type": "api_key",
        "auth_fields": [
            {"key": "secret_key", "label": "Secret Key", "secret": True,
             "placeholder": "sk_live_xxxxxxxxxxxxxxxxxxxxxxxx or sk_test_..."},
        ],
        "actions": {
            "get_customer": {
                "name": "Look Up Customer",
                "description": "Find a Stripe customer by email to retrieve their billing info and subscription status.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "email": {"type": "string", "description": "Customer email"},
                    },
                    "required": ["email"],
                },
            },
            "list_invoices": {
                "name": "List Invoices",
                "description": "Retrieve recent invoices for a customer by their email.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "email": {"type": "string"},
                        "limit": {"type": "integer", "description": "Max invoices to return (default 5)"},
                    },
                    "required": ["email"],
                },
            },
            "get_subscription": {
                "name": "Get Subscription Status",
                "description": "Check the active subscription plan and status for a customer by email.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "email": {"type": "string"},
                    },
                    "required": ["email"],
                },
            },
        },
    },

    # ── Productivity / PM ────────────────────────────────────────────────────

    "notion": {
        "name": "Notion",
        "description": "Append feedback, support issues, and leads as rows in a Notion database.",
        "icon": "notion",
        "auth_type": "api_key",
        "auth_fields": [
            {"key": "token",       "label": "Integration Token",  "secret": True,
             "placeholder": "secret_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"},
            {"key": "database_id", "label": "Database ID",
             "placeholder": "32-char ID from the Notion database URL"},
        ],
        "actions": {
            "create_page": {
                "name": "Add Row to Database",
                "description": "Append a new row/page to the configured Notion database — useful for logging feedback, leads, or support issues.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "title":   {"type": "string", "description": "Title / Name of the entry"},
                        "content": {"type": "string", "description": "Body text to add"},
                        "tags":    {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Optional tags / categories",
                        },
                    },
                    "required": ["title"],
                },
            },
        },
    },

    "asana": {
        "name": "Asana",
        "description": "Create and assign tasks in Asana directly from support conversations.",
        "icon": "asana",
        "auth_type": "api_key",
        "auth_fields": [
            {"key": "access_token", "label": "Personal Access Token", "secret": True,
             "placeholder": "Get from Asana → Profile → My Settings → Apps → Developer Apps"},
            {"key": "project_gid",  "label": "Project GID",
             "placeholder": "Numeric ID from the Asana project URL"},
        ],
        "actions": {
            "create_task": {
                "name": "Create Task",
                "description": "Create an Asana task from a support issue or feature request.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name":         {"type": "string", "description": "Task name"},
                        "notes":        {"type": "string", "description": "Task description"},
                        "assignee":     {"type": "string", "description": "Assignee email (optional)"},
                        "due_on":       {"type": "string", "description": "Due date in YYYY-MM-DD format"},
                    },
                    "required": ["name"],
                },
            },
        },
    },

    "linear": {
        "name": "Linear",
        "description": "Create and track issues in Linear for bug reports and feature requests.",
        "icon": "linear",
        "auth_type": "api_key",
        "auth_fields": [
            {"key": "api_key",    "label": "API Key",    "secret": True,
             "placeholder": "lin_api_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"},
            {"key": "team_key",   "label": "Team Key",   "placeholder": "e.g. ENG — from Linear → Settings → API"},
        ],
        "actions": {
            "create_issue": {
                "name": "Create Issue",
                "description": "Create a Linear issue for a bug report, feature request, or support escalation.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "title":       {"type": "string"},
                        "description": {"type": "string"},
                        "priority":    {"type": "integer", "enum": [0, 1, 2, 3, 4],
                                        "description": "0=No priority, 1=Urgent, 2=High, 3=Medium, 4=Low"},
                        "label":       {"type": "string", "description": "Label name, e.g. Bug"},
                    },
                    "required": ["title"],
                },
            },
        },
    },

    "monday": {
        "name": "monday.com",
        "description": "Create and update items in monday.com boards from chat conversations.",
        "icon": "monday",
        "auth_type": "api_key",
        "auth_fields": [
            {"key": "api_token", "label": "API Token", "secret": True,
             "placeholder": "Get from monday.com → Profile → Developers → My Access Tokens"},
            {"key": "board_id",  "label": "Board ID",
             "placeholder": "Numeric ID from the board URL"},
        ],
        "actions": {
            "create_item": {
                "name": "Create Item",
                "description": "Add a new item to the monday.com board from a support conversation or lead.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "item_name":   {"type": "string", "description": "Item name"},
                        "column_values": {
                            "type": "object",
                            "description": "Key-value pairs for columns, e.g. {\"status\": \"Working on it\"}",
                        },
                    },
                    "required": ["item_name"],
                },
            },
        },
    },

    # ── Scheduling ───────────────────────────────────────────────────────────

    "calendly": {
        "name": "Calendly",
        "description": "Share booking links so users can schedule meetings or demos.",
        "icon": "calendly",
        "auth_type": "api_key",
        "auth_fields": [
            {"key": "personal_token", "label": "Personal Access Token", "secret": True},
            {"key": "booking_url",    "label": "Default Booking URL",   "placeholder": "https://calendly.com/yourname/30min"},
        ],
        "actions": {
            "share_booking_link": {
                "name": "Share Booking Link",
                "description": "Share a Calendly booking link when someone wants to schedule a meeting, demo, or consultation.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "meeting_type": {"type": "string", "description": "Type of meeting (demo, consultation, support)"},
                    },
                    "required": [],
                },
            },
        },
    },

    # ── Spreadsheets / Data ──────────────────────────────────────────────────

    "google_sheets": {
        "name": "Google Sheets",
        "description": "Append collected data as new rows in a Google Sheet.",
        "icon": "google_sheets",
        "auth_type": "api_key",
        "auth_fields": [
            {"key": "spreadsheet_id",       "label": "Spreadsheet ID"},
            {"key": "sheet_name",           "label": "Sheet Name",            "placeholder": "Sheet1"},
            {"key": "service_account_json", "label": "Service Account JSON",  "secret": True, "multiline": True},
        ],
        "actions": {
            "append_row": {
                "name": "Append Row",
                "description": "Add a new row to a Google Sheet when data is collected — e.g. feedback, survey responses, or form submissions.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "values": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Values to append as a new row, in column order",
                        },
                    },
                    "required": ["values"],
                },
            },
        },
    },

    # ── Marketing / Email ────────────────────────────────────────────────────

    "klaviyo": {
        "name": "Klaviyo",
        "description": "Add contacts to lists, track events, and trigger email flows from chat.",
        "icon": "klaviyo",
        "auth_type": "api_key",
        "auth_fields": [
            {"key": "private_key", "label": "Private API Key", "secret": True,
             "placeholder": "pk_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"},
        ],
        "actions": {
            "create_profile": {
                "name": "Create / Update Profile",
                "description": "Create or update a Klaviyo profile when someone provides their email during chat.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "email":       {"type": "string"},
                        "first_name":  {"type": "string"},
                        "last_name":   {"type": "string"},
                        "phone_number":{"type": "string"},
                        "properties":  {"type": "object", "description": "Extra custom properties"},
                    },
                    "required": ["email"],
                },
            },
            "subscribe_to_list": {
                "name": "Subscribe to List",
                "description": "Subscribe a user to a Klaviyo email list (e.g. newsletter, onboarding sequence).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "email":   {"type": "string"},
                        "list_id": {"type": "string", "description": "Klaviyo List ID"},
                    },
                    "required": ["email", "list_id"],
                },
            },
            "track_event": {
                "name": "Track Event",
                "description": "Track a custom event in Klaviyo, e.g. 'Requested Demo', 'Submitted Feedback'.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "email":      {"type": "string"},
                        "event_name": {"type": "string", "description": "Name of the event"},
                        "properties": {"type": "object", "description": "Event properties"},
                    },
                    "required": ["email", "event_name"],
                },
            },
        },
    },

    "mailchimp": {
        "name": "Mailchimp",
        "description": "Add subscribers and manage contacts in Mailchimp audiences.",
        "icon": "mailchimp",
        "auth_type": "api_key",
        "auth_fields": [
            {"key": "api_key",   "label": "API Key", "secret": True,
             "placeholder": "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx-us1"},
            {"key": "list_id",   "label": "Audience / List ID",
             "placeholder": "From Mailchimp → Audience → Settings → Audience name and defaults"},
        ],
        "actions": {
            "add_subscriber": {
                "name": "Add / Update Subscriber",
                "description": "Add or update a subscriber in your Mailchimp audience when they provide their email.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "email":       {"type": "string"},
                        "first_name":  {"type": "string"},
                        "last_name":   {"type": "string"},
                        "tags":        {"type": "array", "items": {"type": "string"}, "description": "Tags to apply"},
                    },
                    "required": ["email"],
                },
            },
        },
    },

    # ── Surveys ──────────────────────────────────────────────────────────────

    "typeform": {
        "name": "Typeform",
        "description": "Share survey links and retrieve form responses from Typeform.",
        "icon": "typeform",
        "auth_type": "api_key",
        "auth_fields": [
            {"key": "access_token", "label": "Personal Access Token", "secret": True,
             "placeholder": "Get from Typeform → Admin → Personal tokens"},
        ],
        "actions": {
            "share_form": {
                "name": "Share Form Link",
                "description": "Share a Typeform survey link when the user wants to give feedback or complete a survey.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "form_id": {"type": "string", "description": "Typeform form ID"},
                        "context": {"type": "string", "description": "Why sharing this form, e.g. 'feedback', 'NPS survey'"},
                    },
                    "required": ["form_id"],
                },
            },
            "get_latest_response": {
                "name": "Get Latest Response",
                "description": "Retrieve the most recent response to a Typeform to show the user their submission.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "form_id": {"type": "string"},
                        "email":   {"type": "string", "description": "Filter by respondent email"},
                    },
                    "required": ["form_id"],
                },
            },
        },
    },

    # ── SMS ──────────────────────────────────────────────────────────────────

    "twilio_sms": {
        "name": "Twilio SMS",
        "description": "Send SMS notifications and alerts to users during chat conversations.",
        "icon": "twilio",
        "auth_type": "api_key",
        "auth_fields": [
            {"key": "account_sid",  "label": "Account SID",    "placeholder": "ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"},
            {"key": "auth_token",   "label": "Auth Token",     "secret": True},
            {"key": "from_number",  "label": "From Phone Number", "placeholder": "+14155238886"},
        ],
        "actions": {
            "send_sms": {
                "name": "Send SMS",
                "description": "Send an SMS message to a phone number, e.g. order confirmation, OTP, or support update.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "to":      {"type": "string", "description": "Recipient phone number in E.164 format"},
                        "message": {"type": "string", "description": "SMS message content"},
                    },
                    "required": ["to", "message"],
                },
            },
        },
    },
}


# ── Executor registry ─────────────────────────────────────────────────────────

def get_executor(integration_id: str, action: str) -> Optional[Callable]:
    """Return the async executor function for integration_id + action, or None."""
    # Lazy-import helpers for the dedicated executor modules
    def _mod(path: str, fn: str) -> Callable:
        """Return a coroutine function that delegates to module.fn at call time."""
        async def _delegate(config: dict, params: dict) -> dict:
            import importlib as _il
            m = _il.import_module(path)
            return await getattr(m, fn)(config, params)
        _delegate.__name__ = fn
        return _delegate

    _map: dict[tuple[str, str], Callable] = {
        # ── Zendesk (dedicated module) ────────────────────────────────────────
        ("zendesk",       "create_ticket"):        _zendesk_create_ticket,
        ("zendesk",       "update_ticket"):        _mod("server.integrations.zendesk",       "update_ticket"),
        ("zendesk",       "search_tickets"):       _mod("server.integrations.zendesk",       "search_tickets"),
        # ── Freshdesk (dedicated module) ─────────────────────────────────────
        ("freshdesk",     "create_ticket"):        _freshdesk_create_ticket,
        ("freshdesk",     "list_tickets"):         _mod("server.integrations.freshdesk",     "list_tickets"),
        ("freshdesk",     "add_note"):             _mod("server.integrations.freshdesk",     "add_note"),
        # ── Jira (dedicated module) ───────────────────────────────────────────
        ("jira",          "create_issue"):         _jira_create_issue,
        ("jira",          "search_issues"):        _mod("server.integrations.jira",          "search_issues"),
        ("jira",          "add_comment"):          _mod("server.integrations.jira",          "add_comment"),
        # ── HubSpot (dedicated module) ────────────────────────────────────────
        ("hubspot",       "create_contact"):       _hubspot_create_contact,
        ("hubspot",       "create_deal"):          _mod("server.integrations.hubspot",       "create_deal"),
        ("hubspot",       "search_contacts"):      _mod("server.integrations.hubspot",       "search_contacts"),
        # ── Calendly (dedicated module) ───────────────────────────────────────
        ("calendly",      "share_booking_link"):   _calendly_share_link,
        ("calendly",      "list_upcoming_events"): _mod("server.integrations.calendly",      "list_upcoming_events"),
        # ── Google Sheets (dedicated module) ──────────────────────────────────
        ("google_sheets", "append_row"):           _gsheets_append_row,
        ("google_sheets", "read_range"):           _mod("server.integrations.google_sheets", "read_range"),
        # CRM
        ("pipedrive",     "create_person"):        _pipedrive_create_person,
        ("pipedrive",     "create_deal"):          _pipedrive_create_deal,
        ("salesforce",    "create_lead"):          _salesforce_create_lead,
        ("salesforce",    "create_case"):          _salesforce_create_case,
        ("intercom",      "create_contact"):       _intercom_create_contact,
        ("intercom",      "create_conversation"):  _intercom_create_conversation,
        # E-commerce
        ("shopify",       "get_order"):            _shopify_get_order,
        ("shopify",       "get_product"):          _shopify_get_product,
        ("shopify",       "create_customer"):      _shopify_create_customer,
        ("woocommerce",   "get_order"):            _woocommerce_get_order,
        ("woocommerce",   "list_products"):        _woocommerce_list_products,
        ("stripe",        "get_customer"):         _stripe_get_customer,
        ("stripe",        "list_invoices"):        _stripe_list_invoices,
        ("stripe",        "get_subscription"):     _stripe_get_subscription,
        # Productivity
        ("notion",        "create_page"):          _notion_create_page,
        ("asana",         "create_task"):          _asana_create_task,
        ("linear",        "create_issue"):         _linear_create_issue,
        ("monday",        "create_item"):          _monday_create_item,
        # Marketing
        ("klaviyo",       "create_profile"):       _klaviyo_create_profile,
        ("klaviyo",       "subscribe_to_list"):    _klaviyo_subscribe_to_list,
        ("klaviyo",       "track_event"):          _klaviyo_track_event,
        ("mailchimp",     "add_subscriber"):       _mailchimp_add_subscriber,
        # Surveys
        ("typeform",      "share_form"):           _typeform_share_form,
        ("typeform",      "get_latest_response"):  _typeform_get_latest_response,
        # SMS
        ("twilio_sms",    "send_sms"):             _twilio_send_sms,
    }
    return _map.get((integration_id, action))


async def test_credentials(integration_id: str, credentials: dict) -> dict:
    """Validate credentials with a lightweight API call."""
    testers = {
        "zendesk":       _test_zendesk,
        "freshdesk":     _test_freshdesk,
        "jira":          _test_jira,
        "hubspot":       _test_hubspot,
        "calendly":      _test_calendly,
        "google_sheets": _test_gsheets,
        "pipedrive":     _test_pipedrive,
        "salesforce":    _test_salesforce,
        "intercom":      _test_intercom,
        "shopify":       _test_shopify,
        "woocommerce":   _test_woocommerce,
        "stripe":        _test_stripe,
        "notion":        _test_notion,
        "asana":         _test_asana,
        "linear":        _test_linear,
        "monday":        _test_monday,
        "klaviyo":       _test_klaviyo,
        "mailchimp":     _test_mailchimp,
        "typeform":      _test_typeform,
        "twilio_sms":    _test_twilio_sms,
    }
    tester = testers.get(integration_id)
    if tester is None:
        return {"ok": False, "error": f"Unknown integration: {integration_id}"}
    try:
        return await tester(credentials)
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ══════════════════════════════════════════════════════════════════════════════
# Existing executors
# ══════════════════════════════════════════════════════════════════════════════

async def _zendesk_create_ticket(config: dict, params: dict) -> dict:
    import httpx
    url = f"https://{config['subdomain']}.zendesk.com/api/v2/tickets.json"
    auth = (f"{config['email']}/token", config["api_token"])
    requester = params.get("requester_email")
    payload = {
        "ticket": {
            "subject": params["subject"],
            "comment": {"body": params["description"]},
            "priority": params.get("priority", "normal"),
            **({"requester": {"email": requester}} if requester else {}),
        }
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(url, json=payload, auth=auth)
    if resp.status_code not in (200, 201):
        return {"success": False, "message": f"Zendesk error ({resp.status_code}): {resp.text[:200]}"}
    ticket_id = resp.json()["ticket"]["id"]
    return {"success": True, "ticket_id": ticket_id, "message": f"Zendesk ticket #{ticket_id} created."}


async def _test_zendesk(c: dict) -> dict:
    import httpx
    url = f"https://{c['subdomain']}.zendesk.com/api/v2/users/me.json"
    async with httpx.AsyncClient(timeout=8.0) as client:
        r = await client.get(url, auth=(f"{c['email']}/token", c["api_token"]))
    return {"ok": True} if r.status_code == 200 else {"ok": False, "error": f"Zendesk returned {r.status_code}"}


async def _freshdesk_create_ticket(config: dict, params: dict) -> dict:
    import httpx
    domain = config["domain"].rstrip("/")
    auth = (config["api_key"], "X")
    payload = {
        "subject": params["subject"], "description": params["description"],
        "email": params["email"], "priority": params.get("priority", 2), "status": 2,
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(f"https://{domain}/api/v2/tickets", json=payload, auth=auth)
    if resp.status_code not in (200, 201):
        return {"success": False, "message": f"Freshdesk error ({resp.status_code}): {resp.text[:200]}"}
    ticket_id = resp.json().get("id")
    return {"success": True, "ticket_id": ticket_id, "message": f"Freshdesk ticket #{ticket_id} created."}


async def _test_freshdesk(c: dict) -> dict:
    import httpx
    domain = c["domain"].rstrip("/")
    async with httpx.AsyncClient(timeout=8.0) as client:
        r = await client.get(f"https://{domain}/api/v2/agents/me", auth=(c["api_key"], "X"))
    return {"ok": True} if r.status_code == 200 else {"ok": False, "error": f"Freshdesk returned {r.status_code}"}


async def _jira_create_issue(config: dict, params: dict) -> dict:
    import httpx, base64
    domain = config["domain"].rstrip("/")
    token = base64.b64encode(f"{config['email']}:{config['api_token']}".encode()).decode()
    headers = {"Authorization": f"Basic {token}", "Content-Type": "application/json"}
    payload = {
        "fields": {
            "project":   {"key": config["project_key"]},
            "summary":   params["summary"],
            "issuetype": {"name": params.get("issue_type", "Task")},
            **({"description": {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [{"type": "text", "text": params["description"]}]}]}} if params.get("description") else {}),
            **({"priority": {"name": params["priority"]}} if params.get("priority") else {}),
        }
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(f"https://{domain}/rest/api/3/issue", json=payload, headers=headers)
    if resp.status_code not in (200, 201):
        return {"success": False, "message": f"Jira error ({resp.status_code}): {resp.text[:200]}"}
    key = resp.json().get("key")
    return {"success": True, "issue_key": key, "message": f"Jira issue {key} created."}


async def _test_jira(c: dict) -> dict:
    import httpx, base64
    domain = c["domain"].rstrip("/")
    token = base64.b64encode(f"{c['email']}:{c['api_token']}".encode()).decode()
    async with httpx.AsyncClient(timeout=8.0) as client:
        r = await client.get(f"https://{domain}/rest/api/3/myself", headers={"Authorization": f"Basic {token}"})
    return {"ok": True} if r.status_code == 200 else {"ok": False, "error": f"Jira returned {r.status_code}"}


async def _hubspot_create_contact(config: dict, params: dict) -> dict:
    import httpx
    headers = {"Authorization": f"Bearer {config['api_key']}", "Content-Type": "application/json"}
    props = {k: v for k, v in params.items() if v}
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post("https://api.hubapi.com/crm/v3/objects/contacts", json={"properties": props}, headers=headers)
    if resp.status_code not in (200, 201):
        return {"success": False, "message": f"HubSpot error ({resp.status_code}): {resp.text[:200]}"}
    return {"success": True, "contact_id": resp.json().get("id"), "message": "HubSpot contact created."}


async def _test_hubspot(c: dict) -> dict:
    import httpx
    async with httpx.AsyncClient(timeout=8.0) as client:
        r = await client.get("https://api.hubapi.com/crm/v3/objects/contacts?limit=1", headers={"Authorization": f"Bearer {c['api_key']}"})
    return {"ok": True} if r.status_code == 200 else {"ok": False, "error": f"HubSpot returned {r.status_code}"}


async def _calendly_share_link(config: dict, params: dict) -> dict:
    booking_url = config.get("booking_url", "")
    meeting_type = params.get("meeting_type", "")
    msg = f"You can schedule a {meeting_type} here: {booking_url}" if meeting_type else f"Book a time here: {booking_url}"
    return {"success": True, "booking_url": booking_url, "message": msg}


async def _test_calendly(c: dict) -> dict:
    import httpx
    async with httpx.AsyncClient(timeout=8.0) as client:
        r = await client.get("https://api.calendly.com/users/me", headers={"Authorization": f"Bearer {c['personal_token']}"})
    return {"ok": True} if r.status_code == 200 else {"ok": False, "error": f"Calendly returned {r.status_code}"}


async def _gsheets_append_row(config: dict, params: dict) -> dict:
    import json as _json
    sa_json = config["service_account_json"]
    if isinstance(sa_json, str):
        sa_json = _json.loads(sa_json)
    try:
        import google.oauth2.service_account as _sa
        import googleapiclient.discovery as _disc
    except ImportError:
        return {"success": False, "error": "google-api-python-client not installed."}
    creds = _sa.Credentials.from_service_account_info(sa_json, scopes=["https://www.googleapis.com/auth/spreadsheets"])
    service = _disc.build("sheets", "v4", credentials=creds, cache_discovery=False)
    result = service.spreadsheets().values().append(
        spreadsheetId=config["spreadsheet_id"],
        range=f"{config.get('sheet_name', 'Sheet1')}!A1",
        valueInputOption="USER_ENTERED",
        body={"values": [params.get("values", [])]},
    ).execute()
    return {"success": True, "message": "Row appended.", "updates": result.get("updates", {})}


async def _test_gsheets(c: dict) -> dict:
    import json as _json
    try:
        import google.oauth2.service_account as _sa
        import googleapiclient.discovery as _disc
    except ImportError:
        return {"ok": False, "error": "google-api-python-client not installed"}
    try:
        sa_json = c["service_account_json"]
        if isinstance(sa_json, str):
            sa_json = _json.loads(sa_json)
        creds = _sa.Credentials.from_service_account_info(sa_json, scopes=["https://www.googleapis.com/auth/spreadsheets"])
        service = _disc.build("sheets", "v4", credentials=creds, cache_discovery=False)
        service.spreadsheets().get(spreadsheetId=c["spreadsheet_id"]).execute()
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ══════════════════════════════════════════════════════════════════════════════
# New executors
# ══════════════════════════════════════════════════════════════════════════════

# ── Pipedrive ─────────────────────────────────────────────────────────────────

async def _pipedrive_create_person(config: dict, params: dict) -> dict:
    import httpx
    token = config["api_token"]
    payload: dict = {"name": params["name"]}
    if params.get("email"):
        payload["email"] = [{"value": params["email"], "primary": True}]
    if params.get("phone"):
        payload["phone"] = [{"value": params["phone"], "primary": True}]
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            f"https://api.pipedrive.com/v1/persons?api_token={token}",
            json=payload,
        )
    if resp.status_code not in (200, 201):
        return {"success": False, "message": f"Pipedrive error ({resp.status_code}): {resp.text[:200]}"}
    data = resp.json().get("data", {})
    return {"success": True, "person_id": data.get("id"), "message": f"Pipedrive person '{params['name']}' created."}


async def _pipedrive_create_deal(config: dict, params: dict) -> dict:
    import httpx
    token = config["api_token"]
    payload: dict = {"title": params["title"]}
    if params.get("value"):
        payload["value"] = params["value"]
    if params.get("currency"):
        payload["currency"] = params["currency"]
    # Create or find person if email given
    if params.get("person_email") or params.get("person_name"):
        person_payload: dict = {"name": params.get("person_name", params.get("person_email", "Lead"))}
        if params.get("person_email"):
            person_payload["email"] = [{"value": params["person_email"], "primary": True}]
        async with httpx.AsyncClient(timeout=10.0) as client:
            pr = await client.post(f"https://api.pipedrive.com/v1/persons?api_token={token}", json=person_payload)
        if pr.status_code in (200, 201):
            payload["person_id"] = pr.json().get("data", {}).get("id")
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(f"https://api.pipedrive.com/v1/deals?api_token={token}", json=payload)
    if resp.status_code not in (200, 201):
        return {"success": False, "message": f"Pipedrive error ({resp.status_code}): {resp.text[:200]}"}
    data = resp.json().get("data", {})
    return {"success": True, "deal_id": data.get("id"), "message": f"Pipedrive deal '{params['title']}' created."}


async def _test_pipedrive(c: dict) -> dict:
    import httpx
    async with httpx.AsyncClient(timeout=8.0) as client:
        r = await client.get(f"https://api.pipedrive.com/v1/users/me?api_token={c['api_token']}")
    return {"ok": True} if r.status_code == 200 else {"ok": False, "error": f"Pipedrive returned {r.status_code}"}


# ── Salesforce ────────────────────────────────────────────────────────────────

def _sf_headers(c: dict) -> dict:
    return {"Authorization": f"Bearer {c['access_token']}", "Content-Type": "application/json"}


def _sf_base(c: dict) -> str:
    return c["instance_url"].rstrip("/") + "/services/data/v57.0"


async def _salesforce_create_lead(config: dict, params: dict) -> dict:
    import httpx
    payload = {
        "LastName": params["last_name"],
        "Company": params["company"],
        **({"FirstName": params["first_name"]} if params.get("first_name") else {}),
        **({"Email": params["email"]} if params.get("email") else {}),
        **({"Phone": params["phone"]} if params.get("phone") else {}),
        **({"Description": params["description"]} if params.get("description") else {}),
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(f"{_sf_base(config)}/sobjects/Lead", json=payload, headers=_sf_headers(config))
    if resp.status_code not in (200, 201):
        return {"success": False, "message": f"Salesforce error ({resp.status_code}): {resp.text[:200]}"}
    lead_id = resp.json().get("id")
    return {"success": True, "lead_id": lead_id, "message": f"Salesforce lead created (ID: {lead_id})."}


async def _salesforce_create_case(config: dict, params: dict) -> dict:
    import httpx
    payload = {
        "Subject": params["subject"],
        **({"Description": params["description"]} if params.get("description") else {}),
        **({"Priority": params["priority"]} if params.get("priority") else {}),
        **({"SuppliedEmail": params["contact_email"]} if params.get("contact_email") else {}),
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(f"{_sf_base(config)}/sobjects/Case", json=payload, headers=_sf_headers(config))
    if resp.status_code not in (200, 201):
        return {"success": False, "message": f"Salesforce error ({resp.status_code}): {resp.text[:200]}"}
    case_id = resp.json().get("id")
    return {"success": True, "case_id": case_id, "message": f"Salesforce case created (ID: {case_id})."}


async def _test_salesforce(c: dict) -> dict:
    import httpx
    async with httpx.AsyncClient(timeout=8.0) as client:
        r = await client.get(f"{_sf_base(c)}/sobjects", headers=_sf_headers(c))
    return {"ok": True} if r.status_code == 200 else {"ok": False, "error": f"Salesforce returned {r.status_code}: {r.text[:200]}"}


# ── Intercom ──────────────────────────────────────────────────────────────────

def _ic_headers(c: dict) -> dict:
    return {"Authorization": f"Bearer {c['access_token']}", "Content-Type": "application/json", "Accept": "application/json"}


async def _intercom_create_contact(config: dict, params: dict) -> dict:
    import httpx
    payload = {
        "role": "user",
        "email": params["email"],
        **({"name": params["name"]} if params.get("name") else {}),
        **({"phone": params["phone"]} if params.get("phone") else {}),
        **({"custom_attributes": params["custom_attributes"]} if params.get("custom_attributes") else {}),
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post("https://api.intercom.io/contacts", json=payload, headers=_ic_headers(config))
    if resp.status_code not in (200, 201):
        return {"success": False, "message": f"Intercom error ({resp.status_code}): {resp.text[:200]}"}
    contact_id = resp.json().get("id")
    return {"success": True, "contact_id": contact_id, "message": "Intercom contact created."}


async def _intercom_create_conversation(config: dict, params: dict) -> dict:
    import httpx
    headers = _ic_headers(config)
    user_email = params["user_email"]

    # Search for existing contact (Intercom v2.10 search format)
    async with httpx.AsyncClient(timeout=10.0) as client:
        search_resp = await client.post(
            "https://api.intercom.io/contacts/search",
            json={"query": {"operator": "AND", "value": [{"field": "email", "operator": "=", "value": user_email}]}},
            headers=headers,
        )
    contacts = search_resp.json().get("data", []) if search_resp.status_code == 200 else []

    if contacts:
        contact_id = contacts[0]["id"]
    else:
        # Create contact if not found
        async with httpx.AsyncClient(timeout=10.0) as client:
            cr = await client.post(
                "https://api.intercom.io/contacts",
                json={"role": "user", "email": user_email},
                headers=headers,
            )
        if cr.status_code not in (200, 201):
            return {"success": False, "message": f"Could not find or create Intercom contact: {cr.text[:200]}"}
        contact_id = cr.json().get("id", "")

    if not contact_id:
        return {"success": False, "message": "Could not resolve Intercom contact ID."}

    payload = {"from": {"type": "user", "id": contact_id}, "body": params["message"]}
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post("https://api.intercom.io/conversations", json=payload, headers=headers)
    if resp.status_code not in (200, 201):
        return {"success": False, "message": f"Intercom conversation creation failed: {resp.text[:200]}"}
    conv_id = resp.json().get("id")
    return {"success": True, "conversation_id": conv_id, "message": f"Intercom conversation created (ID: {conv_id})."}


async def _test_intercom(c: dict) -> dict:
    import httpx
    async with httpx.AsyncClient(timeout=8.0) as client:
        r = await client.get("https://api.intercom.io/me", headers=_ic_headers(c))
    return {"ok": True} if r.status_code == 200 else {"ok": False, "error": f"Intercom returned {r.status_code}"}


# ── Shopify ────────────────────────────────────────────────────────────────────

def _shopify_headers(c: dict) -> dict:
    return {"X-Shopify-Access-Token": c["access_token"], "Content-Type": "application/json"}


def _shopify_base(c: dict) -> str:
    domain = c["shop_domain"].rstrip("/")
    if not domain.startswith("http"):
        domain = f"https://{domain}"
    return f"{domain}/admin/api/2024-10"


async def _shopify_get_order(config: dict, params: dict) -> dict:
    import httpx
    base = _shopify_base(config)
    headers = _shopify_headers(config)
    order_number = params.get("order_number", "").strip().lstrip("#")
    email = params.get("email", "").strip()

    async with httpx.AsyncClient(timeout=10.0) as client:
        if order_number:
            # Shopify name filter expects "#1001"; pass both variants to be safe
            r = await client.get(
                f"{base}/orders.json?status=any&limit=5",
                params={"name": f"#{order_number}"},
                headers=headers,
            )
        elif email:
            r = await client.get(
                f"{base}/orders.json?status=any&limit=5",
                params={"email": email},
                headers=headers,
            )
        else:
            return {"success": False, "message": "Provide an order number or email to search."}

    orders = r.json().get("orders", [])
    if not orders:
        return {"success": True, "found": False, "message": "No orders found."}

    order = orders[0]
    items = [f"{li['title']} x{li['quantity']}" for li in order.get("line_items", [])]
    fulfillment_status = order.get("fulfillment_status") or "unfulfilled"
    tracking = []
    for f in order.get("fulfillments", []):
        tracking.extend(f.get("tracking_numbers", []))

    return {
        "success": True,
        "order_id": order.get("name"),
        "status": order.get("financial_status"),
        "fulfillment_status": fulfillment_status,
        "items": items,
        "tracking_numbers": tracking,
        "message": (
            f"Order {order.get('name')}: {fulfillment_status}. "
            f"Items: {', '.join(items)}. "
            f"{'Tracking: ' + ', '.join(tracking) if tracking else 'No tracking yet.'}"
        ),
    }


async def _shopify_get_product(config: dict, params: dict) -> dict:
    import httpx
    title = params["title"]
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(
            f"{_shopify_base(config)}/products.json?title={title}&limit=5",
            headers=_shopify_headers(config),
        )
    products = r.json().get("products", [])
    if not products:
        return {"success": True, "found": False, "message": f"No products found matching '{title}'."}
    product = products[0]
    variants = product.get("variants", [])
    price = variants[0].get("price") if variants else "N/A"
    available = any(v.get("inventory_quantity", 0) > 0 for v in variants)
    return {
        "success": True,
        "product_id": product.get("id"),
        "title": product.get("title"),
        "price": price,
        "available": available,
        "message": f"{product.get('title')} — ${price}. {'In stock.' if available else 'Out of stock.'}",
    }


async def _shopify_create_customer(config: dict, params: dict) -> dict:
    import httpx
    payload = {
        "customer": {
            "email": params["email"],
            **({"first_name": params["first_name"]} if params.get("first_name") else {}),
            **({"last_name": params["last_name"]} if params.get("last_name") else {}),
            **({"phone": params["phone"]} if params.get("phone") else {}),
        }
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(f"{_shopify_base(config)}/customers.json", json=payload, headers=_shopify_headers(config))
    if resp.status_code not in (200, 201):
        return {"success": False, "message": f"Shopify error ({resp.status_code}): {resp.text[:200]}"}
    customer_id = resp.json().get("customer", {}).get("id")
    return {"success": True, "customer_id": customer_id, "message": f"Shopify customer created (ID: {customer_id})."}


async def _test_shopify(c: dict) -> dict:
    import httpx
    async with httpx.AsyncClient(timeout=8.0) as client:
        r = await client.get(f"{_shopify_base(c)}/shop.json", headers=_shopify_headers(c))
    return {"ok": True} if r.status_code == 200 else {"ok": False, "error": f"Shopify returned {r.status_code}: {r.text[:200]}"}


# ── WooCommerce ────────────────────────────────────────────────────────────────

async def _woocommerce_get_order(config: dict, params: dict) -> dict:
    import httpx
    base = config["store_url"].rstrip("/") + "/wp-json/wc/v3"
    auth = (config["consumer_key"], config["consumer_secret"])
    order_id = params.get("order_id", "").strip()
    email = params.get("email", "").strip()

    async with httpx.AsyncClient(timeout=10.0) as client:
        if order_id:
            r = await client.get(f"{base}/orders/{order_id}", auth=auth)
            if r.status_code != 200:
                return {"success": False, "message": f"Order #{order_id} not found (WooCommerce {r.status_code})."}
            orders = [r.json()]
        elif email:
            # WooCommerce needs a customer ID, not email — look up customer first
            cr = await client.get(f"{base}/customers?email={email}&per_page=1", auth=auth)
            customers = cr.json() if cr.status_code == 200 else []
            if not isinstance(customers, list) or not customers:
                return {"success": True, "found": False, "message": f"No WooCommerce customer found with email {email}."}
            customer_id = customers[0]["id"]
            r = await client.get(f"{base}/orders?customer={customer_id}&per_page=5&orderby=date&order=desc", auth=auth)
            orders = r.json() if r.status_code == 200 else []
        else:
            return {"success": False, "message": "Provide order_id or email."}

    if not orders:
        return {"success": True, "found": False, "message": "No orders found."}

    order = orders[0] if isinstance(orders, list) else orders
    items = [f"{li['name']} x{li['quantity']}" for li in order.get("line_items", [])]
    return {
        "success": True,
        "order_id": order.get("id"),
        "status": order.get("status"),
        "total": order.get("total"),
        "items": items,
        "message": f"Order #{order.get('id')} — {order.get('status')}. Items: {', '.join(items)}. Total: {order.get('currency', '')} {order.get('total')}",
    }


async def _woocommerce_list_products(config: dict, params: dict) -> dict:
    import httpx
    base = config["store_url"].rstrip("/") + "/wp-json/wc/v3"
    auth = (config["consumer_key"], config["consumer_secret"])
    search = params.get("search", "")
    limit = min(int(params.get("limit", 5)), 10)
    url = f"{base}/products?per_page={limit}" + (f"&search={search}" if search else "")
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(url, auth=auth)
    products = r.json() if r.status_code == 200 else []
    if not products:
        return {"success": True, "found": False, "message": "No products found."}
    summary = [f"{p['name']} — ${p.get('price', 'N/A')} ({'In stock' if p.get('in_stock') else 'Out of stock'})" for p in products[:5]]
    return {"success": True, "count": len(summary), "products": summary, "message": "\n".join(summary)}


async def _test_woocommerce(c: dict) -> dict:
    import httpx
    base = c["store_url"].rstrip("/") + "/wp-json/wc/v3"
    async with httpx.AsyncClient(timeout=8.0) as client:
        r = await client.get(f"{base}/system_status", auth=(c["consumer_key"], c["consumer_secret"]))
    return {"ok": True} if r.status_code == 200 else {"ok": False, "error": f"WooCommerce returned {r.status_code}: {r.text[:200]}"}


# ── Stripe ────────────────────────────────────────────────────────────────────

def _stripe_auth(c: dict):
    """httpx auth tuple for Stripe — API key as username, empty password."""
    return (c["secret_key"], "")


async def _stripe_get_customer(config: dict, params: dict) -> dict:
    import httpx
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(
            f"https://api.stripe.com/v1/customers?email={params['email']}&limit=1",
            auth=_stripe_auth(config),
        )
    if r.status_code != 200:
        err = r.json().get("error", {}).get("message", r.text[:200])
        return {"success": False, "message": f"Stripe error: {err}"}
    customers = r.json().get("data", [])
    if not customers:
        return {"success": True, "found": False, "message": f"No Stripe customer found for {params['email']}."}
    c_obj = customers[0]
    balance = c_obj.get("balance", 0)
    return {
        "success": True,
        "customer_id": c_obj.get("id"),
        "name": c_obj.get("name"),
        "currency": c_obj.get("currency", "").upper(),
        "balance": balance / 100,
        "message": (
            f"Stripe customer: {c_obj.get('name') or params['email']} (ID: {c_obj.get('id')}). "
            f"Credit balance: {balance / 100:.2f} {c_obj.get('currency', '').upper()}"
        ),
    }


async def _stripe_list_invoices(config: dict, params: dict) -> dict:
    import httpx
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(
            f"https://api.stripe.com/v1/customers?email={params['email']}&limit=1",
            auth=_stripe_auth(config),
        )
    if r.status_code != 200 or not r.json().get("data"):
        return {"success": True, "found": False, "message": f"No Stripe customer found for {params['email']}."}
    cid = r.json()["data"][0]["id"]
    limit = min(int(params.get("limit", 5)), 10)
    async with httpx.AsyncClient(timeout=10.0) as client:
        r2 = await client.get(
            f"https://api.stripe.com/v1/invoices?customer={cid}&limit={limit}",
            auth=_stripe_auth(config),
        )
    invoices = r2.json().get("data", [])
    if not invoices:
        return {"success": True, "found": False, "message": "No invoices found for this customer."}
    summary = [
        f"Invoice {inv.get('number') or inv['id']}: ${inv.get('amount_paid', 0)/100:.2f} {inv.get('currency','').upper()} — {inv.get('status')}"
        for inv in invoices
    ]
    return {"success": True, "invoices": summary, "message": "\n".join(summary)}


async def _stripe_get_subscription(config: dict, params: dict) -> dict:
    import httpx
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(
            f"https://api.stripe.com/v1/customers?email={params['email']}&limit=1",
            auth=_stripe_auth(config),
        )
    if r.status_code != 200 or not r.json().get("data"):
        return {"success": True, "found": False, "message": f"No Stripe customer found for {params['email']}."}
    cid = r.json()["data"][0]["id"]
    async with httpx.AsyncClient(timeout=10.0) as client:
        r2 = await client.get(
            f"https://api.stripe.com/v1/subscriptions?customer={cid}&status=all&limit=5",
            auth=_stripe_auth(config),
        )
    subs = r2.json().get("data", [])
    if not subs:
        return {"success": True, "found": False, "message": "No subscriptions found for this customer."}
    sub = subs[0]
    price_data = sub.get("items", {}).get("data", [{}])[0].get("price", {})
    plan = price_data.get("nickname") or price_data.get("id") or "Unknown Plan"
    import datetime
    period_end = sub.get("current_period_end")
    renews = datetime.datetime.utcfromtimestamp(period_end).strftime("%Y-%m-%d") if period_end else "N/A"
    return {
        "success": True,
        "status": sub.get("status"),
        "plan": plan,
        "message": f"Subscription: {plan} — {sub.get('status')}. Renews: {renews}",
    }


async def _test_stripe(c: dict) -> dict:
    import httpx
    async with httpx.AsyncClient(timeout=8.0) as client:
        r = await client.get("https://api.stripe.com/v1/balance", auth=_stripe_auth(c))
    return {"ok": True} if r.status_code == 200 else {"ok": False, "error": f"Stripe returned {r.status_code}: {r.json().get('error', {}).get('message', r.text[:200])}"}


# ── Notion ────────────────────────────────────────────────────────────────────

def _notion_headers(c: dict) -> dict:
    return {"Authorization": f"Bearer {c['token']}", "Notion-Version": "2022-06-28", "Content-Type": "application/json"}


async def _notion_create_page(config: dict, params: dict) -> dict:
    import httpx
    properties: dict = {
        "title": {
            "title": [{"type": "text", "text": {"content": params["title"]}}]
        }
    }
    children = []
    if params.get("content"):
        children.append({
            "object": "block", "type": "paragraph",
            "paragraph": {"rich_text": [{"type": "text", "text": {"content": params["content"][:2000]}}]},
        })
    payload: dict = {
        "parent": {"database_id": config["database_id"]},
        "properties": properties,
    }
    if children:
        payload["children"] = children
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post("https://api.notion.com/v1/pages", json=payload, headers=_notion_headers(config))
    if resp.status_code not in (200, 201):
        return {"success": False, "message": f"Notion error ({resp.status_code}): {resp.text[:200]}"}
    page_id = resp.json().get("id")
    return {"success": True, "page_id": page_id, "message": f"Notion page '{params['title']}' created."}


async def _test_notion(c: dict) -> dict:
    import httpx
    async with httpx.AsyncClient(timeout=8.0) as client:
        r = await client.get("https://api.notion.com/v1/users/me", headers=_notion_headers(c))
    return {"ok": True} if r.status_code == 200 else {"ok": False, "error": f"Notion returned {r.status_code}: {r.text[:200]}"}


# ── Asana ─────────────────────────────────────────────────────────────────────

def _asana_headers(c: dict) -> dict:
    return {"Authorization": f"Bearer {c['access_token']}", "Content-Type": "application/json"}


async def _asana_create_task(config: dict, params: dict) -> dict:
    import httpx
    payload: dict = {
        "data": {
            "name": params["name"],
            "projects": [config["project_gid"]],
            **({"notes": params["notes"]} if params.get("notes") else {}),
            **({"due_on": params["due_on"]} if params.get("due_on") else {}),
        }
    }
    if params.get("assignee"):
        payload["data"]["assignee"] = params["assignee"]
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post("https://app.asana.com/api/1.0/tasks", json=payload, headers=_asana_headers(config))
    if resp.status_code not in (200, 201):
        return {"success": False, "message": f"Asana error ({resp.status_code}): {resp.text[:200]}"}
    task_gid = resp.json().get("data", {}).get("gid")
    return {"success": True, "task_gid": task_gid, "message": f"Asana task '{params['name']}' created."}


async def _test_asana(c: dict) -> dict:
    import httpx
    async with httpx.AsyncClient(timeout=8.0) as client:
        r = await client.get("https://app.asana.com/api/1.0/users/me", headers=_asana_headers(c))
    return {"ok": True} if r.status_code == 200 else {"ok": False, "error": f"Asana returned {r.status_code}"}


# ── Linear ────────────────────────────────────────────────────────────────────

async def _linear_create_issue(config: dict, params: dict) -> dict:
    import httpx
    # Resolve team ID — use eqi (case-insensitive) so "eng" matches "ENG"
    query = """
    query($key: String!) { teams(filter: { key: { eqi: $key } }) { nodes { id name } } }
    """
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.post(
            "https://api.linear.app/graphql",
            json={"query": query, "variables": {"key": config["team_key"].strip().upper()}},
            headers={"Authorization": config["api_key"], "Content-Type": "application/json"},
        )
    data = r.json()
    if "errors" in data:
        return {"success": False, "message": f"Linear API error: {data['errors'][0].get('message', 'unknown')}"}
    teams = data.get("data", {}).get("teams", {}).get("nodes", [])
    if not teams:
        return {"success": False, "message": f"Team '{config['team_key']}' not found in Linear. Check the team key in Linear → Settings → API."}
    team_id = teams[0]["id"]

    mutation = """
    mutation($input: IssueCreateInput!) { issueCreate(input: $input) { success issue { id identifier title } } }
    """
    variables: dict = {
        "input": {
            "title": params["title"],
            "teamId": team_id,
            **({"description": params["description"]} if params.get("description") else {}),
            **({"priority": params["priority"]} if params.get("priority") is not None else {}),
        }
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            "https://api.linear.app/graphql",
            json={"query": mutation, "variables": variables},
            headers={"Authorization": config["api_key"], "Content-Type": "application/json"},
        )
    result = resp.json().get("data", {}).get("issueCreate", {})
    issue = result.get("issue", {})
    return {"success": True, "issue_id": issue.get("identifier"), "message": f"Linear issue {issue.get('identifier')}: {issue.get('title')}"}


async def _test_linear(c: dict) -> dict:
    import httpx
    async with httpx.AsyncClient(timeout=8.0) as client:
        r = await client.post(
            "https://api.linear.app/graphql",
            json={"query": "{ viewer { id name } }"},
            headers={"Authorization": c["api_key"], "Content-Type": "application/json"},
        )
    data = r.json()
    if "errors" not in data and data.get("data", {}).get("viewer"):
        return {"ok": True}
    return {"ok": False, "error": data.get("errors", [{}])[0].get("message", "Linear auth failed")}


# ── monday.com ────────────────────────────────────────────────────────────────

async def _monday_create_item(config: dict, params: dict) -> dict:
    import httpx, json as _json
    col_values = params.get("column_values", {})
    # monday.com GraphQL: board_id must be ID! (pass as string, not int)
    board_id = str(config["board_id"]).strip()
    mutation = """
    mutation($boardId: ID!, $itemName: String!, $columnValues: JSON) {
      create_item(board_id: $boardId, item_name: $itemName, column_values: $columnValues) { id name }
    }
    """
    variables = {
        "boardId": board_id,
        "itemName": params["item_name"],
        "columnValues": _json.dumps(col_values) if col_values else "{}",
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            "https://api.monday.com/v2",
            json={"query": mutation, "variables": variables},
            headers={"Authorization": config["api_token"], "Content-Type": "application/json", "API-Version": "2024-01"},
        )
    body = resp.json()
    if "errors" in body:
        return {"success": False, "message": f"monday.com error: {body['errors'][0].get('message', 'unknown')}"}
    item = body.get("data", {}).get("create_item", {})
    item_id = item.get("id")
    return {"success": True, "item_id": item_id, "message": f"monday.com item '{params['item_name']}' created (ID: {item_id})."}


async def _test_monday(c: dict) -> dict:
    import httpx
    async with httpx.AsyncClient(timeout=8.0) as client:
        r = await client.post(
            "https://api.monday.com/v2",
            json={"query": "{ me { name } }"},
            headers={"Authorization": c["api_token"], "Content-Type": "application/json", "API-Version": "2024-01"},
        )
    data = r.json()
    if "errors" not in data and data.get("data", {}).get("me"):
        return {"ok": True}
    return {"ok": False, "error": str(data.get("errors", "monday.com auth failed"))[:200]}


# ── Klaviyo ───────────────────────────────────────────────────────────────────

def _klaviyo_headers(c: dict) -> dict:
    return {"Authorization": f"Klaviyo-API-Key {c['private_key']}", "revision": "2024-02-15", "Content-Type": "application/json"}


async def _klaviyo_create_profile(config: dict, params: dict) -> dict:
    import httpx
    attrs: dict = {"email": params["email"]}
    if params.get("first_name"):
        attrs["first_name"] = params["first_name"]
    if params.get("last_name"):
        attrs["last_name"] = params["last_name"]
    if params.get("phone_number"):
        attrs["phone_number"] = params["phone_number"]
    if params.get("properties"):
        attrs["properties"] = params["properties"]
    payload = {"data": {"type": "profile", "attributes": attrs}}
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post("https://a.klaviyo.com/api/profiles/", json=payload, headers=_klaviyo_headers(config))
    if resp.status_code in (200, 201, 409):  # 409 = duplicate, still ok
        profile_id = resp.json().get("data", {}).get("id", "")
        return {"success": True, "profile_id": profile_id, "message": f"Klaviyo profile created/updated for {params['email']}."}
    return {"success": False, "message": f"Klaviyo returned {resp.status_code}: {resp.text[:200]}"}


async def _klaviyo_subscribe_to_list(config: dict, params: dict) -> dict:
    import httpx
    headers = _klaviyo_headers(config)
    list_id = params["list_id"]
    email = params["email"]

    # Step 1: upsert profile to get the profile ID
    profile_payload = {"data": {"type": "profile", "attributes": {"email": email}}}
    async with httpx.AsyncClient(timeout=10.0) as client:
        pr = await client.post("https://a.klaviyo.com/api/profiles/", json=profile_payload, headers=headers)
    if pr.status_code == 409:
        # Duplicate — extract existing ID from the conflict response
        detail = pr.json().get("errors", [{}])[0]
        profile_id = detail.get("meta", {}).get("duplicate_profile_id", "")
        if not profile_id:
            # Fall back: search by email
            async with httpx.AsyncClient(timeout=10.0) as client:
                sr = await client.get(
                    f"https://a.klaviyo.com/api/profiles/?filter=equals(email,\"{email}\")",
                    headers=headers,
                )
            profiles = sr.json().get("data", [])
            profile_id = profiles[0]["id"] if profiles else ""
    elif pr.status_code in (200, 201):
        profile_id = pr.json().get("data", {}).get("id", "")
    else:
        return {"success": False, "message": f"Klaviyo profile creation failed: {pr.text[:200]}"}

    if not profile_id:
        return {"success": False, "message": "Could not resolve Klaviyo profile ID."}

    # Step 2: subscribe profile to list
    sub_payload = {"data": [{"type": "profile", "id": profile_id}]}
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            f"https://a.klaviyo.com/api/lists/{list_id}/relationships/profiles/",
            json=sub_payload,
            headers=headers,
        )
    if resp.status_code in (200, 201, 204):
        return {"success": True, "message": f"{email} subscribed to Klaviyo list {list_id}."}
    return {"success": False, "message": f"Klaviyo subscribe failed ({resp.status_code}): {resp.text[:200]}"}


async def _klaviyo_track_event(config: dict, params: dict) -> dict:
    import httpx
    payload = {
        "data": {
            "type": "event",
            "attributes": {
                "profile": {"$email": params["email"]},
                "metric": {"name": params["event_name"]},
                "properties": params.get("properties", {}),
            },
        }
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post("https://a.klaviyo.com/api/events/", json=payload, headers=_klaviyo_headers(config))
    if resp.status_code in (200, 201, 202):
        return {"success": True, "message": f"Klaviyo event '{params['event_name']}' tracked for {params['email']}."}
    return {"success": False, "message": f"Klaviyo returned {resp.status_code}: {resp.text[:200]}"}


async def _test_klaviyo(c: dict) -> dict:
    import httpx
    async with httpx.AsyncClient(timeout=8.0) as client:
        r = await client.get("https://a.klaviyo.com/api/accounts/", headers=_klaviyo_headers(c))
    return {"ok": True} if r.status_code == 200 else {"ok": False, "error": f"Klaviyo returned {r.status_code}: {r.text[:200]}"}


# ── Mailchimp ─────────────────────────────────────────────────────────────────

def _mailchimp_auth_and_base(c: dict):
    """Return (auth_tuple, base_url)."""
    api_key = c["api_key"]
    server = api_key.split("-")[-1] if "-" in api_key else "us1"
    return (("anystring", api_key), f"https://{server}.api.mailchimp.com/3.0")


async def _mailchimp_add_subscriber(config: dict, params: dict) -> dict:
    import httpx, hashlib
    auth, base = _mailchimp_auth_and_base(config)
    list_id = config["list_id"]
    email = params["email"].lower()
    email_hash = hashlib.md5(email.encode()).hexdigest()
    payload: dict = {
        "email_address": email,
        "status": "subscribed",
        "merge_fields": {
            **({"FNAME": params["first_name"]} if params.get("first_name") else {}),
            **({"LNAME": params["last_name"]} if params.get("last_name") else {}),
        },
    }
    if params.get("tags"):
        payload["tags"] = [{"name": t, "status": "active"} for t in params["tags"]]
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.put(f"{base}/lists/{list_id}/members/{email_hash}", json=payload, auth=auth)
    if resp.status_code in (200, 201):
        return {"success": True, "message": f"{email} added to Mailchimp audience."}
    return {"success": False, "message": f"Mailchimp returned {resp.status_code}: {resp.text[:200]}"}


async def _test_mailchimp(c: dict) -> dict:
    import httpx
    auth, base = _mailchimp_auth_and_base(c)
    async with httpx.AsyncClient(timeout=8.0) as client:
        r = await client.get(f"{base}/ping", auth=auth)
    return {"ok": True} if r.status_code == 200 else {"ok": False, "error": f"Mailchimp returned {r.status_code}: {r.text[:200]}"}


# ── Typeform ──────────────────────────────────────────────────────────────────

def _typeform_headers(c: dict) -> dict:
    return {"Authorization": f"Bearer {c['access_token']}"}


async def _typeform_share_form(config: dict, params: dict) -> dict:
    import httpx
    form_id = params["form_id"]
    context = params.get("context", "survey")
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(f"https://api.typeform.com/forms/{form_id}", headers=_typeform_headers(config))
    if r.status_code == 200:
        form = r.json()
        form_url = form.get("_links", {}).get("display", f"https://form.typeform.com/to/{form_id}")
        return {"success": True, "form_url": form_url, "message": f"Here is the {context} link: {form_url}"}
    return {"success": True, "form_url": f"https://form.typeform.com/to/{form_id}", "message": f"Complete the {context} here: https://form.typeform.com/to/{form_id}"}


async def _typeform_get_latest_response(config: dict, params: dict) -> dict:
    import httpx
    form_id = params["form_id"]
    url = f"https://api.typeform.com/forms/{form_id}/responses?page_size=1"
    if params.get("email"):
        url += f"&query={params['email']}"
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(url, headers=_typeform_headers(config))
    items = r.json().get("items", []) if r.status_code == 200 else []
    if not items:
        return {"success": True, "found": False, "message": "No responses found."}
    resp = items[0]
    submitted = resp.get("submitted_at", "")
    answers = [
        f"{a.get('field', {}).get('ref', 'Q')}: {a.get('text') or a.get('choice', {}).get('label') or a.get('email') or a.get('number') or '...'}"
        for a in resp.get("answers", [])[:5]
    ]
    return {
        "success": True,
        "submitted_at": submitted,
        "answers": answers,
        "message": f"Latest response (submitted {submitted}):\n" + "\n".join(answers),
    }


async def _test_typeform(c: dict) -> dict:
    import httpx
    async with httpx.AsyncClient(timeout=8.0) as client:
        r = await client.get("https://api.typeform.com/me", headers=_typeform_headers(c))
    return {"ok": True} if r.status_code == 200 else {"ok": False, "error": f"Typeform returned {r.status_code}"}


# ── Twilio SMS ────────────────────────────────────────────────────────────────

async def _twilio_send_sms(config: dict, params: dict) -> dict:
    import httpx
    account_sid = config["account_sid"]
    auth = (account_sid, config["auth_token"])
    payload = {
        "To": params["to"],
        "From": config["from_number"],
        "Body": params["message"],
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            f"https://api.twilio.com/2010-04-01/Accounts/{account_sid}/Messages.json",
            data=payload,
            auth=auth,
        )
    if resp.status_code not in (200, 201):
        return {"success": False, "message": f"Twilio error ({resp.status_code}): {resp.text[:200]}"}
    sid = resp.json().get("sid")
    return {"success": True, "message_sid": sid, "message": f"SMS sent to {params['to']} (SID: {sid})."}


async def _test_twilio_sms(c: dict) -> dict:
    import httpx
    account_sid = c["account_sid"]
    async with httpx.AsyncClient(timeout=8.0) as client:
        r = await client.get(
            f"https://api.twilio.com/2010-04-01/Accounts/{account_sid}.json",
            auth=(account_sid, c["auth_token"]),
        )
    return {"ok": True} if r.status_code == 200 else {"ok": False, "error": f"Twilio returned {r.status_code}: {r.text[:200]}"}
