WITH target_artists AS (
  SELECT id, gid FROM artist WHERE gid = ANY($1::uuid[])
)
SELECT
  t.gid::text AS artist,
  other.gid::text AS related_id,
  other.name AS related_name,
  CASE
    WHEN lt.name = 'member of band' AND l.entity1 = t.id THEN 'member'
    WHEN lt.name = 'member of band' AND l.entity0 = t.id THEN 'memberOf'
    WHEN lt.name = 'subgroup' AND l.entity1 = t.id THEN 'subgroup'
    WHEN lt.name = 'subgroup' AND l.entity0 = t.id THEN 'parentGroup'
    WHEN lt.name = 'collaboration' THEN 'collaboration'
  END AS relation,
  ARRAY(
      SELECT DISTINCT lat.name::text
      FROM link_attribute la
      JOIN link_attribute_type lat ON lat.id = la.attribute_type
      WHERE la.link = k.id
      ORDER BY 1
    ) AS attributes,
  k.begin_date_year AS begin_year,
  k.end_date_year AS end_year,
  k.ended AS ended
FROM target_artists t
JOIN l_artist_artist l ON l.entity0 = t.id OR l.entity1 = t.id
JOIN link k ON k.id = l.link
JOIN link_type lt ON lt.id = k.link_type
JOIN artist other ON other.id = CASE WHEN l.entity0 = t.id THEN l.entity1 ELSE l.entity0 END
WHERE lt.name IN ('member of band', 'subgroup', 'collaboration')
  AND other.id <> t.id
ORDER BY t.gid, relation, k.ended ASC, other.name ASC, other.gid ASC
