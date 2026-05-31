#!/usr/bin/env python3
"""Move success-url / fail-url from baigebao, libao, taikang into pay-redirect.yaml."""

import importlib.util
import json
import sys
from collections import Counter
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

try:
    import yaml
except ImportError:
    import subprocess

    subprocess.check_call([sys.executable, "-m", "pip", "install", "pyyaml", "-q"])
    import yaml

PORTAL = "http://127.0.0.1:18070"
APP_ID = "yscore"
ENV = "DEV"
CLUSTER = "default"
TOKEN = "yscore-import-token-2026"
NEW_NAMESPACE_BASE = "pay-redirect"
NEW_NAMESPACE = f"{NEW_NAMESPACE_BASE}.yaml"
CACHE_DIR = Path(r"C:\Users\Yin\yscore\apollo-cache\yscore\config-cache")

VENDOR_PATHS = {
    "baigebao": (["ys", "baigebao"], "baigebao.yaml"),
    "libao": (["ys", "libao"], "libao.yaml"),
    "taikang": (["ys", "taikang", "pay"], "taikang.yaml"),
}


def load_import_helpers():
    spec = importlib.util.spec_from_file_location(
        "import_yscore", Path(__file__).with_name("import-yscore-to-apollo.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")


def parse_json_map(raw: str) -> dict:
    return json.loads(raw.replace("\\#", "#"))


def get_vendor_url_maps(imp):
    maps = {}
    for vendor, (path, _) in VENDOR_PATHS.items():
        props = imp.parse_properties_file(CACHE_DIR / f"{APP_ID}+default+{vendor}.properties")
        node = imp.nest_dict(props)
        for part in path:
            node = node[part]
        maps[vendor] = {
            "success-url": parse_json_map(node["success-url"]),
            "fail-url": parse_json_map(node["fail-url"]),
        }
    return maps


def pick_url(vendor_values: dict) -> str:
    """Pick one URL when multiple vendors define the same shortCode."""
    values = [v for v in vendor_values.values() if v]
    if not values:
        return ""
    counts = Counter(values)
    return counts.most_common(1)[0][0]


def build_pay_redirect(maps: dict) -> dict:
    all_codes = sorted(
        set().union(
            *[
                set(m["success-url"]) | set(m["fail-url"])
                for m in maps.values()
            ]
        )
    )
    success_url_map = {}
    fail_url_map = {}
    for code in all_codes:
        success = {
            vendor: maps[vendor]["success-url"].get(code)
            for vendor in maps
            if code in maps[vendor]["success-url"]
        }
        fail = {
            vendor: maps[vendor]["fail-url"].get(code)
            for vendor in maps
            if code in maps[vendor]["fail-url"]
        }
        success_url_map[code] = pick_url(success)
        fail_url_map[code] = pick_url(fail)
    return {
        "ys": {
            "pay-redirect": {
                "successUrlMap": success_url_map,
                "failUrlMap": fail_url_map,
            }
        }
    }


def namespace_exists(name: str) -> bool:
    status, text = request("GET", f"/openapi/v1/envs/{ENV}/apps/{APP_ID}/clusters/{CLUSTER}/namespaces")
    if status != 200:
        return False
    return any(x.get("namespaceName") == name for x in json.loads(text))


def create_namespace(base_name: str):
    body = {
        "name": base_name,
        "appId": APP_ID,
        "format": "yaml",
        "isPublic": False,
        "comment": "支付成功/失败跳转页，按 shortCode 配置",
        "dataChangeCreatedBy": "apollo",
    }
    status, text = request("POST", f"/openapi/v1/apps/{APP_ID}/appnamespaces", body)
    print(f"CREATE {base_name} -> {base_name}.yaml: {status} {text[:120]}")


def upsert_namespace_content(namespace_name: str, content: str):
    body = {
        "key": "content",
        "value": content,
        "comment": "pay redirect by shortCode",
        "dataChangeLastModifiedBy": "apollo",
        "dataChangeCreatedBy": "apollo",
    }
    status, text = request(
        "PUT",
        f"/openapi/v1/envs/{ENV}/apps/{APP_ID}/clusters/{CLUSTER}/namespaces/{namespace_name}/items/content",
        body,
        params={"createIfNotExists": "true"},
    )
    print(f"UPSERT {namespace_name}: {status}")
    if status not in (200, 201):
        print(text[:300])


def publish(namespace_name: str, comment: str):
    body = {
        "releaseTitle": "migrate-pay-redirect",
        "releaseComment": comment,
        "releasedBy": "apollo",
    }
    status, text = request(
        "POST",
        f"/openapi/v1/envs/{ENV}/apps/{APP_ID}/clusters/{CLUSTER}/namespaces/{namespace_name}/releases",
        body,
    )
    print(f"RELEASE {namespace_name}: {status}")
    if status not in (200, 201):
        print(text[:300])


def fetch_namespace_yaml(namespace_name: str) -> dict:
    status, text = request(
        "GET",
        f"/openapi/v1/envs/{ENV}/apps/{APP_ID}/clusters/{CLUSTER}/namespaces/{namespace_name}/releases/latest",
    )
    if status != 200:
        raise RuntimeError(f"fetch {namespace_name} failed: {status} {text[:200]}")
    content = json.loads(text)["configurations"]["content"]
    return yaml.safe_load(content)


def remove_url_keys_from_vendors():
    for _, (path, namespace_name) in VENDOR_PATHS.items():
        data = fetch_namespace_yaml(namespace_name)
        node = data
        for part in path:
            node = node[part]
        node.pop("success-url", None)
        node.pop("fail-url", None)
        content = yaml.dump(
            data,
            allow_unicode=True,
            default_flow_style=False,
            sort_keys=False,
            width=120,
        )
        upsert_namespace_content(namespace_name, content)
        publish(namespace_name, f"remove success-url/fail-url, moved to {NEW_NAMESPACE}")


def main():
    imp = load_import_helpers()
    maps = get_vendor_url_maps(imp)
    pay_redirect = build_pay_redirect(maps)
    content = yaml.dump(
        pay_redirect,
        allow_unicode=True,
        default_flow_style=False,
        sort_keys=False,
        width=120,
    )

    print(f"New namespace: {NEW_NAMESPACE}")
    pr = pay_redirect["ys"]["pay-redirect"]
    print(f"successUrlMap keys: {len(pr['successUrlMap'])}, failUrlMap keys: {len(pr['failUrlMap'])}")

    if not namespace_exists(NEW_NAMESPACE):
        create_namespace(NEW_NAMESPACE_BASE)
    upsert_namespace_content(NEW_NAMESPACE, content)
    publish(NEW_NAMESPACE, "successUrlMap / failUrlMap by shortCode")

    has_urls = False
    for _, (path, namespace_name) in VENDOR_PATHS.items():
        data = fetch_namespace_yaml(namespace_name)
        node = data
        for part in path:
            node = node.get(part, {})
        if "success-url" in node or "fail-url" in node:
            has_urls = True
            break
    if has_urls:
        print("\nUpdating vendor namespaces...")
        remove_url_keys_from_vendors()
    else:
        print("\nVendor namespaces already without success-url/fail-url, skip.")
    print("\nDone.")


if __name__ == "__main__":
    main()
