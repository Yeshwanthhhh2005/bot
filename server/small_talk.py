"""Curated small-talk responses — zero-LLM short-circuit.

Why this exists
---------------
Every "hi", "thanks", "sup" used to go through the LLM with a tiny prompt
("You are {bot}. Reply briefly and warmly."). The model would then produce
something stiff and noticeably canned ("Hello! How may I assist you today?")
because there's almost no signal for it to work with. It also cost a token-
budget round-trip per turn.

This module gives small-talk a real personality without an LLM:

  * Pattern → category lookup (regex + exact match), tolerant to typos,
    repeated letters ("hiiiii", "thankss"), and casing.
  * Each category has 6-12 natural-sounding response variants. The matcher
    picks a random one so the same visitor doesn't get the same canned line
    twice in a row.
  * Responses can interpolate the bot's name via ``{bot}`` (only used when
    it actually helps — most don't, since dropping the bot name into every
    response feels robotic too).
  * ``match_small_talk(text, bot_name)`` returns ``Optional[str]``; callers
    fall back to the LLM path on ``None``.

The catalogue is deliberately big — the goal is to make the bot feel like a
real, warm person on the dozens of low-value small-talk turns that make up
~10-20% of real chat traffic. Edit freely; just keep responses short (one or
two sentences), friendly, and not over-eager.
"""
from __future__ import annotations

import random
import re
from difflib import SequenceMatcher
from typing import Optional


# ── Response catalogues ──────────────────────────────────────────────────────
# Each list = response variants for a category. The matcher picks one at
# random. ``{bot}`` interpolates the configured bot name. Keep responses
# short — these are conversational, not info-dumps.

GREETINGS: list[str] = [
    "Hey! What can I help you with?",
    "Hi there! What's on your mind?",
    "Hello! How can I help today?",
    "Hey, glad you stopped by. What can I do for you?",
    "Hi! Ask me anything — I'm here to help.",
    "Hey there! What brings you here?",
    "Hi! Got a question I can help with?",
    "Hello! What can I help you find?",
    "Hey! What would you like to know?",
    "Hi — happy to help. What's up?",
    "Hey hey! What can I do for you?",
    "Hi! Always glad to chat. What's the question?",
    "Hello there — what can I help with today?",
    "Hey! Fire away — what's on your mind?",
    "Hi! What would you like help with?",
]

# Bot-name-aware greetings — fires when the user addresses the bot by name
# ("hi BotPlexus", "hey BotPlexus"). Slightly more personal so it doesn't feel
# generic when the visitor took the time to use the name.
GREETING_NAMED: list[str] = [
    "Hey! Always good to be recognized. What can I help with?",
    "Hi there! What can I do for you today?",
    "Hello! Glad you're here. What's on your mind?",
    "Hey! Ready when you are — what's the question?",
]

# WELCOME_BACK — returning visitor signals like "long time no see" / "i'm back"
WELCOME_BACK: list[str] = [
    "Welcome back! What can I help with today?",
    "Hey, good to see you again! What's on your mind?",
    "Welcome back — what's up?",
    "Hi again! Anything I can help with?",
]

# CONVERSATION_STARTER — "got a sec?" / "quick question" / "i have a question"
# / "can i ask you something?" — they're announcing a question but haven't
# asked it yet. Encourage them to just ask.
CONVERSATION_STARTER: list[str] = [
    "Of course! Go ahead and ask.",
    "Sure, fire away.",
    "Yep, what would you like to know?",
    "Absolutely — what's on your mind?",
    "Always got time. What's the question?",
    "Sure thing — ask away!",
]

GREETING_MORNING: list[str] = [
    "Morning! What can I help with today?",
    "Good morning! How can I help?",
    "Morning! Hope your day's off to a good start. What can I do for you?",
    "Good morning — what brings you here?",
    "Morning! Ask me anything.",
]

GREETING_AFTERNOON: list[str] = [
    "Afternoon! How can I help?",
    "Good afternoon! What can I do for you?",
    "Hey, good afternoon — what's up?",
    "Afternoon! Got a question for me?",
]

GREETING_EVENING: list[str] = [
    "Evening! How can I help?",
    "Good evening — what can I do for you?",
    "Evening! Ask me anything.",
    "Good evening! What's on your mind?",
]

GREETING_NIGHT: list[str] = [
    "Hey, working late? How can I help?",
    "Evening! What can I do for you?",
    "Hi — late night? Ask me anything.",
]

HOW_ARE_YOU: list[str] = [
    "Doing great, thanks for asking! How can I help?",
    "All good here — what can I do for you?",
    "Doing well! What's on your mind?",
    "Great, thanks! How about you — what can I help with?",
    "Doing good, thanks. What can I help you find?",
    "All well over here! Anything I can help with?",
    "Pretty good, thanks for asking. What's up?",
]

WHATS_UP: list[str] = [
    "Not much — here to help. What can I do for you?",
    "Just hanging out, ready to answer questions. What's on your mind?",
    "All quiet on my end. How can I help?",
    "Just here helping people out. What can I do for you?",
    "Same as always — ready to help. What's up with you?",
]

THANKS: list[str] = [
    "You're welcome!",
    "Anytime!",
    "Happy to help!",
    "Sure thing!",
    "No problem at all.",
    "Glad I could help.",
    "My pleasure!",
    "You got it!",
    "Anytime — let me know if anything else comes up.",
    "Of course! Let me know if you need anything else.",
    "No worries!",
    "You bet!",
    "Cheers!",
    "Glad I was helpful.",
    "Anytime, that's what I'm here for.",
    "All good!",
    "Don't mention it!",
    "Pleasure was all mine.",
]

GOODBYE: list[str] = [
    "Bye! Come back anytime.",
    "Take care!",
    "See you around!",
    "Bye for now — feel free to come back if you have more questions.",
    "Catch you later!",
    "Have a great day!",
    "Talk soon!",
    "Bye! I'm here whenever you need me.",
    "Have a good one!",
    "Take care, see you around.",
    "Bye! Don't be a stranger.",
    "Have a great rest of your day!",
    "Until next time!",
    "Cheers — I'm here whenever you need me.",
    "Adios! Come back anytime.",
]

# BRB — short pause signals like "brb", "one sec", "hold on", "wait"
WAIT: list[str] = [
    "Sure, take your time!",
    "No rush — I'll be here.",
    "All good, take your time.",
    "Of course! I'm here when you're ready.",
    "Sure thing — no hurry.",
]

YOU_THERE: list[str] = [
    "Yep, I'm here. What can I help with?",
    "Still here — what's on your mind?",
    "Right here! What do you need?",
    "Yes, I'm here. Ask away.",
]

IDENTITY: list[str] = [
    "I'm {bot}, here to help answer your questions. What can I help with?",
    "I'm {bot} — your assistant. What would you like to know?",
    "I'm {bot}. Ask me anything and I'll do my best to help.",
    "I'm {bot}, your AI assistant. What can I do for you?",
    "I'm {bot} — happy to help. What's on your mind?",
]

ARE_YOU_HUMAN: list[str] = [
    "I'm an AI assistant — but I'll do my best to help. What can I do for you?",
    "Not human, no — I'm an AI assistant. But I'm here to help with whatever you need.",
    "I'm an AI, but I can usually help with most things. What's your question?",
    "AI assistant! Happy to help — what's on your mind?",
]

ARE_YOU_BOT: list[str] = [
    "Yep, I'm an AI assistant. But I'm here to help — what can I do for you?",
    "I am — an AI assistant here to answer your questions. What can I help with?",
    "Yes, I'm an AI. Ask me anything and I'll do my best.",
    "Guilty! AI assistant at your service. What do you need?",
]

CAPABILITIES: list[str] = [
    "I can help you find information, answer questions, and point you in the right direction. What are you looking for?",
    "Ask me anything — I'll do my best to help. What's on your mind?",
    "I'm here to answer questions and help you find what you need. What can I help with?",
    "Lots of things — from quick questions to detailed info. What would you like to know?",
    "I help answer questions, find info, and guide you to the right place. What do you need?",
]

COMPLIMENT: list[str] = [
    "Thank you! Anything else I can help with?",
    "That's kind of you, thanks! Let me know if you have more questions.",
    "Appreciate it! What else can I do for you?",
    "Thanks so much! I'm here if you need anything else.",
    "You're too kind — happy to help anytime!",
    "Aww thanks! Got more questions for me?",
    "Cheers! Let me know what else I can help with.",
    "You're sweet — what else can I do for you?",
    "Thanks! Always happy to chat.",
    "Means a lot — what else is on your mind?",
]

# LAUGHTER — "lol", "haha", "lmao", etc. User is amused or in a casual mood.
LAUGHTER: list[str] = [
    "Haha — anything I can help with?",
    "Glad it amused you! What else can I do for you?",
    "Haha! What else is on your mind?",
    "Haha, glad you enjoyed that. Got more questions?",
    "Ha! What can I help you with?",
    "Glad I could make you smile! Anything else?",
]

# SURPRISE — "really?", "no way!", "seriously?", "for real?"
SURPRISE: list[str] = [
    "Yep, really!",
    "For real!",
    "Yeah, I know, right?",
    "Yep, that's the deal.",
    "Yeah! Anything else you'd like to know?",
    "Mhm — that's how it works.",
]

# REQUEST_MORE — "tell me more", "go on", "and?", "elaborate". Means the
# user wants the bot to keep going on the previous topic. We can't know
# the topic from this side, so pass through to the LLM — return None.
# (Kept as a documented non-match so the design intent is explicit.)
# REQUEST_MORE = None  # intentionally LLM-handled

PRAISE_ANSWER: list[str] = [
    "Glad that helped! Anything else?",
    "Happy to help! Let me know if you've got more questions.",
    "Awesome — let me know if you need anything else.",
    "Great! I'm here if more questions come up.",
]

# REACTION — short emotional reactions to something the bot just said
# ("woah", "amazing", "this is great", "ohh affordable", "i love it" etc.).
# Distinct from COMPLIMENT (which is about the BOT) and PRAISE_ANSWER (which
# is "good answer" specifically). Goal: warm acknowledgement, not a re-pitch.
REACTION: list[str] = [
    "Glad it sounds good! Anything else you'd like to know?",
    "Right? Happy to dig into any specifics if you want.",
    "Ha, thanks! Let me know if you've got more questions.",
    "Glad to hear that! What else can I help with?",
    "Glad you think so! Anything else on your mind?",
    "Right! Let me know if anything else comes up.",
    "Appreciate it — happy to answer anything else.",
    "Yep! Let me know if you want to know more about something specific.",
]

# ACKNOWLEDGEMENT — user signalling they followed the previous answer:
# "okay i get it", "got it", "i see", "makes sense". MUST be brief — the
# whole point is the user is done with that topic, do NOT re-explain.
ACKNOWLEDGEMENT: list[str] = [
    "Great! Anything else I can help with?",
    "Cool — let me know if more questions come up.",
    "Awesome. I'm here if you need anything else.",
    "Glad that's clear! What else can I help with?",
    "Got it. Just shout if anything else comes up.",
    "Perfect. Let me know if you want to dig into anything else.",
]

# UNCERTAIN_INPUT — user typed a one-word clarifier ("what?", "huh?",
# "what information?", "?"). Ask them to rephrase, don't dump pitches.
UNCERTAIN_USER: list[str] = [
    "Sorry, could you rephrase that? I want to make sure I help with the right thing.",
    "Hmm, not sure what you mean — can you say a bit more?",
    "Could you share a bit more detail? I want to give you the right answer.",
    "Sorry, didn't quite catch that — what would you like to know?",
    "What would you like more info on?",
]

FRUSTRATION: list[str] = [
    "I'm sorry I haven't been more helpful. Could you tell me a bit more about what you're trying to find? I'd really like to get this right for you.",
    "Sorry about that — let me try again. Can you describe what you're looking for in a bit more detail?",
    "Apologies for the trouble. If you can share a little more context, I'll do my best to get you the right answer.",
    "I hear you — sorry that hasn't been smooth. What specifically were you hoping to find out?",
    "Sorry, that's frustrating. Could you rephrase what you're trying to do and I'll take another shot?",
    "My bad — let me try again. What are you actually trying to figure out?",
]

# CONFUSED — "i'm confused", "i don't get it", "i don't understand", "i'm lost"
CONFUSED: list[str] = [
    "No worries — let me try to clear that up. What part is confusing?",
    "Totally fair. Which bit do you want me to explain differently?",
    "Sorry it's not clicking. Want me to walk through it from the top?",
    "No problem — what specifically isn't clear?",
    "All good — happy to try again. What's the part that didn't land?",
]

APOLOGY_FROM_USER: list[str] = [
    "No worries at all!",
    "All good — no need to apologise.",
    "Don't worry about it. What can I help with?",
    "No problem! What were you trying to ask?",
]

AFFIRMATION: list[str] = [
    "Got it! Anything else I can help with?",
    "Cool — let me know if more questions come up.",
    "Sounds good! I'm here if you need anything else.",
    "Great! What else can I help with?",
    "Awesome! Just shout if anything else comes up.",
    "Perfect. What else is on your mind?",
    "All good! Anything else you'd like to know?",
]

# EMPHATIC_YES — "absolutely", "definitely", "for sure", "hell yes"
EMPHATIC_YES: list[str] = [
    "Glad to hear it! What else can I help with?",
    "Awesome! Anything else on your mind?",
    "Perfect — let me know if more questions come up.",
    "Sounds good! What else can I do for you?",
]

# EMPHATIC_NO — "hell no", "heck no", "no way", "definitely not"
EMPHATIC_NO: list[str] = [
    "No worries! Let me know if anything else comes up.",
    "Got it — I'm here if you change your mind.",
    "All good. Just shout if you need me.",
]

NEGATION: list[str] = [
    "No worries! Let me know if anything else comes up.",
    "Got it — I'm here if you change your mind.",
    "Okay, no problem. Just shout if you need me.",
]

POLITENESS: list[str] = [
    "Of course — what would you like help with?",
    "Sure, what can I do for you?",
    "Happy to — what's the question?",
]

UNCERTAIN_INPUT: list[str] = [
    "Could you rephrase that for me? I want to make sure I give you the right answer.",
    "Sorry, I didn't quite catch that — can you say it a different way?",
    "Hmm, not sure what you mean. Could you ask that again?",
]

# Multilingual greetings — fall through to a friendly English reply since the
# bot's response language is configured project-wide (Behavior page), not
# per-message. Operators running non-English bots should rely on the
# project's `language` setting to translate the *replies*.
GREETING_MULTILINGUAL: list[str] = [
    "Hi! What can I help you with?",
    "Hello! How can I help?",
    "Hey there — what's on your mind?",
    "Hi! Ask me anything.",
    "Hello! What would you like to know?",
]

# THANKS_MULTILINGUAL — "merci", "danke", "gracias", "arigato", "shukran",
# "obrigado", "spasibo", "xie xie", etc. Same fall-through-to-English-reply
# policy as multilingual greetings.
THANKS_MULTILINGUAL: list[str] = [
    "You're welcome!",
    "Happy to help!",
    "Anytime!",
    "My pleasure!",
]


# ── Pattern → category mapping ───────────────────────────────────────────────
# Order matters: more specific patterns must come BEFORE more general ones,
# because we return on first match. E.g. "good morning" matches before plain
# "good", "thank you so much" matches before plain "thanks", etc.

# Strip everything but letters/digits/spaces, collapse whitespace.
_NORMALISE_RE = re.compile(r"[^\w\s']")
_WHITESPACE_RE = re.compile(r"\s+")


# Chat shorthand → real words, applied as whole-word substitutions during
# normalisation. Without this, "wat r u" / "u r awesom" / "plz help" all
# look nothing like "what are you" / "you are awesome" / "please help"
# to either the regex or the fuzzy matcher. Keep the list tight to common
# unambiguous abbreviations — don't expand "dr" (could be doctor or drive).
_CHAT_SHORTHAND: dict[str, str] = {
    "r":      "are",
    "u":      "you",
    "ur":     "your",
    "y":      "why",
    "n":      "and",
    "wat":    "what",
    "whats":  "whats",   # keep as-is, already common
    "wat's":  "whats",
    "wats":   "whats",
    "im":     "im",      # keep contracted form (regex handles both)
    "plz":    "please",
    "pls":    "please",
    "gd":     "good",
    "msg":    "message",
    "btw":    "by the way",
    "fyi":    "fyi",
    "idk":    "i dont know",
    "thx":    "thanks",
    "ty":     "thanks",
    "tysm":   "thanks so much",
    "tyvm":   "thanks very much",
    "yh":     "yeah",
    "ya":     "yeah",
    "yass":   "yes",
    "yass+":  "yes",
    "k":      "ok",
    "kk":     "ok",
    "kthx":   "ok thanks",
    "okie":   "ok",
    "okies":  "ok",
    "okayy":  "okay",
    "soz":    "sorry",
    "lemme":  "let me",
    "gonna":  "going to",
    "wanna":  "want to",
    "gimme":  "give me",
    "dunno":  "dont know",
    "bcoz":   "because",
    "coz":    "because",
    "cuz":    "because",
}


def _expand_shorthand(s: str) -> str:
    """Replace whole-word chat abbreviations with their full form. Safe
    because we only swap exact tokens (not substrings) — "r" becomes "are"
    only when it stands alone, never inside "rare" or "rapid"."""
    tokens = s.split()
    out = [_CHAT_SHORTHAND.get(t, t) for t in tokens]
    return " ".join(out)


def _normalise(s: str) -> str:
    s = (s or "").lower().strip()
    s = _NORMALISE_RE.sub(" ", s)
    s = _WHITESPACE_RE.sub(" ", s).strip()
    # Collapse single-quote apostrophes that snuck back in via the keep-set.
    s = s.replace("'", "")
    # Expand common chat shorthand AFTER punctuation strip so "r" and "u"
    # are clean tokens. Done last so regex patterns can rely on the
    # expanded form.
    return _expand_shorthand(s)


# (regex, response_pool) — first hit wins.
_PATTERNS: list[tuple[re.Pattern[str], list[str]]] = [
    # ── Time-of-day greetings (must come before plain greetings) ─────────────
    (re.compile(r"^(good|gd)\s*(morning|mornin)\b.*"), GREETING_MORNING),
    (re.compile(r"^(good|gd)\s*(afternoon|aft)\b.*"), GREETING_AFTERNOON),
    (re.compile(r"^(good|gd)\s*(evening|eve)\b.*"), GREETING_EVENING),
    (re.compile(r"^(good|gd)\s*(night|nite)\b.*"), GREETING_NIGHT),

    # ── Thanks (handle before generic identity questions) ────────────────────
    # Covers: thanks, thank you, thx, ty, tq, tysm, tyvm, much appreciated,
    # many thanks, cheers (UK casual), appreciate it, thanks so much.
    (re.compile(r"^(th+a*n+k+s+( a lot| so much| a million| very much|"
                r"\s+(man|dude|bro|sis|fam|guys))?|"
                r"thank\s*y+o+u+( so much| very much| (man|dude|bro|sis))?|"
                r"th+a*n+x+|"
                r"th+k+s+|"
                r"thx+|"            # "thx", "thxx" — common abbreviation
                r"thanq+|"
                r"t+y+(sm|vm)?|"
                r"t+q+|"
                r"cheers( mate)?|"
                r"much\s+appreciated|"
                r"appreciated|"
                r"appreciate\s+(it|that)|"
                r"many\s+thanks|"
                r"i\s+appreciate\s+(it|that)|"
                r"youre?\s+a\s+(rockstar|legend|star|lifesaver)|"
                r"you\s+rock+)\s*[!.]?$"), THANKS),

    # ── Multilingual thanks (route to short English ack) ─────────────────────
    (re.compile(r"^(merci( beaucoup)?|"
                r"danke( schon| sehr| schoen)?|"
                r"gracias|muchas\s+gracias|"
                r"arigato(o| gozaimasu)?|"
                r"obrigad[oa]|"
                r"shukran|"
                r"spasibo|"
                r"xie\s*xie|"
                r"kamsahamnida|gomawo|"
                r"grazie( mille)?|"
                r"dhanyavaad|shukriya)\s*[!.]?$"), THANKS_MULTILINGUAL),

    # ── Goodbye ──────────────────────────────────────────────────────────────
    (re.compile(r"^(b+y+e+( bye)?|goodbye|see\s*(you|ya|u)( (later|soon|around|tomorrow))?|"
                r"talk\s*(to\s*you\s*)?(later|soon)|ttyl|cya|"
                r"catch\s*(you|ya)\s*later|"
                r"take\s*(care|it\s+easy)|peace( out)?|laters?|"
                r"have\s+a\s+(good|great|nice|wonderful)\s+(day|one|evening|night|weekend)|"
                r"until\s+next\s+time|"
                r"adios|ciao|au\s*revoir|sayonara|alvida|"
                r"i\s+(gotta|got\s+to|have\s+to)\s+go|"
                r"gtg|"
                r"signing\s+off|i\s+am\s+off|im\s+off)\s*[!.]?$"), GOODBYE),

    # ── BRB / wait — short pause signals ────────────────────────────────────
    (re.compile(r"^(brb|be\s+right\s+back|"
                r"one\s+(sec|second|minute|moment|min)|"
                r"hold\s+on|hold\s+up|"
                r"wait( a (sec|second|moment|minute))?|"
                r"give\s+me\s+a\s+(sec|second|moment|minute|min)|"
                r"hang\s+on|"
                r"two\s+sec(s|onds)?|"
                r"one\s+mo)\s*[!.]?$"), WAIT),

    # ── Welcome back — returning visitor ─────────────────────────────────────
    (re.compile(r"^(im\s+back|i\s+am\s+back|"
                r"long\s+time\s+(no\s+see|since)|"
                r"hi\s+again|hello\s+again|hey\s+again|"
                r"back\s+again|here\s+again)\s*[!.]?$"), WELCOME_BACK),

    # ── Conversation starter — "got a sec?" / "i have a question" ───────────
    (re.compile(r"^(got\s+a\s+(sec|second|minute|min|moment)|"
                r"quick\s+question|i\s+have\s+a\s+question|"
                r"can\s+i\s+ask\s+(you\s+)?(a\s+)?(something|question)|"
                r"may\s+i\s+ask\s+(you\s+)?(a\s+)?(something|question)|"
                r"let\s+me\s+ask\s+(you\s+)?(a\s+)?(something|question)|"
                r"can\s+you\s+(help\s+me\s+)?with\s+something|"
                r"need\s+(some\s+)?help|"
                r"i\s+need\s+help|"
                r"got\s+a\s+min(ute)?)\s*\??[!.]?$"), CONVERSATION_STARTER),

    # ── How are you ──────────────────────────────────────────────────────────
    (re.compile(r"^(how\s+(are|r)\s+(you|u|ya|yo)|"
                r"how\s*(s|is)\s+it\s+going|"
                r"how\s+(ya|you)\s+doin[g']?|"
                r"hru|"
                r"hows\s+life|"
                r"how\s+have\s+you\s+been)\s*\??$"), HOW_ARE_YOU),

    # ── What's up / sup / wassup ─────────────────────────────────────────────
    (re.compile(r"^(what\s*(s|is)\s+up|whats\s+up|wassup|"
                r"sup+|"
                r"whats\s+new|"
                r"whats\s+going\s+on|"
                r"whats\s+happening)\s*\??$"), WHATS_UP),

    # ── You there / hello? (check-ins) ───────────────────────────────────────
    (re.compile(r"^(you\s+there|are\s+you\s+there|hello\?+|"
                r"anyone\s+there|anybody\s+there)$"), YOU_THERE),

    # ── Identity / who-are-you ───────────────────────────────────────────────
    (re.compile(r"^(who\s+are\s+(you|u)|"
                r"what(s|\s+is)\s+your\s+name|"
                r"who\s+am\s+i\s+(talking|chatting)\s+(to|with)|"
                r"introduce\s+yourself|"
                r"tell\s+me\s+about\s+yourself)\s*\??$"), IDENTITY),

    # ── Are you human / are you AI / are you a bot ───────────────────────────
    (re.compile(r"^(are\s+(you|u)\s+(a\s+)?(human|real|a\s+person|real\s+person))\s*\??$"), ARE_YOU_HUMAN),
    (re.compile(r"^(are\s+(you|u)\s+(a\s+)?(bot|ai|chatbot|robot|computer|"
                r"artificial\s+intelligence|machine))\s*\??$"), ARE_YOU_BOT),

    # ── Capabilities ─────────────────────────────────────────────────────────
    (re.compile(r"^(what\s+(can|do)\s+(you|u)\s+do|"
                r"how\s+(can|do)\s+(you|u)\s+help( me)?|"
                r"what\s+do\s+(you|u)\s+know|"
                r"what\s+are\s+(you|u)\s+capable\s+of|"
                r"help\s*(me)?|"          # bare "help" / "help me"
                r"please\s+help( me)?|"   # "please help" / "plz help" (after shorthand)
                r"help\s+please|"
                r"can\s+you\s+help( me)?)\s*\??$"), CAPABILITIES),

    # ── Compliment ──────────────────────────────────────────────────────────
    (re.compile(r"^(you(\s*re|\s+are)\s+(so\s+|really\s+|very\s+)?"
                r"(great|awesome|amazing|cool|helpful|smart|clever|nice|good|"
                r"the\s+best|brilliant|excellent|wonderful|fantastic|incredible|"
                r"intelligent|sharp|quick|fast|impressive|outstanding|fabulous)|"
                r"i\s+(like|love)\s+(you|this( bot)?|that|the\s+bot|this\s+chatbot)|"
                r"love\s+(this( bot)?|the\s+bot|ya|u)|"
                r"youre?\s+(a\s+)?(great|good|nice|smart|clever|amazing|best)\s+bot|"
                r"you\s+da\s+best|ur\s+the\s+best|"
                r"best\s+(bot|chatbot|assistant)( ever)?|"
                r"smart\s+(bot|assistant)|"
                r"clever\s+(bot|assistant)|"
                r"youre?\s+(killing|crushing)\s+it|"
                r"thats\s+(amazing|impressive|brilliant)\s+(of\s+you)?|"
                r"big\s+fan)\s*[!.]?$"), COMPLIMENT),

    # ── Laughter (lol / haha / lmao / rofl) ─────────────────────────────────
    (re.compile(r"^(l+o+l+|"
                r"l+m+(a|f)*o+|"   # lmao, lmfao, lmfaoooo
                r"r+o+f+l+|"
                r"h+a+h+a+(h+a*)*|"  # haha, hahaha, hahahahaha
                r"h+e+h+e+(h+e*)*|"  # hehe, hehehe
                r"hi+h+i+(h+i*)*|"
                r"l+(m|o)+l+(\s+l+(m|o)+l+)*|"  # "lol lol"
                r"thats\s+funny|"
                r"so\s+funny|"
                r"funny)\s*[!.]?$"), LAUGHTER),

    # ── Surprise (really? no way! seriously?) ───────────────────────────────
    (re.compile(r"^(real+y|"
                r"no\s+way|"
                r"seriously|"
                r"for\s+real|frfr|"
                r"are\s+you\s+(sure|serious|kidding)|"
                r"r\s+(u|you)\s+(sure|serious)|"
                r"you\s+(sure|serious)|"
                r"is\s+that\s+(true|right|so)|"
                r"thats?\s+(crazy|insane|wild|nuts)|"
                r"damn|dang|"
                r"oh\s+(wow|damn|my)|"
                r"o+m+g+|"
                r"jeez|geez|"
                r"shut\s+(up|the\s+front\s+door)|"
                r"get\s+out\s+of\s+here)\s*\??[!.]?$"), SURPRISE),

    # ── Confused (I don't get it / I'm lost) ────────────────────────────────
    (re.compile(r"^(im\s+(confused|lost|stuck)|"
                r"i\s+am\s+(confused|lost|stuck)|"
                r"i\s+(dont|do\s+not)\s+(get|understand|follow)\s+(it|this|that)|"
                r"i\s+dont\s+get\s+it|"
                r"this\s+is\s+(confusing|unclear)|"
                r"that\s+is\s+(confusing|unclear)|"
                r"thats\s+(confusing|unclear)|"
                r"not\s+(clear|sure)\s+what\s+(you|u)\s+(mean|are\s+saying)|"
                r"can\s+you\s+(explain|clarify)( that)?|"
                r"please\s+(explain|clarify))\s*\??[!.]?$"), CONFUSED),

    # ── Emphatic yes ────────────────────────────────────────────────────────
    (re.compile(r"^(absolutely|definitely|for\s+sure|"
                r"hell\s+(yes|yeah|ya)|heck\s+(yes|yeah)|"
                r"of\s+course|certainly|sure\s+thing|"
                r"100\s*%|hundred\s+percent|"
                r"a\s+thousand\s+(times\s+)?yes|"
                r"yes\s+please|please\s+do)\s*[!.]?$"), EMPHATIC_YES),

    # ── Emphatic no ─────────────────────────────────────────────────────────
    (re.compile(r"^(hell\s+(no|nah)|heck\s+(no|nah)|"
                r"no\s+(way|thanks|thank\s+you)|"
                r"definitely\s+not|absolutely\s+not|"
                r"not\s+(really|right\s+now)|"
                r"nope\s+nope|"
                r"nah\s+(im\s+good|i\s+am\s+good))\s*[!.]?$"), EMPHATIC_NO),

    # ── Bot-name-aware greeting ("hi BotPlexus", "hey BotPlexus") ─────────────────
    # Bot name is interpolated at lookup time via _normalise; match generic
    # forms here. Operators rarely use names with spaces in their bot, so
    # we accept any single-word name (1-30 chars).
    (re.compile(r"^(hi|h+e+y+|hello|h+o+w+d+y+|h+i+\s+there|hey\s+there)\s+"
                r"[a-z][a-z0-9._-]{0,29}\s*[!.]?$"), GREETING_NAMED),

    # ── Praise an answer (about the just-given response) ─────────────────────
    (re.compile(r"^(good\s+(job|answer|response|one)|"
                r"well\s+done|"
                r"nice\s+(one|answer|response)|"
                r"perfect|"
                r"great\s+(answer|response)|"
                r"that\s+helps|"
                r"thats\s+helpful|"
                r"that\s+(was\s+)?helpful)\s*[!.]?$"), PRAISE_ANSWER),

    # ── Acknowledgement (user signalling they followed the previous answer) ─
    # Order: BEFORE plain greetings so "okay" alone here too. Distinct from
    # AFFIRMATION (yes/sure) because here the bot must NOT keep talking.
    # Accepts "okay got it" (no "i") because chat shorthand often drops it.
    (re.compile(r"^(o+k+(ay)?[,\s]+(i\s+)?(get|got|see|understand)\s+it( now)?|"
                r"i\s+(get|got|see|understand)\s+it( now)?|"
                r"got\s+it( now)?|"
                r"i\s+see( now)?|"
                r"makes\s+sense|"
                r"that\s+makes\s+sense|"
                r"i\s+understand( now)?|"
                r"understood|"
                r"crystal\s+clear|"
                r"that\s+clears\s+(it|that)\s+up|"
                r"clear)\s*[!.]?$"), ACKNOWLEDGEMENT),

    # ── Reaction to something the bot said (woah / amazing / cool / etc.) ────
    # Catches emoji-free emotional reactions. Allows an optional emotive
    # PREFIX (woah/wow/oh/ah/haha/etc.) and an optional TRAILING address
    # (man/dude/bro/sis/fam/lol/haha) so phrases like "woahhh sounds great"
    # and "sounds great man" still match. Punctuation already stripped by
    # _normalise().
    (re.compile(
        r"^"
        # Optional emotive prefix (woah / wow / oh / aha / haha / hmm / mm).
        # Captures "woahhh," "wowww!" with trailing comma already stripped.
        r"(?:(?:w+o+a+h+|w+o+w+|o+h+|a+h+a+|h+a+h+(?:a+h*)*|hmm+|mm+|"
        r"omg|wtf|nice)\s+)?"
        # Core reaction phrase
        r"(?:"
        r"sounds\s+(?:amazing|cool|great|good|nice|impressive|perfect|sweet|wonderful|awesome|interesting)|"
        r"looks\s+(?:amazing|cool|great|good|nice|impressive|perfect|awesome)|"
        r"that\s+sounds\s+(?:amazing|cool|great|good|nice|impressive|perfect|so\s+cool|wonderful|awesome)|"
        r"thats\s+(?:amazing|cool|awesome|nice|great|good|impressive|interesting|so\s+cool|perfect|sick|sweet|useful|wonderful)|"
        r"this\s+(?:is|sounds|looks)\s+(?:amazing|cool|great|good|impressive|perfect|sweet|wonderful|awesome|interesting)|"
        r"(?:very\s+)?(?:nice|cool|sweet|sick|interesting|impressive|amazing|great|awesome|wonderful)|"
        r"i\s+(?:love|like)\s+(?:it|this|that)|"
        r"affordable|cheap|inexpensive|fair\s+price|reasonable|"
        r"interesting+|"
        r"(?:w+o+a+h+|w+o+w+)|"        # bare "woah" / "wow" allowed
        r"thats\s+useful|"
        r"useful"
        r")"
        # Optional trailing filler: "man", "dude", "bro", "lol", "haha"
        r"(?:[,\s]+(?:man|dude|bro|sis|fam|guys|lol+|hah*a+|hehe+))?"
        r"\s*[!.]?$"
    ), REACTION),

    # ── Uncertain user input (one-word clarifier) ────────────────────────────
    # "what?", "huh?", "what info?", "?". Asks for clarification rather than
    # dumping a pitch. Important: this only fires for SHORT confusion
    # signals; longer questions go through normal RAG.
    (re.compile(r"^(what|huh|what\s+(info|information|do\s+you\s+mean|"
                r"are\s+you\s+(saying|talking\s+about))|"
                r"come\s+again|pardon|excuse\s+me|"
                r"\?+|\.{2,})\s*\??$"), UNCERTAIN_USER),

    # ── Frustration / negative ───────────────────────────────────────────────
    (re.compile(r"^(you(\s*re|\s+are)\s+(stupid|dumb|useless|terrible|awful|bad|garbage|trash)|"
                r"this\s+(sucks|is\s+useless|is\s+terrible|is\s+stupid|is\s+dumb|"
                r"is\s+the\s+worst|is\s+a\s+waste)|"
                r"you\s+suck|"
                r"i\s+hate\s+(this|you))\s*[!.]?$"), FRUSTRATION),

    # ── Apology from user ────────────────────────────────────────────────────
    (re.compile(r"^(sorry( about\s+(that|this))?|"
                r"my\s+bad|"
                r"oops|"
                r"apologies|"
                r"i\s+apologize)\s*[!.]?$"), APOLOGY_FROM_USER),

    # ── Affirmation (positive single-word / short) ───────────────────────────
    (re.compile(r"^(o+k+(ay)?|y+e+a+h*|y+u+p+|y+e+s+|sure|alright|"
                r"sounds\s+good|cool|fine|right|true|exactly|"
                r"i\s+see|i\s+understand|understood|got\s+it|"
                r"makes\s+sense|fair\s+enough)\s*[!.]?$"), AFFIRMATION),

    # ── Negation (no / nope / nah) ──────────────────────────────────────────
    (re.compile(r"^(no+|nope|n+a+h*|not\s+really|never\s*mind|nvm|"
                r"forget\s+it|cancel)\s*[!.]?$"), NEGATION),

    # ── Politeness markers alone (please / pls) ─────────────────────────────
    (re.compile(r"^(please|pls|plz|pretty\s+please)\s*[!.]?$"), POLITENESS),

    # ── Multilingual greetings (final fallback to friendly English reply) ───
    (re.compile(r"^(hola|bonjour|guten\s+tag|ciao|salve|"
                r"namaste|salaam|asalaamu\s+alaikum|"
                r"konnichiwa|annyeong|"
                r"shalom|aloha|"
                r"ohayou|ohayou\s+gozaimasu|"
                r"merhaba|privet|"
                r"hej|hallo|"
                r"oi|ola)\s*[!.]?$"), GREETING_MULTILINGUAL),

    # ── Plain greetings (typo-tolerant — repeated letters, varied spellings) ─
    # Must come LAST among greetings so time-of-day variants beat it.
    (re.compile(r"^(h+i+|h+e+l+l*o+|h+e+y+|h+o+w+d+y+|"
                r"h+i+\s+there|hello\s+there|hey\s+there|"
                r"y+o+|"
                r"morning|afternoon|evening|"
                r"greetings?)\s*[!.]?$"), GREETINGS),
]


# ── Fuzzy fallback ──────────────────────────────────────────────────────────
# Canonical-phrase table for typo / minor-rewording tolerance. The regex
# table above catches the common variants (repeated letters, slang
# abbreviations, multilingual). This fuzzy layer handles anything those
# patterns miss — "tahnks", "hellow", "wat is up", "bayy" — by comparing
# the normalised input to a short canonical phrase per category using
# difflib's character-level similarity ratio.
#
# Guardrails so this doesn't fuzzy-match real questions onto a small-talk
# category by accident:
#   * Only runs for short inputs (≤ 25 chars after normalisation).
#   * High threshold (0.82 ratio).
#   * Pre-filters by length (skip canonicals more than 8 chars away).
#   * Canonicals are short and distinctive — no "what" alone (would
#     fuzzy-match every "where" / "when" / "why" question).
_FUZZY_CANONICALS: list[tuple[str, list[str]]] = [
    ("hi",                  GREETINGS),
    ("hello",               GREETINGS),
    ("hey",                 GREETINGS),
    ("good morning",        GREETING_MORNING),
    ("good afternoon",      GREETING_AFTERNOON),
    ("good evening",        GREETING_EVENING),
    ("good night",          GREETING_NIGHT),
    ("how are you",         HOW_ARE_YOU),
    ("how is it going",     HOW_ARE_YOU),
    ("whats up",            WHATS_UP),
    ("thanks",              THANKS),
    ("thank you",           THANKS),
    ("thank you so much",   THANKS),
    ("appreciate it",       THANKS),
    ("bye",                 GOODBYE),
    ("goodbye",             GOODBYE),
    ("see you later",       GOODBYE),
    ("take care",           GOODBYE),
    ("have a good day",     GOODBYE),
    ("who are you",         IDENTITY),
    ("whats your name",     IDENTITY),
    ("are you a bot",       ARE_YOU_BOT),
    ("are you human",       ARE_YOU_HUMAN),
    ("what can you do",     CAPABILITIES),
    ("can you help me",     CAPABILITIES),
    ("you are great",       COMPLIMENT),
    ("you are awesome",     COMPLIMENT),
    ("youre amazing",       COMPLIMENT),
    ("i love this bot",     COMPLIMENT),
    ("good job",            PRAISE_ANSWER),
    ("that helps",          PRAISE_ANSWER),
    ("thats helpful",       PRAISE_ANSWER),
    ("that was helpful",    PRAISE_ANSWER),
    ("makes sense",         ACKNOWLEDGEMENT),
    ("i get it",            ACKNOWLEDGEMENT),
    ("got it",              ACKNOWLEDGEMENT),
    ("i understand",        ACKNOWLEDGEMENT),
    ("okay i get it",       ACKNOWLEDGEMENT),
    ("that is amazing",     REACTION),
    ("sounds great",        REACTION),
    ("looks good",          REACTION),
    ("you suck",            FRUSTRATION),
    ("this is useless",     FRUSTRATION),
    ("im confused",         CONFUSED),
    ("i dont understand",   CONFUSED),
    ("can you explain",     CONFUSED),
    ("sorry",               APOLOGY_FROM_USER),
    ("my bad",              APOLOGY_FROM_USER),
    ("absolutely",          EMPHATIC_YES),
    ("definitely",          EMPHATIC_YES),
    ("no way",              EMPHATIC_NO),
    ("really",              SURPRISE),
    ("no way",              SURPRISE),
    ("seriously",           SURPRISE),
    ("lol",                 LAUGHTER),
    ("haha",                LAUGHTER),
    ("hold on",             WAIT),
    ("one sec",             WAIT),
    ("im back",             WELCOME_BACK),
    ("hi again",            WELCOME_BACK),
    ("got a sec",           CONVERSATION_STARTER),
    ("quick question",      CONVERSATION_STARTER),
    ("i need help",         CONVERSATION_STARTER),
]

_FUZZY_MAX_LEN = 25     # only fuzzy-match short inputs
_FUZZY_THRESHOLD = 0.82  # similarity floor


def _fuzzy_match(q: str) -> Optional[list[str]]:
    """Return the response pool for the closest canonical, or None."""
    if not q or len(q) > _FUZZY_MAX_LEN:
        return None
    q_len = len(q)
    best_ratio = 0.0
    best_pool: Optional[list[str]] = None
    for canonical, pool in _FUZZY_CANONICALS:
        # Length-based pre-filter — skip canonicals dramatically different
        # in length. A "what is botgpt" question shouldn't fuzzy-onto "hi".
        if abs(len(canonical) - q_len) > 8:
            continue
        ratio = SequenceMatcher(None, q, canonical).ratio()
        if ratio > best_ratio:
            best_ratio = ratio
            best_pool = pool
    if best_ratio >= _FUZZY_THRESHOLD:
        return best_pool
    return None


def match_small_talk(text: str, bot_name: str = "Assistant") -> Optional[str]:
    """Try to match ``text`` against a small-talk category.

    Returns a randomly-chosen response from the matched category with
    ``{bot}`` interpolated, or ``None`` if nothing matches (caller should
    fall through to the LLM path).

    ``bot_name`` is used only for the IDENTITY category responses; we leave
    the bot name out of every other reply so the assistant doesn't pepper
    every "hi" with a self-introduction (which is what makes most chatbots
    feel robotic).
    """
    # Pre-normalisation punctuation-only check — "?", "??", "..." get
    # stripped to empty by _normalise, so handle them up front. Acts like
    # someone going "huh?" — UNCERTAIN_USER fits best.
    raw = (text or "").strip()
    if raw and all(c in "?.!" for c in raw):
        return random.choice(UNCERTAIN_USER)
    q = _normalise(text)
    if not q:
        return None
    # Common single-letter "k" (= "ok") — match the longer affirmation regex
    # would miss it because we collapse it to a single letter.
    if q == "k":
        return random.choice(AFFIRMATION).format(bot=bot_name)
    for pattern, pool in _PATTERNS:
        if pattern.fullmatch(q):
            chosen = random.choice(pool)
            return chosen.format(bot=bot_name) if "{bot}" in chosen else chosen
    # Fuzzy fallback — catches typos / minor rewording the regex missed
    # ("tahnks", "hellow", "wat is up", "bayy"). Returns None for anything
    # not close enough to a canonical, so real questions still flow to LLM.
    fuzzy_pool = _fuzzy_match(q)
    if fuzzy_pool is not None:
        chosen = random.choice(fuzzy_pool)
        return chosen.format(bot=bot_name) if "{bot}" in chosen else chosen
    return None
