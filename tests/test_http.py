import base64, http.client, io, json, tempfile, threading, unittest, zipfile
from pathlib import Path
from distiller.server import make_server


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.server = make_server(Path(self.tmp.name), port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]
        self.origin = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.tmp.cleanup()

    def call(self, method, path, body=None, headers=None, token=True):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        h = {"Origin": self.origin}
        if token:
            h["X-Distiller-Token"] = self.server.token
        if body is not None:
            body = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        if headers:
            h.update(headers)
        conn.request(method, path, body=body, headers=h)
        response = conn.getresponse()
        raw = response.read()
        status = response.status
        response_headers = dict(response.getheaders())
        conn.close()
        return status, raw, response_headers

    def test_health_is_static_and_home_has_csp(self):
        s, b, h = self.call("GET", "/healthz", token=False)
        self.assertEqual(s, 200)
        self.assertEqual(json.loads(b)["app"], "jarvis-distiller")
        s, b, h = self.call("GET", "/", token=False)
        self.assertEqual(s, 200)
        self.assertIn(b"distiller-token", b)
        self.assertIn("frame-ancestors 'none'", h["Content-Security-Policy"])

    def test_fresh_workbench_has_no_preloaded_materials(self):
        status, body, _ = self.call("GET", "/api/v1/jobs")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), [])

    def test_cross_origin_and_missing_token_rejected(self):
        body = {
            "title": "x",
            "kind": "knowledge_system",
            "purpose": "test",
            "consent": False,
        }
        self.assertEqual(self.call("POST", "/api/jobs", body, token=False)[0], 403)
        self.assertEqual(
            self.call(
                "POST", "/api/jobs", body, headers={"Origin": "https://evil.invalid"}
            )[0],
            403,
        )
        self.assertEqual(
            self.call("GET", "/api/jobs", headers={"Host": "evil.invalid"})[0], 403
        )
        self.assertEqual(
            self.call("GET", "/api/jobs", headers={"Sec-Fetch-Site": "cross-site"})[0],
            403,
        )

    def test_port_stripped_loopback_origin_requires_all_same_origin_checks(self):
        body = {
            "title": "browser compatibility",
            "kind": "knowledge_system",
            "purpose": "test",
            "consent": False,
        }
        headers = {"Origin": "http://127.0.0.1", "Sec-Fetch-Site": "same-origin"}
        self.assertEqual(self.call("POST", "/api/jobs", body, headers=headers)[0], 201)

    def test_origin_compatibility_rejects_other_sites_ports_hosts_and_tokens(self):
        body = {
            "title": "must not be saved",
            "kind": "knowledge_system",
            "purpose": "test",
            "consent": False,
        }
        cases = [
            {"Origin": "http://127.0.0.1"},
            {"Origin": "", "Sec-Fetch-Site": "same-origin"},
            {"Origin": "http://127.0.0.1", "Sec-Fetch-Site": "same-origin", "Content-Type": "text/plain"},
            {"Origin": "http://127.0.0.1", "Sec-Fetch-Site": "same-site"},
            {"Origin": "http://127.0.0.1", "Sec-Fetch-Site": "cross-site"},
            {"Origin": "http://127.0.0.1", "Sec-Fetch-Site": "none"},
            {"Origin": "null", "Sec-Fetch-Site": "same-origin"},
            {"Origin": "http://127.0.0.1:8766", "Sec-Fetch-Site": "same-origin"},
            {"Origin": "https://evil.invalid", "Sec-Fetch-Site": "same-origin"},
            {"Origin": "http://localhost", "Sec-Fetch-Site": "same-origin"},
            {"Origin": "http://127.0.0.1", "Sec-Fetch-Site": "same-origin", "Host": "evil.invalid"},
            {"Origin": "http://127.0.0.1", "Sec-Fetch-Site": "same-origin", "Host": f"localhost:{self.port}"},
            {"Origin": "http://127.0.0.1", "Sec-Fetch-Site": "same-origin", "Host": "127.0.0.1:8766"},
            {"Origin": "http://127.0.0.1", "Sec-Fetch-Site": "same-origin", "X-Distiller-Token": "wrong"},
        ]
        for headers in cases:
            with self.subTest(headers=headers):
                self.assertEqual(self.call("POST", "/api/jobs", body, headers=headers)[0], 403)
        self.assertEqual(
            self.call("POST", "/api/jobs", body,
                      headers={"Origin": "http://127.0.0.1", "Sec-Fetch-Site": "same-origin"},
                      token=False)[0], 403
        )
        self.assertEqual(json.loads(self.call("GET", "/api/jobs")[1]), [])

    def test_invalid_paths_and_json_do_not_mutate(self):
        self.assertEqual(self.call("GET", "/api/jobs/../../secret")[0], 404)
        self.assertEqual(self.call("POST", "/api/jobs", {"title": "x"})[0], 400)
        self.assertEqual(json.loads(self.call("GET", "/api/jobs")[1]), [])

    def test_full_material_task_draft_query_export_flow(self):
        from helpers import draft_for

        s, b, _ = self.call(
            "POST",
            "/api/jobs",
            {
                "title": "流程測試",
                "kind": "knowledge_system",
                "purpose": "理解框架",
                "consent": False,
            },
        )
        self.assertEqual(s, 201)
        job = json.loads(b)
        jid = job["id"]
        raw = "不要將到貨率換算為80%合格率。\n\n只有完成核對的書才能上架。".encode()
        s, b, _ = self.call(
            "POST",
            f"/api/jobs/{jid}/materials",
            {
                "filename": "source.md",
                "data_b64": base64.b64encode(raw).decode(),
                "metadata": {},
            },
        )
        self.assertEqual(s, 200)
        job = json.loads(b)
        s, task, _ = self.call("GET", f"/api/jobs/{jid}/task")
        self.assertEqual(s, 200)
        self.assertIn(job["source_digest"].encode(), task)
        envelope = {"source_digest": job["source_digest"], "draft": draft_for(job)}
        self.assertEqual(self.call("POST", f"/api/jobs/{jid}/draft", envelope)[0], 200)
        s, b, _ = self.call("POST", f"/api/jobs/{jid}/query", {"question": "上架"})
        self.assertEqual(s, 200)
        lookup = json.loads(b)
        self.assertEqual(lookup["kind"], "SOURCE_RETRIEVAL_ONLY")
        self.assertTrue(lookup["results"])
        s, b, _ = self.call("GET", f"/api/jobs/{jid}/export")
        self.assertEqual(s, 200)
        with zipfile.ZipFile(io.BytesIO(b)) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(manifest["status"], "CANDIDATE")
            self.assertEqual(manifest["source_digest"], envelope["source_digest"])
            self.assertIn("分階段", archive.read("SKILL.md").decode())

    def test_body_limit_and_invalid_base64(self):
        self.assertEqual(
            self.call("POST", "/api/jobs", {}, headers={"Content-Length": "5000000"})[
                0
            ],
            413,
        )
        s, b, _ = self.call(
            "POST",
            "/api/jobs",
            {
                "title": "x",
                "kind": "knowledge_system",
                "purpose": "test",
                "consent": False,
            },
        )
        jid = json.loads(b)["id"]
        self.assertEqual(
            self.call(
                "POST",
                f"/api/jobs/{jid}/materials",
                {"filename": "x.txt", "data_b64": "!!!", "metadata": {}},
            )[0],
            400,
        )

    def test_versioned_contract_and_improvement_entry(self):
        s, b, _ = self.call("GET", "/api/v1/capabilities")
        self.assertEqual(s, 200)
        app_version = json.loads(b)["version"]
        self.assertEqual(json.loads(b)["api_version"], "1")
        s, b, _ = self.call("GET", "/api/v1/draft-schema")
        self.assertEqual(s, 200)
        self.assertEqual(json.loads(b)["type"], "object")
        s, b, _ = self.call(
            "POST",
            "/api/v1/improvements",
            {
                "title": "新增來源",
                "kind": "feature",
                "expectation": "保留時間碼與原文",
                "context": "測試用",
            },
        )
        self.assertEqual(s, 201)
        self.assertEqual(json.loads(b)["app_version"], app_version)
        self.assertEqual(
            len(json.loads(self.call("GET", "/api/v1/improvements")[1])), 1
        )
        self.assertEqual(self.call("GET", "/api/v1/improvements", token=False)[0], 403)

    def test_study_and_quality_routes_keep_auth_and_full_sources(self):
        s, b, _ = self.call('POST', '/api/v1/jobs', {'title':'研究包', 'kind':'knowledge_system','purpose':'詳盡閱讀','consent':False})
        jid = json.loads(b)['id']
        self.assertEqual(self.call('GET', f'/api/v1/jobs/{jid}/study')[0], 400)
        self.call('POST', f'/api/v1/jobs/{jid}/materials', {'filename':'source.md','data_b64':base64.b64encode('不要將到貨率換算為80%合格率。\n\n保留條件。'.encode()).decode(),'metadata':{}})
        for action in ['study','quality']:
            self.assertEqual(self.call('GET', f'/api/v1/jobs/{jid}/{action}', token=False)[0],403)
        s, b, _ = self.call('GET', f'/api/v1/jobs/{jid}/quality')
        self.assertEqual(s,200)
        self.assertEqual(json.loads(b)['total_evidence'],2)
        s, b, h = self.call('GET', f'/api/v1/jobs/{jid}/study')
        self.assertEqual(s,200)
        self.assertTrue(b.startswith(b'PK'))
        self.assertIn('attachment', h['Content-Disposition'])
        self.assertEqual(self.call('GET', f'/api/jobs/{jid}/quality')[0],200)
