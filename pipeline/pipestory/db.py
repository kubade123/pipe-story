"""DuckDB schema (DATA_MODEL.md §3/§4, M1 tables). The pipeline is the only
writer. All timestamps are naive UTC; `story_date` is the local story day."""

from __future__ import annotations

from pathlib import Path

import duckdb

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS dim_device (
        device_id VARCHAR PRIMARY KEY, kind VARCHAR, name VARCHAR)""",
    """CREATE TABLE IF NOT EXISTS dim_app (
        app_key VARCHAR PRIMARY KEY, display_name VARCHAR, category VARCHAR, is_passive BOOLEAN)""",
    """CREATE TABLE IF NOT EXISTS dim_domain (
        domain VARCHAR PRIMARY KEY, category VARCHAR, is_work BOOLEAN)""",
    """CREATE TABLE IF NOT EXISTS bronze_window_segments (
        segment_id BIGINT, device_id VARCHAR, source VARCHAR,
        start_utc TIMESTAMP, end_utc TIMESTAMP, app_key VARCHAR, window_title VARCHAR,
        state VARCHAR, story_date DATE, end_reason VARCHAR,
        source_file VARCHAR, ingested_at TIMESTAMP)""",
    """CREATE TABLE IF NOT EXISTS bronze_chrome_visits (
        visit_id BIGINT, device_id VARCHAR, source VARCHAR, profile VARCHAR, chrome_visit_id BIGINT,
        visit_utc TIMESTAMP, url VARCHAR, domain VARCHAR, page_title VARCHAR,
        visit_duration_sec DOUBLE, transition_type INTEGER, story_date DATE,
        source_file VARCHAR, ingested_at TIMESTAMP)""",
    """CREATE TABLE IF NOT EXISTS silver_activity_timeline (
        segment_id BIGINT, story_date DATE, device_id VARCHAR,
        start_utc TIMESTAMP, end_utc TIMESTAMP, app_key VARCHAR, title_scrubbed VARCHAR,
        state VARCHAR, duration_sec INTEGER)""",
    """CREATE TABLE IF NOT EXISTS silver_tab_attribution (
        segment_id BIGINT, story_date DATE, visit_id BIGINT, domain VARCHAR,
        url_scrubbed VARCHAR, match_type VARCHAR)""",
    """CREATE TABLE IF NOT EXISTS silver_focus_arcs (
        arc_id VARCHAR, story_date DATE, device_id VARCHAR, start_utc TIMESTAMP, end_utc TIMESTAMP,
        primary_app VARCHAR, switch_count INTEGER, active_sec INTEGER, segment_count INTEGER)""",
    """CREATE TABLE IF NOT EXISTS silver_browse_chains (
        chain_id VARCHAR, story_date DATE, start_utc TIMESTAMP, end_utc TIMESTAMP,
        page_count INTEGER, distinct_domains INTEGER, work_pct DOUBLE, is_rabbit_hole BOOLEAN,
        rabbit_hole_start_utc TIMESTAMP, top_domains VARCHAR)""",
    """CREATE TABLE IF NOT EXISTS fct_app_usage_daily (
        story_date DATE, device_id VARCHAR, app_key VARCHAR,
        active_sec INTEGER, passive_sec INTEGER, idle_sec INTEGER, late_night_sec INTEGER, segments INTEGER)""",
    """CREATE TABLE IF NOT EXISTS fct_activity_hourly (
        story_date DATE, device_id VARCHAR, local_hour INTEGER,
        active_sec INTEGER, passive_sec INTEGER, idle_sec INTEGER, switch_count INTEGER)""",
    """CREATE TABLE IF NOT EXISTS gold_daily_metrics (
        story_date DATE PRIMARY KEY, metrics_json JSON, coverage_pct DOUBLE, built_at TIMESTAMP)""",
    """CREATE TABLE IF NOT EXISTS silver_cast_appearances (
        story_date DATE, cast_id VARCHAR, kind VARCHAR, ref_key VARCHAR, display_name VARCHAR, role VARCHAR,
        active_sec INTEGER, visits INTEGER, segments INTEGER, first_utc TIMESTAMP, last_utc TIMESTAMP, reason VARCHAR)""",
    """CREATE TABLE IF NOT EXISTS dim_cast_member (
        cast_id VARCHAR PRIMARY KEY, kind VARCHAR, ref_key VARCHAR, display_name VARCHAR, role VARCHAR,
        appearances INTEGER, first_seen DATE, last_seen DATE, role_counts VARCHAR)""",
    """CREATE TABLE IF NOT EXISTS silver_story_beats (
        beat_id VARCHAR, story_date DATE, beat_type VARCHAR, seq INTEGER, start_utc TIMESTAMP, end_utc TIMESTAMP,
        duration_sec INTEGER, start_local VARCHAR, end_local VARCHAR, apps JSON, titles JSON, receipts JSON,
        cast_ids JSON, evidence VARCHAR, strength INTEGER)""",
    # M7: one row per day and mode (story, data, portfolio, learner, balance).
    # 0.17: several story episodes a day: `part` 1..N, each with the UTC window it covers
    # (NULL window = the whole day, how every episode before 0.17 was built)
    """CREATE TABLE IF NOT EXISTS gold_episodes (
        story_date DATE, mode VARCHAR DEFAULT 'story', episode_no INTEGER, title VARCHAR, voice VARCHAR,
        episode_json JSON, episode_markdown VARCHAR, validation_status VARCHAR, validation_notes JSON,
        provider VARCHAR, model VARCHAR, prompt_version VARCHAR, input_hash VARCHAR, markdown_path VARCHAR,
        user_rating INTEGER, starred BOOLEAN, generated_at TIMESTAMP,
        part INTEGER DEFAULT 1, window_start_utc TIMESTAMP, window_end_utc TIMESTAMP,
        PRIMARY KEY (story_date, mode, part))""",
    # Android companion: launcher labels of phone apps (scrubbed), so package names
    # become display names (sources/android.py).
    """CREATE TABLE IF NOT EXISTS dim_android_app (
        package VARCHAR, label VARCHAR, device_id VARCHAR, last_seen DATE)""",
    # M3: one picture per beat. shot_id NULL = generated card (card_json); M5 adds screenshots.
    """CREATE TABLE IF NOT EXISTS gold_story_photos (
        story_date DATE, beat_id VARCHAR, shot_id BIGINT, source VARCHAR, caption VARCHAR,
        image_path VARCHAR, card_json JSON, chosen_at TIMESTAMP)""",
    # M5: screenshot candidates written by the collector (media/<date>/shots/)
    """CREATE TABLE IF NOT EXISTS bronze_screenshots (
        shot_id VARCHAR, device_id VARCHAR, captured_utc TIMESTAMP, app_key VARCHAR, trigger VARCHAR,
        path VARCHAR, phash VARCHAR, ocr_redactions INTEGER, story_date DATE, ingested_at TIMESTAMP)""",
    # M4: notes, rebuilt from media/ on every run (docs/NOTES_FORMAT.md)
    """CREATE TABLE IF NOT EXISTS bronze_voice_notes (
        note_id VARCHAR, device_id VARCHAR, source VARCHAR, recorded_utc TIMESTAMP, story_date DATE,
        duration_sec INTEGER, audio_path VARCHAR, kind VARCHAR, text VARCHAR, language VARCHAR, extra JSON,
        source_file VARCHAR, ingested_at TIMESTAMP)""",
    """CREATE TABLE IF NOT EXISTS silver_voice_insights (
        note_id VARCHAR, story_date DATE, recorded_utc TIMESTAMP, kind VARCHAR, transcript_scrubbed VARCHAR,
        language VARCHAR, mood VARCHAR, promises JSON, corrections JSON, extractor VARCHAR, stt_model VARCHAR)""",
    # to-dos from notes, rebuilt from todos.json (todos.py)
    """CREATE TABLE IF NOT EXISTS silver_todos (
        todo_id VARCHAR, text VARCHAR, note_id VARCHAR, quote VARCHAR, created_day DATE, due_day DATE,
        status VARCHAR, done_by VARCHAR, source VARCHAR, suggested JSON)""",
    # M7 modes (DATA_MODEL.md §6 rule 8): what the day's work and learning were made of
    """CREATE TABLE IF NOT EXISTS silver_work_items (
        story_date DATE, item_id VARCHAR, kind VARCHAR, name VARCHAR, project VARCHAR, app VARCHAR,
        active_sec INTEGER, segments INTEGER, first_local VARCHAR, last_local VARCHAR, is_new BOOLEAN, skills JSON, signals JSON)""",
    """CREATE TABLE IF NOT EXISTS silver_learning_topics (
        story_date DATE, topic_id VARCHAR, topic VARCHAR, kind VARCHAR, source VARCHAR, active_sec INTEGER,
        visits INTEGER, first_local VARCHAR, skills JSON)""",
    """CREATE TABLE IF NOT EXISTS dim_skill (
        skill VARCHAR PRIMARY KEY, learning_sec INTEGER, doing_sec INTEGER, days INTEGER, first_seen DATE, last_seen DATE)""",
    # confirmed portfolio entries, rebuilt from portfolio.json (the owner's decisions)
    """CREATE TABLE IF NOT EXISTS gold_portfolio_entries (
        entry_id VARCHAR PRIMARY KEY, story_date DATE, kind VARCHAR, title VARCHAR, summary VARCHAR, skills JSON,
        evidence JSON, edited BOOLEAN, confirmed_at TIMESTAMP)""",
    # 0.15 music (music.py): what played, from the PC collector and (opt-in) the phone
    """CREATE TABLE IF NOT EXISTS bronze_media_plays (
        play_id BIGINT, device_id VARCHAR, source VARCHAR, app_key VARCHAR, app_name VARCHAR, app_id VARCHAR,
        title VARCHAR, artist VARCHAR, album VARCHAR, kind VARCHAR, start_utc TIMESTAMP, end_utc TIMESTAMP,
        story_date DATE, end_reason VARCHAR, source_file VARCHAR, ingested_at TIMESTAMP)""",
    """CREATE TABLE IF NOT EXISTS silver_music_tracks (
        story_date DATE, listen_id VARCHAR, track_key VARCHAR, device_ids VARCHAR, device VARCHAR, app_key VARCHAR,
        app_name VARCHAR, title VARCHAR, artist VARCHAR, album VARCHAR, start_utc TIMESTAMP, end_utc TIMESTAMP,
        listened_sec INTEGER, segments INTEGER, is_music BOOLEAN, reason VARCHAR, beat_id VARCHAR)""",
    # sleep and steps from the phone's Health Connect (health.py), off unless [health] phone
    """CREATE TABLE IF NOT EXISTS bronze_health (
        story_date DATE, device_id VARCHAR, health_id VARCHAR, kind VARCHAR, start_utc TIMESTAMP, end_utc TIMESTAMP,
        steps INTEGER, source_file VARCHAR, ingested_at TIMESTAMP)""",
    """CREATE TABLE IF NOT EXISTS silver_health (
        story_date DATE, kind VARCHAR, start_utc TIMESTAMP, end_utc TIMESTAMP, value INTEGER)""",
    # Google Calendar (calendar.py), off unless [calendar] on; attendees are only a number
    """CREATE TABLE IF NOT EXISTS bronze_calendar_events (
        story_date DATE, event_id VARCHAR, start_utc TIMESTAMP, end_utc TIMESTAMP, all_day BOOLEAN, title VARCHAR,
        location VARCHAR, attendees INTEGER, type VARCHAR, ingested_at TIMESTAMP)""",
    """CREATE TABLE IF NOT EXISTS silver_calendar_events (
        story_date DATE, start_utc TIMESTAMP, end_utc TIMESTAMP, all_day BOOLEAN, title VARCHAR, location VARCHAR,
        attendees INTEGER, kind VARCHAR)""",
    """CREATE TABLE IF NOT EXISTS ops_pipeline_runs (
        run_id VARCHAR, step VARCHAR, story_date DATE, status VARCHAR,
        rows_in BIGINT, rows_out BIGINT, started_at TIMESTAMP, ended_at TIMESTAMP, message VARCHAR)""",
    """CREATE TABLE IF NOT EXISTS ops_data_quality (
        run_id VARCHAR, story_date DATE, check_name VARCHAR, status VARCHAR,
        value DOUBLE, threshold DOUBLE, detail VARCHAR, checked_at TIMESTAMP)""",
]

PARTITIONED = [
    "bronze_window_segments",
    "bronze_chrome_visits",
    "silver_activity_timeline",
    "silver_tab_attribution",
    "silver_focus_arcs",
    "silver_browse_chains",
    "fct_app_usage_daily",
    "fct_activity_hourly",
    "gold_daily_metrics",
    "silver_cast_appearances",
    "silver_story_beats",
    "bronze_screenshots",
    "silver_work_items",
    "silver_learning_topics",
    "bronze_media_plays",
    "silver_music_tracks",
    "bronze_health",
    "silver_health",
    "bronze_calendar_events",
    "silver_calendar_events",
]


def _migrate_episode_key(con) -> None:
    """gold_episodes was keyed by story_date alone (M2-M6), then story_date + mode (M7);
    0.17 adds `part` (several episodes a day). Old rows become part 1 with no window."""
    pk = con.execute(
        "SELECT constraint_column_names FROM duckdb_constraints() WHERE table_name = 'gold_episodes' AND constraint_type = 'PRIMARY KEY'"
    ).fetchall()
    if pk and list(pk[0][0]) == ["story_date", "mode", "part"]:
        return
    old = [r[0] for r in con.execute("DESCRIBE gold_episodes").fetchall()]
    con.execute("BEGIN")
    con.execute("ALTER TABLE gold_episodes RENAME TO gold_episodes_old")
    con.execute(next(s for s in SCHEMA if "TABLE IF NOT EXISTS gold_episodes" in s))
    cols = ", ".join(c for c in old if c not in ("mode", "part"))
    mode = "coalesce(mode, 'story')" if "mode" in old else "'story'"
    part = "coalesce(part, 1)" if "part" in old else "1"
    con.execute(f"INSERT INTO gold_episodes ({cols}, mode, part) SELECT {cols}, {mode}, {part} FROM gold_episodes_old")
    con.execute("DROP TABLE gold_episodes_old")
    con.execute("COMMIT")


_TYPES: dict[str, list[str]] = {}


def insert_rows(con, table: str, rows: list) -> None:
    """INSERT rows (tuples in column order) in one statement: one list parameter per
    column, unnested. DuckDB's executemany prepares and runs one statement per row
    (seconds for a few thousand rows); this is the same insert, about 100x faster."""
    if not rows:
        return
    types = _TYPES.get(table)
    if types is None:
        types = [r[1] for r in con.execute(f"DESCRIBE {table}").fetchall()]
        _TYPES[table] = types
    cols = list(zip(*rows))
    if len(cols) != len(types):
        raise ValueError(f"{table}: {len(types)} columns, rows have {len(cols)}")
    sel = ", ".join(f"unnest(?::{t}[])" for t in types)
    con.execute(f"INSERT INTO {table} SELECT {sel}", [list(c) for c in cols])


def connect(path: Path, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path), read_only=read_only)
    if not read_only:
        for stmt in SCHEMA:
            con.execute(stmt)
        _migrate_episode_key(con)
        con.execute("ALTER TABLE gold_episodes ADD COLUMN IF NOT EXISTS genre VARCHAR")  # 0.25 poster genre
    return con
