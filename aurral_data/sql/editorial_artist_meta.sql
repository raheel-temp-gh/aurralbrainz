WITH band_members AS (
    SELECT l.entity1 AS band_id,
           m.id AS member_id,
           mg.name AS member_gender,
           bool_or(lat.name = 'lead vocals') AS is_lead_vocal,
           bool_or(lat.name ILIKE '%vocal%') AS is_vocal
      FROM l_artist_artist l
      JOIN link lk ON lk.id = l.link
      JOIN link_type lt ON lt.id = lk.link_type AND lt.name = 'member of band'
      JOIN artist m ON m.id = l.entity0
      LEFT JOIN gender mg ON mg.id = m.gender
      LEFT JOIN link_attribute la ON la.link = lk.id
      LEFT JOIN link_attribute_type lat ON lat.id = la.attribute_type
     GROUP BY l.entity1, m.id, mg.name
),
band_summary AS (
    SELECT band_id,
           count(*) FILTER (WHERE member_gender = 'Female' AND is_lead_vocal) AS fem_lead,
           count(*) FILTER (WHERE member_gender = 'Male' AND is_lead_vocal) AS male_lead,
           count(*) FILTER (WHERE member_gender = 'Female' AND is_vocal) AS fem_voc,
           count(*) FILTER (WHERE member_gender = 'Male' AND is_vocal) AS male_voc,
           count(*) FILTER (WHERE member_gender = 'Female') AS fem_mem,
           count(*) FILTER (WHERE member_gender = 'Male') AS male_mem
      FROM band_members
     GROUP BY band_id
),
band_gender AS (
    SELECT band_id,
           CASE
             WHEN (fem_lead > 0 AND male_lead = 0)
               OR (fem_lead = 0 AND male_lead = 0 AND fem_voc > 0 AND male_voc = 0)
               OR (fem_mem >= 2 AND male_mem = 0)
             THEN 'Female'
             WHEN (male_lead > 0 AND fem_lead = 0)
               OR (fem_lead = 0 AND male_lead = 0 AND male_voc > 0 AND fem_voc = 0)
               OR (male_mem >= 2 AND fem_mem = 0)
             THEN 'Male'
             ELSE NULL
           END AS inferred_gender
      FROM band_summary
)
SELECT a.gid,
       coalesce(g.name, CASE WHEN at.name = 'Group' THEN bg.inferred_gender END, ''),
       coalesce(at.name, ''),
       coalesce(a.begin_date_year::text, ''),
       coalesce(ar.gid::text, ''),
       coalesce(ar.name, ''),
       coalesce(art.name, ''),
       coalesce(bar.gid::text, ''),
       coalesce(bar.name, ''),
       coalesce(bart.name, '')
  FROM artist a
  LEFT JOIN gender g ON g.id = a.gender
  LEFT JOIN artist_type at ON at.id = a.type
  LEFT JOIN band_gender bg ON bg.band_id = a.id
  LEFT JOIN area ar ON ar.id = a.area
  LEFT JOIN area_type art ON art.id = ar.type
  LEFT JOIN area bar ON bar.id = a.begin_area
  LEFT JOIN area_type bart ON bart.id = bar.type
 WHERE a.gender IS NOT NULL
    OR (at.name = 'Group' AND bg.inferred_gender IS NOT NULL)
    OR a.area IS NOT NULL
    OR a.begin_area IS NOT NULL
    OR a.begin_date_year IS NOT NULL
