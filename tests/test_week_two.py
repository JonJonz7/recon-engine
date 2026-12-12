"""Week two features: 835 adapter, aliases, exclusions, effective-dated rates, new matching rules, monitor."""
import datetime as dt
from decimal import Decimal

from helpers import D, cfg, exp, rec

from recon.adapters.x12_835 import balance_errors, parse
from recon.classify import classify, find_duplicates, net_reversals
from recon.config import Side
from recon.match import run_matching
from recon.monitor import detect
from recon.normalize import Prep, load_rates, normalize

AS_OF = dt.date(2026, 6, 30)


def isa(comp=":"):
    s = f"ISA*00*{'':10}*00*{'':10}*ZZ*{'PAYER':<15}*ZZ*{'CLINIC':<15}*260301*0800*^*00501*000000001*0*P*{comp}"
    assert len(s) == 105
    return s


def x12(body, comp=":", term="~\n"):
    segs = [isa(comp), "GS*HP*P*C*20260301*0800*1*X*005010X221A1", "ST*835*0001",
            "BPR*I*150.00*C*ACH*CCP*01*1*DA*1*1**01*1*DA*1*20260301", "TRN*1*TRN001*1", "N1*PR*ACME HEALTH", *body,
            "SE*9*0001", "GE*1*1", "IEA*1*000000001"]
    return term.join(segs) + term


BODY = ["CLP*CLM-1*1*300*100*20*CI*X1", "SVC*HC>99213>25*300*100**1", "DTM*472*20260215", "CAS*CO*45*180",
        "CAS*PR*3*20", "REF*6R*LC1",
        "CLP*CLM-1*22*-300*-100*-20*CI*X1", "SVC*HC>99213>25*-300*-100**1", "DTM*472*20260215", "CAS*CO*45*-180", "CAS*PR*3*-20",
        "CLP*CLM-1*1*300*150*0*CI*X1", "SVC*HC>99213*300*150**1", "DTM*472*20260215", "CAS*CO*45*150",
        "PLB*1*20260301*WO>CLM-9*0"]


def test_835_parses_any_separator_and_keeps_ids_unique():
    for comp, term in ((">", "~\n"), (">", "~")):
        t = parse(x12(BODY, comp, term))
        ids = [ln["remit_line_id"] for ln in t["lines"]]
        assert ids == ["TRN001:CLM-1:1:1", "TRN001:CLM-1:2:1", "TRN001:CLM-1:3:1"]   # reversal and repost differ
        assert t["lines"][0]["cpt"] == "99213" and t["lines"][0]["modifiers"] == "25"
        assert t["lines"][0]["adj_codes"] == "CO-45;PR-3" and t["lines"][0]["patient_resp"] == "20"
        assert t["lines"][0]["line_control"] == "LC1" and t["lines"][0]["pay_date"] == "2026-03-01"
        assert t["payments"][0]["payer_name"] == "ACME HEALTH"


def test_835_balance_rule():
    assert balance_errors(x12(BODY, ">")) == []
    assert balance_errors(x12(BODY[:-1] + ["PLB*1*20260301*WO>CLM-9*10"], ">"))


def test_835_claim_without_service_lines_becomes_a_claim_level_row():
    t = parse(x12(["CLP*CLM-2*1*300*150*0*CI*X2", "DTM*232*20260210", "CAS*CO*45*150"]))
    assert t["lines"][0]["cpt"] == "CLAIM" and t["lines"][0]["service_date"] == "2026-02-10"


def side(**kw):
    base = dict(file="a.csv", map={"record_id": "id", "party": "payer", "item_code": "code", "date": "dt", "amount": "amt"})
    return Side(**{**base, **kw})


def rows(*rs):
    return [{**r, "_row": str(i)} for i, r in enumerate(rs, 2)]


def test_aliases_cleaners_exclusions_and_date_formats(tmp_path):
    (tmp_path / "al.csv").write_text("raw,canonical\nAcme Health,acme\nACME HLTH PLAN,acme\n")
    c = cfg()
    c.base_dir = tmp_path
    s = side(aliases={"party": "al.csv"}, exclude=[{"column": "payer", "equals": ["self pay"]}],
             clean={"item_code": [{"regex_sub": ["-.*$", ""]}]}, date_formats=["%Y-%m-%d", "%m/%d/%Y"])
    prep = Prep(s, c)
    recs, q = normalize(rows({"id": "1", "payer": " ACME  hlth plan", "code": "99213-25", "dt": "3/1/2026", "amt": "$1,000.00"},
                             {"id": "2", "payer": "SELF PAY", "code": "x", "dt": "2026-03-01", "amt": "1"},
                             {"id": "3", "payer": "Acme Hlth Pln", "code": "x", "dt": "2026-03-01", "amt": "1"}),
                        s, "actual", "a.csv", prep)
    assert [(r.party, r.item_code, r.date, r.amount) for r in recs] == [("acme", "99213", D, Decimal("1000.00"))]
    assert prep.excluded == 1 and "alias" in q[0]["reason"]


def test_effective_dated_rate_table():
    s = side(map={"record_id": "id", "party": "payer", "item_code": "code", "date": "dt", "units": "u"},
             rate_table={"file": "r.csv", "keys": {"party": "payer", "item_code": "code"}, "rate_column": "rate",
                         "effective_from": "from", "effective_to": "to"})
    prep = Prep(s, cfg())
    rates = load_rates([{"payer": "P", "code": "X", "rate": "10.00", "from": "2026-01-01", "to": "2026-03-31"},
                        {"payer": "P", "code": "X", "rate": "12.00", "from": "2026-04-01", "to": ""}], s.rate_table, prep)
    recs, q = normalize(rows({"id": "1", "payer": "p", "code": "x", "dt": "2026-03-31", "u": "2"},
                             {"id": "2", "payer": "p", "code": "x", "dt": "2026-04-01", "u": "1"},
                             {"id": "3", "payer": "p", "code": "x", "dt": "2025-12-31", "u": "1"}), s, "expected", "e.csv", prep, rates)
    assert [r.expected_amount for r in recs] == [Decimal("20.00"), Decimal("12.00")]
    assert "no rate" in q[0]["reason"]


def labels(expected, actual, c=None):
    c = c or cfg()
    E, A = {r.record_id: r for r in expected}, {r.record_id: r for r in actual}
    rev, rest = net_reversals(actual)
    dups, rest = find_duplicates(rest, c.classify.duplicate_keys)
    m, ue, ua = run_matching(expected, rest, c.match)
    return {f.record_id: (f.label, f.match_pass) for f in classify(m, ue, ua, rev, dups, E, A, c, AS_OF)}


def test_denial_then_paid_appeal_is_judged_on_the_total():
    e = [exp("e1", "100.00", ref="r1")]
    a = [rec("a1", amount="0.00", ref="r1", codes=["CO-197"]), rec("a2", amount="100.00", ref="r1")]
    assert labels(e, a)["a2"] == ("within_tolerance", "pass0_reference")


def test_secondary_remit_without_reference_attaches():
    c = cfg(keys=["party", "group_key", "item_code"])
    e = [exp("e1", "100.00", group="c1")]
    a = [rec("a1", amount="100.00", group="c1"), rec("a2", amount="0.00", group="c1", codes=["CO-16"])]
    got = labels(e, a, c)
    assert got["a2"] == ("within_tolerance", "pass1_exact+attach") and "a1" not in got   # anchor = latest remit


def test_different_references_never_pair():
    e = [exp("e1", "100.00", ref="TRN1")]
    a = [rec("a1", amount="100.00", ref="TRN2")]
    got = labels(e, a)
    assert got["a1"][0] == "missing_expected" and got["e1"][0] == "missing_actual" or got["e1"][0] == "pending"


def test_only_a_summary_line_pays_for_several_items():
    c = cfg(keys=["party", "group_key", "item_code"])
    e = [exp("e1", "30.00", group="g", item="fsc"), exp("e2", "20.00", group="g", item="lift")]
    a = [rec("a1", amount="50.00", group="g", item="fsc")]          # coincidental sum: must not group
    assert labels(e, a, c)["a1"] == ("overpay", "pass4_key")
    a = [rec("a1", amount="40.00", group="g", item="claim")]        # claim-level payment, short
    assert labels(e, a, c)["a1"] == ("short_pay", "pass4b_summary")


def test_monitor_finds_a_shift_and_ignores_one_bad_week():
    c = cfg()
    from recon.config import Monitor
    m = Monitor(min_weeks=8, z=4, min_change=0.02, min_lines=1, consecutive=2)
    wk = [dt.date(2026, 1, 5) + dt.timedelta(weeks=i) for i in range(20)]
    ratios = [1.0, 1.001, .999, 1.0, 1.0, .9, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, .95, .948, .95, .949, .95, .95, .95, .95]
    alarms = detect({("p", "x"): [(w, r, 50) for w, r in zip(wk, ratios)]}, m)
    assert len(alarms) == 1 and alarms[0]["first_week"] == wk[12]
