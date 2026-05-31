#!/usr/bin/env python3
"""Import yscore apollo-cache properties into Apollo as YAML namespaces via Open API."""

import json
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

try:
    import yaml
except ImportError:
    subprocess.check_call([sys.executable, "-m", "pip", "install", "pyyaml", "-q"])
    import yaml

PORTAL = "http://127.0.0.1:18070"
APP_ID = "yscore"
ENV = "DEV"
CLUSTER = "default"
TOKEN = "yscore-import-token-2026"
CACHE_DIR = Path(r"C:\Users\Yin\yscore\apollo-cache\yscore\config-cache")

NAMESPACES = [
    "application",
    "db",
    "redis",
    "logging",
    "sms",
    "baigebao",
    "libao",
    "taikang",
]


def yaml_namespace_name(base: str) -> str:
    return f"{base}.yaml"


def request(method, path, body=None, params=None):
    url = f"{PORTAL}{path}"
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    data = None
    headers = {
        "Content-Type": "application/json;charset=UTF-8",
        "Authorization": TOKEN,
    }
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            text = resp.read().decode("utf-8")
            return resp.status, text
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")


def decode_java_unicode_escapes(value: str) -> str:
    """Decode Java properties \\uXXXX unicode escapes to real characters."""
    return re.sub(
        r"\\u([0-9a-fA-F]{4})",
        lambda m: chr(int(m.group(1), 16)),
        value,
    )


def parse_properties_file(path: Path) -> dict:
    props = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        value = value.replace("\\:", ":").replace("\\=", "=").replace("\\n", "\n").replace("\\#", "#")
        value = decode_java_unicode_escapes(value)
        props[key] = value
    return props


def nest_dict(flat: dict) -> dict:
    root = {}
    for key, value in flat.items():
        parts = key.split(".")
        node = root
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value
    return root


def to_yaml_content(flat: dict) -> str:
    nested = nest_dict(flat)
    return yaml.dump(
        nested,
        allow_unicode=True,
        default_flow_style=False,
        sort_keys=False,
        width=120,
    )


def namespace_exists(name: str) -> bool:
    status, text = request("GET", f"/openapi/v1/envs/{ENV}/apps/{APP_ID}/clusters/{CLUSTER}/namespaces")
    if status != 200:
        print(f"  WARN list namespaces failed: {status} {text[:160]}")
        return False
    items = json.loads(text)
    return any(x.get("namespaceName") == name for x in items)


def create_app_namespace(name: str):
    body = {
        "name": name,
        "appId": APP_ID,
        "format": "yaml",
        "isPublic": False,
        "comment": f"yscore {name} config",
        "dataChangeCreatedBy": "apollo",
    }
    status, text = request("POST", f"/openapi/v1/apps/{APP_ID}/appnamespaces", body)
    print(f"  CREATE appnamespace {name}: {status} {text[:160]}")


def ensure_yaml_namespace(base: str):
    name = yaml_namespace_name(base)
    if namespace_exists(name):
        print(f"  namespace {name} exists")
        return
    create_app_namespace(name)


def upsert_yaml_item(namespace_name: str, yaml_content: str):
    if len(yaml_content) > 20000:
        raise ValueError(f"{namespace_name} yaml exceeds Apollo 20000 char limit ({len(yaml_content)})")

    body = {
        "key": "content",
        "value": yaml_content,
        "comment": "imported from yscore apollo-cache",
        "dataChangeLastModifiedBy": "apollo",
        "dataChangeCreatedBy": "apollo",
    }
    status, text = request(
        "PUT",
        f"/openapi/v1/envs/{ENV}/apps/{APP_ID}/clusters/{CLUSTER}/namespaces/{namespace_name}/items/content",
        body,
        params={"createIfNotExists": "true"},
    )
    print(f"  UPSERT item {namespace_name}: {status}")
    if status not in (200, 201):
        print(f"    {text[:300]}")


def publish_namespace(namespace_name: str):
    body = {
        "releaseTitle": "import-yaml",
        "releaseComment": "import from yscore apollo-cache",
        "releasedBy": "apollo",
    }
    status, text = request(
        "POST",
        f"/openapi/v1/envs/{ENV}/apps/{APP_ID}/clusters/{CLUSTER}/namespaces/{namespace_name}/releases",
        body,
    )
    print(f"  RELEASE {namespace_name}: {status}")
    if status not in (200, 201):
        print(f"    {text[:300]}")


def main():
    targets = sys.argv[1:] if len(sys.argv) > 1 else NAMESPACES
    print(f"Import yscore config from {CACHE_DIR}")
    print(f"Portal Open API: {PORTAL}")
    for base in targets:
        prop_file = CACHE_DIR / f"{APP_ID}+default+{base}.properties"
        if not prop_file.exists():
            print(f"SKIP {base}: {prop_file} not found")
            continue

        namespace_name = yaml_namespace_name(base)
        print(f"\n=== {namespace_name} ===")
        flat = parse_properties_file(prop_file)
        yaml_content = to_yaml_content(flat)
        ensure_yaml_namespace(base)
        upsert_yaml_item(namespace_name, yaml_content)
        publish_namespace(namespace_name)

    print("\nDone. Verify: http://127.0.0.1:18070/config.html#/appid=yscore")
    print("Client namespaces: application.yaml,db.yaml,redis.yaml,logging.yaml,sms.yaml,baigebao.yaml,libao.yaml,taikang.yaml")


if __name__ == "__main__":
    main()
