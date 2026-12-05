-- Synthetic example. Intentionally incompatible with compatibility level 110.
SELECT value FROM STRING_SPLIT(N'east,west', N',');
SELECT [key], value FROM OPENJSON(N'{"example":42}');
SELECT value FROM GENERATE_SERIES(1, 4);
