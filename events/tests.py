import io
import json
import os
import shutil
import stat
import tempfile
import zipfile
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings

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
        settings = override_settings(MEDIA_ROOT=self.root)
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

    def test_a_link_in_a_zip_does_not_read_the_file_it_points_to(self):
        for entry, path in (
            (link("data/0/0-img.json", str(self.secret)), "event/0/img/"),
            (link("data/0/0-img.json", "../../../../secret"), "event/0/img/"),
        ):
            set_id = self.upload(zipped(entry))
            self.assertNotIn("the secret key", self.get(f"/set/{set_id}/{path}"))
        self.assertEqual([p for p in self.root.rglob("*") if p.is_symlink()], [])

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
