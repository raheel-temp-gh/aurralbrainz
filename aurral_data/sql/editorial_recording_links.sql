WITH cover_links AS MATERIALIZED (
  SELECT k.id
    FROM link k
    JOIN link_type lt ON lt.id = k.link_type
    JOIN link_attribute la ON la.link = k.id
    JOIN link_attribute_type lat ON lat.id = la.attribute_type
   WHERE lt.name = 'performance' AND lat.name = 'cover'
),
cover_recs AS MATERIALIZED (
  SELECT DISTINCT l.entity0 AS id
    FROM l_recording_work l
    JOIN cover_links c ON c.id = l.link
)
SELECT 'sampled', sampled.gid::text, count(DISTINCT l.entity0)
  FROM l_recording_recording l
  JOIN link k ON k.id = l.link
  JOIN link_type lt ON lt.id = k.link_type
  JOIN recording sampled ON sampled.id = l.entity1
 WHERE lt.name = 'samples material'
 GROUP BY sampled.gid
UNION ALL
SELECT 'cover', r.gid::text, 1
  FROM recording r
  JOIN cover_recs c ON c.id = r.id
