import argparse
import json
import os
import re
import subprocess
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import numpy as np

from acoustic import AUDIO_DIMS

DEFAULT_DUMP_URL = "https://data.metabrainz.org/pub/musicbrainz/acousticbrainz/dumps/acousticbrainz-highlevel-json-20220623/"
UUID_RE = re.compile(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", re.I)
SHARD_LINK_RE = re.compile(r'href="([^"]+\.tar\.zst)"', re.I)

FIELD_PATHS = (
    ("danceable", "danceability", "danceable"),
    ("acoustic", "mood_acoustic", "acoustic"),
    ("aggressive", "mood_aggressive", "aggressive"),
    ("electronic", "mood_electronic", "electronic"),
    ("happy", "mood_happy", "happy"),
    ("party", "mood_party", "party"),
    ("relaxed", "mood_relaxed", "relaxed"),
    ("sad", "mood_sad", "sad"),
    ("instrumental", "voice_instrumental", "instrumental"),
    ("bright", "timbre", "bright"),
)


def parse_submission(raw: dict, fallback_name: str = "") -> tuple[str, tuple[float, ...]] | None:
    highlevel = raw.get("highlevel")
    if not isinstance(highlevel, dict):
        return None
    mbid = None
    tags = raw.get("metadata", {}).get("tags", {}) if isinstance(raw.get("metadata"), dict) else {}
    if isinstance(tags, dict):
        rec_ids = tags.get("musicbrainz_recordingid")
        if isinstance(rec_ids, list) and rec_ids and isinstance(rec_ids[0], str):
            m = UUID_RE.search(rec_ids[0])
            if m:
                mbid = m.group(1).lower()
        elif isinstance(rec_ids, str):
            m = UUID_RE.search(rec_ids)
            if m:
                mbid = m.group(1).lower()
    if not mbid and fallback_name:
        m = UUID_RE.search(fallback_name)
        if m:
            mbid = m.group(1).lower()
    if not mbid:
        return None

    values: list[float] = []
    for _, section, key in FIELD_PATHS:
        block = highlevel.get(section)
        prob = block.get("all", {}).get(key) if isinstance(block, dict) and isinstance(block.get("all"), dict) else None
        if not isinstance(prob, (int, float)) or not (0.0 <= float(prob) <= 1.0):
            return None
        values.append(float(prob))
    return mbid, tuple(values)


def _iter_archive(path: Path):
    if path.is_dir():
        for item in sorted(path.rglob("*.json")):
            try:
                yield item.name, json.loads(item.read_bytes())
            except ValueError:
                continue
        return

    if path.name.endswith(".zst") or path.name.endswith(".zstd"):
        proc = subprocess.Popen(
            ["zstd", "-dc", str(path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        assert proc.stdout is not None
        try:
            with tarfile.open(fileobj=proc.stdout, mode="r|*") as archive:
                for member in archive:
                    if not member.isfile() or not member.name.endswith(".json"):
                        continue
                    extracted = archive.extractfile(member)
                    if extracted is None:
                        continue
                    try:
                        yield member.name, json.loads(extracted.read())
                    except ValueError:
                        continue
        finally:
            proc.stdout.close()
            proc.wait()
        return

    with tarfile.open(path, mode="r:*") as archive:
        for member in archive:
            if not member.isfile() or not member.name.endswith(".json"):
                continue
            extracted = archive.extractfile(member)
            if extracted is None:
                continue
            try:
                yield member.name, json.loads(extracted.read())
            except ValueError:
                continue


def _configure_duckdb(con: duckdb.DuckDBPyConnection, tmp_dir: Path | None, memory_limit: str, threads: int | None = None) -> None:
    con.execute(f"SET memory_limit = '{memory_limit}'")
    if threads is not None:
        con.execute(f"SET threads = {int(threads)}")
    if tmp_dir is not None:
        tmp_dir.mkdir(parents=True, exist_ok=True)
        con.execute("SET temp_directory = ?", [str(tmp_dir)])


def parse_source_to_parquet(
    source: Path,
    target: Path,
    batch_size: int = 50_000,
    tmp_dir: Path | None = None,
) -> int:
    sums: dict[str, list[float]] = {}
    counts: dict[str, int] = {}
    total = 0
    dim_count = len(AUDIO_DIMS)

    for name, payload in _iter_archive(source):
        parsed = parse_submission(payload, name)
        if parsed is None:
            continue
        mbid, vals = parsed
        total += 1
        acc = sums.get(mbid)
        if acc is None:
            sums[mbid] = list(vals)
            counts[mbid] = 1
        else:
            for i in range(dim_count):
                acc[i] += vals[i]
            counts[mbid] += 1

    if total == 0:
        return 0

    mbids = list(sums.keys())
    sub_arr = np.fromiter((counts[m] for m in mbids), dtype=np.int32, count=len(mbids))
    mat = np.array(list(sums.values()), dtype=np.float32) / sub_arr[:, None]
    sums.clear()
    counts.clear()

    batch = {
        "recording": np.array(mbids, dtype=str),
        **{dim: mat[:, j] for j, dim in enumerate(AUDIO_DIMS)},
        "submissions": sub_arr,
    }
    con = duckdb.connect(":memory:")
    _configure_duckdb(con, tmp_dir or target.parent, "2GB", threads=2)
    dim_select = ", ".join(f"{dim}::FLOAT AS {dim}" for dim in AUDIO_DIMS)
    part = target.with_suffix(".parquet.part")
    con.execute(
        f"COPY (SELECT recording::UUID AS recording, {dim_select}, submissions::INT AS submissions FROM batch) "
        f"TO ? (FORMAT parquet, COMPRESSION zstd)",
        [str(part)],
    )
    con.close()
    part.replace(target)
    return total


def merge_shards(shards: list[Path], target: Path, tmp_dir: Path | None = None) -> int:
    if not shards:
        raise ValueError("No AcousticBrainz shards to merge")
    con = duckdb.connect(":memory:")
    _configure_duckdb(con, tmp_dir or target.parent, "5GB", threads=4)
    files = [str(p) for p in sorted(shards)]
    weighted = ", ".join(
        f"(sum({dim} * submissions) / sum(submissions))::FLOAT AS {dim}" for dim in AUDIO_DIMS
    )
    part = target.with_suffix(".parquet.part")
    con.execute(
        f"""
        COPY (
            SELECT recording, {weighted}
            FROM read_parquet(?)
            GROUP BY recording
            ORDER BY recording
        ) TO ? (FORMAT parquet, COMPRESSION zstd)
        """,
        [files, str(part)],
    )
    count = con.execute("SELECT count(*) FROM read_parquet(?)", [str(part)]).fetchone()[0]
    con.close()
    part.replace(target)
    return int(count)


def list_dump_urls(dump_url: str = DEFAULT_DUMP_URL) -> list[str]:
    req = urllib.request.Request(dump_url, headers={"User-Agent": "aurral-data"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        html = resp.read().decode("utf-8", errors="replace")
    names = sorted(set(SHARD_LINK_RE.findall(html)))
    return [urllib.parse.urljoin(dump_url, name) for name in names]


def _download_file(url: str, dest: Path, retries: int = 3) -> None:
    part = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "aurral-data"})
            with urllib.request.urlopen(req, timeout=300) as resp, part.open("wb") as out:
                while chunk := resp.read(1024 * 1024):
                    out.write(chunk)
            part.replace(dest)
            return
        except (urllib.error.URLError, TimeoutError, OSError):
            if part.exists():
                part.unlink()
            if attempt == retries:
                raise
            time.sleep(attempt * 5)


def _process_one_url(idx: int, total_shards: int, url: str, shard_out: Path, scratch_dir: Path) -> tuple[Path | None, int]:
    if shard_out.exists() and shard_out.stat().st_size > 0:
        return shard_out, -1
    name = Path(url.split("?", 1)[0]).name or f"shard-{idx:03d}.tar.zst"
    archive_path = scratch_dir / f"{idx:03d}-{name}"
    try:
        _download_file(url, archive_path)
        rows = parse_source_to_parquet(archive_path, shard_out, tmp_dir=scratch_dir)
        print(f"ab_moods: shard {idx + 1}/{total_shards} ({name}) -> {rows} submissions", flush=True)
        return (shard_out if rows > 0 else None), rows
    finally:
        if archive_path.exists():
            archive_path.unlink()


def _process_one_source(idx: int, source: Path, shard_out: Path, scratch_dir: Path | None = None) -> tuple[Path | None, int]:
    if shard_out.exists() and shard_out.stat().st_size > 0:
        return shard_out, -1
    rows = parse_source_to_parquet(source, shard_out, tmp_dir=scratch_dir)
    return (shard_out if rows > 0 else None), rows


def ingest_sources(
    sources: list[Path],
    target: Path,
    tmp_dir: Path,
    *,
    shards_dir: Path | None = None,
    workers: int = 1,
) -> int:
    tmp_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=tmp_dir) as scratch:
        scratch_path = Path(scratch)
        out_dir = shards_dir if shards_dir is not None else scratch_path
        out_dir.mkdir(parents=True, exist_ok=True)
        shard_files: list[Path] = []
        if workers <= 1 or len(sources) <= 1:
            for idx, source in enumerate(sources):
                shard_out, _ = _process_one_source(idx, source, out_dir / f"shard-{idx:03d}.parquet", scratch_path)
                if shard_out is not None:
                    shard_files.append(shard_out)
        else:
            with ProcessPoolExecutor(max_workers=min(workers, len(sources))) as pool:
                futures = [
                    pool.submit(_process_one_source, idx, source, out_dir / f"shard-{idx:03d}.parquet", scratch_path)
                    for idx, source in enumerate(sources)
                ]
                for fut in as_completed(futures):
                    shard_out, _ = fut.result()
                    if shard_out is not None:
                        shard_files.append(shard_out)
        return merge_shards(shard_files, target, tmp_dir=scratch_path)


def ingest_urls(
    urls: list[str],
    target: Path,
    tmp_dir: Path,
    *,
    shards_dir: Path | None = None,
    workers: int = 1,
) -> int:
    tmp_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=tmp_dir) as scratch:
        scratch_path = Path(scratch)
        out_dir = shards_dir if shards_dir is not None else scratch_path
        out_dir.mkdir(parents=True, exist_ok=True)
        shard_files: list[Path] = []
        total_shards = len(urls)
        if workers <= 1 or total_shards <= 1:
            for idx, url in enumerate(urls):
                shard_out, _ = _process_one_url(idx, total_shards, url, out_dir / f"shard-{idx:03d}.parquet", scratch_path)
                if shard_out is not None:
                    shard_files.append(shard_out)
        else:
            with ProcessPoolExecutor(max_workers=min(workers, total_shards)) as pool:
                futures = [
                    pool.submit(
                        _process_one_url,
                        idx,
                        total_shards,
                        url,
                        out_dir / f"shard-{idx:03d}.parquet",
                        scratch_path,
                    )
                    for idx, url in enumerate(urls)
                ]
                for fut in as_completed(futures):
                    shard_out, _ = fut.result()
                    if shard_out is not None:
                        shard_files.append(shard_out)
        return merge_shards(shard_files, target, tmp_dir=scratch_path)


def main() -> None:
    default_work = Path(os.environ.get("WORK", Path(__file__).resolve().parents[1] / "work"))
    parser = argparse.ArgumentParser(description="Stream AcousticBrainz highlevel archives into ab_moods.parquet.")
    parser.add_argument("--input", type=Path, nargs="*", default=[])
    parser.add_argument("--urls-file", type=Path, default=None)
    parser.add_argument("--dump-url", type=str, default=None)
    parser.add_argument("--shards-dir", type=Path, default=None)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--output", type=Path, default=default_work / "ab_moods.parquet")
    parser.add_argument("--tmp-dir", type=Path, default=default_work / "tmp")
    args = parser.parse_args()

    if args.dump_url:
        urls = list_dump_urls(args.dump_url)
        count = ingest_urls(urls, args.output, args.tmp_dir, shards_dir=args.shards_dir, workers=args.workers)
    elif args.urls_file:
        urls = [line.strip() for line in args.urls_file.read_text().splitlines() if line.strip() and not line.startswith("#")]
        count = ingest_urls(urls, args.output, args.tmp_dir, shards_dir=args.shards_dir, workers=args.workers)
    elif args.input:
        count = ingest_sources(args.input, args.output, args.tmp_dir, shards_dir=args.shards_dir, workers=args.workers)
    else:
        parser.error("Provide --input paths, --urls-file, or --dump-url")
    print(f"ab_moods: wrote {count} recordings to {args.output}")


if __name__ == "__main__":
    main()
