VARIOUS_ARTISTS = "89ad4ac3-39f7-470e-963a-56509c546377"
CLEAN_TYPES = "('Album', 'EP', 'Single')"
VA_COMP = f"(s.artistId = '{VARIOUS_ARTISTS}'::UUID AND NOT list_contains(s.secondaryTypes, 'Soundtrack'))"
MIX = f"(list_has_any(s.secondaryTypes, ['Compilation', 'DJ-mix', 'Mixtape/Street']) OR {VA_COMP})"
PLAIN = f"(s.type IN {CLEAN_TYPES} AND len(s.secondaryTypes) = 0 AND NOT {VA_COMP})"
PICK = " || ".join(f"({flag})::INT::VARCHAR" for flag in (
    "r.official",
    PLAIN,
    f"s.type IN {CLEAN_TYPES} AND NOT {MIX}",
    "s.type = 'Album'",
    f"len(s.secondaryTypes) = 0 AND NOT {VA_COMP}",
)) + " || r.rg::VARCHAR"

NOISE_TITLE_PATTERN = (
    r"(?:^|[\s(\[-])(?:karaoke|tribute to|commentary|ringtone|8-bit|lullaby version|"
    r"sped up|slowed(?:\s*\+\s*reverb)?|a\s*cappella|acapella)(?:$|[\s)\]-])"
)
REISSUE_TITLE_PATTERN = (
    r"(?:[\(\[]|\s[-–]\s)\s*(?:\d{4}\s+)?(?:remaster(?:ed)?|reissue|anniversary|"
    r"deluxe|expanded|bonus\s+track|collector'?s?\s+edition|mono\s+version|stereo\s+mix)"
)

# Scripts such as Thai and Hindi spell vowels with combining marks, so marks stay.
# Emoji variation selectors are marks too, and they name nothing.
NOT_SPELLING = r"[^\p{L}\p{Mn}\p{Mc}\p{N}]+|[\x{FE00}-\x{FE0F}]+"


def song_key(title: str) -> str:
    return rf"""CASE WHEN regexp_matches({title}, '[\p{{L}}\p{{N}}]')
        THEN regexp_replace(lower(replace(nfc_normalize({title}), '&', 'and')), '{NOT_SPELLING}', '', 'g')
        ELSE lower(trim({title})) END"""


def songs(*, use_canonical: bool = False) -> str:
    if use_canonical:
        canon_join = "LEFT JOIN canonical_recording_redirects cr ON cr.recording = r.recording"
        stats_join = "JOIN recording_stats st ON st.recording = coalesce(cr.canonical_recording, r.recording)"
        is_canon_expr = "bool_and(cr.recording IS NULL) AS is_canonical"
        variant_order = "(mix_leads AND plain) DESC, is_canonical DESC, listeners DESC, recording"
    else:
        canon_join = ""
        stats_join = "JOIN recording_stats st ON st.recording = r.recording"
        is_canon_expr = "true AS is_canonical"
        variant_order = "(mix_leads AND plain) DESC, listeners DESC, recording"
    return f"""
        SELECT artist, recording, song_listeners AS listeners, title, durationMs, rg, release_rank FROM (
            SELECT *, row_number() OVER (
                PARTITION BY artist, song ORDER BY {variant_order}) AS variant
            FROM (
                SELECT *, first_value(listeners) OVER leaders AS song_listeners, first_value(mix) OVER leaders AS mix_leads
                FROM (
                    SELECT *, {song_key("title")} AS song FROM (
                        SELECT r.artist, r.recording, st.listeners, max({PICK}) AS release_rank,
                               arg_max(r.title, {PICK}) AS title, arg_max(r.durationMs, {PICK}) AS durationMs,
                               arg_max(r.rg, {PICK}) AS rg, arg_max({PLAIN}, {PICK}) AS plain, arg_max({MIX}, {PICK}) AS mix,
                               {is_canon_expr}
                        FROM recordings r
                        JOIN summaries s ON s.rg = r.rg
                        {canon_join}
                        {stats_join}
                        WHERE NOT s.bootlegOnly AND r.artist IS NOT NULL AND length(trim(coalesce(r.title, ''))) > 0
                        GROUP BY r.artist, r.recording, st.listeners
                    )
                )
                WINDOW leaders AS (PARTITION BY artist, song ORDER BY listeners DESC, recording)
            )
        ) WHERE variant = 1
    """
