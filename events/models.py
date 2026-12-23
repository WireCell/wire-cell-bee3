from django.db import models
from django.conf import settings
import convention
import os, json, logging
from glob import glob

# The record of uploads and of refused reads. bee.conf names the file: see LOGGING in the settings.
log = logging.getLogger("bee.uploads")

# Create your models here.


def is_inside(root, path):
    """Whether a path, with any links followed, stays inside a folder. One that does not is recorded."""
    root = os.path.realpath(root)
    inside = os.path.commonpath([root, os.path.realpath(path)]) == root
    if not inside:
        log.warning("read refused path=%r", path)
    return inside


class EventSet(models.Model):
    event_type = models.CharField(max_length=50)
    num_events = models.IntegerField()
    energy = models.CharField(max_length=50)
    geometry = models.CharField(max_length=50)
    desc = models.CharField(max_length=200, blank=True)
    alias = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField("date created")

    def __unicode__(self):
        return "%i: %s @ %s" % (self.pk, self.event_type, self.alias)

    def geom(self, eventNo=0):
        if self.pk == None:  # temporay, not saved to database
            return self.summary()[eventNo]["geom"]
        else:
            return self.geometry

    def bounding_box(self, eventNo=0):
        if self.pk == None:  # temporay, not saved to database
            return self.summary()[eventNo]["bounding_box"]
        else:
            return []

    def root_dir(self):
        """The folder that this set's files must be in"""
        if self.pk == None:  # temporay, not saved to database
            return str(settings.MEDIA_ROOT)
        return "%s/%s" % (settings.BASE_DIR, settings.DATA_DIR)

    def data_dir(self):
        d = "%s/%s/data" % (self.root_dir(), self.alias)

        if is_inside(self.root_dir(), d) and os.path.exists(d):
            return d
        else:
            return None

    def event_list(self):
        results = []
        d = self.data_dir()
        if d:
            results = [int(x) for x in os.listdir(self.data_dir()) if x.isdigit()]
        return results

    def event_count(self):
        if self.num_events != None:
            return self.num_events
        else:
            return len(self.event_list())

    def data_info(self, eventNo=0):
        results = {}
        for x in glob("%s/%i/*.json" % (self.data_dir(), eventNo)):
            # f = os.path.basename(x).rstrip('.json')  // rstrip is a set!
            f = os.path.basename(x)[:-5]
            results[f[f.find("-") + 1 :]] = x
        return results

    def recon_list(self, eventNo=0):
        results = []
        info = self.data_info(eventNo)
        info.pop("mc", None)
        info.pop("op", None)
        for name in convention.SORTED_RECON_FILES:
            if name in info:
                results.append(convention.FILENAME_ALIAS.get(name, name))
                info.pop(name, None)
        keys = sorted(list(info.keys()))
        for name in keys:
            if (
                name.find("-track") > 0
                or name.startswith("channel")
                or name.find("auto-sel") >= 0
            ):
                info.pop(name)
            else:
                results.append(name)
        return results

    def has_MC(self, eventNo=0):
        return "mc" in self.data_info(eventNo)

    def has_OP(self, eventNo=0):
        return "op" in self.data_info(eventNo)

    def has_DeadArea(self, eventNo=0):
        return len(self.deadarea_list(eventNo)) > 0
        # return "channel-deadarea" in self.data_info(eventNo)
    
    def deadarea_list(self, eventNo=0):
        results = []
        info = self.data_info(eventNo)
        for name in sorted(info.keys()):
            if name.startswith("channel-deadarea"):
                results.append(name)
        return results

    def content_list(self, eventNo=0):
        results = []
        if self.has_MC():
            results.append("mc")
        results.extend(self.recon_list(eventNo))
        return results

    def summary(self):
        info = {}
        d = self.data_dir()
        if not d:
            return info
        summary_file = self.data_dir() + "/summary.json"
        if os.path.exists(summary_file):
            # print(summary_file, 'found')
            # print self.event_list()
            with open(summary_file) as json_file:
                info = json.load(json_file)
        else:
            if not self.pk:  # only for tmp dirs
                print("creating summary: ", summary_file)
                # print self.event_list()
                for event_id in self.event_list():
                    runNo = 0
                    subRunNo = 0
                    eventNo = 0
                    trigger = 0
                    geom = "uboone"
                    bounding_box = []
                    data_info = self.data_info(event_id)
                    recon_list = self.recon_list(event_id)
                    if data_info:
                        for name, filename in data_info.items():
                            if name == "mc" or name.startswith("channel"):
                                continue
                            with open(filename) as f:
                                try:
                                    content = json.load(f)
                                    runNo = content.get("runNo", 0)
                                    subRunNo = content.get("subRunNo", 0)
                                    eventNo = content.get("eventNo", 0)
                                    geom = content.get("geom", "uboone")
                                    trigger = content.get("trigger", 0)
                                    bounding_box = content.get("bounding_box", [])
                                except ValueError:
                                    pass
                            break
                    info[event_id] = {
                        "runNo": runNo,
                        "subRunNo": subRunNo,
                        "eventNo": eventNo,
                        "geom": geom,
                        "trigger": trigger,
                        "bounding_box": bounding_box,
                        "content_list": self.content_list(event_id),
                        "data": data_info,
                    }
                # Bee may not write in the folder of an upload that another user unpacked: then the summary
                # is not kept, and is worked out again at each visit.
                try:
                    with open(summary_file, "w") as of:
                        json.dump(info, of)
                except OSError:
                    pass
        return info


# class UploadFile(models.Model):
#     file = models.FileField(upload_to='raw/%Y/%m/%d')
