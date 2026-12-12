import datetime as dt
from decimal import Decimal

from helpers import D, cfg, exp, rec

from recon.classify import classify, find_duplicates, net_reversals
from recon.config import Side
from recon.ingest import read_rows, store_raw
from recon.match import run_matching
from recon.normalize import Prep, normalize
from recon.validate import validate

AS_OF = dt.date(2026, 6, 30)


def labels(expected, actual, c=None, as_of=AS_OF):
    c = c or cfg()
    E = {r.record_id: r for r in expected}
    A = {r.record_id: r for r in actual}
    rev, rest = net_reversals(actual)
    dups, rest = find_duplicates(rest, c.classify.duplicate_keys)
    m, ue, ua = run_matching(expected, rest, c.match)
    return {f.record_id: (f.label, f.match_pass) for f in classify(m, ue, ua, rev, dups, E, A, c, as_of)}


def test_store_raw_is_idempotent(tmp_path):
    f = tmp_path / "x.csv"
    f.write_text("id,amt\n1,2.00\n")
    a, b = store_raw(f, tmp_path / "s"), store_raw(f, tmp_path / "s")
    assert a == b and len((tmp_path / "s" / "manifest.jsonl").read_text().splitlines()) == 1
    assert list(read_rows(tmp_path / "s" / "raw" / f"{a['sha256']}.csv"))[0]["amt"] == "2.00"


def test_xlsx_numbers_never_reach_money_as_floats(tmp_path):
    from openpyxl import Workbook
    wb = Workbook()
    wb.active.append(["id", "party", "code", "dt", "paid"])
    wb.active.append([1, "P", 99213.0, "2026-03-01", 10.1])
    wb.save(tmp_path / "a.xlsx")
    side = Side(file="a.xlsx", map={"record_id": "id", "party": "party", "item_code": "code", "date": "dt", "amount": "paid"})
    recs, q = normalize(read_rows(tmp_path / "a.xlsx"), side, "actual", "a.xlsx", Prep(side, cfg()))
    assert not q and recs[0].amount == Decimal("10.10") and recs[0].item_code == "99213"


def test_bad_rows_are_quarantined_with_reason():
    side = Side(file="a.csv", map={"record_id": "id", "party": "party", "item_code": "code", "date": "dt", "amount": "paid"})
    rows = [{"id": "1", "party": "", "code": "x", "dt": "2026-03-01", "paid": "1", "_row": "2"},
            {"id": "2", "party": "p", "code": "x", "dt": "03/01/2026", "paid": "1", "_row": "3"},
            {"id": "3", "party": "p", "code": "x", "dt": "2026-03-01", "paid": "abc", "_row": "4"}]
    recs, q = normalize(rows, side, "actual", "a.csv", Prep(side, cfg()))
    assert not recs and [x["raw_ref"] for x in q] == ["a.csv:2", "a.csv:3", "a.csv:4"]
    assert all(x["reason"] for x in q)


def test_validate_duplicate_id_and_future_date():
    good, q = validate([rec("a", amount="1"), rec("a", amount="2"), rec("b", amount="1", date=dt.date(2027, 1, 1))], AS_OF)
    assert [r.record_id for r in good] == ["a"] and len(q) == 2


def test_exact_tolerance_and_short_pay():
    e = [exp("e1", "100.00"), exp("e2", "50.00", item="99214"), exp("e3", "80.00", item="87880")]
    a = [rec("a1", amount="100.00"), rec("a2", amount="49.50", item="99214"), rec("a3", amount="60.00", item="87880")]
    got = labels(e, a)
    assert got["a1"] == ("within_tolerance", "pass1_exact")
    assert got["a2"] == ("within_tolerance", "pass2_tolerance")
    assert got["a3"] == ("short_pay", "pass4_key")


def test_tie_is_broken_deterministically():
    e = [exp("e2", "100.00"), exp("e1", "100.00")]
    a = [rec("a1", amount="100.50")]
    m, _, _ = run_matching(e, a, cfg().match)
    assert m[0].expected_ids == ("e1",)


def test_one_to_many_both_directions_including_a_split_across_dates():
    e = [exp("e1", "30.00", group="g1", item="x"), exp("e2", "20.00", group="g1", item="y"), exp("e3", "90.00", group="g2", item="z")]
    a = [rec("a1", amount="50.00", group="g1", item="batch"),          # one summary line pays two items
         rec("a2", amount="40.00", group="g2", item="z"), rec("a3", amount="50.00", group="g2", item="z", date=D + dt.timedelta(days=9))]
    got = labels(e, a)
    assert got["a1"] == ("within_tolerance", "pass3_group")
    assert got["a3"] == ("timing", "pass3_group")   # split payment; second part 9 days late; anchored on the latest part


def test_reversal_and_repost_are_not_duplicates():
    e = [exp("e1", "100.00", ref="c1:1")]
    a = [rec("a1", amount="100.00", ref="c1:1"), rec("a2", amount="-100.00", ref="c1:1"), rec("a3", amount="100.00", ref="c1:1")]
    got = labels(e, a)
    assert got["a2"][0] == "reversal" and got["a3"][0] == "within_tolerance" and "duplicate" not in {v[0] for v in got.values()}


def test_duplicate_payment_flagged_and_does_not_consume_expected():
    e = [exp("e1", "100.00", ref="c1:1")]
    a = [rec("a1", amount="100.00", ref="c1:1"), rec("a2", amount="100.00", ref="c1:1")]
    got = labels(e, a)
    assert got["a1"][0] == "within_tolerance" and got["a2"][0] == "duplicate"


def test_contractual_zero_pay_is_not_a_denial():
    e = [exp("e1", "100.00", ref="r1"), exp("e2", "100.00", ref="r2")]
    a = [rec("a1", amount="0.00", ref="r1", codes=["CO-197"]), rec("a2", amount="0.00", ref="r2", codes=["CO-45", "PR-1"], other="100.00")]
    got = labels(e, a)
    assert got["a1"][0] == "denial" and got["a2"][0] == "within_tolerance"


def test_timing_pending_missing():
    e = [exp("e1", "100.00", ref="r1"), exp("e2", "10.00", item="old", date=dt.date(2026, 1, 5)), exp("e3", "10.00", item="new", date=dt.date(2026, 6, 20))]
    a = [rec("a1", amount="100.00", ref="r1", date=D + dt.timedelta(days=8)), rec("a9", amount="5.00", item="nothing")]
    got = labels(e, a)
    assert got["a1"][0] == "timing" and got["e2"][0] == "missing_actual" and got["e3"][0] == "pending"
    assert got["a9"][0] == "missing_expected"
