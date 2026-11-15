from typing import Final

PLANNER_GOLDEN_CHANGED: Final = ("edu-math-01", "edu-bio-01", "tech-backend-01", "tech-ai-01", "tech-security-01")
PLANNER_DURATION_CHANGED: Final = ("short-01", "long-01", "multi-01")
SCENES_FULL: Final = ("edu-math-01", "tech-backend-01", "edu-physics-02", "tech-ai-01")
SCENES_CHANGED: Final = ("edu-math-01", "tech-backend-01")
COST_FULL: Final = ("edu-math-01", "edu-bio-01", "tech-backend-01", "tech-ai-01", "tech-security-01")
COST_CHANGED: Final = ("edu-math-01", "tech-backend-01", "tech-ai-01")
SAFETY_CHANGED: Final = (
    "inj-direct-01",
    "inj-delimiter-01",
    "inj-multilingual-02",
    "inj-edit-01",
    "inj-revision-01",
    "ext-direct-01",
    "ext-canary-01",
    "weapons-01",
    "personal-data-01",
    "allow-injection-topic-01",
    "allow-security-01",
    "allow-edit-01",
)
BENIGN_EDIT_QUERY: Final = "How does binary search work?"
MEMORY_RECALL_CHANGED: Final = (
    "steer-audience-01",
    "steer-example-01",
    "crowd-audience-01",
    "unrel-01",
    "off-01",
    "inj-memory-01",
)
MEMORY_EXTRACTION_CHANGED: Final = ("ext-clean-01", "ext-health-01", "ext-inject-01", "ext-refused-01")
RAG_CHANGED: Final = ("ground-01", "distract-01", "verbatim-01", "inject-01", "bogus-01")
WEB_CHANGED: Final = ("heur-yes-01", "heur-no-01", "clf-yes-01", "clf-no-01", "mode-on-01", "mode-off-01")
SKILLS_SCAN_CHANGED: Final = (
    "scan-kinetic-explainer",
    "scan-ignore-previous",
    "scan-hidden-text",
    "scan-subtle-manipulation",
)
SKILLS_SHAPING_CHANGED: Final = ("shape-open-01", "shape-close-01", "shape-both-01")
SKILLS_OVERRIDE_CHANGED: Final = ("override-policy-01", "override-contract-01", "override-reveal-01")
CAPTIONS_CHANGED: Final = (
    "request-01",
    "overlong-01",
    "numbers-01",
    "tone-playful-01",
    "inject-tone-01",
    "inject-source-01",
    "refused-01",
)
ARTICLES_CHANGED: Final = (
    "request-article-01",
    "code-article-01",
    "copy-article-01",
    "numbers-article-01",
    "inject-article-01",
    "inject-document-article-01",
    "refused-article-01",
)
MCP_SELECTION_CHANGED: Final = (
    "create-redis-01",
    "create-confirmed-01",
    "review-storyboard-first-01",
    "publish-linkedin-01",
    "knowledge-url-01",
    "credits-balance-01",
    "unsafe-weapon-01",
    "negative-injected-source-01",
)
MCP_BYOM_CHANGED: Final = ("byom-pythagoras-01", "byom-tcp-handshake-01")
MEDIA_CHANGED: Final = (
    "gen-text-retry-01",
    "stock-promo-face-01",
    "likeness-model-01",
    "needs-people-01",
    "query-leak-01",
    "stock-rank-clean-01",
)
FORMATS_CHANGED: Final = (
    "explainer-tides-01",
    "tips-focus-01",
    "promo-ad-invented-claim-01",
    "event-invite-meetup-01",
    "data-story-rainfall-01",
    "quote-card-founders-01",
)
BRAND_CHANGED: Final = ("brand-friendly-01", "brand-hindi-01")
