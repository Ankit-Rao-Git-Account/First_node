COMPLEXITY_SIGNALS = [
    {"pattern": "integration", "weight": 2},
    {"pattern": "api", "weight": 2},
    {"pattern": "sso", "weight": 3},
    {"pattern": "workflow", "weight": 2},
    {"pattern": "approval", "weight": 2},
    {"pattern": "pdf", "weight": 1},
    {"pattern": "multi", "weight": 1},
    {"pattern": "security", "weight": 2},
    {"pattern": "ai", "weight": 3},
    {"pattern": "ml", "weight": 3},
    {"pattern": "estimate", "weight": 2},
    {"pattern": "timeline", "weight": 1},
    {"pattern": "resource", "weight": 1},
]

RISK_SIGNALS = [
    {"pattern": "maybe", "message": "Contains tentative language that could hide scope ambiguity."},
    {"pattern": "etc", "message": "Uses open-ended phrasing that may expand scope later."},
    {"pattern": "as needed", "message": "Leaves implementation depth unspecified."},
    {"pattern": "future", "message": "Mentions future capability without release boundary."},
    {"pattern": "all", "message": "May imply very broad coverage without clear constraints."},
]

CATEGORY_EFFORT_MULTIPLIERS = {
    "ai": 1.3,
    "integrations": 1.25,
    "security": 1.2,
    "performance": 1.15,
    "core-platform": 1.1,
    "reporting": 1.05,
    "ui": 1.0,
}

DEFAULT_STORY_POINT_HOURS = 6
