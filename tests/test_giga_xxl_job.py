"""Offline CLI tests. Replace the entire HTTP opener before calling main."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/giga-xxl-job/scripts"))
import xxl_job as x


class TestJob(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.dict(os.environ, {"GIGA_LOG_QUERY_CONFIG_DIR": tmp.name}, clear=True))
        self.enterContext(patch.object(x, "build_opener", return_value=self))
        self.calls = []
        self.logs = []
        self.timeout = False
        for site in x.SITES:
            for key in x.keys(site):
                os.environ[key] = site

    def open(self, url, body, timeout):
        site = next(s for s, base in x.SITES.items() if url.startswith(base))
        path = url[len(x.SITES[site]):]
        args = {k: v[0] for k, v in parse_qs((body or b"").decode(), keep_blank_values=True).items()}
        self.calls.append((path, args))
        if path == "/login":
            self.assertEqual(args, dict(userName=site, password=site))
            data = dict(code=200)
        elif path == "/jobinfo":
            return io.BytesIO(b'<select id="jobGroup"><option value="8">QC</option></select>')
        elif path == "/jobinfo/pageList":
            job = dict(id=1, jobGroup=8, jobDesc="同步", executorHandler="sync",
                       executorParam="default", triggerStatus=0)
            data = dict(recordsFiltered=1, data=[job])
        elif path == "/joblog/pageList":
            data = dict(data=self.logs if self.posts() else [self.row(9)])
        elif path == "/jobinfo/trigger":
            if self.timeout:
                raise TimeoutError
            data = dict(code=200)
        else:
            self.fail(path)
        return io.BytesIO(json.dumps(data).encode())

    def posts(self):
        return [a for p, a in self.calls if p == "/jobinfo/trigger"]

    def cli(self, *args):
        with patch.object(sys, "argv", ["xxl_job.py", *args]), redirect_stdout(io.StringIO()) as output:
            x.main()
        return json.loads(output.getvalue())

    def run_job(self, *args):
        return self.cli("run", "--site", "pre-sz", "--group", "8", "--id", "1", "--execute", *args)

    def row(self, ident, kind="手动触发", param="default"):
        return dict(id=ident, jobGroup=8, jobId=1, executorParam=param, triggerCode=200,
                    handleCode=200, triggerMsg="任务触发类型：" + kind + "<br>")

    def test_shared_env(self):
        path = x.env_path()
        path.write_text("KEEP=ok\nPRE_SZ_XXLJOB_PASSWORD=keep")
        self.cli("init")
        first = path.read_bytes()
        self.cli("init")
        self.assertEqual(first, path.read_bytes())
        self.assertTrue(first.startswith(b"KEEP=ok\nPRE_SZ_XXLJOB_PASSWORD=keep\n"))
        self.assertEqual(first.count(b"XXLJOB_"), 6)

    def test_catalog(self):
        result = self.cli("catalog", "--site", "uat")
        self.assertEqual(result["status"], "OK")
        self.assertEqual(result["items"], [dict(site="uat", group=8, executor="QC")])
        self.assertEqual([path for path, _ in self.calls], ["/login", "/jobinfo"])

    def test_pre(self):
        result = self.cli("search", "--site", "pre", "--project", "qc")
        self.assertEqual(result["status"], "AMBIGUOUS_TARGET")
        self.assertEqual([r["site"] for r in result["items"]], ["pre-hk", "pre-sz"])
        del os.environ["PRE_HK_XXLJOB_PASSWORD"]
        self.assertEqual(self.cli("search", "--site", "pre", "--id", "1")["status"], "INCOMPLETE")
        self.assertFalse(self.posts())

    def test_default_param(self):
        self.logs = [self.row(9), self.row(10, "Cron触发"), self.row(11), self.row(12, param="other")]
        result = self.run_job()
        self.assertEqual(result["status"], "SUCCESS")
        self.assertEqual(result["log"]["id"], 11)
        self.assertEqual(self.posts(), [dict(id="1", executorParam="default", addressList="")])

    def test_concurrent(self):
        self.logs = [self.row(i, param="123") for i in (10, 11)]
        self.assertEqual(self.run_job("--param", "123")["status"], "AMBIGUOUS_LOG")
        self.assertEqual(self.posts()[0]["executorParam"], "123")

    def test_no_retry(self):
        self.timeout = True
        self.assertEqual(self.run_job()["status"], "SUBMISSION_UNKNOWN")
        self.assertEqual(len(self.posts()), 1)

    def test_logs_read_only(self):
        result = self.cli("logs", "--site", "uat", "--group", "8", "--id", "1", "--log-id", "9")
        self.assertEqual(result["logs"][0]["state"], "SUCCESS")
        self.assertFalse(self.posts())

    def test_accepted_without_matching_manual_log(self):
        self.logs = [self.row(10, "Cron触发")]
        with patch.object(x.time, "monotonic", side_effect=[0, 0, 60, 61]):
            result = self.run_job()
        self.assertEqual(result["status"], "RESULT_UNKNOWN")
        self.assertEqual(len(self.posts()), 1)

    def test_override_and_execution_failure(self):
        self.logs = [dict(self.row(10, param="123"), handleCode=500)]
        result = self.run_job("--param", "123", "--handler", "sync")
        self.assertEqual(result["status"], "EXECUTION_FAILED")
        self.assertEqual(self.posts(), [dict(id="1", executorParam="123", addressList="")])

    def test_wrong_handler(self):
        self.assertEqual(self.run_job("--handler", "other")["status"], "NOT_FOUND")
        self.assertFalse(self.posts())

    def test_states(self):
        for t, h, state in [(500, 0, "DISPATCH_FAILED"), (200, 500, "EXECUTION_FAILED"), (200, 0, "PENDING")]:
            self.assertEqual(x.summary(dict(triggerCode=t, handleCode=h))["state"], state)


if __name__ == "__main__":
    unittest.main()
