from app.features import FactContext
from app.timeutil import parse_ts
from tests.helpers import CUSTOMER, ev, transfer, ts

OTHER = dict(CUSTOMER, id="C-2")


def ctx(history, current, balance=100000, fraud=()):
    return FactContext(current, parse_ts(current["ts"]), history,
                       [parse_ts(e["ts"]) for e in history], balance, set(fraud))


def login(seq, minute, success=False, customer=None, device="D-1"):
    return ev("LOGIN", seq, minute, customer=customer, device_id=device, geo="Dhaka", success=success)


def cashout(seq, minute, amount=1000, agent="AG-1", memo=None, account="A-1", customer=None, device=None):
    e = ev("MFS_CASHOUT", seq, minute, customer=customer, account_id=account, amount=amount, agent_id=agent, geo="Dhaka")
    if memo is not None:
        e["memo"] = memo
    if device:
        e["device_id"] = device
    return e


def card(seq, minute, amount=50, card_id="K-1", account="A-1"):
    return ev("CARD_TXN", seq, minute, account_id=account, amount=amount, card_id=card_id,
              merchant={"id": "M-1", "category": "GROCERY", "country": "BD"}, entry_mode="ONLINE")


def bill(seq, minute, amount=500):
    return ev("BILL_PAY", seq, minute, account_id="A-1", amount=amount, biller_category="GAS")


def test_failed_logins_window_inclusive():
    h = [login(2, 0), login(3, 1), login(4, 10, success=True), login(5, 20, customer=OTHER), login(6, 30)]
    c = ctx(h, transfer(7, 46))
    assert c.get("f.failed_logins_45m") == 2      # minute 1 and 30 (0 is 46 min before)
    c = ctx(h, transfer(7, 45))
    assert c.get("f.failed_logins_45m") == 3      # boundary included
    assert c.get("f.failed_25m") == 1
    assert c.get("f.mins_since_fail") == 15
    assert c.get("f.mins_since_login") == 35


def test_out_count_excludes_current_and_counts_all_kinds():
    h = [transfer(2, 0), cashout(3, 2), card(4, 3), bill(5, 4), transfer(6, 5, account="A-2")]
    c = ctx(h, transfer(7, 10))
    assert c.get("f.out_count_10m") == 4
    assert c.get("f.out_cnt_60m") == 4
    assert c.get("f.out_sum_30m") == 1000 + 1000 + 50 + 500
    assert c.get("f.out_sum_30m_inc") == 1000 + 1000 + 50 + 500 + 1000
    assert c.get("f.mins_since_out") == 6
    assert c.get("f.bills_20m") == 1
    assert c.get("f.tr_max_60m") == 1000


def test_empty_history_values():
    c = ctx([], transfer(2, 0, amount=500))
    assert c.get("f.out_count_10m") == 0
    assert c.get("f.out_sum_30m_inc") == 500
    assert c.get("f.tr_max_60m") is None
    assert c.get("f.mins_since_sim_swap") is None
    assert c.get("f.last_memo") is None
    assert c.get("f.senders_15m") == 1
    assert c.get("f.payers_60m") == 0


def test_mins_since_floor():
    h = [ev("SIM_SWAP", 2, 0)]
    cur = transfer(3, 15)
    cur["ts"] = "2026-12-10T22:15:59+06:00"
    assert ctx(h, cur).get("f.mins_since_sim_swap") == 15
    other = [ev("SIM_SWAP", 2, 0, customer=OTHER)]
    assert ctx(other, cur).get("f.mins_since_sim_swap") is None


def test_memo_features():
    h = [transfer(2, 0, memo="first"), cashout(3, 1, memo="cash memo"), transfer(4, 2, memo=None)]
    c = ctx(h, transfer(5, 3))
    assert c.get("f.last_memo") is None            # latest transfer has null memo
    assert c.get("f.last_out_memo") is None        # latest of both is the transfer at seq 4
    h = [transfer(2, 0, memo="first"), cashout(3, 1, memo="cash memo")]
    c = ctx(h, transfer(4, 3))
    assert c.get("f.last_memo") == "first"
    assert c.get("f.last_out_memo") == "cash memo"


def test_cashout_features():
    h = [cashout(2, 0, agent="AG-1", amount=3000), cashout(3, 5, agent="AG-2", amount=7000),
         cashout(4, 6, agent="AG-1"), cashout(5, 7, agent="AG-9", account="A-2", customer=OTHER)]
    cur = cashout(6, 10, agent="AG-3")
    c = ctx(h, cur)
    assert c.get("f.agents_90m") == 3              # AG-1, AG-2 + current AG-3
    assert c.get("f.cashouts_10m") == 3
    assert c.get("f.cash_count_60m") == 3
    assert c.get("f.cash_max_45m") == 7000


def test_card_features():
    h = [card(2, 0, 20), card(3, 1, 100), card(4, 2, 150), card(5, 3, 30, card_id="K-2")]
    cur = card(6, 5, 5000)
    c = ctx(h, cur)
    assert c.get("f.card_cnt_5m") == 3
    assert c.get("f.small_card_10m") == 2
    assert c.get("f.card_max_30m") == 150
    assert c.get("f.card_max_120m") == 5000
    assert c.get("f.card_30m") == 3
    assert c.get("f.dev_big_60m") is None          # card payments carry no device


def test_payee_features():
    other_tr = transfer(3, 1, account="A-2", cp="X-9", customer=OTHER)
    h = [transfer(2, 0, cp="X-9"), other_tr, transfer(4, 2, cp="X-9"), transfer(5, 3, cp="X-1")]
    cur = transfer(6, 5, cp="X-9", account="A-3", customer=dict(CUSTOMER, id="C-3"))
    c = ctx(h, cur)
    assert c.get("f.payers_60m") == 2
    assert c.get("f.senders_to_cp_60m") == 3
    assert c.get("f.cp_senders_30m") == 3
    assert c.get("f.senders_15m") == 3


def test_device_features():
    h = [login(2, 0, device="D-7"), login(3, 1, customer=OTHER, device="D-7", success=True),
         transfer(4, 2, amount=15000, device_id="D-7"), cashout(5, 3, amount=20000, device="D-7"),
         transfer(6, 4, amount=500, device_id="D-7"), login(7, 5, device="D-8")]
    cur = transfer(8, 10, device_id="D-7")
    c = ctx(h, cur)
    assert c.get("f.dev_fail_30m") == 1
    assert c.get("f.dev_people_60m") == 2
    assert c.get("f.dev_big_60m") == 2
    assert c.get("f.devices_60m") == 2
    h2 = [login(2, 0, device="D-7"), login(3, 1, device="D-8"), login(4, 2, device="D-7")]
    assert ctx(h2, cur).get("f.devices_60m") == 2


def test_new_payee_sum_and_cust_amt():
    h = [transfer(2, 0, amount=1000), transfer(3, 1, amount=2000, first_seen="2026-01-01"),
         login(4, 2), transfer(5, 3, amount=4000)]
    c = ctx(h, transfer(6, 5))
    assert c.get("f.out_new_sum_90m") == 5000
    assert c.get("f.cust_amt_60m") == 7000


def test_device_change_and_reset():
    h = [ev("DEVICE_CHANGE", 2, 0, old_device_id="D-1", new_device_id="D-2"),
         ev("PASSWORD_RESET", 3, 3, device_id="D-2", method="CALL_CENTER"),
         ev("DEVICE_CHANGE", 4, 5, old_device_id="D-2", new_device_id="D-3")]
    c = ctx(h, transfer(5, 20))
    assert c.get("f.new_device") == "D-3"
    assert c.get("f.mins_since_device_change") == 15
    assert c.get("f.last_reset_method") == "CALL_CENTER"
    assert c.get("f.mins_since_reset") == 17


def test_builtins():
    cur = transfer(2, 0, amount=45000, first_seen="2026-12-08", geo="Dhaka")
    cur["ts"] = "2026-12-11T00:30:00+06:00"
    c = ctx([], cur, balance=1234, fraud={"X-1"})
    assert c.get("account.balance") == 1234
    assert c.get("txn.hour") == 0
    assert c.get("txn.geo_is_home") is True
    assert c.get("txn.amount_pct_of_monthly_avg") == 150
    assert c.get("counterparty.is_new") is False
    assert c.get("counterparty.first_seen_days") == 3
    assert c.get("counterparty.confirmed_fraud") is True
    assert c.get("counterparty.mins_since_beneficiary_add") is None
    assert c.get("event.customer.segment") == "SALARIED"
    assert c.get("event.memo") is None


def test_builtins_on_other_events():
    cust = dict(CUSTOMER, avg_monthly_out=0)
    cur = ev("BILL_PAY", 2, 0, customer=cust, account_id="A-1", amount=7, biller_category="GAS")
    c = ctx([], cur)
    assert c.get("txn.geo_is_home") is None
    assert c.get("counterparty.is_new") is None
    assert c.get("counterparty.confirmed_fraud") is None
    assert c.get("txn.amount_pct_of_monthly_avg") == 700


def test_beneficiary_add():
    h = [ev("BENEFICIARY_ADD", 2, 0, beneficiary={"account_id": "X-1", "bank": "B", "name": "N"}),
         ev("BENEFICIARY_ADD", 3, 5, beneficiary={"account_id": "X-2", "bank": "B", "name": "N"})]
    assert ctx(h, transfer(4, 12, cp="X-1")).get("counterparty.mins_since_beneficiary_add") == 12
    assert ctx(h, transfer(4, 12, cp="X-3")).get("counterparty.mins_since_beneficiary_add") is None
