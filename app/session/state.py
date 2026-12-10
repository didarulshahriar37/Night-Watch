from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class Account:
    account_id: str
    customer_id: str
    balance: int          # available balance: credits - debits - open holds


@dataclass
class Hold:
    seq: int
    account_id: str
    amount: int
    receiver: str | None  # INTERNAL receiving account, credited on LEGIT
    open: bool = True


@dataclass
class Session:
    session_id: str
    config: dict
    accounts: dict[str, Account] = field(default_factory=dict)
    history: list[dict] = field(default_factory=list)
    history_ts: list[datetime] = field(default_factory=list)
    ruleset: Any = None                     # CompiledRuleset or None
    default: tuple = ("APPROVE", "NONE")
    holds: dict[int, Hold] = field(default_factory=dict)
    frozen: set = field(default_factory=set)
    fraud_payees: set = field(default_factory=set)
    hold_usage: dict = field(default_factory=dict)   # Dhaka hour bucket -> count
    decisions: dict[int, dict] = field(default_factory=dict)  # seq -> event of processed money events
    sequencer: Any = None

    @classmethod
    def from_start(cls, event: dict) -> "Session":
        cfg = event["config"]
        s = cls(session_id=event["session_id"], config=cfg)
        for a in cfg["accounts"]:
            s.accounts[a["account_id"]] = Account(a["account_id"], a["customer_id"], a["balance"])
        return s
