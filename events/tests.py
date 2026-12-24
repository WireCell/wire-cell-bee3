import bz2
import io
import json
import os
import shutil
import stat
import tempfile
import zipfile
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, SimpleTestCase, override_settings

EVENT = json.dumps({"runNo": 7, "geom": "sbnd", "x": [1], "y": [2], "z": [3], "q": [4]})


def link(name, target):
    info = zipfile.ZipInfo(name)
    info.create_system = 3
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    return info, target


def zipped(*entries):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("data/", "")
        for name, content in entries:
            z.writestr(name, content)
    return out.getvalue()


class UploadTest(SimpleTestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.secret = self.tmp / "secret"
        self.secret.write_text("the secret key")
        self.root = self.tmp / "uploads"
        self.root.mkdir()
        settings = override_settings(MEDIA_ROOT=self.root, BEE_UPLOAD_FROM=None)  # whatever this site's bee.conf lists
        settings.enable()
        self.addCleanup(settings.disable)

    def upload(self, content):
        res = self.client.post("/upload/", {"file": SimpleUploadedFile("events.zip", content)})
        return res.content.decode()

    def get(self, path):
        return self.client.get(path).content.decode()

    def test_a_normal_upload_still_works(self):
        set_id = self.upload(zipped(("data/0/0-img.json", EVENT), ("data/0/0-mc.json", "[]")))
        self.assertEqual(self.get(f"/set/{set_id}/event/0/img/"), EVENT)
        self.assertEqual(json.loads(self.get(f"/set/{set_id}/event/0/deadarea/")), {"deadarea_list": []})
        self.assertIn("sbnd", self.get(f"/set/{set_id}/event/list/"))
        self.assertTrue((self.root / set_id / "data/0/0-img.json").stat().st_mode & stat.S_IWGRP)

    def test_an_upload_in_a_folder_that_cannot_be_written_still_opens(self):
        # as for uploads unpacked by another user, before Bee had a user of its own
        data = self.root / "old/data"
        (data / "0").mkdir(parents=True)
        (data / "0/0-img.json").write_text(EVENT)
        data.chmod(0o555)
        self.addCleanup(data.chmod, 0o755)
        for _ in range(2):
            self.assertIn("sbnd", self.get("/set/old/event/list/"))
        self.assertFalse((data / "summary.json").exists())

    def test_a_zip_with_a_link_is_refused_whole(self):
        for target in (str(self.secret), "../../../../secret"):
            content = zipped(("data/0/0-mc.json", "[]"), link("data/0/0-img.json", target))
            self.assertEqual(self.upload(content), "DataNotValid")
        self.assertEqual([p for p in self.root.iterdir() if p.is_dir()], [])

    def test_a_zip_over_the_limits_is_refused(self):
        many = zipped(*((f"data/0/0-{i}.json", "[]") for i in range(5)))
        with override_settings(BEE_MAX_ENTRIES=5):  # the data/ folder is the sixth
            self.assertEqual(self.upload(many), "DataNotValid")
        bomb = io.BytesIO()
        with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("data/", "")
            z.writestr("data/0/0-img.json", "[" + " " * 2_000_000 + "]")
        self.assertLess(len(bomb.getvalue()), 10_000)
        with override_settings(BEE_MAX_UNPACKED=1_000_000):
            self.assertEqual(self.upload(bomb.getvalue()), "DataNotValid")
        self.assertEqual([p for p in self.root.iterdir() if p.is_dir()], [])
        self.assertNotEqual(self.upload(many), "DataNotValid")
        self.assertNotEqual(self.upload(bomb.getvalue()), "DataNotValid")

    def test_only_json_is_sent(self):
        event = self.root / "old/data/0"
        event.mkdir(parents=True)
        (event / "0-img.json").write_text("SECRET_KEY = the secret key")
        (event / "0-mc.json").write_text("  \n [1, 2]")
        (event / "0-op.json").write_text("")
        with self.assertLogs("bee.uploads", level="WARNING") as log:
            self.assertNotIn("the secret key", self.get("/set/old/event/0/img/"))
        self.assertIn("read refused", log.output[0])
        self.assertIn("[1, 2]", self.get("/set/old/event/0/mc/"))
        self.assertEqual(self.get("/set/old/event/0/op/"), "")

    def test_a_link_already_on_disk_is_not_followed(self):
        event = self.root / "old/data/0"
        event.mkdir(parents=True)
        (event / "0-img.json").symlink_to(self.secret)
        self.assertNotIn("the secret key", self.get("/set/old/event/0/img/"))

    def test_a_linked_folder_outside_the_uploads_is_not_opened(self):
        (self.tmp / "private/data/0").mkdir(parents=True)
        (self.tmp / "private/data/0/0-img.json").write_text("the secret key")
        (self.root / "bad").symlink_to(self.tmp / "private")
        self.client.raise_request_exception = False
        self.assertNotIn("the secret key", self.get("/set/bad/event/0/img/"))
        self.assertIn("does not exist", self.get("/collection/bad/"))

    def test_a_linked_folder_inside_the_uploads_still_works(self):
        (self.root / "protodune/gallery/data/0").mkdir(parents=True)
        (self.root / "protodune/gallery/data/0/0-img.json").write_text(EVENT)
        (self.root / "mine").symlink_to("protodune/gallery")
        self.assertEqual(self.get("/set/mine/event/0/img/"), EVENT)

    def test_answers_do_not_name_folders_on_the_server(self):
        set_id = self.upload(zipped(("data/0/0-img.json", EVENT)))
        self.assertNotIn(str(self.tmp), self.get(f"/set/{set_id}/event/0/nothing/"))

    def test_refuses_what_is_not_an_event_zip(self):
        damaged = zipped(("data/0/0-img.json", EVENT)).replace(b"runNo", b"xxxxx", 1)
        notes = io.BytesIO()
        with zipfile.ZipFile(notes, "w") as z:
            z.writestr("notes.txt", "")
        for content in (b"not a zip", notes.getvalue(), damaged):
            self.assertEqual(self.upload(content), "DataNotValid")
        self.assertEqual([p for p in self.root.iterdir() if p.is_dir()], [])

    def test_an_upload_from_outside_the_listed_networks_is_refused(self):
        import ipaddress

        content = zipped(("data/0/0-img.json", EVENT))
        networks = [ipaddress.ip_network(n) for n in ("127.0.0.0/8", "130.199.0.0/16")]

        def post(client=self.client, **meta):
            return client.post("/upload/", {"file": SimpleUploadedFile("events.zip", content)}, **meta)

        with override_settings(BEE_UPLOAD_FROM=networks):
            for meta in (
                {"REMOTE_ADDR": "198.51.100.7"},
                {"HTTP_X_FORWARDED_FOR": "198.51.100.7"},  # twister is told the visitor by the main web server
                {"HTTP_X_FORWARDED_FOR": "130.199.3.4, 198.51.100.7"},  # the visitor wrote the first one itself
                {"HTTP_X_FORWARDED_FOR": "at BNL, honestly"},
            ):
                with self.assertLogs("bee.uploads", level="INFO") as log:
                    res = post(**meta)
                self.assertEqual(res.status_code, 403, meta)
                self.assertIn("listed networks", res.content.decode())
                (line,) = log.output
                self.assertTrue(line.startswith("WARNING:bee.uploads:upload rejected from="), line)
                self.assertTrue(line.endswith("reason=not a listed network"), line)
            self.assertEqual(list(self.root.iterdir()), [])
            # refused before the step that reads the whole body to look for its token
            res = post(Client(enforce_csrf_checks=True), REMOTE_ADDR="198.51.100.7")
            self.assertIn("listed networks", res.content.decode())

            self.assertEqual(post().status_code, 200)
            self.assertEqual(post(HTTP_X_FORWARDED_FOR="130.199.3.4, 130.199.3.4").status_code, 200)
            self.assertEqual(len([p for p in self.root.iterdir() if p.is_dir()]), 2)
        self.assertEqual(post(REMOTE_ADDR="198.51.100.7").status_code, 200)  # no list: anyone may

    def test_the_pages_have_an_upload_box_only_for_the_listed_networks(self):
        import ipaddress
        from django.template.loader import render_to_string
        from django.test import RequestFactory

        (self.root / "WireGeometry/archive").mkdir(parents=True)
        outside = {"REMOTE_ADDR": "198.51.100.7"}
        self.assertIn('id="dropzone"', self.client.get("/wires/archive/", **outside).content.decode())  # no list
        with override_settings(BEE_UPLOAD_FROM=[ipaddress.ip_network("127.0.0.0/8")]):
            self.assertIn('new Dropzone("#dropzone"', self.get("/wires/archive/"))
            page = self.client.get("/wires/archive/", **outside).content.decode()
            self.assertIn("file-list-table", page)
            self.assertNotIn("dropzone\"", page.lower())  # neither the box nor the script that looks for it

        request = RequestFactory().get("/")
        for request.may_upload in (True, False):  # the gallery page, without its database
            page = render_to_string("events/eventsets.html", {"eventset_list": []}, request)
            self.assertEqual('id="dropzone"' in page, request.may_upload)
            self.assertEqual("js/upload.js" in page, request.may_upload)

    def log_of(self, action):
        with self.assertLogs("bee.uploads", level="INFO") as log:
            action()
        return log.output

    def test_an_upload_is_recorded_with_its_sender_and_size(self):
        content = zipped(("data/0/0-img.json", EVENT))
        with self.assertLogs("bee.uploads", level="INFO") as log:
            res = self.client.post(
                "/upload/", {"file": SimpleUploadedFile("events.zip", content)}, HTTP_X_FORWARDED_FOR="192.0.2.7"
            )
        (line,) = log.output
        self.assertTrue(line.startswith("INFO:bee.uploads:upload accepted id=" + res.content.decode()), line)
        self.assertIn("from='192.0.2.7' size=%d entries=2" % len(content), line)

    def test_a_refused_upload_is_a_warning_with_the_reason(self):
        notes = io.BytesIO()
        with zipfile.ZipFile(notes, "w") as z:
            z.writestr("notes.txt", "")
        linked = zipped(link("data/0/0-img.json", str(self.secret)))
        for content, reason in (
            (b"not a zip", "BadZipFile"), (notes.getvalue(), "not event data"), (linked, "holds links"),
        ):
            (line,) = self.log_of(lambda: self.upload(content))
            self.assertTrue(line.startswith("WARNING:bee.uploads:upload rejected id="), line)
            self.assertIn("from='127.0.0.1' size=%d reason=%s" % (len(content), reason), line)

    def test_a_wire_geometry_upload_is_recorded(self):
        (self.root / "WireGeometry/archive").mkdir(parents=True)
        for content, result in ((b'{"Store": {"anodes": []}}', "INFO:bee.uploads:upload accepted"), (b"{}", "WARNING:bee.uploads:upload rejected")):
            packed = bz2.compress(content)
            (line,) = self.log_of(lambda: self.client.post("/upload/", {"file": SimpleUploadedFile("w.json.bz2", packed)}))
            self.assertEqual(line, "%s wires='w.json.bz2' from='127.0.0.1' size=%d" % (result, len(packed)))

    def wires(self, name, content):
        return self.client.post("/upload/", {"file": SimpleUploadedFile(name, bz2.compress(content))}).content.decode()

    def test_a_wire_geometry_file_over_the_limit_is_refused(self):
        (self.root / "WireGeometry/archive").mkdir(parents=True)
        content = json.dumps({"Store": {"anodes": []}, "padding": "x" * 1000}).encode()
        with override_settings(BEE_MAX_WIRES=500):
            self.assertIn("Deleted", self.wires("a.json.bz2", content))
        self.assertEqual(self.wires("a.json.bz2", content), "a.json.bz2")
        self.assertEqual([p.name for p in (self.root / "WireGeometry/archive").iterdir()], ["a.json.bz2"])

    def test_the_wire_page_prints_text_from_the_file_where_vue_does_not_run_it(self):
        (self.root / "WireGeometry/archive").mkdir(parents=True)
        anodes = [{"Anode": {"ident": "[[ 6*7 ]]", "faces": ["[[ 1+1 ]]"]}}]
        self.wires("a.json.bz2", json.dumps({"Store": {"anodes": anodes}}).encode())
        page = self.get("/wires/uboone/a.json.bz2/")
        self.assertIn("v-pre>[[ 6*7 ]]</label>", page)
        self.assertIn("v-pre>[[ 1+1 ]]</label>", page)

    def test_a_refused_read_is_a_warning(self):
        event = self.root / "old/data/0"
        event.mkdir(parents=True)
        (event / "0-img.json").symlink_to(self.secret)
        (line,) = self.log_of(lambda: self.get("/set/old/event/0/img/"))
        self.assertEqual(line, "WARNING:bee.uploads:read refused path=%r" % str(event / "0-img.json"))

    def test_a_path_that_climbs_out_of_the_uploads_is_a_warning_even_if_nothing_is_there(self):
        self.client.raise_request_exception = False
        for path in ("/set/../../nothing/event/0/img/", "/set/../../nothing/event/list/", "/collection/../../nothing/"):
            (line,) = self.log_of(lambda: self.get(path))
            self.assertIn("WARNING:bee.uploads:read refused path=", line)
            self.assertIn("/../../nothing", line)

    def test_an_ordinary_read_is_not_recorded(self):
        set_id = self.upload(zipped(("data/0/0-img.json", EVENT)))
        with self.assertNoLogs("bee.uploads", level="INFO"):
            self.get(f"/set/{set_id}/event/0/img/")
            self.get(f"/set/{set_id}/event/0/nothing/")
            self.get("/set/no-such-set/event/list/")
