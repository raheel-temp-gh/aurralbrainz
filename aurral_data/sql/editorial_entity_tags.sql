SELECT 'artist', a.gid, lower(t.name), at.count
  FROM artist_tag at
  JOIN tag t ON t.id = at.tag
  JOIN artist a ON a.id = at.artist
  LEFT JOIN genre g ON g.name = t.name
 WHERE at.count > 0 AND g.id IS NULL AND (at.count >= 2 OR lower(t.name) IN (
       'chill', 'chillout', 'relaxing', 'mellow', 'calm', 'peaceful', 'soothing', 'sleep',
       'focus', 'study', 'ambient', 'meditation', 'instrumental', 'acoustic', 'unplugged',
       'melancholic', 'melancholy', 'sad', 'bittersweet', 'heartbreak', 'somber', 'dark', 'moody', 'brooding', 'gloom',
       'upbeat', 'happy', 'feel good', 'uplifting', 'energetic', 'party', 'danceable', 'workout', 'driving', 'summer',
       'romantic', 'love', 'sensual', 'late night', 'nocturnal', 'dreamy', 'ethereal', 'atmospheric', 'hypnotic', 'warm',
       'aggressive', 'angry', 'rage', 'intense', 'raw', 'lo-fi', 'lofi', 'coffeehouse', 'cozy', 'nostalgic',
       'female vocals', 'female vocalists', 'lgbtq', 'queer', 'soundtrack', 'film score', 'video game', 'video game music',
       'anime', 'christmas', 'holiday', 'halloween', 'autumn', 'winter', 'rainy', 'live', 'cover', 'piano', 'saxophone', 'banjo'
 ))
UNION ALL
SELECT 'rg', rg.gid, lower(t.name), rgt.count
  FROM release_group_tag rgt
  JOIN tag t ON t.id = rgt.tag
  JOIN release_group rg ON rg.id = rgt.release_group
  LEFT JOIN genre g ON g.name = t.name
 WHERE rgt.count > 0 AND g.id IS NULL
UNION ALL
SELECT 'recording', r.gid, lower(t.name), rt.count
  FROM recording_tag rt
  JOIN tag t ON t.id = rt.tag
  JOIN recording r ON r.id = rt.recording
  LEFT JOIN genre g ON g.name = t.name
 WHERE rt.count > 0 AND g.id IS NULL
