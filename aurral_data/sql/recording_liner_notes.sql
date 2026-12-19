WITH rg_recordings AS (
  SELECT DISTINCT release_group.gid AS rg_gid, recording.id AS rec_id, recording.gid AS rec_gid
    FROM release_group
    JOIN release ON release.release_group = release_group.id
    JOIN medium ON medium.release = release.id
    JOIN track ON track.medium = medium.id
    JOIN recording ON recording.id = track.recording
   WHERE release_group.gid = ANY($1::uuid[])
),
rec_artist_credits AS (
  SELECT
    rr.rg_gid::text AS rg,
    rr.rec_gid::text AS recording,
    'credit'::text AS entry_kind,
    lt.name AS role,
    a.gid::text AS target_id,
    a.name AS target_name,
    NULL::text AS extra_id,
    NULL::text AS extra_name,
    ARRAY(
      SELECT DISTINCT lat.name::text
      FROM link_attribute la
      JOIN link_attribute_type lat ON lat.id = la.attribute_type
      WHERE la.link = k.id
      ORDER BY 1
    ) AS attributes
  FROM rg_recordings rr
  JOIN l_artist_recording l ON l.entity1 = rr.rec_id
  JOIN link k ON k.id = l.link
  JOIN link_type lt ON lt.id = k.link_type
  JOIN artist a ON a.id = l.entity0
  WHERE lt.name IN (
    'producer', 'co-producer', 'executive producer',
    'mix', 'mastering', 'recording', 'engineer',
    'arranger', 'instrument', 'vocal'
  )
),
work_artist_credits AS (
  SELECT
    rr.rg_gid::text AS rg,
    rr.rec_gid::text AS recording,
    'credit'::text AS entry_kind,
    ltw.name AS role,
    a.gid::text AS target_id,
    a.name AS target_name,
    NULL::text AS extra_id,
    NULL::text AS extra_name,
    ARRAY(
      SELECT DISTINCT lat.name::text
      FROM link_attribute la
      JOIN link_attribute_type lat ON lat.id = la.attribute_type
      WHERE la.link = kw.id
      ORDER BY 1
    ) AS attributes
  FROM rg_recordings rr
  JOIN l_recording_work lrw ON lrw.entity0 = rr.rec_id
  JOIN link krw ON krw.id = lrw.link
  JOIN link_type ltrw ON ltrw.id = krw.link_type AND ltrw.name = 'performance'
  JOIN l_artist_work law ON law.entity1 = lrw.entity1
  JOIN link kw ON kw.id = law.link
  JOIN link_type ltw ON ltw.id = kw.link_type
  JOIN artist a ON a.id = law.entity0
  WHERE ltw.name IN ('composer', 'lyricist', 'writer')
),
rec_samples AS (
  SELECT
    rr.rg_gid::text AS rg,
    rr.rec_gid::text AS recording,
    CASE
      WHEN lt.name = 'samples material' AND l.entity0 = rr.rec_id THEN 'samples'
      WHEN lt.name = 'samples material' AND l.entity1 = rr.rec_id THEN 'sampledBy'
      WHEN lt.name = 'remix' AND l.entity0 = rr.rec_id THEN 'remixOf'
    END AS entry_kind,
    lt.name AS role,
    other.gid::text AS target_id,
    other.name AS target_name,
    primary_artist.gid::text AS extra_id,
    ac.name AS extra_name,
    ARRAY[]::text[] AS attributes
  FROM rg_recordings rr
  JOIN l_recording_recording l ON l.entity0 = rr.rec_id OR l.entity1 = rr.rec_id
  JOIN link k ON k.id = l.link
  JOIN link_type lt ON lt.id = k.link_type
  JOIN recording other ON other.id = CASE WHEN l.entity0 = rr.rec_id THEN l.entity1 ELSE l.entity0 END
  JOIN artist_credit ac ON ac.id = other.artist_credit
  LEFT JOIN artist_credit_name acn ON acn.artist_credit = ac.id AND acn.position = 0
  LEFT JOIN artist primary_artist ON primary_artist.id = acn.artist
  WHERE (lt.name = 'samples material' OR (lt.name = 'remix' AND l.entity0 = rr.rec_id))
    AND other.id <> rr.rec_id
),
rec_covers AS (
  SELECT DISTINCT
    rr.rg_gid::text AS rg,
    rr.rec_gid::text AS recording,
    'cover'::text AS entry_kind,
    'cover'::text AS role,
    w.gid::text AS target_id,
    w.name AS target_name,
    NULL::text AS extra_id,
    NULL::text AS extra_name,
    ARRAY[]::text[] AS attributes
  FROM rg_recordings rr
  JOIN l_recording_work lrw ON lrw.entity0 = rr.rec_id
  JOIN link krw ON krw.id = lrw.link
  JOIN link_type ltrw ON ltrw.id = krw.link_type AND ltrw.name = 'performance'
  JOIN link_attribute la ON la.link = krw.id
  JOIN link_attribute_type lat ON lat.id = la.attribute_type AND lat.name = 'cover'
  JOIN work w ON w.id = lrw.entity1
)
SELECT * FROM rec_artist_credits
UNION ALL
SELECT * FROM work_artist_credits
UNION ALL
SELECT * FROM rec_samples
UNION ALL
SELECT * FROM rec_covers
