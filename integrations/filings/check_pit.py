"""Exercise the actual filing search at synthetic observation times, without writing public tables.

Run on the host with python integrations/filings/check_pit.py. Filing and index
observations in August are hypothetical. They do not establish historical access.
"""

from contextlib import contextmanager
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import subprocess
import sys


KAKAO = "035720"
ORIGINAL = "20260814003797"
AMENDED = "20260819000055"
APPLE = "0000320193-26-000020"
FIRST_LOCAL_DAY = "2026-12-27"
PASSED = []


class FailedCheck(Exception):
    pass


def check(name, condition):
    if not condition:
        raise FailedCheck(name)
    PASSED.append(name)


@contextmanager
def readonly(con):
    # Use the same transaction mode as engine.execute, including when several
    # searches share one consistent view of the actively indexing database.
    with con.transaction(force_rollback=True):
        con.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        con.execute("SET LOCAL search_path = pg_temp, public")
        yield


def search(con, day, accession=None, **extra):
    import engine

    opts = dict(action="search", symbol=KAKAO, through=day, accession=accession,
                point_in_time=True, metric="any", unit="KRW", text="", limit=2)
    opts.update(extra)
    # Blank query exercises the PostgreSQL path without calling the text index.
    result = engine.execute(con, opts)
    if opts["point_in_time"] and result["matches"]:
        for hit in result["matches"]:
            if hit.get("insight") or any(str(f["filed"]) >= day for f in hit["facts"]):
                raise FailedCheck("late_filing_or_retrospective_insight")
    return result


def withheld(result):
    return result["withheld"] is True and not result["matches"]


def receipts(result):
    if result["withheld"]:
        raise FailedCheck("unexpected_withholding")
    return [match["facts"][0]["accession"] for match in result["matches"]]


def observe(con, seq, symbol, accession, at):
    # No sequence defaults or generated identities are copied from the ledger.
    inserted = con.execute("""
        INSERT INTO pg_temp.filing_seen(seq,job,release_id,recorded_at)
        SELECT %s,a.job,a.release_id,%s::timestamptz
        FROM public.market_active a JOIN public.filing f USING(release_id)
        WHERE f.symbol=%s AND f.accession=%s""", (seq, at, symbol, accession))
    check("fixture_" + symbol, inserted.rowcount == 1)


def verify(con):
    import evidence_db
    import market_db

    with readonly(con):
        state = con.execute("""
            SELECT (min(recorded_at) AT TIME ZONE 'Asia/Seoul')::date AS first_seen,
                   (current_timestamp AT TIME ZONE 'Asia/Seoul')::date AS today
            FROM public.filing_seen""").fetchone()
        check("real_first_observation", str(state["first_seen"]) == FIRST_LOCAL_DAY)
        check("real_cutoff_withheld", withheld(search(con, FIRST_LOCAL_DAY, AMENDED)))

    # PostgreSQL requires TEMP DDL before entering a read-only transaction.
    # Only these private, session-lifetime schemas are created. All rows below
    # are inserted inside the forced rollback, including the accounting vintage.
    con.execute("CREATE TEMP TABLE pg_temp.filing_seen (LIKE public.filing_seen)")
    con.execute("CREATE TEMP TABLE pg_temp.accounting_batch (LIKE public.accounting_batch)")
    with readonly(con):
        guard = con.execute("""
            SELECT current_setting('transaction_read_only')='on'
                AND 'filing_seen'::regclass='pg_temp.filing_seen'::regclass
                AND 'filing_seen'::regclass<>'public.filing_seen'::regclass
                AND 'accounting_batch'::regclass='pg_temp.accounting_batch'::regclass
                AND 'accounting_batch'::regclass<>'public.accounting_batch'::regclass AS safe""").fetchone()
        check("temporary_tables_only", guard["safe"])
        check("empty_ledger", withheld(search(con, "2026-08-20", AMENDED)))
        observe(con, 1, KAKAO, ORIGINAL, "2026-08-01 00:00:00+09")
        observe(con, 2, "AAPL", APPLE, "2026-08-20 00:00:00+09")

        check("missing_cutoff", withheld(search(con, None)))
        check("before_snapshot", withheld(search(con, "2026-07-31")))
        check("first_observation_at_midnight", withheld(search(con, "2026-08-01")))
        check("day_after_first_observation", bool(receipts(search(con, "2026-08-02"))))
        future = (state["today"] + timedelta(days=1)).isoformat()
        check("future_day", withheld(search(con, future)))
        window = dict(point_in_time=True, through="2026-08-20")
        check("seoul_midnight", evidence_db.validate_window(con, window) is None
              and window["_cutoff"] == datetime.fromisoformat("2026-08-20T00:00:00+09:00"))
        check("first_filing_day", not receipts(search(con, "2026-08-14", ORIGINAL)))
        first = search(con, "2026-08-15", ORIGINAL)
        check("first_filing_visible", receipts(first) == [ORIGINAL]
              and first["matches"][0].get("amendment") is False
              and "previous" not in first["matches"][0])
        check("day_before_amendment", not receipts(search(con, "2026-08-18", AMENDED)))
        check("amendment_day", not receipts(search(con, "2026-08-19", AMENDED)))
        check("original_on_amendment_day", receipts(search(con, "2026-08-19", ORIGINAL)) == [ORIGINAL])
        after = search(con, "2026-08-20")
        check("both_receipts_retained", receipts(after) == [AMENDED, ORIGINAL])
        correction, initial = after["matches"]
        check("correction_points_backward", correction.get("amendment") is True
              and correction.get("previous") == ORIGINAL
              and correction.get("previous_filed") == date(2026, 8, 14)
              and initial.get("amendment") is False and not initial.get("previous"))
        check("no_retrospective_commentary", all(hit["insight"] is None for hit in after["matches"]))

        numeric = dict(metric="revenue", unit="KRW", period="quarter")
        check("no_restated_fact_backfill", not receipts(search(con, "2026-08-20", ORIGINAL, **numeric)))
        revenue = search(con, "2026-08-20", AMENDED, **numeric)
        check("amended_fact_visible", receipts(revenue) == [AMENDED])
        amount = revenue["matches"][0]["facts"][0]["amount"]
        at = search(con, "2026-08-20", AMENDED, minimum=str(amount), **numeric)
        above = search(con, "2026-08-20", AMENDED, minimum=str(amount + 1), **numeric)
        check("threshold_boundary", receipts(at) == [AMENDED] and not receipts(above))
        check("unit_mismatch", not receipts(search(con, "2026-08-20", AMENDED,
                                                  metric="revenue", unit="USD")))
        aliases = dict(symbol="000000", issuers=[correction["facts"][0]["issuer_id"]],
                       preferred=True, inferred=True)
        check("current_alias_excluded", not receipts(search(con, "2026-08-20", AMENDED, **aliases)))
        check("inclusive_retrospective_date", receipts(search(
            con, "2026-08-19", AMENDED, point_in_time=False)) == [AMENDED])

        sec = dict(symbol="AAPL", metric="revenue", unit="USD", period="quarter")
        check("prior_job_does_not_unlock_new_job", not receipts(search(con, "2026-08-19", APPLE, **sec)))
        check("same_day_observation_excluded", not receipts(search(con, "2026-08-20", APPLE, **sec)))
        us = search(con, "2026-08-21", APPLE, **sec)
        check("new_job_visible_following_day", receipts(us) == [APPLE])
        facts = us["matches"][0]["facts"]
        check("current_period_only", len(facts) == 1 and facts[0]["current_period"] is True)
        check("comparative_request_withheld", withheld(search(
            con, "2026-08-21", APPLE, include_comparatives=True, **sec)))
        retrospective = search(con, "2026-08-21", APPLE, include_comparatives=True,
                               point_in_time=False, **sec)
        check("comparative_exists_in_archive", receipts(retrospective) == [APPLE] and
              {f["current_period"] for f in retrospective["matches"][0]["facts"]} == {False, True})

        # Use one real batch, with only its observation time changed in pg_temp.
        status = con.execute("""
            INSERT INTO pg_temp.accounting_batch(batch,release_id,parser,indexed_at,receipts,passages)
            SELECT b.batch,b.release_id,b.parser,'2026-08-21 00:00:00+09'::timestamptz,b.receipts,b.passages
            FROM public.accounting_batch b JOIN pg_temp.filing_seen s USING(release_id)
            WHERE s.seq=1 ORDER BY b.indexed_at DESC,b.batch DESC LIMIT 1""")
        check("real_accounting_fixture", status.rowcount == 1)
        check("unindexed_accounting_hidden", not receipts(search(con, "2026-08-20", AMENDED, scope="audit")))
        check("same_day_accounting_hidden", not receipts(search(con, "2026-08-21", AMENDED, scope="audit")))
        account = search(con, "2026-08-22", AMENDED, scope="audit")
        check("accounting_visible_next_day", receipts(account) == [AMENDED])
        detail = account["matches"][0]["accounting"]
        check("later_text_comparison_withheld", detail["kind"] == "audit"
              and detail["change"] == "비교 보류" and "previous" not in detail
              and "previous_excerpt" not in detail)

    with readonly(con):
        rolled_back = con.execute("""
            SELECT NOT EXISTS (SELECT FROM pg_temp.filing_seen)
               AND NOT EXISTS (SELECT FROM pg_temp.accounting_batch) AS ok""").fetchone()
        check("fixture_rollback", rolled_back["ok"])


def inside():
    sys.path.insert(0, "/app")
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(host="ledger", dbname="research", user="filings", row_factory=dict_row,
                         password=Path("/run/secrets/ledger_password").read_text().strip(),
                         autocommit=True, connect_timeout=5) as con:
        con.execute("SET statement_timeout='4s'")
        con.execute("SET lock_timeout='750ms'")
        con.execute("SET idle_in_transaction_session_timeout='12s'")
        con.execute("SET max_parallel_workers_per_gather=0")
        verify(con)


def main():
    if sys.argv[0] == "-":
        result = {"simulation": True, "time_zone": "Asia/Seoul", "first_observed": FIRST_LOCAL_DAY}
        try:
            inside()
        except Exception as exc:
            # Never emit SQL, database rows, excerpts, connection strings or passwords.
            result["failed"] = str(exc) if isinstance(exc, FailedCheck) else type(exc).__name__
        result.update(passed=len(PASSED), checks=PASSED)
        print(json.dumps(result))
        return int("failed" in result)

    here = Path(__file__).resolve()
    home = Path(os.environ["LOCALAPPDATA"]) / "Tuna Farm/Filings"
    proc = subprocess.run(["docker", "compose", "run", "--rm", "--no-deps", "-T",
                           "--entrypoint", "python", "tool", "-I", "-B", "-X", "utf8", "-"],
                          cwd=here.parent, input=here.read_bytes(), capture_output=True,
                          env=dict(os.environ, FILINGS_HOME=home.as_posix()), timeout=60)
    try:
        result = json.loads(proc.stdout)
    except ValueError:
        print("PIT check failed to start in the local filings container.", file=sys.stderr)
        return 1
    print("가상 관측 시각으로 검증했습니다. 실제 과거 시점의 자료 보유를 의미하지 않습니다.")
    print(json.dumps(result))
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
