"""GIGA XXL-JOB 2.3.1 client. Only /jobinfo/trigger changes remote state."""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, build_opener

SITES = {
    "uat": "https://xxljob-sz-tester.orsd.tech",
    "pre-hk": "https://xxljob-hk-staging.orsd.tech",
    "pre-sz": "https://xxljob-staging-sz.orsd.tech",
}


def env_path():
    base = (os.getenv("APPDATA") or Path.home() / "AppData/Roaming") if os.name == "nt" else (
        os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
    return Path(os.getenv("GIGA_LOG_QUERY_CONFIG_DIR") or Path(base) / "giga-log-query").expanduser().absolute() / ".env"


def keys(site):
    prefix = site.upper().replace("-", "_") + "_XXLJOB_"
    return [prefix + key for key in ("USERNAME", "PASSWORD")]


def config():
    path = env_path()
    values = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.strip().startswith("#"):
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                    value = value[1:-1]
                values[key.strip()] = value
    missing = [k for site in SITES for k in keys(site) if k not in values]
    if missing:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Preserve the shared file's initial template whichever tool runs first.
        header = "" if path.exists() else (
            "# GIGA 日志查询\nPRE_GIGA_USERNAME=\nPRE_GIGA_PASSWORD1=\n"
            "PRE_GIGA_PASSWORD2=\nUAT_ELK_USERNAME=\nUAT_ELK_PASSWORD=\n")
        with open(
                path, "a", encoding="utf-8", opener=lambda name, flags: os.open(name, flags, 0o600)) as f:
            f.write(header + "\n# XXL-JOB\n" + "".join(k + "=\n" for k in missing))
    return {s: [os.getenv(k) or values.get(k, "") for k in keys(s)] for s in SITES}


class Groups(HTMLParser):
    active = False
    current = None

    def __init__(self):
        super().__init__()
        self.names = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "select":
            self.active = attrs.get("id") == "jobGroup"
        if self.active and tag == "option":
            value = attrs.get("value") or ""
            if value.isdecimal() and int(value) > 0:
                self.current = int(value)
                self.names[self.current] = ""

    def handle_data(self, data):
        if self.current:
            self.names[self.current] += data.strip()

    def handle_endtag(self, tag):
        if tag in ("option", "select"):
            self.current = None
        if tag == "select":
            self.active = False


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Problem(Exception):
    pass


class Client:
    def __init__(self, site, creds):
        self.site = site
        self.http = build_opener(NoRedirect(), HTTPCookieProcessor(CookieJar()))
        if self.request("/login", userName=creds[0], password=creds[1]).get("code") != 200:
            raise Problem("LOGIN_FAILED")
        parser = Groups()
        parser.feed(self.request("/jobinfo"))
        self.groups = parser.names
        if not self.groups:
            raise Problem("NO_VISIBLE_EXECUTORS")

    def request(self, path, **fields):
        body = urlencode(fields).encode() if fields else None
        with self.http.open(SITES[self.site] + path, body, timeout=15) as response:
            raw = response.read().decode("utf-8-sig")
        if path == "/jobinfo":
            return raw
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise Problem("INVALID_RESPONSE")
        return data

    def jobs(self, group, args):
        start = 0
        while True:
            data = self.request("/jobinfo/pageList", jobGroup=group, triggerStatus=-1,
                                jobDesc=args.desc or "", executorHandler=args.handler or "",
                                author="", start=start, length=100)
            rows = data["data"]
            for row in rows:
                if int(row["jobGroup"]) != group:
                    raise Problem("GROUP_MISMATCH")
                if args.id is not None and row["id"] != args.id:
                    continue
                if args.handler and args.handler != row.get("executorHandler"):
                    continue
                if args.desc and args.desc.casefold() not in row["jobDesc"].casefold():
                    continue
                yield row
            start += len(rows)
            if start >= int(data["recordsFiltered"]):
                break
            if not rows:
                raise Problem("INCOMPLETE_PAGE")

    def logs(self, group, job):
        today = datetime.now(timezone(timedelta(hours=8))).date()
        window = f"{today - timedelta(days=1)} 00:00:00 - {today + timedelta(days=1)} 23:59:59"
        rows = self.request("/joblog/pageList", jobGroup=group, jobId=job, logStatus=-1,
                            filterTime=window, start=0, length=100)["data"]
        if any(r["jobId"] != job or r["jobGroup"] != group for r in rows):
            raise Problem("LOG_TARGET_MISMATCH")
        return sorted(rows, key=lambda r: int(r["id"]), reverse=True)


def summary(row):
    trigger, handle = row["triggerCode"], row["handleCode"]
    if trigger != 200:
        state = "DISPATCH_FAILED" if trigger else "PENDING"
    elif handle == 200:
        state = "SUCCESS"
    else:
        state = "EXECUTION_FAILED" if handle else "PENDING"
    return dict(state=state, **{k: row.get(k) for k in (
        "id", "triggerTime", "triggerCode", "handleTime", "handleCode")})


def error(exc):
    return str(exc) if isinstance(exc, Problem) else type(exc).__name__ + (
        f" HTTP {exc.code}" if hasattr(exc, "code") else "")


def trigger(client, args, job):
    param = (job["executorParam"] or "") if args.param is None else args.param
    before = client.logs(args.group, args.id)
    last = int(before[0]["id"]) if before else 0
    result = dict(site=client.site, group=args.group, id=args.id, previousLogId=last,
                  status="SUBMISSION_UNKNOWN", retry=False)
    try:
        reply = client.request("/jobinfo/trigger", id=args.id, executorParam=param, addressList="")
        if reply.get("code") != 200:
            if reply.get("code") is not None:
                result.update(status="REJECTED", code=reply["code"])
            return result
        result.update(status="ACCEPTED")
        deadline = time.monotonic() + args.wait
        while time.monotonic() < deadline:
            fresh = [r for r in client.logs(args.group, args.id) if int(r["id"]) > last]
            manual = [r for r in fresh
                      if (r.get("triggerMsg") or "").split("<", 1)[0].strip() == "任务触发类型：手动触发"
                      and (r.get("executorParam") or "") == param]
            if len(manual) > 1:
                result.update(status="AMBIGUOUS_LOG", logIds=[r["id"] for r in manual])
                return result
            if manual:
                log = summary(manual[0])
                result.update(log=log)
                if log["state"] != "PENDING":
                    result.update(status=log["state"])
                    return result
            time.sleep(min(2, max(0, deadline - time.monotonic())))
        if args.wait:
            result.update(status="RESULT_UNKNOWN")
    except Exception as exc:
        if result["status"] == "ACCEPTED":
            result.update(status="RESULT_UNKNOWN")
        result.update(error=error(exc))
    return result


def execute(args):
    credentials = config()
    if args.action == "init":
        return dict(status="CONFIG", env_path=str(env_path()),
                    configured={s: all(pair) for s, pair in credentials.items()})
    sites = ["pre-hk", "pre-sz"] if args.site == "pre" else [args.site]
    items, failures = [], {}
    for site in sites:
        if not all(credentials[site]):
            failures[site] = "NEEDS_CONFIG"
            continue
        try:
            client = Client(site, credentials[site])
            if args.action == "logs":
                if args.group not in client.groups:
                    raise Problem("UNKNOWN_GROUP")
                logs = client.logs(args.group, args.id)
                return dict(status="OK", site=site, group=args.group, id=args.id,
                            logs=[summary(r) for r in logs if args.log_id in (None, r["id"])][:10])
            for group, name in client.groups.items():
                if args.group is not None and args.group != group:
                    continue
                if args.action != "run" and args.project and args.project.casefold() not in name.casefold():
                    continue
                target = dict(site=site, group=group, executor=name)
                if args.action == "catalog":
                    items.append(target)
                    continue
                for row in client.jobs(group, args):
                    if args.action == "run":
                        return trigger(client, args, row)
                    items.append(dict(target, id=row["id"], desc=row["jobDesc"],
                                      handler=row.get("executorHandler"), enabled=row["triggerStatus"] == 1,
                                      hasParam=bool(row.get("executorParam"))))
        except Exception as exc:
            failures[site] = error(exc)
    if failures:
        return dict(status="INCOMPLETE", errors=failures, env_path=str(env_path()), items=items)
    status = "OK" if items else "NOT_FOUND"
    if args.action == "search" and len(items) > 1:
        status = "AMBIGUOUS_TARGET"
    return dict(status=status, items=items)


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("init")
    for action in ("catalog", "search", "run", "logs"):
        p = commands.add_parser(action)
        exact = action in ("run", "logs")
        p.add_argument("--site", choices=list(SITES) + ([] if exact else ["pre"]), required=True)
        if not exact:
            p.add_argument("--project")
        p.add_argument("--group", type=int, required=exact)
        if action != "catalog":
            p.add_argument("--id", type=int, required=exact)
        if action in ("search", "run"):
            p.add_argument("--desc")
            p.add_argument("--handler")
        if action == "logs":
            p.add_argument("--log-id", type=int)
        if action == "run":
            p.add_argument("--param")
            p.add_argument("--wait", type=int, default=60)
            p.add_argument("--execute", action="store_true", required=True)
    args = parser.parse_args()
    if args.action == "search" and not any((args.project, args.group, args.desc, args.handler, args.id)):
        parser.error("至少指定一个查询条件")
    if args.action == "run" and not 0 <= args.wait <= 600:
        parser.error("--wait 范围为 0 到 600 秒")
    try:
        result = execute(args)
    except Exception as exc:
        result = dict(status="ERROR", error=error(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] in ("OK", "CONFIG", "SUCCESS", "ACCEPTED") else 1


if __name__ == "__main__":
    sys.exit(main())
