"""Keyword table: every feature and built-in fact a rule may read."""
from dataclasses import dataclass

TRANSFER, CASHOUT, CARD, BILL = "TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"
LOGIN, SIM, RESET, DEVCHG = "LOGIN", "SIM_SWAP", "PASSWORD_RESET", "DEVICE_CHANGE"
OUT = frozenset({TRANSFER, CASHOUT, CARD, BILL})


@dataclass(frozen=True)
class Feature:
    agg: str                 # count | sum | max | distinct | since | last
    kinds: frozenset
    key: str                 # account | customer | card | device | payee
    window: int | None = None
    include_current: bool = False
    filter: str | None = None   # fail | success | big | small | newpayee
    field: str | None = None    # value read by distinct / last


def _f(agg, kinds, key, window=None, inc=False, filter=None, field=None):
    return Feature(agg, frozenset(kinds), key, window, inc, filter, field)


FEATURES: dict[str, Feature] = {
    "f.agents_90m": _f("distinct", {CASHOUT}, "account", 90, inc=True, field="agent_id"),
    "f.bills_20m": _f("count", {BILL}, "account", 20),
    "f.card_30m": _f("count", {CARD}, "card", 30),
    "f.card_cnt_5m": _f("count", {CARD}, "card", 5),
    "f.card_count_10m": _f("count", {CARD}, "card", 10),
    "f.card_max_120m": _f("max", {CARD}, "card", 120, inc=True),
    "f.card_max_30m": _f("max", {CARD}, "card", 30),
    "f.card_txn_15m": _f("count", {CARD}, "card", 15),
    "f.cash_count_60m": _f("count", {CASHOUT}, "customer", 60),
    "f.cash_max_45m": _f("max", {CASHOUT}, "account", 45),
    "f.cashouts_10m": _f("count", {CASHOUT}, "account", 10),
    "f.cp_senders_30m": _f("distinct", {TRANSFER}, "payee", 30, inc=True, field="account_id"),
    "f.cust_amt_60m": _f("sum", {TRANSFER, LOGIN}, "customer", 60),
    "f.dev_big_60m": _f("count", {TRANSFER, CASHOUT}, "device", 60, filter="big"),
    "f.dev_fail_30m": _f("count", {LOGIN}, "device", 30, filter="fail"),
    "f.dev_people_60m": _f("distinct", {LOGIN, TRANSFER}, "device", 60, field="customer.id"),
    "f.devices_60m": _f("distinct", {LOGIN}, "customer", 60, field="device_id"),
    "f.failed_25m": _f("count", {LOGIN}, "customer", 25, filter="fail"),
    "f.last_memo": _f("last", {TRANSFER}, "account", field="memo"),
    "f.last_out_memo": _f("last", {TRANSFER, CASHOUT}, "account", field="memo"),
    "f.last_reset_method": _f("last", {RESET}, "customer", field="method"),
    "f.mins_since_device_change": _f("since", {DEVCHG}, "customer"),
    "f.mins_since_fail": _f("since", {LOGIN}, "customer", filter="fail"),
    "f.mins_since_login": _f("since", {LOGIN}, "customer", filter="success"),
    "f.mins_since_out": _f("since", OUT, "account"),
    "f.mins_since_reset": _f("since", {RESET}, "customer"),
    "f.mins_since_sim_swap": _f("since", {SIM}, "customer"),
    "f.new_device": _f("last", {DEVCHG}, "customer", field="new_device_id"),
    "f.out_cnt_60m": _f("count", OUT, "account", 60),
    "f.out_new_sum_90m": _f("sum", {TRANSFER}, "account", 90, filter="newpayee"),
    "f.out_sum_30m_inc": _f("sum", OUT, "account", 30, inc=True),
    "f.payers_60m": _f("distinct", {TRANSFER}, "payee", 60, field="account_id"),
    "f.senders_15m": _f("distinct", {TRANSFER}, "payee", 15, inc=True, field="account_id"),
    "f.senders_to_cp_60m": _f("distinct", {TRANSFER}, "payee", 60, inc=True, field="account_id"),
    "f.small_card_10m": _f("count", {CARD}, "card", 10, filter="small"),
    "f.tr_max_60m": _f("max", {TRANSFER}, "account", 60),
}
for _n in (20, 30, 45, 60):
    FEATURES[f"f.failed_logins_{_n}m"] = _f("count", {LOGIN}, "customer", _n, filter="fail")
for _n in (10, 15, 20, 25, 30):
    FEATURES[f"f.out_count_{_n}m"] = _f("count", OUT, "account", _n)
for _n in (15, 30, 60, 90):
    FEATURES[f"f.out_sum_{_n}m"] = _f("sum", OUT, "account", _n)

BUILTINS = {
    "account.balance", "txn.hour", "txn.geo_is_home", "txn.amount_pct_of_monthly_avg",
    "counterparty.is_new", "counterparty.first_seen_days", "counterparty.confirmed_fraud",
    "counterparty.mins_since_beneficiary_add",
}

EVENT_FIELDS = {
    "event.type", "event.amount", "event.account_id", "event.customer.id", "event.customer.segment",
    "event.customer.age_band", "event.customer.account_age_days", "event.customer.last_active_days",
    "event.customer.avg_monthly_out", "event.customer.home_geo", "event.geo", "event.device_id",
    "event.rail", "event.memo", "event.counterparty.account_id", "event.counterparty.bank",
    "event.counterparty.name", "event.counterparty.first_seen", "event.agent_id", "event.card_id",
    "event.merchant.id", "event.merchant.category", "event.merchant.country", "event.entry_mode",
    "event.biller_category", "event.source", "event.source_country", "event.success",
    "event.old_device_id", "event.new_device_id", "event.method", "event.beneficiary.account_id",
    "event.beneficiary.bank", "event.beneficiary.name", "event.ref_seq", "event.verdict",
}


def is_known(fact: str) -> bool:
    return fact in FEATURES or fact in BUILTINS or fact in EVENT_FIELDS
