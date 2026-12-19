SELECT d.gid, p.gid, p.name, coalesce(pt.name, ''), ac.depth
  FROM area_containment ac
  JOIN area d ON d.id = ac.descendant
  JOIN area p ON p.id = ac.parent
  LEFT JOIN area_type pt ON pt.id = p.type
 WHERE pt.name IN ('City', 'Subdivision', 'Country', 'Municipality')
