WITH album_links AS (
  SELECT url.url, release_group.gid
    FROM l_release_url
    JOIN url ON url.id = l_release_url.entity1
    JOIN release ON release.id = l_release_url.entity0
    JOIN release_group ON release_group.id = release.release_group
   WHERE url.url LIKE '%deezer.com/%'
      OR url.url LIKE '%open.spotify.com/%'
      OR url.url LIKE '%apple.com/%'
      OR url.url LIKE '%tidal.com/%'
      OR url.url LIKE '%.bandcamp.com/album/%'
  UNION ALL
  SELECT url.url, release_group.gid
    FROM l_release_group_url
    JOIN url ON url.id = l_release_group_url.entity1
    JOIN release_group ON release_group.id = l_release_group_url.entity0
   WHERE url.url LIKE '%deezer.com/%'
      OR url.url LIKE '%open.spotify.com/%'
      OR url.url LIKE '%apple.com/%'
      OR url.url LIKE '%tidal.com/%'
      OR url.url LIKE '%.bandcamp.com/album/%'
)
SELECT DISTINCT key, gid
  FROM (
    SELECT
      CASE
        WHEN url ~* '^https?://(?:www\.)?deezer\.com/(?:[a-z]{2}/)?album/\d+'
          THEN 'deezer-album:' || substring(url FROM 'deezer\.com/(?:[a-z]{2}/)?album/(\d+)')
        WHEN url ~* '^https?://open\.spotify\.com/album/[A-Za-z0-9]{22}(?:[/?#]|$)'
          THEN 'spotify-album:' || substring(url FROM 'open\.spotify\.com/album/([A-Za-z0-9]{22})')
        WHEN url ~* '^https?://(?:music|itunes)\.apple\.com/(?:[a-z]{2}/)?album/(?:[^/]+/)?(?:id)?\d+'
          AND url !~* '[?&]i=\d+'
          THEN 'apple-album:' || substring(url FROM '(?:music|itunes)\.apple\.com/(?:[a-z]{2}/)?album/(?:[^/]+/)?(?:id)?(\d+)')
        WHEN url ~* '^https?://(?:(?:www|listen)\.)?tidal\.com/(?:browse/)?album/\d+'
          THEN 'tidal-album:' || substring(url FROM 'tidal\.com/(?:browse/)?album/(\d+)')
        WHEN url ~* '^https?://[a-z0-9][a-z0-9-]{0,62}\.bandcamp\.com/album/[a-z0-9_-]+'
          THEN 'bandcamp-album:' || lower(substring(url FROM '^https?://([a-z0-9][a-z0-9-]{0,62})\.bandcamp\.com/album/')) || '/' || lower(substring(url FROM '\.bandcamp\.com/album/([a-z0-9_-]+)'))
      END AS key,
      gid
    FROM album_links
  ) extracted
 WHERE key IS NOT NULL
