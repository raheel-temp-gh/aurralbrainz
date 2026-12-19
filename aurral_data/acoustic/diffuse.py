import argparse
import os
from pathlib import Path

import duckdb
import numpy as np
from scipy.sparse import csr_matrix

from acoustic import AUDIO_DIMS

ANCHOR_ALPHA = 0.80
DIFFUSION_STEPS = 2
MIN_EDGE_SCORE = 0.05
MIN_NEIGHBOR_WEIGHT = 0.15


def diffuse_audio(
    ab_moods_path: Path,
    related_edges_path: Path,
    output_path: Path,
    *,
    steps: int = DIFFUSION_STEPS,
    alpha: float = ANCHOR_ALPHA,
    min_edge_score: float = MIN_EDGE_SCORE,
    min_neighbor_weight: float = MIN_NEIGHBOR_WEIGHT,
) -> int:
    if not ab_moods_path.exists():
        raise FileNotFoundError(f"Missing AcousticBrainz parquet: {ab_moods_path}")
    tmp_dir = Path(os.environ.get("TMPDIR", str(output_path.parent)))
    tmp_dir.mkdir(parents=True, exist_ok=True)
    cols = ", ".join(AUDIO_DIMS)
    con = duckdb.connect(":memory:")
    con.execute("SET memory_limit = '5GB'")
    con.execute("SET threads = 4")
    con.execute("SET temp_directory = ?", [str(tmp_dir)])
    try:
        ab_total = int(con.execute("SELECT count(*) FROM read_parquet(?)", [str(ab_moods_path)]).fetchone()[0])
        if ab_total == 0:
            return 0

        if not related_edges_path.exists():
            part = output_path.with_suffix(".parquet.part")
            con.execute(
                f"""
                COPY (
                    SELECT recording, {cols}, 'ab'::VARCHAR AS source, 1.0::FLOAT AS confidence
                    FROM read_parquet(?)
                    ORDER BY recording
                ) TO ? (FORMAT parquet, COMPRESSION zstd)
                """,
                [str(ab_moods_path), str(part)],
            )
            part.replace(output_path)
            return ab_total

        edge_rows = con.execute(
            "SELECT seed::VARCHAR, neighbor::VARCHAR, score::DOUBLE FROM read_parquet(?) WHERE score >= ?",
            [str(related_edges_path), min_edge_score],
        ).fetchall()

        ab_rows = con.execute(
            f"""
            WITH graph_nodes AS (
                SELECT seed AS recording FROM read_parquet(?) WHERE score >= ?
                UNION
                SELECT neighbor AS recording FROM read_parquet(?) WHERE score >= ?
            )
            SELECT a.recording::VARCHAR AS recording, {cols}
            FROM read_parquet(?) a
            SEMI JOIN graph_nodes g ON a.recording = g.recording
            """,
            [str(related_edges_path), min_edge_score, str(related_edges_path), min_edge_score, str(ab_moods_path)],
        ).fetchall()
    finally:
        con.close()

    ab_map: dict[str, tuple[float, ...]] = {row[0]: tuple(float(x) for x in row[1:]) for row in ab_rows}
    node_set: set[str] = set(ab_map)
    for u, v, _ in edge_rows:
        node_set.add(u)
        node_set.add(v)

    nodes = sorted(node_set)
    idx = {rid: i for i, rid in enumerate(nodes)}
    n = len(nodes)
    d = len(AUDIO_DIMS)

    rows_i: list[int] = []
    cols_j: list[int] = []
    weights: list[float] = []
    for u, v, score in edge_rows:
        if u == v:
            continue
        ui, vi = idx[u], idx[v]
        w = float(score)
        rows_i.extend((ui, vi))
        cols_j.extend((vi, ui))
        weights.extend((w, w))

    adj = csr_matrix((weights, (rows_i, cols_j)), shape=(n, n), dtype=np.float32)
    adj.sum_duplicates()

    v0 = np.zeros((n, d), dtype=np.float32)
    known = np.zeros(n, dtype=bool)
    for rid, vec in ab_map.items():
        i = idx[rid]
        v0[i] = vec
        known[i] = True

    current = v0.copy()
    has_val = known.copy()
    confidence = np.where(known, 1.0, 0.0).astype(np.float32)

    for _ in range(steps):
        active_w = adj.dot(has_val.astype(np.float32))
        weighted_sum = adj.dot(current * has_val[:, None])
        valid = active_w >= min_neighbor_weight
        neighbor_avg = np.zeros_like(current)
        neighbor_avg[valid] = weighted_sum[valid] / active_w[valid, None]

        next_vals = current.copy()
        update_known = known & valid
        next_vals[update_known] = alpha * v0[update_known] + (1.0 - alpha) * neighbor_avg[update_known]

        update_unknown = (~known) & valid
        next_vals[update_unknown] = neighbor_avg[update_unknown]
        has_val = has_val | update_unknown
        conf_update = np.minimum(0.9, active_w[update_unknown] / (active_w[update_unknown] + 1.0))
        confidence[update_unknown] = np.maximum(confidence[update_unknown], conf_update)
        current = next_vals

    kept = np.flatnonzero(has_val)
    kept_ids = [nodes[i] for i in kept]
    kept_vecs = np.clip(current[kept], 0.0, 1.0) if len(kept) else np.zeros((0, d), dtype=np.float32)
    kept_sources = ["ab" if known[i] else "diffused" for i in kept]
    kept_conf = confidence[kept]

    out_con = duckdb.connect(":memory:")
    out_con.execute("SET memory_limit = '5GB'")
    out_con.execute("SET threads = 4")
    out_con.execute("SET temp_directory = ?", [str(tmp_dir)])
    try:
        batch = {
            "recording": np.array(kept_ids, dtype=str),
            **{dim: kept_vecs[:, col_i] for col_i, dim in enumerate(AUDIO_DIMS)},
            "source": np.array(kept_sources, dtype=str),
            "confidence": kept_conf,
        }
        part = output_path.with_suffix(".parquet.part")
        dim_select = ", ".join(f"{dim}::FLOAT AS {dim}" for dim in AUDIO_DIMS)
        ab_dim_select = ", ".join(f"a.{dim}::FLOAT AS {dim}" for dim in AUDIO_DIMS)
        out_con.execute(
            f"""
            CREATE TEMP TABLE diffused_graph AS
            SELECT recording::UUID AS recording, {dim_select}, source::VARCHAR AS source, confidence::FLOAT AS confidence
            FROM batch
            """
        )
        out_con.execute(
            f"""
            COPY (
                SELECT recording, {cols}, source, confidence
                FROM (
                    SELECT recording, {cols}, source, confidence FROM diffused_graph
                    UNION ALL
                    SELECT a.recording, {ab_dim_select}, 'ab'::VARCHAR AS source, 1.0::FLOAT AS confidence
                    FROM read_parquet(?) a
                    ANTI JOIN diffused_graph d ON a.recording = d.recording
                )
                ORDER BY recording
            ) TO ? (FORMAT parquet, COMPRESSION zstd)
            """,
            [str(ab_moods_path), str(part)],
        )
        total_out = int(out_con.execute("SELECT count(*) FROM read_parquet(?)", [str(part)]).fetchone()[0])
        part.replace(output_path)
    finally:
        out_con.close()
    return total_out


def main() -> None:
    default_work = Path(os.environ.get("WORK", Path(__file__).resolve().parents[1] / "work"))
    parser = argparse.ArgumentParser(description="Propagate 10D AcousticBrainz vectors over the recording graph.")
    parser.add_argument("--ab-moods", type=Path, default=default_work / "ab_moods.parquet")
    parser.add_argument("--edges", type=Path, default=default_work / "related_edges.parquet")
    parser.add_argument("--output", type=Path, default=default_work / "recording_audio.parquet")
    args = parser.parse_args()
    count = diffuse_audio(args.ab_moods, args.edges, args.output)
    print(f"recording_audio: wrote {count} vectors to {args.output}")


if __name__ == "__main__":
    main()
