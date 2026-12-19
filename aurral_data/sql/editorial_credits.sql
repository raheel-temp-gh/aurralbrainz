SELECT 'producer', a.gid::text, a.name, r.gid::text
  FROM l_artist_recording l
  JOIN link k ON k.id = l.link
  JOIN link_type lt ON lt.id = k.link_type
  JOIN artist a ON a.id = l.entity0
  JOIN recording r ON r.id = l.entity1
 WHERE lt.name = 'producer'
UNION ALL
SELECT 'composer', a.gid::text, a.name, r.gid::text
  FROM l_artist_work law
  JOIN link kw ON kw.id = law.link
  JOIN link_type ltw ON ltw.id = kw.link_type
  JOIN l_recording_work lrw ON lrw.entity1 = law.entity1
  JOIN link krw ON krw.id = lrw.link
  JOIN link_type ltrw ON ltrw.id = krw.link_type
  JOIN artist a ON a.id = law.entity0
  JOIN recording r ON r.id = lrw.entity0
 WHERE ltw.name = 'composer' AND ltrw.name = 'performance'
UNION ALL
SELECT 'instrument', '', lower(lat.name), r.gid::text
  FROM l_artist_recording l
  JOIN link k ON k.id = l.link
  JOIN link_type lt ON lt.id = k.link_type
  JOIN link_attribute la ON la.link = k.id
  JOIN link_attribute_type lat ON lat.id = la.attribute_type
  JOIN recording r ON r.id = l.entity1
 WHERE lt.name = 'instrument'
   AND lower(lat.name) IN (
       'piano', 'grand piano', 'upright piano', 'rhodes piano', 'electric piano',
       'acoustic guitar', 'classical guitar', 'steel-string acoustic guitar', 'nylon-string guitar',
       'saxophone', 'tenor saxophone', 'alto saxophone', 'baritone saxophone', 'soprano saxophone',
       'cello', 'violin', 'viola', 'banjo', 'organ', 'hammond organ', 'synthesizer',
       'trumpet', 'flute', 'harp'
   )
