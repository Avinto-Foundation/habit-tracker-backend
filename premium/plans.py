"""Premium plans and the free plan's limits (in code: they're product decisions)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Plan:
    key: str
    name: str
    amount: int  # whole rupees (NPR), eSewa test mode
    days: int


PLANS = {
    "monthly": Plan("monthly", "Monthly", 150, 30),
    "yearly": Plan("yearly", "Yearly", 1500, 365),
}
CHOICES = [(plan.key, plan.name) for plan in PLANS.values()]

# The free plan. Premium has no limits. People who already have more keep them:
# only adding more is blocked.
FREE_HABITS = 5  # active (not archived) habits
FREE_SQUADS = 2  # squads you created (own)
