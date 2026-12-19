SELECT release_group.gid, genre.name, release_group_tag.count
  FROM release_group_tag
         JOIN tag ON tag.id = release_group_tag.tag
         JOIN genre ON genre.name = tag.name
         JOIN release_group ON release_group.id = release_group_tag.release_group
 WHERE release_group_tag.count > 0
