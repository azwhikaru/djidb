"""Unit tests for the incremental DJI firmware collector, history scanner, and exporter."""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest import mock
import urllib.parse

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

TEST_SECRET = b"0123456789abcdef0123456789abcdef"

from collector import dji_client
from collector.db import FirmwareDB
from collector.encryption import classify_firmware_header, scan_module_encryption
from collector.exporter import export_site
from collector.history import sync_historical_modules
from collector.products import DJI_PRODUCT_BY_ID, DJI_PRODUCTS, load_products
from collector.sync import sync_all


class FakeClient:
    def __init__(
        self,
        lists: dict[tuple[str, str], list[dji_client.RemoteRelease] | None],
        manifests: dict[tuple[str, str], dji_client.ParsedManifest],
    ) -> None:
        self.lists = lists
        self.manifests = manifests
        self.list_calls: list[tuple[str, str]] = []
        self.manifest_calls: list[tuple[str, str]] = []

    def fetch_release_list(
        self, product_id: str, *, lan: str = "zh_cn", secret: bytes | None = None
    ) -> list[dji_client.RemoteRelease] | None:
        self.list_calls.append((product_id, lan))
        return self.lists.get((product_id, lan))

    def fetch_manifest(
        self, product_id: str, product_version: str, *, secret: bytes | None = None
    ) -> dji_client.ParsedManifest:
        self.manifest_calls.append((product_id, product_version))
        return self.manifests[(product_id, product_version)]


class FakeDownpathPool:
    def __init__(self, builds: dict[tuple[str, str, str], str]) -> None:
        # maps (product_id, module_id, module_version) -> filename
        self.builds = builds
        self.batch_calls: int = 0
        self.queried_versions: list[tuple[str, str, str]] = []

    def run_batch(
        self, pairs: list[tuple[str, str]]
    ) -> tuple[list[tuple[str, str]], int]:
        self.batch_calls += 1
        hits: list[tuple[str, str]] = []
        for key, path in pairs:
            parsed = urllib.parse.urlparse(path)
            qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
            pid = qs.get("product_id", [""])[0]
            mid = qs.get("module_id", [""])[0]
            mver = qs.get("module_version", [""])[0]
            self.queried_versions.append((pid, mid, mver))
            fname = self.builds.get((pid, mid, mver))
            if fname:
                hits.append((key, fname))
        return hits, 0


class TestCollector(unittest.TestCase):
    def test_product_catalog_populated(self) -> None:
        self.assertGreaterEqual(len(DJI_PRODUCTS), 170)
        ids = [p.product_id for p in DJI_PRODUCTS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("tp703", ids)  # AeroScope (大疆云哨)
        self.assertIn("xw607", ids)  # RoboMaster S1
        self.assertIn("eb100", ids)  # Avinox
        self.assertIn("rc710", ids)  # RC Plus 3 Enterprise
        self.assertIn("bt440", ids)  # BS100 Battery Station
        self.assertIn("wa1616", ids)  # Specta Mini (OEM)
        self.assertIn("specta", ids)  # Specta Air (OEM)
        self.assertIn("am01", ids)  # AM01 (WA146) (OEM)
        self.assertIn("ac207", ids)  # Osmo Action AC207
        self.assertIn("cr830", ids)  # ROMO CR830
        self.assertIn("al002", ids)  # DJI Relay AL002
        self.assertIn("ch630", ids)  # TB51 Charging Hub
        self.assertIn("wa160", ids)
        self.assertIn("wa240", ids)
        self.assertIn("ta301", ids)
        self.assertIn("ep610", ids)
        self.assertIn("ag813", ids)
        self.assertIn("eb110", ids)
        self.assertIn("dt200rx", ids)
        self.assertIn("ch902", ids)
        self.assertIn("hg715", ids)
        self.assertIn("hg714", ids)
        self.assertIn("dm303", ids)
        self.assertIn("dm304", ids)
        self.assertIn("bt430", ids)
        self.assertIn("bt431", ids)
        self.assertIn("ch712", ids)
        self.assertEqual(DJI_PRODUCT_BY_ID["wa151"].name, "Lito X1")
        self.assertEqual(DJI_PRODUCT_BY_ID["wa152"].name, "Lito 1")
        self.assertEqual(DJI_PRODUCT_BY_ID["hg224"].name, "Osmo Pocket 4 Pro")
        self.assertEqual(DJI_PRODUCT_BY_ID["ta301"].name, "FlyCart 200")
        self.assertEqual(DJI_PRODUCT_BY_ID["dm303"].name, "DJI Mic 3")
        self.assertEqual(DJI_PRODUCT_BY_ID["dm203"].name, "DJI Mic Mini 2")
        self.assertEqual(DJI_PRODUCT_BY_ID["dm304"].name, "DJI Mic Mini 2S")

    def test_seed_versions_sync_when_getallfile_empty(self) -> None:
        manifest = dji_client.ParsedManifest(
            device_id="rc710",
            product_version="01.02.0007",
            from_date="2026/12/09",
            expire_date="2027/12/09",
            antirollback="0",
            cfg_filename="rc710_0000_v01.02.0007_20261209.pro.cfg.sig",
            modules=(
                dji_client.ParsedModule(
                    module_id="0600",
                    name="RC_MCU",
                    version="10.03.03.03",
                    size=1024,
                    md5="abcdef",
                    filename="rc710_0600_v10.03.03.03_20261012.pro.fw.sig",
                    group="rc",
                ),
            ),
        )
        client = FakeClient(
            lists={},
            manifests={
                ("rc710", "01.02.0007"): manifest,
                ("rc710", "01.02.0005"): manifest,
            },
        )
        with tempfile.TemporaryDirectory() as tmp:
            with FirmwareDB(Path(tmp) / "seed.db") as db:
                stats = sync_all(
                    db, product_ids=["rc710"], workers=2, secret=TEST_SECRET, client=client
                )
                self.assertEqual(stats.products_with_releases, 1)
                self.assertEqual(stats.new_releases, 2)
                self.assertEqual(stats.manifests_fetched, 2)

    def test_waf_html_detection_aborts_cleanly(self) -> None:
        waf_html = b'<textarea id="renderData" style="display:none">{"l1":"var arg1=x;"}</textarea><html>aliyun_waf</html>'
        with self.assertRaises(dji_client.WAFBlockedError):
            dji_client.parse_manifest_bytes(waf_html, "wa140", "01.00.1000")

        class WafClient:
            def fetch_release_list(
                self, product_id: str, *, lan: str = "zh_cn", secret: bytes | None = None
            ) -> list[dji_client.RemoteRelease] | None:
                raise dji_client.WAFBlockedError(f"blocked {product_id}")

            def fetch_manifest(
                self, product_id: str, product_version: str, *, secret: bytes | None = None
            ) -> dji_client.ParsedManifest:
                raise AssertionError("should not fetch manifest on WAF")

        with tempfile.TemporaryDirectory() as tmp:
            with FirmwareDB(Path(tmp) / "waf.db") as db:
                stats = sync_all(
                    db, product_ids=["wa140", "tp703"], workers=2, secret=TEST_SECRET, client=WafClient()
                )
                self.assertEqual(stats.errors, 1)
                self.assertEqual(stats.new_releases, 0)

    def test_signature_parity_with_reference(self) -> None:
        secret = TEST_SECRET
        # Deterministic check independent of external scripts
        self.assertEqual(
            dji_client.sign_md5(secret, "wa140", ""),
            dji_client.sign_md5(secret, "wa140", ""),
        )
        self.assertEqual(len(dji_client.sign_md5(secret, "wa140", "01.00.1000", "")), 32)
        env_ref = os.environ.get("DJI_REF_SIGNING_SCRIPT")
        if not env_ref:
            return
        ref_path = Path(env_ref)
        if not ref_path.is_file():
            self.skipTest("DJI_REF_SIGNING_SCRIPT path not present")
        spec = importlib.util.spec_from_file_location("ref_signing", ref_path)
        assert spec and spec.loader
        ref_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ref_mod)

        self.assertEqual(
            dji_client.sign_md5(secret, "wa140", ""),
            ref_mod.signature_getallfile(secret, "wa140", ""),
        )
        self.assertEqual(
            dji_client.sign_md5(secret, "wa140", "01.00.1000", ""),
            ref_mod.signature_download(secret, "wa140", "01.00.1000", ""),
        )
        self.assertEqual(
            dji_client.sign_md5(secret, "wa140", "01.00.1000", "1200", "01.26.00.12", ""),
            ref_mod.signature_firmware(
                secret, "wa140", "01.00.1000", "1200", "01.26.00.12", ""
            ),
        )

    def test_parse_manifest_bytes_binary_prefix(self) -> None:
        xml = (
            b'<?xml version="1.0" encoding="utf-8"?>'
            b"<dji>"
            b'<device id="wa140"/>'
            b"<firmware>"
            b'<release version="01.00.1000" from="2025/05/13" expire="2026/05/13" antirollback="1">'
            b'<module id="1200" name="ESC0" version="01.26.00.12" size="60064" '
            b'md5="8C9688CA40BF7B8D770915563EB1CB50" group="ac">'
            b"wa140_1200_v01.26.00.12_20231027.pro.fw.sig"
            b"</module>"
            b"</release>"
            b"</firmware>"
            b"</dji>"
        )
        raw = b"\x00\x01\x02\xfe\xffBINARY_SIG_HEADER" + xml + b"\x99\x88TRAILING_SIG"
        parsed = dji_client.parse_manifest_bytes(
            raw,
            "wa140",
            "01.00.1000",
            "https://terra-2-g-a.djicdn.com/abc/wa140_0000_v01.00.1000_20250513.pro.cfg.sig?auth_key=xyz",
        )
        self.assertEqual(parsed.device_id, "wa140")
        self.assertEqual(parsed.antirollback, "1")
        self.assertEqual(len(parsed.modules), 1)
        self.assertEqual(parsed.modules[0].md5, "8c9688ca40bf7b8d770915563eb1cb50")

    def test_incremental_sync_history_and_export_caching(self) -> None:
        rel = dji_client.RemoteRelease("01.00.1000", "2025-05-13", "formal", "修复问题")
        rel_en = dji_client.RemoteRelease("01.00.1000", "2025-05-13", "formal", "Fixed issues")
        rel_ja = dji_client.RemoteRelease("01.00.1000", "2025-05-13", "formal", "不具合修正")
        manifest = dji_client.ParsedManifest(
            device_id="wa140",
            product_version="01.00.1000",
            from_date="2025/05/13",
            expire_date="2026/05/13",
            antirollback="2",
            cfg_filename="wa140_0000_v01.00.1000_20250513.pro.cfg.sig",
            modules=(
                dji_client.ParsedModule(
                    module_id="1200",
                    name="ESC0",
                    version="01.26.01.12",
                    size=60064,
                    md5="abcdef",
                    filename="wa140_1200_v01.26.01.12_20231027.ar2.pro.fw.sig",
                    group="ac",
                ),
            ),
        )
        lists = {
            ("wa140", "zh_cn"): [rel],
            ("wa140", "en"): [rel_en],
            ("wa140", "ja"): [rel_ja],
        }
        manifests = {("wa140", "01.00.1000"): manifest}

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test.db"
            out_dir = Path(tmp) / "out"

            with FirmwareDB(db_path) as db:
                # First sync
                client1 = FakeClient(lists, manifests)
                stats1 = sync_all(
                    db, product_ids=["wa140"], workers=2, secret=TEST_SECRET, client=client1
                )
                self.assertEqual(stats1.new_releases, 1)
                self.assertEqual(stats1.manifests_fetched, 1)

                # Historical scan #1: discovers older builds in cc=01 and cc=00
                pool1 = FakeDownpathPool(
                    {
                        ("wa140", "1200", ""): "wa140_1200_v01.26.01.12_20231027.ar2.pro.fw.sig",
                        ("wa140", "1200", "01.26.01.12"): "wa140_1200_v01.26.01.12_20231027.ar2.pro.fw.sig",
                        ("wa140", "1200", "01.26.01.11"): "wa140_1200_v01.26.01.11_20230905.pro.fw.sig",
                        ("wa140", "1200", "01.26.00.10"): "wa140_1200_v01.26.00.10_20230801.pro.fw.sig",
                    }
                )
                h1 = sync_historical_modules(
                    db, product_ids=["wa140"], secret=TEST_SECRET, pool=pool1
                )
                self.assertEqual(h1.pairs_scanned, 1)
                self.assertGreaterEqual(h1.blocks_scanned, 2)
                self.assertEqual(h1.new_builds, 2)

                # Historical scan #2: unchanged latest -> 0 block probes!
                pool2 = FakeDownpathPool(pool1.builds)
                h2 = sync_historical_modules(
                    db, product_ids=["wa140"], secret=TEST_SECRET, pool=pool2
                )
                self.assertEqual(h2.pairs_skipped_cached, 1)
                self.assertEqual(h2.blocks_scanned, 0)
                self.assertEqual(h2.new_builds, 0)
                self.assertEqual(pool2.batch_calls, 1)  # Phase A latest check only

                # Historical scan #3: new latest in cc=02 -> scans ONLY frontier cc=01 + new cc=02
                builds3 = dict(pool1.builds)
                builds3[("wa140", "1200", "")] = "wa140_1200_v01.26.02.01_20260101.pro.fw.sig"
                builds3[("wa140", "1200", "01.26.02.01")] = "wa140_1200_v01.26.02.01_20260101.pro.fw.sig"
                pool3 = FakeDownpathPool(builds3)
                h3 = sync_historical_modules(
                    db, product_ids=["wa140"], secret=TEST_SECRET, pool=pool3
                )
                self.assertEqual(h3.pairs_scanned, 1)
                self.assertEqual(h3.blocks_scanned, 2)  # cc=01 frontier + cc=02 new block (cc=00 skipped)
                queried_ccs = {
                    ver[:8]
                    for _, _, ver in pool3.queried_versions
                    if ver
                }
                self.assertNotIn("01.26.00", queried_ccs)

                # Export includes catalog, releases.json, modules.json, products/wa140.json (+ meta.json)
                exp1 = export_site(db, out_dir, secret=TEST_SECRET)
                self.assertEqual(exp1.written_files, 4)
                meta = json.loads((out_dir / "meta.json").read_text(encoding="utf-8"))
                self.assertIn("updatedAt", meta)
                self.assertTrue(meta["updatedAt"])
                cat = json.loads((out_dir / "catalog.json").read_text(encoding="utf-8"))
                self.assertEqual(cat["totals"]["historicalModules"], 4)
                self.assertEqual(cat["products"][0]["historicalModuleCount"], 4)
                self.assertEqual(cat["products"][0]["latestArb"], "2")
                self.assertIn("hasImage", cat["products"][0])
                rels = json.loads((out_dir / "releases.json").read_text(encoding="utf-8"))
                self.assertEqual(len(rels["items"]), 1)
                self.assertEqual(rels["items"][0]["antirollback"], "2")
                mods = json.loads((out_dir / "modules.json").read_text(encoding="utf-8"))
                self.assertEqual(len(mods["items"]), 4)
                self.assertEqual(len(mods["items"][0]), 11)  # compact 11-element tuple

                # No SQLite files or secret leaked
                self.assertEqual(list(out_dir.rglob("*.db")), [])
                secret_str = TEST_SECRET.decode("ascii")
                for jf in out_dir.rglob("*.json"):
                    self.assertNotIn(secret_str, jf.read_text(encoding="utf-8"))

                # Second export writes 0 files
                exp2 = export_site(db, out_dir, secret=TEST_SECRET)
                self.assertEqual(exp2.written_files, 0)
                self.assertEqual(exp2.skipped_files, 4)

    def test_module_only_seed_modules_history_and_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "neo3.db"
            out_dir = Path(tmp) / "out"
            builds = {
                ("wa030", "0802", ""): "wa030_0802_v10.00.14.01_20261225.ar0.pro.fw.sig",
                ("wa030", "0802", "10.00.14.01"): "wa030_0802_v10.00.14.01_20261225.ar0.pro.fw.sig",
                ("wa030", "0802", "10.00.14.00"): "wa030_0802_v10.00.14.00_20261220.ar0.pro.fw.sig",
                ("wa030", "1100", ""): "wa030_1100_v21.00.01.35_20261222_CX9P.pro.fw.sig",
                ("wa030", "1100", "21.00.01.35"): "wa030_1100_v21.00.01.35_20261222_CX9P.pro.fw.sig",
            }
            with FirmwareDB(db_path) as db:
                pool1 = FakeDownpathPool(builds)
                h1 = sync_historical_modules(
                    db, product_ids=["wa030"], secret=TEST_SECRET, pool=pool1
                )
                self.assertEqual(h1.pairs_checked, 2)
                self.assertEqual(h1.pairs_scanned, 2)
                self.assertEqual(h1.new_builds, 3)

                # Re-run hits cache with 0 blocks scanned
                pool2 = FakeDownpathPool(builds)
                h2 = sync_historical_modules(
                    db, product_ids=["wa030"], secret=TEST_SECRET, pool=pool2
                )
                self.assertEqual(h2.pairs_skipped_cached, 2)
                self.assertEqual(h2.blocks_scanned, 0)

                exp = export_site(db, out_dir, secret=TEST_SECRET)
                self.assertEqual(exp.total_products, 1)
                cat = json.loads((out_dir / "catalog.json").read_text(encoding="utf-8"))
                self.assertEqual(cat["totals"]["products"], 1)
                self.assertEqual(cat["totals"]["releases"], 0)
                self.assertEqual(cat["totals"]["historicalModules"], 3)
                p = cat["products"][0]
                self.assertEqual(p["id"], "wa030")
                self.assertEqual(p["name"], "Neo 3")
                self.assertEqual(p["releaseCount"], 0)
                self.assertEqual(p["historicalModuleCount"], 3)
                self.assertEqual(p["latestVersion"], "10.00.14.01")
                self.assertEqual(p["latestDate"], "2026-12-25")
                self.assertEqual(p["latestArb"], "0")

                detail = json.loads((out_dir / "products" / "wa030.json").read_text(encoding="utf-8"))
                self.assertEqual(detail["releases"], [])
                self.assertEqual(len(detail["historicalModules"]), 3)

    def test_products_json_validation_and_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "dup.json"
            bad.write_text(
                json.dumps(
                    {
                        "seriesOrder": ["Mini"],
                        "products": [
                            {"id": "wa140", "name": "Mini 4 Pro", "series": "Mini"},
                            {"id": "WA140", "name": "Dup", "series": "Mini"},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                load_products(bad)

            good = Path(tmp) / "good.json"
            good.write_text(
                json.dumps(
                    {
                        "seriesOrder": ["Mini"],
                        "products": [
                            {
                                "id": "wa140",
                                "name": "Mini 4 Pro",
                                "series": "Mini",
                                "aliases": ["M4P"],
                                "seedVersions": [{"version": "01.00.0100", "date": "2025-01-01"}],
                                "seedModules": [{"id": "0802", "name": "E3"}],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            prods, series = load_products(good)
            self.assertEqual(len(prods), 1)
            self.assertEqual(series, ("Mini",))
            self.assertEqual(prods[0].aliases, ("M4P",))
            self.assertEqual(prods[0].seed_versions, (("01.00.0100", "2025-01-01"),))
            self.assertEqual(prods[0].seed_modules, (("0802", "E3"),))

    def test_classify_firmware_header_all_formats(self) -> None:
        def make_imh(ver: int, enc_alg: int, auth: bytes, enc: bytes, iv: bytes) -> bytes:
            buf = bytearray(64)
            buf[0:4] = b"IM*H"
            struct.pack_into("<I", buf, 4, ver)
            struct.pack_into("<HH", buf, 0x24, 1, enc_alg)
            buf[0x28:0x2C] = auth
            buf[0x2C:0x30] = enc
            buf[0x30:0x40] = iv
            return bytes(buf)

        v1 = classify_firmware_header(make_imh(1, 0, b"PRAK", b"PUEK", b"\x01" * 16))
        self.assertTrue(v1.encrypted)
        self.assertEqual(v1.enc_key, "PUEK")
        self.assertEqual(v1.fw_format, "imh_v1")

        stue = classify_firmware_header(make_imh(2, 4, b"PRAK", b"STUE", b"\x02" * 16))
        self.assertTrue(stue.encrypted)
        self.assertEqual(stue.enc_key, "STUE")
        self.assertEqual(stue.fw_format, "imh_v2")

        ufie = classify_firmware_header(make_imh(2, 4, b"PRAK", b"UFIE", b"\x03" * 16))
        self.assertTrue(ufie.encrypted)
        self.assertEqual(ufie.enc_key, "UFIE")

        plain_imh = classify_firmware_header(make_imh(2, 0, b"PRAK", b"\x00\x00\x00\x00", b"\x00" * 16))
        self.assertFalse(plain_imh.encrypted)
        self.assertEqual(plain_imh.enc_key, "")

        # 0xC3C3C3C3 + LZMA-alone unencrypted
        c3 = bytearray(0x80 + 16)
        c3[0:4] = b"\xc3\xc3\xc3\xc3"
        struct.pack_into("<III", c3, 4, 0x80, 1, 0x0009EDF2)
        c3[0x80] = 0x5D
        struct.pack_into("<IQ", c3, 0x81, 0x00100000, 0x0009EDF2)
        c3_info = classify_firmware_header(bytes(c3))
        self.assertFalse(c3_info.encrypted)
        self.assertEqual(c3_info.fw_format, "c3_lzma")

        # 0xA55A55AA unencrypted
        a5 = b"\xa5\x5a\x55\xaa" + b"\x00" * 60
        a5_info = classify_firmware_header(a5)
        self.assertFalse(a5_info.encrypted)
        self.assertEqual(a5_info.fw_format, "a55a")

        # Raw ARM Cortex-M vector table
        arm = struct.pack("<4I", 0x2000A520, 0x00020F7D, 0x0002094D, 0x00020F51)
        arm_info = classify_firmware_header(arm)
        self.assertFalse(arm_info.encrypted)
        self.assertEqual(arm_info.fw_format, "arm_raw")

        # Unknown format -> None
        unk = classify_firmware_header(b"\xde\xad\xbe\xef" + b"\x00" * 60)
        self.assertIsNone(unk.encrypted)
        self.assertEqual(unk.fw_format, "other_deadbeef")

    def test_scan_encryption_caching_waf_and_export(self) -> None:
        buf_stue = bytearray(64)
        buf_stue[0:4] = b"IM*H"
        struct.pack_into("<I", buf_stue, 4, 2)
        struct.pack_into("<HH", buf_stue, 0x24, 3, 4)
        buf_stue[0x28:0x2C] = b"PRAK"
        buf_stue[0x2C:0x30] = b"STUE"
        buf_stue[0x30:0x40] = b"\xaa" * 16

        buf_plain = bytearray(64)
        buf_plain[0:4] = b"IM*H"
        struct.pack_into("<I", buf_plain, 4, 2)
        struct.pack_into("<HH", buf_plain, 0x24, 3, 0)
        buf_plain[0x28:0x2C] = b"PRAK"

        class FakeProber:
            def __init__(self, fail_waf_on: str | None = None) -> None:
                self.calls: list[str] = []
                self.fail_waf_on = fail_waf_on

            def fetch_header(
                self,
                product_id: str,
                product_version: str,
                module_id: str,
                module_version: str,
                filename: str,
                secret: bytes,
            ) -> bytes:
                self.calls.append(module_version)
                if self.fail_waf_on and module_version == self.fail_waf_on:
                    raise dji_client.WAFBlockedError("blocked")
                if module_version == "10.00.13.39":
                    return bytes(buf_stue)
                return bytes(buf_plain)

        rel = dji_client.RemoteRelease("01.00.0200", "2026-11-11", "formal", "")
        manifest = dji_client.ParsedManifest(
            device_id="wa530",
            product_version="01.00.0200",
            from_date="2026/11/11",
            expire_date="2027/11/11",
            antirollback="3",
            cfg_filename="wa530_0000_v01.00.0200.pro.cfg.sig",
            modules=(
                dji_client.ParsedModule(
                    "0802",
                    "E3",
                    "10.00.13.39",
                    1024,
                    "aa",
                    "wa530_0802_v10.00.13.39_20261111.ar3.pro.fw.sig",
                    "ac",
                ),
            ),
        )
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "enc.db"
            out_dir = Path(tmp) / "out"
            with FirmwareDB(db_path) as db:
                client = FakeClient({("wa530", "zh_cn"): [rel]}, {("wa530", "01.00.0200"): manifest})
                sync_all(db, product_ids=["wa530"], workers=1, secret=TEST_SECRET, client=client)
                db.upsert_historical_modules(
                    [
                        (
                            "wa530",
                            "0802",
                            "10.00.08.94",
                            "E3",
                            "2026-07-09",
                            "ar2",
                            "wa530_0802_v10.00.08.94_20260709.ar2.pro.fw.sig",
                        )
                    ]
                )
                db.commit()

                # First scan probes 2 modules; WAF on second saves first cleanly
                p_waf = FakeProber(fail_waf_on="10.00.08.94")
                s1 = scan_module_encryption(db, workers=1, secret=TEST_SECRET, prober=p_waf)
                self.assertTrue(s1.waf_aborted)
                self.assertEqual(s1.probed, 1)
                self.assertEqual(s1.encrypted, 1)

                # Resume scan probes only the remaining uncached module
                p_ok = FakeProber()
                s2 = scan_module_encryption(db, workers=1, secret=TEST_SECRET, prober=p_ok)
                self.assertFalse(s2.waf_aborted)
                self.assertEqual(s2.probed, 1)
                self.assertEqual(s2.unencrypted, 1)
                self.assertEqual(p_ok.calls, ["10.00.08.94"])

                # Third scan hits cache with 0 probes
                p_cached = FakeProber()
                s3 = scan_module_encryption(db, workers=1, secret=TEST_SECRET, prober=p_cached)
                self.assertEqual(s3.probed, 0)
                self.assertEqual(p_cached.calls, [])

                # Export includes encryption metadata in products/wa530.json and modules.json
                export_site(db, out_dir, secret=TEST_SECRET)
                detail = json.loads((out_dir / "products" / "wa530.json").read_text(encoding="utf-8"))
                rmod = detail["releases"][0]["modules"][0]
                self.assertTrue(rmod["encrypted"])
                self.assertEqual(rmod["encKey"], "STUE")
                hmap = {h["version"]: h for h in detail["historicalModules"]}
                self.assertTrue(hmap["10.00.13.39"]["encrypted"])
                self.assertEqual(hmap["10.00.13.39"]["encKey"], "STUE")
                self.assertFalse(hmap["10.00.08.94"]["encrypted"])
                self.assertNotIn("encKey", hmap["10.00.08.94"])

                mods = json.loads((out_dir / "modules.json").read_text(encoding="utf-8"))
                by_ver = {tup[5]: tup for tup in mods["items"]}
                self.assertEqual(len(by_ver["10.00.13.39"]), 11)
                self.assertEqual(by_ver["10.00.13.39"][10], "STUE")
                self.assertEqual(by_ver["10.00.08.94"][10], "0")

    def test_get_secret_dotenv_priority_env_fallback_and_validation(self) -> None:
        orig = os.environ.get("DJI_APP_SECRET")
        dotenv_secret = "D" * dji_client.SECRET_LENGTH
        env_secret = "E" * dji_client.SECRET_LENGTH
        try:
            with tempfile.TemporaryDirectory() as tmp:
                missing_env = Path(tmp) / "missing.env"
                os.environ.pop("DJI_APP_SECRET", None)
                with self.assertRaises(ValueError):
                    dji_client.get_secret(missing_env)

                os.environ["DJI_APP_SECRET"] = "   "
                with self.assertRaises(ValueError):
                    dji_client.get_secret(missing_env)

                # Fallback to environment variable when .env is absent
                os.environ["DJI_APP_SECRET"] = env_secret
                self.assertEqual(dji_client.get_secret(missing_env), env_secret.encode("ascii"))

                # Local .env takes priority over environment variable
                dotenv_path = Path(tmp) / ".env"
                dotenv_path.write_text(
                    f'# comment\nexport DJI_APP_SECRET="{dotenv_secret}"\n',
                    encoding="utf-8",
                )
                self.assertEqual(dji_client.get_secret(dotenv_path), dotenv_secret.encode("ascii"))

                # Empty .env value falls back to environment variable
                dotenv_path.write_text("DJI_APP_SECRET=\n", encoding="utf-8")
                self.assertEqual(dji_client.get_secret(dotenv_path), env_secret.encode("ascii"))

                # Invalid length raises ValueError
                dotenv_path.write_text("DJI_APP_SECRET=too-short\n", encoding="utf-8")
                with self.assertRaises(ValueError):
                    dji_client.get_secret(dotenv_path)
        finally:
            if orig is None:
                os.environ.pop("DJI_APP_SECRET", None)
            else:
                os.environ["DJI_APP_SECRET"] = orig

    def test_persistent_downpath_pool_worker_loop_compat(self) -> None:
        class FakeResp:
            def __init__(self, status: int, body: bytes) -> None:
                self.status = status
                self._body = body

            def read(self) -> bytes:
                return self._body

        class FakeHTTPSConnection:
            def __init__(self, *_args: object, **_kwargs: object) -> None:
                self._last_path = ""

            def request(self, _method: str, path: str, headers: dict[str, str] | None = None) -> None:
                self._last_path = path

            def getresponse(self) -> FakeResp:
                if "ok_hit" in self._last_path:
                    return FakeResp(
                        200,
                        json.dumps(
                            {
                                "code": 0,
                                "url": "https://terra-2-g-a.djicdn.com/abc/wa140_0802_v10.00.00.01_20250501.pro.fw.sig",
                            }
                        ).encode("utf-8"),
                    )
                if "waf" in self._last_path:
                    return FakeResp(200, b"<!DOCTYPE html><html>aliyun_waf</html>")
                return FakeResp(500, b"err")

            def close(self) -> None:
                pass

        with (
            mock.patch("collector.dji_client.http.client.HTTPSConnection", FakeHTTPSConnection),
            mock.patch("collector.dji_client._retry_sleep"),
        ):
            with dji_client.PersistentDownpathPool(max_workers=2) as pool:
                hits, errs = pool.run_batch(
                    [
                        ("k1", "/getfile/downpath?ok_hit=1"),
                        ("k2", "/getfile/downpath?fail=1"),
                    ]
                )
            self.assertEqual(hits, [("k1", "wa140_0802_v10.00.00.01_20250501.pro.fw.sig")])
            self.assertEqual(errs, 1)

            with dji_client.PersistentDownpathPool(max_workers=2) as waf_pool:
                with self.assertRaises(dji_client.WAFBlockedError):
                    waf_pool.run_batch(
                        [
                            ("w1", "/getfile/downpath?waf=1"),
                            ("w2", "/getfile/downpath?ok_hit=1"),
                        ]
                    )

    def test_get_keepalive_bytes_retries_429_and_aborts_on_waf(self) -> None:
        class FakeResp:
            def __init__(self, status: int, body: bytes) -> None:
                self.status = status
                self._body = body

            def read(self) -> bytes:
                return self._body

            def getheader(self, _name: str) -> str | None:
                return None

        calls: list[int] = []
        responses = [FakeResp(429, b'{"msg":"rate limited"}'), FakeResp(200, b'{"ok":true}')]

        class FakeConn:
            def __init__(self, *_args: object, **_kwargs: object) -> None:
                self.timeout = 15.0

            def request(self, _method: str, _path: str, headers: dict[str, str] | None = None) -> None:
                calls.append(1)

            def getresponse(self) -> FakeResp:
                return responses.pop(0)

            def close(self) -> None:
                pass

        if hasattr(dji_client._THREAD_LOCAL, "conn"):
            dji_client._THREAD_LOCAL.conn = None

        with (
            mock.patch("collector.dji_client.http.client.HTTPSConnection", FakeConn),
            mock.patch("collector.dji_client._retry_sleep") as sleep_mock,
        ):
            raw = dji_client._get_keepalive_bytes("/getfile/getallfile?product_id=hg215")
            self.assertEqual(raw, b'{"ok":true}')
            self.assertEqual(len(calls), 2)
            self.assertEqual(sleep_mock.call_count, 1)

        waf_calls: list[int] = []

        class FakeWafConn:
            def __init__(self, *_args: object, **_kwargs: object) -> None:
                self.timeout = 15.0

            def request(self, _method: str, _path: str, headers: dict[str, str] | None = None) -> None:
                waf_calls.append(1)

            def getresponse(self) -> FakeResp:
                return FakeResp(429, b"<!DOCTYPE html><html>aliyun_waf</html>")

            def close(self) -> None:
                pass

        if hasattr(dji_client._THREAD_LOCAL, "conn"):
            dji_client._THREAD_LOCAL.conn = None

        with (
            mock.patch("collector.dji_client.http.client.HTTPSConnection", FakeWafConn),
            mock.patch("collector.dji_client._retry_sleep") as sleep_mock,
        ):
            with self.assertRaises(dji_client.WAFBlockedError):
                dji_client._get_keepalive_bytes("/getfile/getallfile?product_id=hg215")
            self.assertEqual(len(waf_calls), 1)
            self.assertEqual(sleep_mock.call_count, 0)

    def test_prober_falls_back_to_downpath_on_record_not_found(self) -> None:
        from collector.encryption import _KeepAliveHeaderProber, classify_firmware_header

        imh = bytearray(64)
        imh[0:4] = b"IM*H"
        struct.pack_into("<I", imh, 4, 1)
        struct.pack_into("<HH", imh, 0x24, 1, 0)
        imh[0x28:0x2C] = b"PRAK"
        imh[0x2C:0x30] = b"PUEK"
        imh[0x30:0x40] = b"\x01" * 16
        imh_bytes = bytes(imh)

        class FakeResp:
            def __init__(self, status: int, body: bytes, headers: dict[str, str] | None = None) -> None:
                self.status = status
                self._body = body
                self._headers = headers or {}

            def read(self, _n: int | None = None) -> bytes:
                return self._body

            def getheader(self, name: str) -> str | None:
                return self._headers.get(name)

        requested_paths: list[str] = []

        class FakeHTTPSConnection:
            def __init__(self, host: str, *_args: object, **_kwargs: object) -> None:
                self._host = host
                self._last_path = ""

            def request(self, _method: str, path: str, headers: dict[str, str] | None = None) -> None:
                self._last_path = path
                requested_paths.append(f"{self._host}{path.split('?', 1)[0]}")

            def getresponse(self) -> FakeResp:
                if self._host == dji_client.ALLOWED_HOSTNAME:
                    if self._last_path.startswith("/getfile/firmware"):
                        return FakeResp(200, b'{"msg":"can\'t find the record","status":2}')
                    if self._last_path.startswith("/getfile/downpath"):
                        return FakeResp(
                            200,
                            json.dumps(
                                {
                                    "code": 0,
                                    "url": "https://terra-2-g-a.djicdn.com/abc/UG1LDSZkCSt7bK8EmHjcT5N8.sig?auth_key=1",
                                }
                            ).encode("utf-8"),
                        )
                return FakeResp(206, imh_bytes)

            def close(self) -> None:
                pass

        prober = _KeepAliveHeaderProber()
        try:
            with mock.patch("collector.encryption.http.client.HTTPSConnection", FakeHTTPSConnection):
                raw = prober.fetch_header(
                    "ag406",
                    "01.00.0000",
                    "1300",
                    "00.01.05.04",
                    "UG1LDSZkCSt7bK8EmHjcT5N8.sig",
                    TEST_SECRET,
                )
        finally:
            prober.close()

        info = classify_firmware_header(raw)
        self.assertTrue(info.encrypted)
        self.assertEqual(info.enc_key, "PUEK")
        self.assertEqual(info.fw_format, "imh_v1")
        self.assertEqual(
            requested_paths,
            [
                f"{dji_client.ALLOWED_HOSTNAME}/getfile/firmware",
                f"{dji_client.ALLOWED_HOSTNAME}/getfile/downpath",
                "terra-2-g-a.djicdn.com/abc/UG1LDSZkCSt7bK8EmHjcT5N8.sig",
            ],
        )

    def test_scan_encryption_caches_permanent_not_found(self) -> None:
        from collector.encryption import RecordNotFoundError, scan_module_encryption

        class NotFoundProber:
            def fetch_header(self, *_args: object) -> bytes:
                raise RecordNotFoundError("record not found")

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "nf.db"
            with FirmwareDB(db_path) as db:
                db.upsert_historical_modules(
                    [
                        (
                            "ag406",
                            "1300",
                            "00.01.05.04",
                            "ESC",
                            "2019-02-14",
                            "",
                            "ag406_1300_v00.01.05.04_20190214.pro.fw.sig",
                        )
                    ]
                )
                db.commit()

                s1 = scan_module_encryption(
                    db, scope="all", workers=1, secret=TEST_SECRET, prober=NotFoundProber()
                )
                self.assertEqual(s1.probed, 1)
                self.assertEqual(s1.unknown, 1)
                self.assertEqual(s1.errors, 0)
                row = db.conn.execute(
                    "SELECT encrypted, fw_format FROM module_encryption "
                    "WHERE product_id='ag406' AND module_id='1300' AND module_version='00.01.05.04'"
                ).fetchone()
                self.assertIsNone(row[0])
                self.assertEqual(row[1], "not_found")

                s2 = scan_module_encryption(
                    db, scope="all", workers=1, secret=TEST_SECRET, prober=NotFoundProber()
                )
                self.assertEqual(s2.total_candidates, 0)
                self.assertEqual(s2.probed, 0)


if __name__ == "__main__":
    unittest.main()
