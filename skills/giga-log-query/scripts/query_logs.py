#!/usr/bin/env python3
"""
GIGA 统一日志查询脚本（支持 UAT Kibana + PRE GIGA Monitor/SLS）
仅依赖 Python 3 标准库（Python 3.7+），兼容 macOS / Windows / Linux。
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import http.cookiejar
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SKILL_CONFIG_NAME = "giga-log-query"

# PRE (IT研效通 + GIGA Monitor + 阿里云 SLS)
PRE_ENV = "pre"
ITDW_ORIGIN = "https://itdw.oristand.com"
MP_ORIGIN = "https://mp.oristand.com"
SLS_ORIGIN = "https://sls.console.aliyun.com"
CASDOOR_CLIENT_ID = "9753c04aceef699ea7f6"
CASDOOR_REDIRECT_URI = f"{MP_ORIGIN}/jeecg-boot/sys/callback"

# UAT (Kibana 7.17 / ELK)
UAT_ELK_ORIGIN = "http://tester.elk.orsd.tech"

CATALOG_TTL_SEC = 10 * 60
MP_TOKEN_TTL_SEC = 3 * 60 * 60
SLS_TOKEN_BUFFER_SEC = 120
HTTP_TIMEOUT_SEC = 20

PRE_PASSWORD_KEYS = ("PRE_GIGA_PASSWORD1", "PRE_GIGA_PASSWORD2")

ENV_TEMPLATE = """# GIGA 日志查询凭证
# 该文件位于用户独立配置目录，npx skills 更新时不会被覆盖，也不会提交到 git
# 两套凭证互不阻塞，使用哪个环境就填写对应字段即可

# PRE 预发环境：IT研效通 / GIGA Monitor（https://mp.oristand.com）
# 支持配置 2 个交替使用的密码（至少填写其中 1 个，空值自动跳过；登录按 1 -> 2 顺序尝试）
PRE_GIGA_USERNAME=
PRE_GIGA_PASSWORD1=
PRE_GIGA_PASSWORD2=

# UAT 测试环境：Kibana / ELK（http://tester.elk.orsd.tech）
UAT_ELK_USERNAME=
UAT_ELK_PASSWORD=
"""


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def emit(payload: dict, exit_code: int = 0) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    sys.exit(exit_code)


def get_config_dir() -> Path:
    override = os.environ.get("GIGA_LOG_QUERY_CONFIG_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    if sys.platform == "win32" or os.name == "nt":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / SKILL_CONFIG_NAME
    xdg = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(xdg).expanduser() / SKILL_CONFIG_NAME


def get_paths() -> tuple[Path, Path, Path]:
    cfg_dir = get_config_dir()
    return cfg_dir, cfg_dir / ".env", cfg_dir / "cache.json"


def safe_chmod(path: Path, mode: int) -> None:
    if sys.platform != "win32" and os.name != "nt":
        try:
            os.chmod(path, mode)
        except OSError:
            pass


def ensure_env_file() -> tuple[Path, bool]:
    cfg_dir, env_path, _ = get_paths()
    if not cfg_dir.exists():
        cfg_dir.mkdir(parents=True, exist_ok=True)
        safe_chmod(cfg_dir, 0o700)
    if not env_path.exists():
        env_path.write_text(ENV_TEMPLATE, encoding="utf-8")
        safe_chmod(env_path, 0o600)
        return env_path, True
    return env_path, False


def parse_dotenv(env_path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    raw = env_path.read_text(encoding="utf-8-sig")
    for line in raw.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        key, val = s.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
            val = val[1:-1]
        if key:
            data[key] = val
    return data


def get_pre_password_candidates(parsed: dict[str, str]) -> list[tuple[str, str]]:
    candidates: list[tuple[str, str]] = []
    seen: set[str] = set()
    for key in PRE_PASSWORD_KEYS:
        val = (os.environ.get(key) or parsed.get(key) or "").strip()
        if not val or val in seen:
            continue
        seen.add(val)
        candidates.append((key, val))
    return candidates


def is_pre_password_expired_error(msg: str) -> bool:
    return "your password has expired" in (msg or "").lower()


def load_env_creds(env: str) -> dict:
    env_path, created = ensure_env_file()
    parsed = parse_dotenv(env_path)

    if env == "pre":
        username = (os.environ.get("PRE_GIGA_USERNAME") or parsed.get("PRE_GIGA_USERNAME") or "").strip()
        password_candidates = get_pre_password_candidates(parsed)
        missing = []
        if not username:
            missing.append("PRE_GIGA_USERNAME")
        if not password_candidates:
            missing.append("PRE_GIGA_PASSWORD1 (或 PRE_GIGA_PASSWORD2)")
        if missing:
            label = "PRE（研效通邮箱与密码，PRE_GIGA_PASSWORD1 / PRE_GIGA_PASSWORD2 至少填 1 个）"
            emit(
                {
                    "status": "NEEDS_CONFIG",
                    "env": env,
                    "env_path": str(env_path),
                    "created": created,
                    "platform": sys.platform,
                    "missing_fields": missing,
                    "message": (
                        f"已创建凭证模板文件 {env_path}，请先填写 {label}（{', '.join(missing)}）后再重新查询。"
                        if created
                        else f"配置文件 {env_path} 缺少 {label}（{', '.join(missing)}），请补全后再重新查询。"
                    ),
                },
                2,
            )
        return {
            "username": username,
            "passwords": password_candidates,
            "env_path": str(env_path),
        }

    if env == "uat":
        user_key, pass_key = "UAT_ELK_USERNAME", "UAT_ELK_PASSWORD"
        label = "UAT（Kibana 账号与密码）"
    else:
        emit({"status": "ENV_FORBIDDEN", "message": f"不支持的环境 '{env}'，仅允许 uat 或 pre。"}, 3)
        raise AssertionError("unreachable")

    username = (os.environ.get(user_key) or parsed.get(user_key) or "").strip()
    password = (os.environ.get(pass_key) or parsed.get(pass_key) or "").strip()

    missing = []
    if not username:
        missing.append(user_key)
    if not password:
        missing.append(pass_key)

    if missing:
        emit(
            {
                "status": "NEEDS_CONFIG",
                "env": env,
                "env_path": str(env_path),
                "created": created,
                "platform": sys.platform,
                "missing_fields": missing,
                "message": (
                    f"已创建凭证模板文件 {env_path}，请先填写 {label}（{', '.join(missing)}）后再重新查询。"
                    if created
                    else f"配置文件 {env_path} 缺少 {label}（{', '.join(missing)}），请补全后再重新查询。"
                ),
            },
            2,
        )

    return {"username": username, "password": password, "env_path": str(env_path)}


def load_cache() -> dict:
    _, _, cache_path = get_paths()
    if cache_path.exists():
        try:
            obj = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(obj, dict):
                return obj
        except (OSError, json.JSONDecodeError):
            pass
    return {}


def save_cache(cache: dict) -> None:
    cfg_dir, _, cache_path = get_paths()
    if not cfg_dir.exists():
        cfg_dir.mkdir(parents=True, exist_ok=True)
        safe_chmod(cfg_dir, 0o700)
    cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    safe_chmod(cache_path, 0o600)


def decode_jwt_exp(token: str) -> int:
    try:
        parts = token.split(".")
        if len(parts) < 2:
            return 0
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        exp = payload.get("exp")
        return int(exp) if isinstance(exp, (int, float)) else 0
    except Exception:
        return 0


def http_request(
    url: str,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
    opener: urllib.request.OpenerDirector | None = None,
    timeout: int = HTTP_TIMEOUT_SEC,
) -> tuple[int, dict[str, str], bytes]:
    req = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    try:
        if opener is not None:
            resp = opener.open(req, timeout=timeout)
        else:
            resp = urllib.request.urlopen(req, timeout=timeout)
        with resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as e:
        raw = e.read() if e.fp else b""
        hdrs = {k.lower(): v for k, v in e.headers.items()} if e.headers else {}
        return e.code, hdrs, raw


# ======================== 时间解析与三档递进 ========================


def parse_duration_sec(expr: str) -> int:
    m = re.match(r"^\s*(\d+)\s*(s|sec|m|min|h|hr|d|day)s?\s*$", expr, re.I)
    if not m:
        raise ValueError(f"无法解析时间范围 '{expr}'，示例：15m、1h、6h、24h、2d")
    val = int(m.group(1))
    unit = m.group(2).lower()
    if unit.startswith("s"):
        return val
    if unit.startswith("m"):
        return val * 60
    if unit.startswith("h"):
        return val * 3600
    if unit.startswith("d"):
        return val * 86400
    return val * 60


def parse_time_sec(val: str | None) -> int | None:
    if val is None or not str(val).strip():
        return None
    s = str(val).strip()
    if re.match(r"^\d{10}$", s):
        return int(s)
    if re.match(r"^\d{13}$", s):
        return int(s) // 1000
    norm = s.replace(" ", "T")
    if norm.endswith("Z"):
        norm = norm[:-1] + "+00:00"
    try:
        parsed = dt.datetime.fromisoformat(norm)
        if parsed.tzinfo is None:
            local_tz = dt.datetime.now().astimezone().tzinfo
            parsed = parsed.replace(tzinfo=local_tz)
        return int(parsed.timestamp())
    except ValueError as exc:
        raise ValueError(
            f"无法解析时间 '{val}'，请使用秒级时间戳或如 '2026-12-11 09:00:00'"
        ) from exc


def build_time_windows(
    range_expr: str | None,
    from_str: str | None,
    to_str: str | None,
    auto_expand: bool,
) -> tuple[list[tuple[str, int, int]], bool]:
    now_dt = dt.datetime.now().astimezone()
    now_sec = int(now_dt.timestamp())

    # 用户显式指定时间：严格执行单次查询，不自动扩大
    if range_expr or from_str or to_str:
        to_sec = parse_time_sec(to_str) or now_sec
        if from_str:
            from_sec = parse_time_sec(from_str)
            assert from_sec is not None
        else:
            from_sec = to_sec - parse_duration_sec(range_expr or "1h")
        if from_sec >= to_sec:
            raise ValueError(f"起始时间 ({from_sec}) 必须早于结束时间 ({to_sec})")
        return [("custom", from_sec, to_sec)], False

    # 未指定时间：严格按 最近1h -> 今天 -> 昨天+今天 递进
    today_start = int(now_dt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    yesterday_start = int((now_dt - dt.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    last_1h_start = now_sec - 3600

    windows: list[tuple[str, int, int]] = [("last_1h", last_1h_start, now_sec)]
    if auto_expand:
        if today_start < last_1h_start:
            windows.append(("today", today_start, now_sec))
        windows.append(("yesterday_and_today", yesterday_start, now_sec))
    return windows, auto_expand


def fmt_local_iso(ts_sec: int) -> str:
    return dt.datetime.fromtimestamp(ts_sec).astimezone().isoformat(timespec="seconds")


# ======================== URL 识别 ========================


def parse_input_url(raw_url: str) -> dict:
    u = urllib.parse.urlparse(raw_url.strip())
    host = (u.hostname or "").lower()
    if host == "mp.oristand.com":
        qs = urllib.parse.parse_qs(u.query)
        logstore_id = (qs.get("logstoreId") or qs.get("logStoreId") or [""])[0].strip()
        logstore = (qs.get("logstore") or [""])[0].strip()
        if not logstore_id and not logstore:
            raise ValueError(f"PRE 链接中未找到 logstoreId 或 logstore 参数: {raw_url}")
        return {"env": "pre", "logStoreId": logstore_id, "logstore": logstore}

    if host == "tester.elk.orsd.tech":
        combined = urllib.parse.unquote(raw_url)
        m = re.search(r"index:['\"]([^'\"]+)['\"]", combined)
        index_id = m.group(1).strip() if m else ""
        if not index_id:
            raise ValueError(f"UAT Kibana 链接中未找到 index 参数: {raw_url}")
        return {"env": "uat", "indexId": index_id}

    raise ValueError(
        f"无法识别该链接所属平台（仅支持 mp.oristand.com [PRE] 与 tester.elk.orsd.tech [UAT]）: {raw_url}"
    )


# ======================== 纯标准库 AES-128-CBC（Casdoor passwordObfuscator） ========================

_AES_SBOX = (
    0x63, 0x7C, 0x77, 0x7B, 0xF2, 0x6B, 0x6F, 0xC5, 0x30, 0x01, 0x67, 0x2B, 0xFE, 0xD7, 0xAB, 0x76,
    0xCA, 0x82, 0xC9, 0x7D, 0xFA, 0x59, 0x47, 0xF0, 0xAD, 0xD4, 0xA2, 0xAF, 0x9C, 0xA4, 0x72, 0xC0,
    0xB7, 0xFD, 0x93, 0x26, 0x36, 0x3F, 0xF7, 0xCC, 0x34, 0xA5, 0xE5, 0xF1, 0x71, 0xD8, 0x31, 0x15,
    0x04, 0xC7, 0x23, 0xC3, 0x18, 0x96, 0x05, 0x9A, 0x07, 0x12, 0x80, 0xE2, 0xEB, 0x27, 0xB2, 0x75,
    0x09, 0x83, 0x2C, 0x1A, 0x1B, 0x6E, 0x5A, 0xA0, 0x52, 0x3B, 0xD6, 0xB3, 0x29, 0xE3, 0x2F, 0x84,
    0x53, 0xD1, 0x00, 0xED, 0x20, 0xFC, 0xB1, 0x5B, 0x6A, 0xCB, 0xBE, 0x39, 0x4A, 0x4C, 0x58, 0xCF,
    0xD0, 0xEF, 0xAA, 0xFB, 0x43, 0x4D, 0x33, 0x85, 0x45, 0xF9, 0x02, 0x7F, 0x50, 0x3C, 0x9F, 0xA8,
    0x51, 0xA3, 0x40, 0x8F, 0x92, 0x9D, 0x38, 0xF5, 0xBC, 0xB6, 0xDA, 0x21, 0x10, 0xFF, 0xF3, 0xD2,
    0xCD, 0x0C, 0x13, 0xEC, 0x5F, 0x97, 0x44, 0x17, 0xC4, 0xA7, 0x7E, 0x3D, 0x64, 0x5D, 0x19, 0x73,
    0x60, 0x81, 0x4F, 0xDC, 0x22, 0x2A, 0x90, 0x88, 0x46, 0xEE, 0xB8, 0x14, 0xDE, 0x5E, 0x0B, 0xDB,
    0xE0, 0x32, 0x3A, 0x0A, 0x49, 0x06, 0x24, 0x5C, 0xC2, 0xD3, 0xAC, 0x62, 0x91, 0x95, 0xE4, 0x79,
    0xE7, 0xC8, 0x37, 0x6D, 0x8D, 0xD5, 0x4E, 0xA9, 0x6C, 0x56, 0xF4, 0xEA, 0x65, 0x7A, 0xAE, 0x08,
    0xBA, 0x78, 0x25, 0x2E, 0x1C, 0xA6, 0xB4, 0xC6, 0xE8, 0xDD, 0x74, 0x1F, 0x4B, 0xBD, 0x8B, 0x8A,
    0x70, 0x3E, 0xB5, 0x66, 0x48, 0x03, 0xF6, 0x0E, 0x61, 0x35, 0x57, 0xB9, 0x86, 0xC1, 0x1D, 0x9E,
    0xE1, 0xF8, 0x98, 0x11, 0x69, 0xD9, 0x8E, 0x94, 0x9B, 0x1E, 0x87, 0xE9, 0xCE, 0x55, 0x28, 0xDF,
    0x8C, 0xA1, 0x89, 0x0D, 0xBF, 0xE6, 0x42, 0x68, 0x41, 0x99, 0x2D, 0x0F, 0xB0, 0x54, 0xBB, 0x16,
)
_AES_RCON = (0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36)


def _xtime(a: int) -> int:
    return ((a << 1) ^ 0x1B) & 0xFF if (a & 0x80) else (a << 1)


def _aes128_expand_key(key: bytes) -> list[list[int]]:
    if len(key) != 16:
        raise ValueError(f"AES-128 密钥长度必须为 16 字节，实际 {len(key)} 字节")
    words: list[list[int]] = [list(key[i : i + 4]) for i in range(0, 16, 4)]
    for i in range(4, 44):
        temp = list(words[i - 1])
        if i % 4 == 0:
            temp = [_AES_SBOX[temp[1]] ^ _AES_RCON[i // 4 - 1], _AES_SBOX[temp[2]], _AES_SBOX[temp[3]], _AES_SBOX[temp[0]]]
        words.append([words[i - 4][j] ^ temp[j] for j in range(4)])
    return [words[r * 4] + words[r * 4 + 1] + words[r * 4 + 2] + words[r * 4 + 3] for r in range(11)]


def _aes128_encrypt_block(block: bytes, round_keys: list[list[int]]) -> bytes:
    s = [block[i] ^ round_keys[0][i] for i in range(16)]
    for rnd in range(1, 11):
        # SubBytes + ShiftRows
        s = [
            _AES_SBOX[s[0]],  _AES_SBOX[s[5]],  _AES_SBOX[s[10]], _AES_SBOX[s[15]],
            _AES_SBOX[s[4]],  _AES_SBOX[s[9]],  _AES_SBOX[s[14]], _AES_SBOX[s[3]],
            _AES_SBOX[s[8]],  _AES_SBOX[s[13]], _AES_SBOX[s[2]],  _AES_SBOX[s[7]],
            _AES_SBOX[s[12]], _AES_SBOX[s[1]],  _AES_SBOX[s[6]],  _AES_SBOX[s[11]],
        ]
        # MixColumns (all rounds except final round 10)
        if rnd < 10:
            for c in range(0, 16, 4):
                a0, a1, a2, a3 = s[c], s[c + 1], s[c + 2], s[c + 3]
                t = a0 ^ a1 ^ a2 ^ a3
                s[c]     = a0 ^ t ^ _xtime(a0 ^ a1)
                s[c + 1] = a1 ^ t ^ _xtime(a1 ^ a2)
                s[c + 2] = a2 ^ t ^ _xtime(a2 ^ a3)
                s[c + 3] = a3 ^ t ^ _xtime(a3 ^ a0)
        # AddRoundKey
        rk = round_keys[rnd]
        s = [s[i] ^ rk[i] for i in range(16)]
    return bytes(s)


def casdoor_aes_obfuscate(key_hex: str, plaintext: str, iv: bytes | None = None) -> str:
    key = bytes.fromhex(key_hex)
    iv_bytes = iv if iv is not None else os.urandom(16)
    data = plaintext.encode("utf-8")
    pad_len = 16 - (len(data) % 16)
    padded = data + bytes([pad_len] * pad_len)
    round_keys = _aes128_expand_key(key)
    out = bytearray(iv_bytes)
    prev = iv_bytes
    for i in range(0, len(padded), 16):
        xored = bytes(padded[i + j] ^ prev[j] for j in range(16))
        prev = _aes128_encrypt_block(xored, round_keys)
        out.extend(prev)
    return out.hex()


def casdoor_obfuscate_password(password: str, opener: urllib.request.OpenerDirector) -> str:
    st, _, raw = http_request(
        f"{ITDW_ORIGIN}/api/get-application?id=admin/GIGA-B2B",
        method="GET",
        headers={"Accept": "application/json"},
        opener=opener,
    )
    if st != 200 or not raw:
        return password
    try:
        j = json.loads(raw.decode("utf-8", "replace"))
        org = (j.get("data") or {}).get("organizationObj") or {}
        obf_type = (org.get("passwordObfuscatorType") or "").strip()
        obf_key = (org.get("passwordObfuscatorKey") or "").strip()
    except Exception:
        return password

    if not obf_type or obf_type == "Plain":
        return password
    if obf_type == "AES":
        return casdoor_aes_obfuscate(obf_key, password)
    raise RuntimeError(f"研效通使用了暂不支持的密码混淆算法: {obf_type}")


# ======================== PRE: GIGA Monitor + SLS ========================


def pre_login_mp_token(creds: dict, cache: dict) -> str:
    candidates: list[tuple[str, str]] = creds.get("passwords") or []
    if not candidates:
        raise RuntimeError("未配置有效的 PRE 登录密码（PRE_GIGA_PASSWORD1 / PRE_GIGA_PASSWORD2）。")

    cookie_opener: urllib.request.OpenerDirector | None = None
    attempt_errors: list[str] = []

    for pwd_key, password in candidates:
        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

        # Step 0: 获取组织密码混淆配置（如 AES-128-CBC）并对密码编码
        encoded_password = casdoor_obfuscate_password(password, opener)

        # Step 1: 登录 IT研效通 (GIGA-B2B)
        login_body = json.dumps(
            {
                "application": "GIGA-B2B",
                "organization": "GIGACLOUD",
                "username": creds["username"],
                "password": encoded_password,
                "autoSignin": True,
                "language": "",
                "signinMethod": "Password",
                "type": "login",
            }
        ).encode("utf-8")
        st, _, raw = http_request(
            f"{ITDW_ORIGIN}/api/login",
            method="POST",
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            body=login_body,
            opener=opener,
        )
        raw_text = raw.decode("utf-8", "replace") if raw else ""
        try:
            j = json.loads(raw_text) if raw_text else {}
        except json.JSONDecodeError:
            j = {}
        if not isinstance(j, dict):
            j = {}

        if st == 200 and j.get("status") == "ok":
            cookie_opener = opener
            break

        err_detail = str(j.get("msg") or raw_text[:200] or "unknown error")
        if is_pre_password_expired_error(f"{err_detail} {raw_text}"):
            raise RuntimeError(
                f"研效通登录失败 [{pwd_key}] (HTTP {st}): {err_detail}。"
                "该密码正确但已过期，已停止尝试其他备用密码，请先前往研效通重置密码。"
            )
        attempt_errors.append(f"[{pwd_key}] HTTP {st}: {err_detail}")

    if cookie_opener is None:
        if len(attempt_errors) == 1:
            raise RuntimeError(f"研效通登录失败 {attempt_errors[0]}")
        raise RuntimeError(
            f"研效通登录失败（已依次尝试 {len(attempt_errors)} 个密码）：" + "；".join(attempt_errors)
        )

    # Step 2: 换取 GIGA-MP OAuth code
    qs = urllib.parse.urlencode(
        {
            "clientId": CASDOOR_CLIENT_ID,
            "responseType": "code",
            "redirectUri": CASDOOR_REDIRECT_URI,
            "scope": "read",
            "state": "casdoor",
        }
    )
    code_body = json.dumps(
        {"application": "GIGA-MP", "organization": "GIGACLOUD", "type": "code"}
    ).encode("utf-8")
    st2, _, raw2 = http_request(
        f"{ITDW_ORIGIN}/api/login?{qs}",
        method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        body=code_body,
        opener=cookie_opener,
    )
    j2 = json.loads(raw2.decode("utf-8", "replace")) if raw2 else {}
    code = j2.get("data") if j2.get("status") == "ok" else None
    if st2 != 200 or not code:
        raise RuntimeError(f"换取 GIGA-MP OAuth code 失败 (HTTP {st2}): {j2.get('msg') or 'empty code'}")

    # Step 3: 回调 mp.oristand.com 拿 302 Location 里的 oauth2LoginToken
    no_redir_opener = urllib.request.build_opener(NoRedirectHandler())
    cb_url = f"{CASDOOR_REDIRECT_URI}?code={urllib.parse.quote(str(code))}&state=casdoor"
    st3, hdrs3, _ = http_request(cb_url, method="GET", opener=no_redir_opener)
    loc = hdrs3.get("location")
    if not loc:
        raise RuntimeError(f"GIGA Monitor 回调未返回 Location (HTTP {st3})")
    loc_url = urllib.parse.urljoin(MP_ORIGIN, loc)
    oauth2_token = (urllib.parse.parse_qs(urllib.parse.urlparse(loc_url).query).get("oauth2LoginToken") or [""])[0]
    if not oauth2_token:
        raise RuntimeError("GIGA Monitor 回调 Location 中未找到 oauth2LoginToken")

    # Step 4: 换取最终 X-Access-Token
    user_url = f"{MP_ORIGIN}/jeecgboot/sys/thirdLogin/getLoginUser/{urllib.parse.quote(oauth2_token)}/casdoor/0"
    st4, _, raw4 = http_request(user_url, method="GET", headers={"Accept": "application/json"})
    j4 = json.loads(raw4.decode("utf-8", "replace")) if raw4 else {}
    mp_token = (j4.get("result") or {}).get("token")
    if st4 != 200 or not j4.get("success") or not mp_token:
        raise RuntimeError(f"换取 X-Access-Token 失败 (HTTP {st4}): {j4.get('message') or 'unknown'}")

    pre_cache = cache.setdefault("pre", {})
    pre_cache["mpToken"] = mp_token
    pre_cache["mpTokenUpdatedAt"] = int(time.time())
    save_cache(cache)
    return mp_token


def pre_is_auth_err(status: int, obj: dict | None) -> bool:
    if status == 401:
        return True
    if not isinstance(obj, dict):
        return False
    if obj.get("code") == 401:
        return True
    msg = str(obj.get("message") or "")
    return bool(re.search(r"token.*(失效|过期|无效|超时)|未登录|请重新登录", msg, re.I))


def pre_mp_get(api_path: str, creds: dict, cache: dict, allow_retry: bool = True) -> dict:
    pre_cache = cache.setdefault("pre", {})
    now = int(time.time())
    if not pre_cache.get("mpToken") or now - int(pre_cache.get("mpTokenUpdatedAt") or 0) > MP_TOKEN_TTL_SEC:
        pre_login_mp_token(creds, cache)

    st, _, raw = http_request(
        f"{MP_ORIGIN}{api_path}",
        method="GET",
        headers={"Accept": "application/json", "X-Access-Token": pre_cache["mpToken"]},
    )
    obj = None
    try:
        obj = json.loads(raw.decode("utf-8", "replace"))
    except json.JSONDecodeError:
        pass

    if allow_retry and pre_is_auth_err(st, obj):
        pre_cache["mpToken"] = None
        pre_login_mp_token(creds, cache)
        return pre_mp_get(api_path, creds, cache, allow_retry=False)

    if st != 200 or not isinstance(obj, dict) or obj.get("success") is False:
        err_msg = obj.get("message") if isinstance(obj, dict) else raw.decode("utf-8", "replace")[:250]
        raise RuntimeError(f"GIGA Monitor 接口失败 [{api_path}] (HTTP {st}): {err_msg}")
    return obj


def pre_get_catalog(creds: dict, cache: dict, force_refresh: bool = False) -> list[dict]:
    pre_cache = cache.setdefault("pre", {})
    now = int(time.time())
    cached = pre_cache.get("catalog")
    if (
        not force_refresh
        and isinstance(cached, list)
        and cached
        and now - int(pre_cache.get("catalogUpdatedAt") or 0) < CATALOG_TTL_SEC
    ):
        return cached

    obj = pre_mp_get(
        f"/jeecgboot/sls/view/getUserLogStoreList?name=&env={PRE_ENV}&_t={int(time.time() * 1000)}",
        creds,
        cache,
    )
    flat: list[dict] = []
    for proj in obj.get("result") or []:
        p_name = proj.get("showName") or ""
        p_id = str(proj.get("id") or "")
        for child in proj.get("children") or []:
            flat.append(
                {
                    "project": p_name,
                    "projectId": p_id,
                    "logstore": child.get("showName") or "",
                    "logStoreId": str(child.get("id") or ""),
                }
            )
    pre_cache["catalog"] = flat
    pre_cache["catalogUpdatedAt"] = now
    save_cache(cache)
    return flat


def pre_get_sls_token(logstore_id: str, creds: dict, cache: dict, force_refresh: bool = False) -> dict:
    pre_cache = cache.setdefault("pre", {})
    sls_tokens = pre_cache.setdefault("slsTokens", {})
    now = int(time.time())
    cached = sls_tokens.get(logstore_id)
    if (
        not force_refresh
        and isinstance(cached, dict)
        and cached.get("token")
        and int(cached.get("expiresAt") or 0) > now + SLS_TOKEN_BUFFER_SEC
    ):
        return cached

    share_obj = pre_mp_get(
        f"/jeecgboot/sls/view/getShareUrl?logStoreId={urllib.parse.quote(logstore_id)}&_t={int(time.time() * 1000)}",
        creds,
        cache,
    )
    share_url = share_obj.get("result")
    if not isinstance(share_url, str) or not share_url:
        raise RuntimeError(f"getShareUrl 未返回有效链接 (logStoreId={logstore_id})")

    parsed = urllib.parse.urlparse(share_url)
    m = re.search(r"/lognext/project/([^/]+)/logsearch/([^/]+)", parsed.path)
    if not m:
        raise RuntimeError(f"无法从 shareUrl 解析 ProjectName/LogStoreName: {parsed.path}")
    project = urllib.parse.unquote(m.group(1))
    logstore = urllib.parse.unquote(m.group(2))

    st, _, html_raw = http_request(share_url, method="GET")
    html = html_raw.decode("utf-8", "replace")
    tm = re.search(r'slsAccessToken:\s*"([^"]+)"', html)
    if not tm:
        raise RuntimeError(f"无法从阿里云 SLS 分享页提取 slsAccessToken (HTTP {st})")

    token = tm.group(1)
    exp = decode_jwt_exp(token) or (now + 55 * 60)
    entry = {"token": token, "project": project, "logstore": logstore, "expiresAt": exp}
    sls_tokens[logstore_id] = entry
    save_cache(cache)
    return entry


def pre_is_sls_auth_err(status: int, obj: dict | None) -> bool:
    if status in (401, 403):
        return True
    if not isinstance(obj, dict):
        return False
    combined = f"{obj.get('code', '')} {obj.get('errorCode', '')} {obj.get('message', '')} {obj.get('errorMessage', '')}"
    return bool(
        re.search(
            r"Unauthorized|TokenExpired|InvalidAccessToken|TicketUnavailable|SignatureNotMatch",
            combined,
            re.I,
        )
    )


def pre_execute_query(
    target: dict,
    query: str,
    from_sec: int,
    to_sec: int,
    size: int,
    page: int,
    reverse: bool,
    fields: list[str] | None,
    creds: dict,
    cache: dict,
    allow_retry: bool = True,
) -> dict:
    sls = pre_get_sls_token(target["logStoreId"], creds, cache, force_refresh=not allow_retry)
    form = urllib.parse.urlencode(
        {
            "ProjectName": sls["project"],
            "LogStoreName": sls["logstore"],
            "from": str(from_sec),
            "to": str(to_sec),
            "query": query or "*",
            "Page": str(page),
            "Size": str(size),
            "Reverse": "true" if reverse else "false",
            "pSql": "false",
            "fullComplete": "false",
            "schemaFree": "false",
            "needHighlight": "false",
        }
    ).encode("utf-8")

    st, _, raw = http_request(
        f"{SLS_ORIGIN}/console/logs/getLogs.json",
        method="POST",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
            "X-CSRF-TOKEN": "$csrfToken",
            "slsAccessToken": sls["token"],
        },
        body=form,
    )
    obj = None
    try:
        obj = json.loads(raw.decode("utf-8", "replace"))
    except json.JSONDecodeError:
        pass

    if allow_retry and pre_is_sls_auth_err(st, obj):
        cache.setdefault("pre", {}).setdefault("slsTokens", {}).pop(target["logStoreId"], None)
        save_cache(cache)
        return pre_execute_query(
            target, query, from_sec, to_sec, size, page, reverse, fields, creds, cache, allow_retry=False
        )

    if st != 200 or not isinstance(obj, dict) or (obj.get("success") is False and "data" not in obj):
        err_msg = (
            obj.get("message") or obj.get("errorMessage")
            if isinstance(obj, dict)
            else raw.decode("utf-8", "replace")[:250]
        )
        raise RuntimeError(f"阿里云 SLS getLogs.json 失败 (HTTP {st}): {err_msg}")

    rows = obj.get("data") if isinstance(obj.get("data"), list) else []
    if fields:
        filtered_rows = []
        for row in rows:
            picked = {k: row[k] for k in fields if k in row}
            if "time" not in fields and "__time__" in row:
                picked["__time__"] = row["__time__"]
            filtered_rows.append(picked)
        rows = filtered_rows

    meta = obj.get("meta") or {}
    return {
        "env": "pre",
        "project": sls["project"],
        "logstore": sls["logstore"],
        "logStoreId": target["logStoreId"],
        "query": query or "*",
        "total_in_page": len(rows),
        "meta": {
            "count": meta.get("count", len(rows)),
            "progress": meta.get("progress"),
            "hasSQL": meta.get("hasSQL"),
            "isAccurate": meta.get("isAccurate"),
            "elapsedMillisecond": meta.get("elapsedMillisecond"),
            "keys": meta.get("keys"),
        },
        "data": rows,
    }


def pre_match_catalog(
    catalog: list[dict],
    logstore_id: str | None = None,
    project: str | None = None,
    logstore: str | None = None,
    keyword: str | None = None,
) -> list[dict]:
    if logstore_id:
        return [i for i in catalog if i["logStoreId"] == logstore_id]

    items = catalog
    if project:
        p = project.lower()
        exact = [i for i in items if i["project"].lower() == p]
        items = exact if exact else [i for i in items if p in i["project"].lower()]

    if logstore:
        ls = logstore.lower()
        exact = [i for i in items if i["logstore"].lower() == ls]
        return exact if exact else [i for i in items if ls in i["logstore"].lower()]

    if keyword:
        k = keyword.lower()
        exact = [i for i in items if i["logstore"].lower() == k or i["logStoreId"] == keyword]
        if exact:
            return exact
        return [i for i in items if k in i["logstore"].lower() or k in i["project"].lower()]

    return items


# ======================== UAT: Kibana / ELK ========================


def uat_headers(creds: dict) -> dict[str, str]:
    token = base64.b64encode(f"{creds['username']}:{creds['password']}".encode("utf-8")).decode("ascii")
    return {
        "Authorization": f"Basic {token}",
        "kbn-xsrf": "true",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


def uat_get_catalog(creds: dict, cache: dict, force_refresh: bool = False) -> list[dict]:
    uat_cache = cache.setdefault("uat", {})
    now = int(time.time())
    cached = uat_cache.get("catalog")
    if (
        not force_refresh
        and isinstance(cached, list)
        and cached
        and now - int(uat_cache.get("catalogUpdatedAt") or 0) < CATALOG_TTL_SEC
    ):
        return cached

    headers = uat_headers(creds)
    items: list[dict] = []
    page = 1
    per_page = 500
    while True:
        url = f"{UAT_ELK_ORIGIN}/api/saved_objects/_find?type=index-pattern&per_page={per_page}&page={page}"
        st, _, raw = http_request(url, method="GET", headers=headers)
        if st == 401:
            raise RuntimeError("UAT Kibana 鉴权失败 (HTTP 401)，请检查 .env 中的 UAT_ELK_USERNAME 和 UAT_ELK_PASSWORD。")
        if st != 200:
            raise RuntimeError(f"UAT Kibana 获取索引目录失败 (HTTP {st}): {raw.decode('utf-8', 'replace')[:250]}")
        obj = json.loads(raw.decode("utf-8", "replace"))
        batch = obj.get("saved_objects") or []
        for so in batch:
            attrs = so.get("attributes") or {}
            items.append(
                {
                    "id": str(so.get("id") or ""),
                    "index": attrs.get("title") or "",
                    "timeField": attrs.get("timeFieldName") or "@timestamp",
                }
            )
        total = int(obj.get("total") or len(items))
        if len(items) >= total or not batch:
            break
        page += 1

    uat_cache["catalog"] = items
    uat_cache["catalogUpdatedAt"] = now
    save_cache(cache)
    return items


def uat_resolve_index_by_id(index_id: str, creds: dict, catalog: list[dict]) -> dict | None:
    for item in catalog:
        if item["id"] == index_id:
            return item
    url = f"{UAT_ELK_ORIGIN}/api/saved_objects/index-pattern/{urllib.parse.quote(index_id)}"
    st, _, raw = http_request(url, method="GET", headers=uat_headers(creds))
    if st != 200:
        return None
    obj = json.loads(raw.decode("utf-8", "replace"))
    attrs = obj.get("attributes") or {}
    return {
        "id": str(obj.get("id") or index_id),
        "index": attrs.get("title") or "",
        "timeField": attrs.get("timeFieldName") or "@timestamp",
    }


def uat_match_catalog(
    catalog: list[dict],
    index_id: str | None = None,
    target: str | None = None,
) -> list[dict]:
    if index_id:
        return [i for i in catalog if i["id"] == index_id]
    if not target:
        return catalog
    t = target.lower()
    exact = [i for i in catalog if i["index"].lower() == t or i["index"].lower().rstrip("-*") == t.rstrip("-*")]
    if exact:
        return exact
    return [i for i in catalog if t in i["index"].lower()]


def uat_build_es_query(
    time_field: str,
    from_sec: int,
    to_sec: int,
    query: str | None,
    level: str | None,
    use_simple: bool = False,
) -> dict:
    filters: list[dict] = [
        {
            "range": {
                time_field: {
                    "gte": from_sec * 1000,
                    "lte": to_sec * 1000,
                    "format": "epoch_millis",
                }
            }
        }
    ]
    if level:
        filters.append({"match_phrase": {"level": level}})

    must: list[dict] = []
    q = (query or "").strip()
    if q and q != "*":
        if use_simple:
            must.append({"simple_query_string": {"query": q, "default_operator": "AND"}})
        else:
            must.append(
                {
                    "query_string": {
                        "query": q,
                        "analyze_wildcard": True,
                        "default_operator": "AND",
                    }
                }
            )

    return {"bool": {"must": must, "filter": filters}}


def uat_execute_query(
    target: dict,
    query: str | None,
    level: str | None,
    from_sec: int,
    to_sec: int,
    size: int,
    page: int,
    reverse: bool,
    fields: list[str] | None,
    creds: dict,
) -> dict:
    time_field = target.get("timeField") or "@timestamp"
    offset = (page - 1) * size
    headers = uat_headers(creds)

    def run(use_simple: bool) -> tuple[int, bytes]:
        es_body: dict = {
            "from": offset,
            "size": size,
            "sort": [{time_field: {"order": "desc" if reverse else "asc", "unmapped_type": "boolean"}}],
            "query": uat_build_es_query(time_field, from_sec, to_sec, query, level, use_simple=use_simple),
        }
        if fields:
            es_body["_source"] = list(dict.fromkeys([time_field, *fields]))
        payload = {"params": {"index": target["index"], "body": es_body}}
        st, _, raw = http_request(
            f"{UAT_ELK_ORIGIN}/internal/search/es",
            method="POST",
            headers=headers,
            body=json.dumps(payload).encode("utf-8"),
        )
        return st, raw

    st, raw = run(use_simple=False)
    # 若 query_string 因特殊字符报语法错，自动降级为 simple_query_string
    if st in (400, 500) and query and query.strip() not in ("", "*"):
        txt = raw.decode("utf-8", "replace")
        if "query_shard_exception" in txt or "parse_exception" in txt or "Failed to parse query" in txt:
            st, raw = run(use_simple=True)

    if st == 401:
        raise RuntimeError("UAT Kibana 鉴权失败 (HTTP 401)，请检查 .env 中的 UAT_ELK_USERNAME 和 UAT_ELK_PASSWORD。")
    if st != 200:
        raise RuntimeError(f"UAT Kibana 查询失败 (HTTP {st}): {raw.decode('utf-8', 'replace')[:300]}")

    obj = json.loads(raw.decode("utf-8", "replace"))
    raw_resp = obj.get("rawResponse") or {}
    if raw_resp.get("error"):
        raise RuntimeError(f"Elasticsearch 返回错误: {json.dumps(raw_resp['error'], ensure_ascii=False)[:300]}")

    hits_obj = raw_resp.get("hits") or {}
    total_raw = hits_obj.get("total")
    total_hits = total_raw.get("value", 0) if isinstance(total_raw, dict) else int(total_raw or 0)
    rows = []
    for h in hits_obj.get("hits") or []:
        src = h.get("_source") or {}
        row = {"_index": h.get("_index"), **src}
        rows.append(row)

    return {
        "env": "uat",
        "index": target["index"],
        "indexId": target["id"],
        "timeField": time_field,
        "query": query or "*",
        "total_in_page": len(rows),
        "meta": {
            "total": total_hits,
            "tookMs": raw_resp.get("took"),
            "timedOut": raw_resp.get("timed_out"),
        },
        "data": rows,
    }


# ======================== 主入口 ========================


def handle_init() -> None:
    env_path, created = ensure_env_file()
    parsed = parse_dotenv(env_path)
    pre_ready = bool(
        (os.environ.get("PRE_GIGA_USERNAME") or parsed.get("PRE_GIGA_USERNAME") or "").strip()
        and get_pre_password_candidates(parsed)
    )
    uat_ready = bool(
        (os.environ.get("UAT_ELK_USERNAME") or parsed.get("UAT_ELK_USERNAME") or "").strip()
        and (os.environ.get("UAT_ELK_PASSWORD") or parsed.get("UAT_ELK_PASSWORD") or "").strip()
    )
    _, _, cache_path = get_paths()
    emit(
        {
            "status": "READY" if (pre_ready or uat_ready) else "NEEDS_CONFIG",
            "env_path": str(env_path),
            "cache_path": str(cache_path),
            "created": created,
            "platform": sys.platform,
            "configured": {"pre": pre_ready, "uat": uat_ready},
            "message": (
                f"配置文件已存在：{env_path}（PRE={'已配置' if pre_ready else '未配置'}，UAT={'已配置' if uat_ready else '未配置'}）"
                if not created
                else f"已自动创建配置文件模板：{env_path}，请打开该文件填写需要使用的环境凭证。"
            ),
        }
    )


def handle_catalog(args: argparse.Namespace) -> None:
    env = (args.env or "").strip().lower()
    if not env:
        emit({"status": "ENV_REQUIRED", "message": "请先通过 --env uat 或 --env pre 指定要查询目录的环境。"}, 4)
    if env not in ("uat", "pre"):
        emit({"status": "ENV_FORBIDDEN", "message": f"禁止查询环境 '{env}'，本技能仅支持 uat 和 pre。"}, 3)

    creds = load_env_creds(env)
    cache = load_cache()
    limit = max(1, min(500, args.limit))

    if env == "pre":
        catalog = pre_get_catalog(creds, cache, force_refresh=args.refresh)
        matched = pre_match_catalog(
            catalog,
            project=args.project,
            logstore=args.logstore,
            keyword=args.keyword,
        )
        projects = sorted({i["project"] for i in matched})
        emit(
            {
                "status": "OK",
                "env": "pre",
                "total_projects": len(projects),
                "total_logstores": len(matched),
                "shown": min(limit, len(matched)),
                "items": matched[:limit],
            }
        )
    else:
        catalog = uat_get_catalog(creds, cache, force_refresh=args.refresh)
        kw = args.keyword or args.project or args.logstore
        matched = uat_match_catalog(catalog, target=kw)
        emit(
            {
                "status": "OK",
                "env": "uat",
                "total_indexes": len(matched),
                "shown": min(limit, len(matched)),
                "items": matched[:limit],
            }
        )


def handle_query(args: argparse.Namespace) -> None:
    url_info = parse_input_url(args.url) if args.url else {}
    env = (args.env or url_info.get("env") or "").strip().lower()

    if args.env and url_info.get("env") and args.env.strip().lower() != url_info["env"]:
        emit(
            {
                "status": "ENV_CONFLICT",
                "message": f"--env {args.env} 与链接所属环境 {url_info['env']} 不一致。",
            },
            3,
        )

    if not env:
        emit(
            {
                "status": "ENV_REQUIRED",
                "message": "未明确查询环境。请先确认要查 UAT（tester.elk.orsd.tech）还是 PRE（mp.oristand.com），或直接提供日志页面链接。",
            },
            4,
        )
    if env not in ("uat", "pre"):
        emit({"status": "ENV_FORBIDDEN", "message": f"禁止查询环境 '{env}'，本技能仅支持 uat 和 pre。"}, 3)

    creds = load_env_creds(env)
    cache = load_cache()
    fields = [f.strip() for f in args.fields.split(",") if f.strip()] if args.fields else None
    size = max(1, min(100, args.size))
    page = max(1, args.page)
    reverse = not args.asc

    windows, expanded_mode = build_time_windows(
        range_expr=args.range,
        from_str=args.from_time,
        to_str=args.to_time,
        auto_expand=not args.no_auto_expand,
    )

    if env == "pre":
        logstore_id = args.logstore_id or url_info.get("logStoreId")
        logstore = args.logstore or url_info.get("logstore")
        project = args.project
        if not (logstore_id or logstore or project):
            emit(
                {
                    "status": "TARGET_REQUIRED",
                    "env": "pre",
                    "message": "未指定 PRE 项目或日志库。请先向用户询问具体项目/服务名称或日志页面链接，切勿盲目检索。",
                },
                4,
            )

        catalog = pre_get_catalog(creds, cache, force_refresh=args.refresh_catalog)
        matched = pre_match_catalog(catalog, logstore_id=logstore_id, project=project, logstore=logstore)
        if not matched and not args.refresh_catalog:
            catalog = pre_get_catalog(creds, cache, force_refresh=True)
            matched = pre_match_catalog(catalog, logstore_id=logstore_id, project=project, logstore=logstore)

        if not matched:
            if logstore_id:
                emit(
                    {
                        "status": "ENV_NOT_PRE",
                        "env": "pre",
                        "logStoreId": logstore_id,
                        "message": f"logStoreId={logstore_id} 不在 PRE 预发环境授权目录中（可能是 PROD 链接或无权限），已拒绝查询。",
                    },
                    3,
                )
            emit(
                {
                    "status": "NOT_FOUND",
                    "env": "pre",
                    "project": project,
                    "logstore": logstore,
                    "message": "在 PRE 预发环境目录中未找到匹配的日志库，请调整项目/日志库名称或先查 catalog。",
                },
                3,
            )

        if len(matched) > 1:
            emit(
                {
                    "status": "AMBIGUOUS_TARGET",
                    "env": "pre",
                    "count": len(matched),
                    "message": f"匹配到 {len(matched)} 个 PRE 日志库，请列出以下候选由用户确认后再查：",
                    "candidates": matched[:40],
                },
                4,
            )

        target = matched[0]
        tried: list[str] = []
        last_res: dict | None = None
        for win_name, f_sec, t_sec in windows:
            tried.append(win_name)
            res = pre_execute_query(
                target=target,
                query=args.query or "*",
                from_sec=f_sec,
                to_sec=t_sec,
                size=size,
                page=page,
                reverse=reverse,
                fields=fields,
                creds=creds,
                cache=cache,
            )
            res["from"] = f_sec
            res["to"] = t_sec
            res["from_iso"] = fmt_local_iso(f_sec)
            res["to_iso"] = fmt_local_iso(t_sec)
            res["time_window_used"] = win_name
            res["tried_windows"] = list(tried)
            res["expanded"] = len(tried) > 1
            last_res = res
            if res["total_in_page"] > 0:
                emit({"status": "OK", **res})

        assert last_res is not None
        if expanded_mode:
            emit(
                {
                    "status": "EMPTY_NEED_TIME_RANGE",
                    **last_res,
                    "message": "已依次检索最近 1 小时、今天、昨天+今天，均未命中日志。请向用户确认具体时间范围或调整关键字。",
                }
            )
        emit({"status": "OK", **last_res})

    else:
        # UAT Kibana
        index_id = args.index_id or url_info.get("indexId")
        target_kw = args.index or args.logstore or args.project
        if not (index_id or target_kw):
            emit(
                {
                    "status": "TARGET_REQUIRED",
                    "env": "uat",
                    "message": "未指定 UAT 项目或索引模式。请先向用户询问具体项目/服务名称或 Kibana 链接，切勿盲目检索。",
                },
                4,
            )

        catalog = uat_get_catalog(creds, cache, force_refresh=args.refresh_catalog)
        target: dict | None = None
        if index_id:
            target = uat_resolve_index_by_id(index_id, creds, catalog)
            if not target:
                emit(
                    {
                        "status": "NOT_FOUND",
                        "env": "uat",
                        "indexId": index_id,
                        "message": f"在 UAT Kibana 中未找到索引 ID={index_id}。",
                    },
                    3,
                )
        else:
            matched = uat_match_catalog(catalog, target=target_kw)
            if not matched and not args.refresh_catalog:
                catalog = uat_get_catalog(creds, cache, force_refresh=True)
                matched = uat_match_catalog(catalog, target=target_kw)
            if not matched:
                emit(
                    {
                        "status": "NOT_FOUND",
                        "env": "uat",
                        "target": target_kw,
                        "message": f"在 UAT Kibana 目录中未找到匹配 '{target_kw}' 的索引模式，请先查 catalog 或让用户确认项目名。",
                    },
                    3,
                )
            if len(matched) > 1:
                emit(
                    {
                        "status": "AMBIGUOUS_TARGET",
                        "env": "uat",
                        "count": len(matched),
                        "message": f"匹配到 {len(matched)} 个 UAT Kibana 索引模式，请列出以下候选由用户确认后再查：",
                        "candidates": matched[:40],
                    },
                    4,
                )
            target = matched[0]

        tried = []
        last_res = None
        for win_name, f_sec, t_sec in windows:
            tried.append(win_name)
            res = uat_execute_query(
                target=target,
                query=args.query,
                level=args.level,
                from_sec=f_sec,
                to_sec=t_sec,
                size=size,
                page=page,
                reverse=reverse,
                fields=fields,
                creds=creds,
            )
            res["from"] = f_sec
            res["to"] = t_sec
            res["from_iso"] = fmt_local_iso(f_sec)
            res["to_iso"] = fmt_local_iso(t_sec)
            res["time_window_used"] = win_name
            res["tried_windows"] = list(tried)
            res["expanded"] = len(tried) > 1
            last_res = res
            if res["total_in_page"] > 0:
                emit({"status": "OK", **res})

        assert last_res is not None
        if expanded_mode:
            emit(
                {
                    "status": "EMPTY_NEED_TIME_RANGE",
                    **last_res,
                    "message": "已依次检索最近 1 小时、今天、昨天+今天，均未命中日志。请向用户确认具体时间范围或调整关键字。",
                }
            )
        emit({"status": "OK", **last_res})


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="GIGA 统一日志查询工具（仅支持 UAT Kibana 与 PRE SLS）")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="检查或创建跨平台 .env 凭证模板并返回路径")

    p_cat = sub.add_parser("catalog", help="列出或模糊搜索 UAT 索引模式 / PRE 日志库目录")
    p_cat.add_argument("--env", required=True, help="环境：uat 或 pre")
    p_cat.add_argument("--keyword", help="模糊搜索关键字")
    p_cat.add_argument("--project", help="PRE 项目名关键字（UAT 也可作搜索词）")
    p_cat.add_argument("--logstore", help="PRE 日志库名关键字")
    p_cat.add_argument("--limit", type=int, default=50, help="最多返回条数，默认 50")
    p_cat.add_argument("--refresh", action="store_true", help="强制刷新目录缓存")

    p_q = sub.add_parser("query", help="查询 UAT 或 PRE 日志")
    p_q.add_argument("--env", help="环境：uat 或 pre（传 --url 时可省略并自动识别）")
    p_q.add_argument("--url", help="日志页面链接（mp.oristand.com 或 tester.elk.orsd.tech）")
    p_q.add_argument("--project", help="项目名或关键字")
    p_q.add_argument("--logstore", help="PRE 日志库名关键字")
    p_q.add_argument("--logstore-id", dest="logstore_id", help="PRE 精确 logStoreId")
    p_q.add_argument("--index", help="UAT Kibana 索引模式名称或关键字")
    p_q.add_argument("--index-id", dest="index_id", help="UAT Kibana 索引模式 UUID")
    p_q.add_argument("--query", default="*", help="关键字、SLS/SQL 语句或 Kibana/Lucene 查询，默认 '*'")
    p_q.add_argument("--level", help="UAT 快捷日志级别过滤，如 ERROR / WARN")
    p_q.add_argument("--range", help="相对时间范围，如 15m / 1h / 6h / 24h（不传则自动按 1h->今天->昨天+今天 递进）")
    p_q.add_argument("--from", dest="from_time", help="起始时间（秒/毫秒时间戳或 'YYYY-MM-DD HH:mm:ss'）")
    p_q.add_argument("--to", dest="to_time", help="结束时间（默认当前时间）")
    p_q.add_argument("--no-auto-expand", action="store_true", help="禁用未命中时的自动扩窗")
    p_q.add_argument("--size", type=int, default=20, help="返回条数，默认 20，最大 100")
    p_q.add_argument("--page", type=int, default=1, help="页码，默认 1")
    p_q.add_argument("--asc", action="store_true", help="按时间正序（默认倒序，最新在前）")
    p_q.add_argument("--fields", help="仅保留指定字段（逗号分隔），减少输出噪音")
    p_q.add_argument("--refresh-catalog", action="store_true", help="强制刷新目录缓存")
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.command == "init":
            handle_init()
        elif args.command == "catalog":
            handle_catalog(args)
        elif args.command == "query":
            handle_query(args)
    except Exception as exc:
        emit({"status": "ERROR", "error": str(exc)}, 1)


if __name__ == "__main__":
    main()
