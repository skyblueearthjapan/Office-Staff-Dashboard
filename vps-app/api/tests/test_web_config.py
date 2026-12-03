"""配備の設定の確認（nginx の CSP・compose・Dockerfile・Tunnel・手順書。ファイルを読むだけ。リポジトリの中で動かすときだけ）。"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

VPS_DIR = Path(__file__).resolve().parents[2]
WEB = VPS_DIR / "web"
APP_DIR = VPS_DIR / "api" / "app"

pytestmark = pytest.mark.skipif(not (WEB / "nginx.conf").exists(), reason="リポジトリの外（イメージの中）では確かめない")


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def rendered_nginx(frame_ancestors: str = "'self'") -> str:
    """公式 nginx イメージの envsubst と同じく、${FRAME_ANCESTORS} だけを置き換えた設定。"""
    return read(WEB / "nginx.conf").replace("${FRAME_ANCESTORS}", frame_ancestors)


def csp(conf: str) -> dict[str, str]:
    value = re.search(r'Content-Security-Policy "([^"]+)"', conf).group(1)
    return {d.split()[0]: " ".join(d.split()[1:]) for d in (x.strip() for x in value.split(";")) if d}


def test_csp_matches_spec():
    policy = csp(rendered_nginx())
    assert policy["default-src"] == "'self'"
    assert policy["script-src"] == "'self'"  # インラインの script は禁止（portal.js だけ）
    # 実装仕様 3 章の frame-src
    assert policy["frame-src"] == (
        "'self' https://*.lineworks-local.net https://script.google.com https://*.googleusercontent.com "
        "https://docs.google.com https://drive.google.com"
    )
    assert policy["frame-ancestors"] == "'self'"
    assert policy["object-src"] == "'none'"
    assert policy["base-uri"] == "'none'"
    assert policy["style-src"] == "'self' 'unsafe-inline' https://fonts.googleapis.com"
    assert policy["font-src"] == "https://fonts.gstatic.com"


def test_googleusercontent_stays_in_frame_src_with_reason():
    """GAS の /exec を埋め込むのに要るので残す。外さないよう、理由をコメントに書いてある。"""
    conf = read(WEB / "nginx.conf")
    assert "https://*.googleusercontent.com" in csp(rendered_nginx())["frame-src"].split()
    comments = "\n".join(line for line in conf.splitlines() if line.strip().startswith("#"))
    assert "*.googleusercontent.com は外さない" in comments.replace("https://", "")


def test_frame_ancestors_comes_from_env_and_no_x_frame_options():
    conf = read(WEB / "nginx.conf")
    assert "frame-ancestors ${FRAME_ANCESTORS}" in conf
    # 置き換える変数は FRAME_ANCESTORS だけ（nginx の $変数 を envsubst に消させない）
    assert set(re.findall(r"\$\{([A-Z_]+)\}", conf)) == {"FRAME_ANCESTORS"}
    assert "X-Frame-Options" not in re.sub(r"#.*", "", conf)
    other = csp(rendered_nginx("'self' https://example.lineworks-local.net"))
    assert other["frame-ancestors"] == "'self' https://example.lineworks-local.net"


def test_nginx_headers_only_at_server_level_and_routes():
    conf = re.sub(r"#[^\n]*", "", rendered_nginx())
    for block in re.findall(r"location [^{]+\{([^}]*)\}", conf):
        assert "add_header" not in block  # location の add_header は server の分を消す
    assert "$http_cf_connecting_ip" in conf
    assert "$proxy_add_x_forwarded_for" not in conf
    locations = dict(re.findall(r"^\s*location ([^{\n]+?)\s*\{([^}]*)\}", conf, flags=re.M))
    assert set(locations) == {"/static/", "/"}
    assert "proxy_pass http://portal_api;" in locations["/"]
    assert "proxy_set_header X-Forwarded-For $portal_client_ip;" in locations["/"]
    assert "proxy_pass" not in locations["/static/"] and "try_files $uri =404;" in locations["/static/"]
    assert "server api:8000;" in conf


def test_inline_script_is_gone_from_templates():
    for path in (APP_DIR / "templates").glob("*.j2"):
        html = read(path)
        assert not re.search(r"<script(?![^>]*\ssrc=)[^>]*>", html), path.name
        assert not re.search(r"\son[a-z]+=", html), path.name  # onclick などのインラインのハンドラ
    assert (WEB / "static" / "portal.js").exists()
    assert (WEB / "static" / "portal.css").exists()
    assert (WEB / "static" / "icon.jpg").read_bytes()[:3] == b"\xff\xd8\xff"


def test_css_is_copied_from_gas_index_html():
    """src/Index.html の <style> の中身が portal.css にそのまま入っている（見た目を変えない）。"""
    gas = VPS_DIR.parent / "src" / "Index.html"
    if not gas.exists():
        pytest.skip("src/Index.html が無い")
    style = re.search(r"<style>\n(.*?)\n\s*</style>", read(gas), flags=re.S).group(1)
    css = read(WEB / "static" / "portal.css")
    normalize = lambda text: [line.strip() for line in text.splitlines() if line.strip()]  # noqa: E731
    gas_lines = normalize(style)
    css_lines = normalize(css)
    start = css_lines.index(gas_lines[0])
    assert css_lines[start:start + len(gas_lines)] == gas_lines


def test_compose_names_network_and_no_host_ports():
    compose = read(VPS_DIR / "docker-compose.yml")
    assert re.search(r"^name: portal$", compose, flags=re.M)
    names = re.findall(r"container_name: (\S+)", compose)
    assert sorted(names) == ["portal-api", "portal-tunnel", "portal-web"]
    assert "name: portal-data" in compose and "name: portal-net" in compose
    assert "subnet: ${PORTAL_NET_SUBNET:-10.100.0.0/24}" in compose
    assert "ipv4_address: ${PORTAL_WEB_IP:-10.100.0.10}" in compose
    assert "FORWARDED_ALLOW_IPS: ${PORTAL_WEB_IP:-10.100.0.10}" in compose
    assert "portal-data:/data" in compose
    assert not re.search(r"^\s+ports:", compose, flags=re.M)  # ホストにポートを出さない
    image = re.search(r"cloudflare/cloudflared:(\S+)", compose).group(1)
    assert re.fullmatch(r"\d{4}\.\d+\.\d+", image)
    # DB・worker・バックアップは無い
    for word in ("postgres", "worker", "backup", "DATABASE_URL"):
        assert word not in compose
    assert "./web/nginx.conf:/etc/nginx/templates/default.conf.template:ro" in compose
    assert "./web/static:/usr/share/nginx/html/static:ro" in compose
    assert "NGINX_ENVSUBST_FILTER: ^FRAME_ANCESTORS$$" in compose
    web = compose.split("\n  web:\n", 1)[1].split("\n  cloudflared:\n", 1)[0]
    assert "FRAME_ANCESTORS: ${FRAME_ANCESTORS}" in web


def test_compose_passes_every_setting_key():
    """config.Settings の値はすべて compose から api に渡す（渡し忘れると起動しない・効かない）。"""
    from app.config import Settings

    compose = read(VPS_DIR / "docker-compose.yml")
    env_example = read(VPS_DIR / ".env.example")
    for field in Settings.model_fields:
        key = field.upper()
        assert f"      {key}: " in compose, key
        if key != "DATA_DIR":
            assert re.search(rf"^{key}=", env_example, flags=re.M), key


def test_env_example_values():
    env = dict(line.split("=", 1) for line in read(VPS_DIR / ".env.example").splitlines()
               if line and not line.startswith("#"))
    assert env["PUBLIC_ORIGIN"] == "https://portal.lineworks-local.net"
    assert env["FRAME_ANCESTORS"] == "\"'self'\""  # 二重引用符で囲む（compose が単引用符を外さないように）
    assert env["SESSION_MAX_AGE_DAYS"] == "90"
    assert env["PORTAL_NET_SUBNET"] == "10.100.0.0/24" and env["PORTAL_WEB_IP"] == "10.100.0.10"
    from app.config import PROD_SHEET_ID

    assert env["PORTAL_SHEET_ID"] == PROD_SHEET_ID
    # 秘密の欄は空のまま
    for key in ("GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET", "SESSION_SECRET", "TUNNEL_TOKEN"):
        assert env[key] == "", key
    assert "Internal Portal (VPS)" in read(VPS_DIR / ".env.example")


def test_dockerfile_pins_base_and_runtime_stage():
    dockerfile = read(VPS_DIR / "api" / "Dockerfile")
    assert "FROM python:3.12-slim-bookworm AS base" in dockerfile
    code = re.sub(r"#.*", "", dockerfile)
    assert "alembic" not in code
    assert "--forwarded-allow-ips='*'" not in dockerfile
    assert "chown -R app:app /app /data" in code
    stages = re.split(r"^FROM ", dockerfile, flags=re.M)
    assert stages[-1].startswith("base AS runtime")
    base = next(s for s in stages if s.startswith("python:"))
    assert "tests" not in re.sub(r"#.*", "", base) and "requirements-dev" not in base


def test_tunnel_script_targets_portal_and_stops_on_existing_tunnel():
    script = read(VPS_DIR / "cloudflare" / "setup_tunnel.py")
    assert 'ZONE = "lineworks-local.net"' in script
    assert 'HOSTNAME = "portal.lineworks-local.net"' in script
    assert 'TUNNEL_NAME = "portal-vps"' in script
    assert 'SERVICE_URL = "http://web:80"' in script
    assert "if tunnels:\n        sys.exit(" in script  # 同じ名前の Tunnel があれば止まる
    assert "if recs:\n        sys.exit(" in script  # 同じホスト名の DNS があれば止まる


def test_runbook_uses_git_archive_and_portal_values():
    runbook = read(VPS_DIR / "docs" / "RUNBOOK.md")
    assert "git archive" in runbook and "/opt/portal" in runbook
    assert "git pull" not in runbook
    assert "portal.lineworks-local.net" in runbook and "portal-vps" in runbook
    assert "Internal Portal (VPS)" in runbook


def test_runbook_explains_session_secret_rotation_and_icon_folders():
    runbook = read(VPS_DIR / "docs" / "RUNBOOK.md")
    rotation = runbook.split("## 全員をログアウトさせる（SESSION_SECRET を変える）", 1)[1].split("\n## ", 1)[0]
    assert "辞めた人" in rotation and "docker compose up -d api" in rotation
    icons = runbook.split("## アイコンのフォルダ（ICON_FOLDER_IDS）", 1)[1].split("\n## ", 1)[0]
    assert "tools/list_icon_parents.py" in icons and "ICON_FOLDER_IDS=" in icons
    assert (VPS_DIR / "tools" / "list_icon_parents.py").exists()


def test_gitattributes_keeps_lf_for_vps_files():
    attrs = read(VPS_DIR / ".gitattributes")
    for pattern in ("*.sh text eol=lf", "*.conf text eol=lf", "*.py text eol=lf", "Dockerfile text eol=lf"):
        assert pattern in attrs


def test_portal_never_writes_to_google():
    """シート・ドライブへ書く API を使っていない（読むだけ。実装仕様 1 章）。"""
    code = "\n".join(read(p) for p in APP_DIR.rglob("*.py"))
    for word in (":batchUpdate", ":append", ":clear", "session.post", "session.put", "session.patch",
                 "session.delete", "/auth/spreadsheets\"", "/auth/drive\""):
        assert word not in code, word


# 写し残しの確認で、意図して残している行（パスと、その行に含まれる文字）
INTENTIONAL = {
    # 埋め込む側のアプリの名前（実装仕様 3 章: 各アプリの FRAME_ANCESTORS に足してもらう連絡先）
    ("docs/RUNBOOK.md", "inout・rooms・car・bento"),
    # テストの見本のタブ（今の超特大カードの 4 つ目のタブ）
    ("api/tests/conftest.py", "https://bento.lineworks-local.net/"),
    ("api/tests/conftest.py", "お弁当予約"),
    ("api/tests/test_pages.py", "お弁当予約"),
    ("api/tests/test_portal.py", "お弁当予約"),
}


def test_no_reference_app_names_left():
    """参照実装から写した後、その固有の文字列（名前・Tunnel・サブネット）が残っていない（意図した見本を除く）。"""
    # このファイル自体（調べる語と INTENTIONAL の表を持つ）は調べない
    pattern = re.compile(r"bento|お弁当|10\.96\.", flags=re.I)
    skip = {".venv", "node_modules", "__pycache__", ".pytest_cache"}
    hits = []
    for path in VPS_DIR.rglob("*"):
        rel = path.relative_to(VPS_DIR).as_posix()
        if not path.is_file() or skip & set(rel.split("/")) or path == Path(__file__).resolve():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if pattern.search(line) and not any(rel == p and s in line for p, s in INTENTIONAL):
                hits.append(f"{rel}:{n}: {line.strip()[:80]}")
    assert hits == []
