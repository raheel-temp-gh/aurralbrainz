SELECT artist.gid, genre.name, artist_tag.count
  FROM artist_tag
         JOIN tag ON tag.id = artist_tag.tag
         JOIN genre ON genre.name = tag.name
         JOIN artist ON artist.id = artist_tag.artist
 WHERE artist_tag.count > 0
