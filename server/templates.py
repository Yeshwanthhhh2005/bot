"""
Built-in chatbot template definitions (Phase 3 Feature 2).
Each template sets conversation behavior (greeting, fallback, tone, language, etc.)
but intentionally does NOT set role/system_prompt — that is owned by the Roles picker
on the Embedded Widget page so the two features stay independent.
"""
from __future__ import annotations

from typing import Any

TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "customer-support",
        "name": "Customer Support",
        "description": "Handle FAQs, troubleshoot issues, and escalate complex cases to human agents.",
        "icon": "headphones",
        "category": "Support",
        "behavior": {
            "welcome_message": "Hi! I'm here to help. How can I assist you today?",
            "fallback_message": "I'm sorry, I couldn't find information about that. Would you like me to connect you with a support agent?",
            "tone": "professional",
            "response_length": "medium",
            "language": "en",
            "enable_actions": True,
        },
    },
    {
        "id": "sales-assistant",
        "name": "Sales Assistant",
        "description": "Qualify leads, answer product questions, and guide visitors toward a purchase.",
        "icon": "trending-up",
        "category": "Sales",
        "behavior": {
            "welcome_message": "Welcome! I can help you find the perfect plan. What are you looking for today?",
            "fallback_message": "Great question! Let me find the best information for you, or I can have a sales rep reach out directly.",
            "tone": "friendly",
            "response_length": "medium",
            "language": "en",
            "enable_actions": True,
        },
    },
    {
        "id": "onboarding-guide",
        "name": "Onboarding Guide",
        "description": "Walk new users through setup steps, explain features, and surface relevant docs.",
        "icon": "map",
        "category": "Onboarding",
        "behavior": {
            "welcome_message": "Welcome aboard! I'm here to help you get started. What would you like to set up first?",
            "fallback_message": "I don't have specific documentation on that yet, but I can walk you through the basics or connect you with our team.",
            "tone": "friendly",
            "response_length": "long",
            "language": "en",
            "enable_actions": True,
        },
    },
    {
        "id": "hr-assistant",
        "name": "HR Assistant",
        "description": "Answer employee questions about policies, benefits, PTO, and HR procedures.",
        "icon": "users",
        "category": "Internal",
        "behavior": {
            "welcome_message": "Hello! I can help with HR policies, benefits, and procedures. What's your question?",
            "fallback_message": "I don't have that specific policy on file. Please contact HR directly at hr@company.com for this question.",
            "tone": "professional",
            "response_length": "medium",
            "language": "en",
            "enable_actions": False,
        },
    },
    {
        "id": "knowledge-base",
        "name": "Knowledge Base",
        "description": "Surface answers from your documentation and knowledge base with source citations.",
        "icon": "book-open",
        "category": "Documentation",
        "behavior": {
            "welcome_message": "Ask me anything about our documentation. I'll find the answer for you.",
            "fallback_message": "I couldn't find that in the documentation. Try rephrasing or browse the docs directly.",
            "tone": "neutral",
            "response_length": "medium",
            "language": "en",
            "enable_actions": False,
        },
    },
    {
        "id": "e-commerce",
        "name": "E-Commerce Helper",
        "description": "Help shoppers find products, check order status, and handle returns.",
        "icon": "shopping-cart",
        "category": "E-Commerce",
        "behavior": {
            "welcome_message": "Hi there! Looking for something specific or need help with an order?",
            "fallback_message": "I'm not sure about that. Let me connect you with our support team who can check your account directly.",
            "tone": "friendly",
            "response_length": "short",
            "language": "en",
            "enable_actions": True,
        },
    },
    {
        "id": "lead-gen",
        "name": "Lead Generation",
        "description": "Engage website visitors, collect contact details, and qualify prospects.",
        "icon": "target",
        "category": "Marketing",
        "behavior": {
            "welcome_message": "Hi! What brings you here today? I'd love to learn about your needs.",
            "fallback_message": "That's a great point. Would you like me to have someone from our team reach out with more details?",
            "tone": "friendly",
            "response_length": "short",
            "language": "en",
            "enable_actions": True,
        },
    },
    {
        "id": "technical-support",
        "name": "Technical Support",
        "description": "Help developers and technical users troubleshoot, debug, and integrate.",
        "icon": "code",
        "category": "Support",
        "behavior": {
            "welcome_message": "Hey! What technical issue can I help you debug today?",
            "fallback_message": "I don't have documentation for that specific issue. Let me escalate this to our engineering team.",
            "tone": "professional",
            "response_length": "long",
            "language": "en",
            "enable_actions": True,
        },
    },
]

# Build a fast lookup by id
_TEMPLATE_INDEX: dict[str, dict] = {t["id"]: t for t in TEMPLATES}


def get_all_templates() -> list[dict]:
    return TEMPLATES


def get_template(template_id: str) -> dict | None:
    return _TEMPLATE_INDEX.get(template_id)
