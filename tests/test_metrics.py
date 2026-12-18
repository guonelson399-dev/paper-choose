from samples import Fixture, core, metrics


class OfflineMetrics(Fixture):
    def setUp(self):
        super().setUp()
        doc = self.deliver()
        audit = doc["stage"]["audit"]
        self.data = {
            "file_sha256": audit["output_sha256"],
            "method": "web",
            "model": "Fixture v0",
            "scope": "main text only",
            "metric": "document_probability",
            "label": "example probability",
            "value": "30%",
            "quality": {
                "grammar": "Plural agreement checked",
                "fidelity": "Numbers verified",
                "argument": "No new claims introduced",
                "change": "Fixed agreement in sentence one",
            },
            "measured_at": "2026-08-14T11:00:00+08:00",
        }

    def log(self, n, **changes):
        p = self.root / ("Entry " + str(n))
        d = dict(self.data, measured_at=f"2026-08-14T11:00:{n:02d}+08:00")
        d.update(changes)
        self.sfp.write_bytes(core.serial(d))
        val = metrics.record(self.cd, self.pd, self.fd, self.sfp, p)
        return p, val

    def test_boundary_and_precision(self):
        for value, ok in (
            ("0%", True),
            ("29.9999%", True),
            ("30%", True),
            ("30.00%", True),
            ("30.000001%", False),
            ("100%", False),
        ):
            self.assertEqual(metrics.measure(dict(self.data, value=value)) <= metrics.LIMIT, ok)

    def test_malformed_mixed_scales_rejected(self):
        for value in ("0.3", 0.3, "30", None, "-0.1%", "100.01%", "99.8%%", "NaN", "∞", "1e2%"):
            with self.assertRaises(core.ReviewError):
                metrics.measure(dict(self.data, value=value))

    def test_unwanted_fields_time_metric_and_sensitive_values_rejected(self):
        for fields in (
            {"token": "a"},
            {"method": "upload"},
            {"model": "Bearer user-secret"},
            {"metric": "AI score"},
            {"measured_at": "2026-10-01T01:00"},
            {"quality": {"argument": "ok"}},
            {"scope": "x" * 5000},
        ):
            with self.assertRaises(core.ReviewError):
                metrics.measure(dict(self.data, **fields))

    def test_wrong_revision_not_recorded(self):
        with self.assertRaisesRegex(core.ReviewError, "同一文件"):
            self.log(1, file_sha256="0" * 64)

    def test_compare_only_like_for_like(self):
        a, va = self.log(1, value="33%")
        b, vb = self.log(2, value="30%")
        c, _ = self.log(3, value="10%", metric="flagged_text_share")
        d, _ = self.log(4, value="70%", metric="flagged_text_share", scope="abstract")
        e, _ = self.log(5, value="45%", method="api")
        f, _ = self.log(6, model="未显示")
        g, _ = self.log(7, model="未显示")
        self.assertTrue(vb["within_preference"])
        self.assertFalse(va["within_preference"])
        path = self.root / "comparison"
        info = metrics.history([g, c, b, a, e, f, d], path)
        self.assertEqual(info["comparable_pairs"], 1)
        contents = (path / "history.md").read_text(encoding="utf-8")
        self.assertIn("-3 个百分点", contents)
        self.assertNotIn("-20 个百分点", contents)
        self.assertEqual(contents.count("不计算变化"), 5)

    def test_no_duplicate_or_changed_observations(self):
        a, _ = self.log(1)
        with self.assertRaises(core.ReviewError):
            metrics.history([a, a], self.root / "dup")
        rec = a / "observation.json"
        raw = core.read_json(rec)
        raw["result"]["value"] = "2%"
        rec.write_bytes(core.serial(raw))
        with self.assertRaises(core.ReviewError):
            metrics.history([a], self.root / "altered")
