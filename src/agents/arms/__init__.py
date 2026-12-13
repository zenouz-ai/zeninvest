"""Control arms. Rules decisions are ``RulesPolicy``, shared with the backtest."""

from src.agents.arms.policy import RulesPolicy
from src.agents.arms.rules_arm import decide, rules_policy

__all__ = ["RulesPolicy", "decide", "rules_policy"]
