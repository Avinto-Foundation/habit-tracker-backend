"""Every badge there is, and the numbers for points and levels.

Badges live here in code (not in the database), so the list is the same everywhere
and adding one is a one-line change. Only *earned* badges are saved (UserBadge).
"""

from dataclasses import dataclass

POINTS_PER_CHECKIN = 10
POINTS_PER_CHALLENGE = 50

# The points needed for each level: level 1 at 0, level 2 at 100, ... level 10 at 10,000.
LEVELS = [0, 100, 250, 500, 1000, 2000, 3500, 5000, 7500, 10000]

# Streak badges (in days; "times per week" habits count weeks and have their own badge).
ON_FIRE_DAYS = 7
UNSTOPPABLE_DAYS = 30
CENTURY_DAYS = 100
WEEK_WARRIOR_WEEKS = 4
HABIT_BUILDER_CHECKINS = 50
CHEERLEADER_REACTIONS = 10


@dataclass(frozen=True)
class Badge:
    key: str
    name: str
    icon: str
    description: str  # how to earn it


FIRST_STEP = "first_step"
ON_FIRE = "on_fire"
UNSTOPPABLE = "unstoppable"
CENTURY = "century"
WEEK_WARRIOR = "week_warrior"
HABIT_BUILDER = "habit_builder"
FRIENDLY = "friendly"
SQUAD_UP = "squad_up"
CHEERLEADER = "cheerleader"
CHALLENGER = "challenger"
CODER = "coder"

BADGES = [
    Badge(FIRST_STEP, "First step", "🌱", "Check in for the first time."),
    Badge(ON_FIRE, "On fire", "🔥", f"Reach a {ON_FIRE_DAYS}-day streak on a habit."),
    Badge(UNSTOPPABLE, "Unstoppable", "⚡", f"Reach a {UNSTOPPABLE_DAYS}-day streak."),
    Badge(CENTURY, "Century", "💯", f"Reach a {CENTURY_DAYS}-day streak."),
    Badge(
        WEEK_WARRIOR,
        "Week warrior",
        "📅",
        f"Meet a 'times per week' habit's goal {WEEK_WARRIOR_WEEKS} weeks in a row.",
    ),
    Badge(HABIT_BUILDER, "Habit builder", "🏗️", f"Check in {HABIT_BUILDER_CHECKINS} times in total."),
    Badge(FRIENDLY, "Friendly", "🤝", "Make your first friend."),
    Badge(SQUAD_UP, "Squad up", "👥", "Create or join a squad."),
    Badge(
        CHEERLEADER,
        "Cheerleader",
        "📣",
        f"React to friends' check-ins {CHEERLEADER_REACTIONS} times.",
    ),
    Badge(CHALLENGER, "Challenger", "🏆", "Complete a squad challenge."),
    Badge(CODER, "Coder", "💻", "Get a check-in from a GitHub push."),
]

BY_KEY = {badge.key: badge for badge in BADGES}
CHOICES = [(badge.key, badge.name) for badge in BADGES]


def level_info(points: int) -> dict:
    """The level for `points`, where it started and where the next one starts
    (None at the top level)."""
    level = sum(1 for needed in LEVELS if points >= needed)
    return {
        "points": points,
        "level": level,
        "level_points": LEVELS[level - 1],
        "next_level_points": LEVELS[level] if level < len(LEVELS) else None,
    }
