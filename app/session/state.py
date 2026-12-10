from dataclasses import dataclass, field


@dataclass
class Account:
    account_id: str
    customer_id: str
    balance: int


@dataclass
class Session:
    session_id: str
    config: dict
    accounts: dict[str, Account] = field(default_factory=dict)

    @classmethod
    def from_start(cls, event: dict) -> "Session":
        cfg = event["config"]
        s = cls(session_id=event["session_id"], config=cfg)
        for a in cfg["accounts"]:
            s.accounts[a["account_id"]] = Account(a["account_id"], a["customer_id"], a["balance"])
        return s
