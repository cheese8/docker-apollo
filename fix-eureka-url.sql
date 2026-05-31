-- 由 scripts/init-db.sh 在 docker compose up 时自动执行
-- 手动修复时可执行: docker compose run --rm apollo-db-init
USE ApolloConfigDB;

UPDATE ServerConfig
SET Value = 'http://localhost:18080/eureka/'
WHERE `Key` = 'eureka.service.url';

SELECT `Key`, Value FROM ServerConfig WHERE `Key` = 'eureka.service.url';
