#!/bin/bash
set -euo pipefail

MYSQL_HOST="${MYSQL_HOST:-host.docker.internal}"
MYSQL_PORT="${MYSQL_PORT:-3306}"
MYSQL_USER="${MYSQL_USER:-root}"
MYSQL_PASSWORD="${MYSQL_PASSWORD:?MYSQL_PASSWORD is required}"
DEV_CONFIG_PORT="${DEV_CONFIG_PORT:-18080}"
TEST_CONFIG_PORT="${TEST_CONFIG_PORT:-18081}"
TEST_CONFIG_DB="${TEST_CONFIG_DB:-ApolloConfigDBTest}"

MYSQL_OPTS=(
  --host="${MYSQL_HOST}"
  --port="${MYSQL_PORT}"
  --user="${MYSQL_USER}"
  --password="${MYSQL_PASSWORD}"
  --ssl-mode=DISABLED
)

wait_for_mysql() {
  local i
  for i in $(seq 1 60); do
    if mysql "${MYSQL_OPTS[@]}" -e "SELECT 1" >/dev/null 2>&1; then
      echo "[init-db] MySQL is ready (${MYSQL_HOST}:${MYSQL_PORT})"
      return 0
    fi
    echo "[init-db] Waiting for MySQL... (${i}/60)"
    sleep 2
  done
  echo "[init-db] ERROR: MySQL not available after 120s" >&2
  exit 1
}

is_portal_initialized() {
  local count
  count="$(mysql "${MYSQL_OPTS[@]}" -N -e \
    "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='ApolloPortalDB' AND table_name='Users'" 2>/dev/null || echo 0)"
  [[ "${count}" == "1" ]]
}

is_config_initialized() {
  local db_name="${1:-ApolloConfigDB}"
  local count
  count="$(mysql "${MYSQL_OPTS[@]}" -N -e \
    "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='${db_name}' AND table_name='ServerConfig'" 2>/dev/null || echo 0)"
  [[ "${count}" == "1" ]]
}

import_sql() {
  local file="$1"
  echo "[init-db] Importing ${file}..."
  mysql "${MYSQL_OPTS[@]}" < "${file}"
}

import_config_db() {
  local db_name="$1"
  local sql_file="$2"
  echo "[init-db] Importing ${sql_file} into ${db_name}..."
  sed "s/ApolloConfigDB/${db_name}/g" "${sql_file}" | mysql "${MYSQL_OPTS[@]}"
}

fix_eureka_url() {
  local db_name="$1"
  local config_port="$2"
  local eureka_url="http://localhost:${config_port}/eureka/"
  echo "[init-db] ${db_name} eureka.service.url -> ${eureka_url}"
  mysql "${MYSQL_OPTS[@]}" -e "
USE ${db_name};
UPDATE ServerConfig SET Value = '${eureka_url}' WHERE \`Key\` = 'eureka.service.url';
SELECT \`Key\`, Value FROM ServerConfig WHERE \`Key\` = 'eureka.service.url';
"
}

enable_test_env_in_portal() {
  echo "[init-db] Enabling TEST env in Portal (apollo.portal.envs)"
  mysql "${MYSQL_OPTS[@]}" -e "
USE ApolloPortalDB;
UPDATE ServerConfig
SET Value = CASE
  WHEN Value IS NULL OR Value = '' THEN 'dev,test'
  WHEN Value NOT LIKE '%test%' THEN CONCAT(Value, ',test')
  ELSE Value
END
WHERE \`Key\` = 'apollo.portal.envs';
SELECT \`Key\`, Value FROM ServerConfig WHERE \`Key\` = 'apollo.portal.envs';
"
}

if [[ "${1:-}" == "--fix-only" ]]; then
  wait_for_mysql
  fix_eureka_url "ApolloConfigDB" "${DEV_CONFIG_PORT}"
  if is_config_initialized "${TEST_CONFIG_DB}"; then
    fix_eureka_url "${TEST_CONFIG_DB}" "${TEST_CONFIG_PORT}"
  fi
  echo "[init-db] Eureka fix done"
  exit 0
fi

wait_for_mysql

if is_portal_initialized; then
  echo "[init-db] ApolloPortalDB already initialized, skip apolloportaldb.sql"
else
  import_sql "/sql/apolloportaldb.sql"
fi

if is_config_initialized "ApolloConfigDB"; then
  echo "[init-db] ApolloConfigDB already initialized, skip apolloconfigdb.sql"
else
  import_config_db "ApolloConfigDB" "/sql/apolloconfigdb.sql"
fi

fix_eureka_url "ApolloConfigDB" "${DEV_CONFIG_PORT}"

if is_config_initialized "${TEST_CONFIG_DB}"; then
  echo "[init-db] ${TEST_CONFIG_DB} already initialized, skip test config import"
else
  import_config_db "${TEST_CONFIG_DB}" "/sql/apolloconfigdb.sql"
fi

if is_config_initialized "${TEST_CONFIG_DB}"; then
  fix_eureka_url "${TEST_CONFIG_DB}" "${TEST_CONFIG_PORT}"
  enable_test_env_in_portal
fi

echo "[init-db] Done"
