SELECT DISTINCT parent.name, child.name
  FROM l_genre_genre
         JOIN link ON link.id = l_genre_genre.link
         JOIN link_type ON link_type.id = link.link_type
         JOIN genre parent ON parent.id = l_genre_genre.entity0
         JOIN genre child ON child.id = l_genre_genre.entity1
 WHERE link_type.name = 'subgenre'
