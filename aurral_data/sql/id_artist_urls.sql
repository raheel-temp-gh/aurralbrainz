SELECT DISTINCT key, gid
  FROM (
    SELECT
      CASE
        WHEN url.url ~* '^https?://(?:www\.)?deezer\.com/(?:[a-z]{2}/)?artist/\d+'
          THEN 'deezer-artist:' || substring(url.url FROM 'deezer\.com/(?:[a-z]{2}/)?artist/(\d+)')
        WHEN url.url ~* '^https?://open\.spotify\.com/artist/[A-Za-z0-9]{22}(?:[/?#]|$)'
          THEN 'spotify-artist:' || substring(url.url FROM 'open\.spotify\.com/artist/([A-Za-z0-9]{22})')
        WHEN url.url ~* '^https?://(?:music|itunes)\.apple\.com/(?:[a-z]{2}/)?artist/(?:[^/]+/)?(?:id)?\d+'
          THEN 'apple-artist:' || substring(url.url FROM '(?:music|itunes)\.apple\.com/(?:[a-z]{2}/)?artist/(?:[^/]+/)?(?:id)?(\d+)')
        WHEN url.url ~* '^https?://(?:(?:www|listen)\.)?tidal\.com/(?:browse/)?artist/\d+'
          THEN 'tidal-artist:' || substring(url.url FROM 'tidal\.com/(?:browse/)?artist/(\d+)')
        WHEN url.url ~* '^https?://[a-z0-9][a-z0-9-]{0,62}\.bandcamp\.com/?$'
          AND lower(substring(url.url FROM '^https?://([a-z0-9][a-z0-9-]{0,62})\.bandcamp\.com')) NOT IN ('www', 'daily', 'bandcamp', 'music')
          THEN 'bandcamp-artist:' || lower(substring(url.url FROM '^https?://([a-z0-9][a-z0-9-]{0,62})\.bandcamp\.com'))
        WHEN url.url ~* '^https?://(?:(?:www|music)\.)?youtube\.com/channel/UC[A-Za-z0-9_-]{22}(?:[/?#]|$)'
          THEN 'youtube-artist:' || substring(url.url FROM 'youtube\.com/channel/(UC[A-Za-z0-9_-]{22})')
      END AS key,
      artist.gid
    FROM l_artist_url
    JOIN url ON url.id = l_artist_url.entity1
    JOIN artist ON artist.id = l_artist_url.entity0
   WHERE url.url LIKE '%deezer.com/%'
      OR url.url LIKE '%open.spotify.com/%'
      OR url.url LIKE '%apple.com/%'
      OR url.url LIKE '%tidal.com/%'
      OR url.url LIKE '%.bandcamp.com%'
      OR url.url LIKE '%youtube.com/channel/%'
  ) extracted
 WHERE key IS NOT NULL
