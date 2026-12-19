SELECT DISTINCT key, gid
  FROM (
    SELECT
      CASE
        WHEN url.url ~* '^https?://(?:www\.)?deezer\.com/(?:[a-z]{2}/)?track/\d+'
          THEN 'deezer-track:' || substring(url.url FROM 'deezer\.com/(?:[a-z]{2}/)?track/(\d+)')
        WHEN url.url ~* '^https?://open\.spotify\.com/track/[A-Za-z0-9]{22}(?:[/?#]|$)'
          THEN 'spotify-track:' || substring(url.url FROM 'open\.spotify\.com/track/([A-Za-z0-9]{22})')
        WHEN url.url ~* '^https?://(?:music|itunes)\.apple\.com/(?:[a-z]{2}/)?(?:song/(?:[^/]+/)?(?:id)?\d+|album/[^?#]+[?&]i=\d+)'
          THEN 'apple-track:' || COALESCE(
            substring(url.url FROM '[?&]i=(\d+)'),
            substring(url.url FROM '(?:music|itunes)\.apple\.com/(?:[a-z]{2}/)?song/(?:[^/]+/)?(?:id)?(\d+)')
          )
        WHEN url.url ~* '^https?://(?:(?:www|listen)\.)?tidal\.com/(?:browse/)?track/\d+'
          THEN 'tidal-track:' || substring(url.url FROM 'tidal\.com/(?:browse/)?track/(\d+)')
        WHEN url.url ~* '^https?://[a-z0-9][a-z0-9-]{0,62}\.bandcamp\.com/track/[a-z0-9_-]+'
          THEN 'bandcamp-track:' || lower(substring(url.url FROM '^https?://([a-z0-9][a-z0-9-]{0,62})\.bandcamp\.com/track/')) || '/' || lower(substring(url.url FROM '\.bandcamp\.com/track/([a-z0-9_-]+)'))
        WHEN url.url ~* '^https?://(?:(?:www|music)\.)?youtube\.com/watch\?(?:[^#]*&)?v=[A-Za-z0-9_-]{11}(?:[&#]|$)'
          THEN 'youtube-track:' || substring(url.url FROM '[?&]v=([A-Za-z0-9_-]{11})')
        WHEN url.url ~* '^https?://youtu\.be/[A-Za-z0-9_-]{11}(?:[/?#]|$)'
          THEN 'youtube-track:' || substring(url.url FROM 'youtu\.be/([A-Za-z0-9_-]{11})')
      END AS key,
      recording.gid
    FROM l_recording_url
    JOIN url ON url.id = l_recording_url.entity1
    JOIN recording ON recording.id = l_recording_url.entity0
   WHERE url.url LIKE '%deezer.com/%'
      OR url.url LIKE '%open.spotify.com/%'
      OR url.url LIKE '%apple.com/%'
      OR url.url LIKE '%tidal.com/%'
      OR url.url LIKE '%.bandcamp.com/track/%'
      OR url.url LIKE '%youtube.com/watch%'
      OR url.url LIKE '%youtu.be/%'
  ) extracted
 WHERE key IS NOT NULL
