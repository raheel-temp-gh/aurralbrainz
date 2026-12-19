from datetime import date, timedelta
from pathlib import Path

import duckdb


def reduce_recent(con: duckdb.DuckDBPyConnection, source: Path, target: Path, today: date) -> None:
    temporary = target.with_suffix(".part")
    rows, = con.execute("""
        COPY (
            SELECT DISTINCT listened_at::DATE AS day, try_cast(recording_mbid AS UUID) AS recording, user_id
            FROM read_parquet(?)
            WHERE listened_at >= ? AND listened_at < ? AND recording IS NOT NULL AND user_id IS NOT NULL
        ) TO ? (FORMAT parquet)
    """, [str(source), today - timedelta(days=28), today + timedelta(days=1), str(temporary)]).fetchone()
    if rows:
        temporary.replace(target)
    else:
        temporary.unlink()


def weekly_audience(con: duckdb.DuckDBPyConnection, folder: Path, today: date) -> date | None:
    con.execute("CREATE OR REPLACE TEMP TABLE audience (recording UUID, current_week BIGINT, prior_week BIGINT)")
    if not any(folder.glob("*.parquet")):
        return None
    files = str(folder / "*.parquet")
    days = con.execute("""
        SELECT day, count(*) FROM read_parquet(?) WHERE day BETWEEN ? AND ?
        GROUP BY day ORDER BY day DESC
    """, [files, today - timedelta(days=20), today]).fetchall()
    if len(days) < 13:
        return None
    end = days[0][0]
    if (today - end).days > 5:
        return None
    window = [(day, n) for day, n in days if end - timedelta(days=14) <= day < end]
    if len(window) < 12:
        return None
    counts = sorted(n for _, n in window)
    median = counts[len(counts) // 2]
    healthy = [day for day, n in window if n >= median * 0.3]
    boundary = end - timedelta(days=7)
    current_days = [day for day in healthy if day >= boundary]
    prior_days = [day for day in healthy if day < boundary]
    if len(current_days) < 5 or len(prior_days) < 5 or len(healthy) < 12:
        return None
    con.execute("""
        INSERT INTO audience
        SELECT recording, count(DISTINCT user_id) FILTER (WHERE day >= $boundary) AS current_week,
               count(DISTINCT user_id) FILTER (WHERE day < $boundary) AS prior_week
        FROM read_parquet($files)
        WHERE day IN (SELECT unnest($healthy::DATE[]))
        GROUP BY recording HAVING current_week >= 5
    """, {"files": files, "boundary": boundary, "healthy": healthy})
    return end - timedelta(days=1)
