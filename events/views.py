from django.shortcuts import render, HttpResponse
from django.core import serializers

# Create your views here.
from .models import EventSet, is_inside, log
from django.conf import settings
import os, json, bz2, shutil, stat, zipfile, zlib
from pathlib import Path


def eventsets(request):
    eventset_list = EventSet.objects.all().order_by("-created_at")

    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        return HttpResponse(serializers.serialize("json", eventset_list))
    else:
        return render(
            request,
            "events/eventsets.html",
            {
                "eventset_list": eventset_list,
            },
        )


def get_eventset(set_id):
    if set_id.isdigit():
        set_id = int(set_id)
        eventset = EventSet.objects.get(pk=set_id)
    else:
        eventset = EventSet()
        eventset.alias = set_id
    return eventset


def collection(request, collection_id):
    context = {"collection_id": collection_id, "sets": []}

    try:
        collection_root = "%s/%s" % (settings.MEDIA_ROOT, collection_id)
        if not is_inside(settings.MEDIA_ROOT, collection_root):
            raise OSError
        subdirs = sorted(os.listdir(collection_root))
        for subdir in subdirs:
            sets = os.listdir(collection_root + "/" + subdir)
            nEvents = "unknown"
            if "data" in sets:
                summary_file = collection_root + "/" + subdir + "/data/summary.json"
                if os.path.exists(summary_file):
                    # print summary_file, 'found'
                    with open(summary_file) as json_file:
                        info = json.load(json_file)
                        nEvents = len(info.keys())
                context["sets"].append(
                    {
                        "name": subdir,
                        "nEvents": nEvents,
                        "url": "set/" + collection_id + "/" + subdir + "/event/list/",
                    }
                )
            else:
                context["sets"].append(
                    {
                        "name": subdir,
                        "nEvents": "[folder]",
                        "url": "collection/" + collection_id + "/" + subdir + "/",
                    }
                )
    except OSError:
        return HttpResponse("Collection " + collection_id + " does not exist.")

    # print context
    return render(request, "events/collection.html", context)


def event_list(request, set_id):
    try:
        eventset = get_eventset(set_id)
    except ObjectDoesNotExist:
        return HttpResponse("Event set for " + set_id + " does not exist.")

    context = {
        "set_id": set_id,
        "event_list": [],
    }

    summary = eventset.summary()
    if summary:
        sorted_keys = sorted(summary.keys(), key=int)
        for key in sorted_keys:
            context["event_list"].append(summary[key])
            context["event_list"][-1]["id"] = key

    # from pprint import pprint
    # pprint(context)

    return render(request, "events/event_list.html", context)


def event(request, set_id, event_id):

    try:
        eventset = get_eventset(set_id)
    except ObjectDoesNotExist:
        return HttpResponse("Event set for " + set_id + " does not exist.")

    context = {
        "eventset": eventset,
        "set_id": set_id,
        "event_id": event_id,
    }

    def queryToOptions(request):
        """only works for two nested levels"""
        options = {}
        q = request.GET
        for key, value in q.items():
            try:
                value_clean = float(value)
            except ValueError:
                value_clean = value
            if value_clean == "true":
                value_clean = True
            elif value_clean == "false":
                value_clean = False

            if key.find(".") > 0:
                key1, key2 = key.split(".")
                options.setdefault(key1, {})
                options[key1][key2] = value_clean
            else:
                options[key] = value_clean
        return options

    def update(d, u):
        for k, v in u.iteritems():
            if isinstance(v, collections.Mapping):
                d[k] = update(d.get(k, {}), v)
            else:
                d[k] = v
        return d

    sst_list = eventset.recon_list(int(event_id))
    if len(sst_list) == 0:
        return HttpResponse("Sorry, no data found.")

    options = {
        "nEvents": eventset.event_count(),
        "id": int(event_id),
        "experiment": eventset.geom(event_id),
        "hasMC": eventset.has_MC(int(event_id)),
        "hasOP": eventset.has_OP(int(event_id)),
        "hasDeadArea": eventset.has_DeadArea(int(event_id)),
        "sst": sst_list,
        "config": {},
    }
    # elif (eventset.geom(event_id) == 'dl'):
    #     options['camera'] = {
    #         'depth': 200,
    #     }
    #     options['geom']['name'] = 'dl'
    #     options['geom']['angleU'] = 60
    #     options['geom']['angleV'] = 60
    #     options['geom']['bounding_box'] = eventset.bounding_box(event_id)

    options["config"] = queryToOptions(request)

    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        return HttpResponse(json.dumps(options))
    else:
        return render(request, "events/event.html", context)


def data(request, set_id, event_id, name):
    """only for ajax"""
    eventset = get_eventset(set_id)
    filename = os.path.join(eventset.data_dir(), event_id, event_id)
    if name == "mc":
        filename += "-mc.json"
    elif name == "op":
        filename += "-op.json"
    elif name == "WireCell-charge":
        filename += "-rec_charge_blob.json"
    elif name == "WireCell-simple":
        filename += "-rec_simple.json"
    elif name == "WireCell-deblob":
        filename += "-rec_charge_cell.json"
    elif name == "truth":
        filename += "-truth.json"
    else:
        filename += "-" + name + ".json"

    try:
        if not is_inside(eventset.root_dir(), filename):
            raise IOError
        data = open(filename).read()
        # Event data is JSON. Whatever else is found under such a name is not sent.
        start = data[:100].lstrip()
        if start and start[0] not in "{[":
            log.warning("read refused path=%r: not JSON", filename)
            raise IOError
        return HttpResponse(data)
    except IOError:
        return HttpResponse(os.path.basename(filename) + " does not exist")

def deadarea_info(request, set_id, event_id):
    """only for ajax"""
    eventset = get_eventset(set_id)
    event_id = int(event_id)
    data = {
        "deadarea_list": eventset.deadarea_list(event_id),
    }
    return HttpResponse(json.dumps(data))


def evd_2D(request, set_id, event_id):
    # print
    d = "%smedia/%s/plots/%s/" % (settings.STATIC_URL, set_id, event_id)

    context = {
        "base_plots_url": d,
    }
    return render(request, "events/evd_2D.html", context)


def why_not(entries):
    """The reason not to unpack a zip that has these entries, or None"""
    if not entries or not entries[0].filename.startswith("data/"):
        return "not event data"
    # No honest upload has ever held a link. The attack of November 2026 was made of them.
    if any(stat.S_ISLNK(entry.external_attr >> 16) for entry in entries):
        return "holds links"
    if len(entries) > settings.BEE_MAX_ENTRIES:
        return "too many entries"
    if sum(entry.file_size for entry in entries) > settings.BEE_MAX_UNPACKED:
        return "too large when unpacked"


def upload(request):
    """file upload"""
    import uuid, subprocess

    if request.method == "POST":
        new_file = request.FILES["file"]
        # Behind the main web server, REMOTE_ADDR is only that server: the visitor is in the header it adds.
        sender = "from=%r size=%d" % (
            request.META.get("HTTP_X_FORWARDED_FOR") or request.META.get("REMOTE_ADDR"),
            new_file.size,
        )
        # print (new_file.name, new_file.size, new_file.content_type)
        if new_file.name.endswith(".zip"):
            # Bee 3d imaging file
            unique_name = str(uuid.uuid4())
            new_filename = os.path.join(settings.MEDIA_ROOT, unique_name + ".zip")
            # print new_filename
            with open(new_filename, "wb+") as destination:
                for chunk in new_file.chunks():
                    destination.write(chunk)

            extract_dir = os.path.join(settings.MEDIA_ROOT, unique_name)
            # Not the unzip command: it makes the symbolic links that a zip can contain, and those can point to any
            # file on the server. Python's zipfile writes a link as an ordinary file.
            try:
                with zipfile.ZipFile(new_filename) as z:
                    entries = z.infolist()
                    reason = why_not(entries)
                    if reason:
                        log.warning("upload rejected id=%s %s reason=%s", unique_name, sender, reason)
                        return HttpResponse("DataNotValid")
                    z.extractall(extract_dir)
            except (zipfile.BadZipFile, zlib.error, EOFError, OSError, RuntimeError) as e:
                # damaged, encrypted, or packed in a way that Python cannot read
                shutil.rmtree(extract_dir, ignore_errors=True)
                log.warning("upload rejected id=%s %s reason=%s", unique_name, sender, type(e).__name__)
                return HttpResponse("DataNotValid")
            subprocess.call(["chmod", "-R", "g+w", extract_dir])
            log.info("upload accepted id=%s %s entries=%d", unique_name, sender, len(entries))
            return HttpResponse(unique_name)
        elif new_file.name.endswith(".bz2"):
            # wire geometry file
            new_filename = (
                Path(settings.MEDIA_ROOT) / "WireGeometry/archive" / new_file.name
            )
            # print(new_filename)
            if new_filename.exists():
                old_suffix = "".join(new_filename.suffixes)
                new_suffix = "__" + uuid.uuid4().hex[:4] + old_suffix
                new_filename = Path(str(new_filename).replace(old_suffix, new_suffix))
            with open(new_filename, "wb+") as destination:
                for chunk in new_file.chunks():
                    destination.write(chunk)
            # validating wire file content
            # data = bz2.open(new_filename, 'r').read()
            # data = json.loads(data)
            # store = data['Store']['anodes']
            # print(store)
            try:
                # cut off at the limit, so that a file made to unpack to far more is not valid JSON
                data = bz2.open(new_filename, "r").read(settings.BEE_MAX_WIRES)
                data = json.loads(data)
                store = data["Store"]["anodes"]
                print(store)
            except:
                new_filename.unlink()
                log.warning("upload rejected wires=%r %s", new_file.name, sender)
                return HttpResponse(
                    "File content is not wire-cell wire geometry. Deleted File."
                )
            log.info("upload accepted wires=%r %s", new_file.name, sender)
            return HttpResponse(new_file.name)
    else:
        return HttpResponse("No Get, Please POST")


def wires(request, exp="uboone", file=None):
    detMap = {
        "protodune": "protodune",
        "protodunehd": "protodunehd",
        "protodunevd": "protodunevd",
        "uboone": "uboone",
        "microboone": "uboone",
        "icarus": "icarus",
        "sbnd": "sbnd",
    }
    if exp == "archive" and file == None:
        files = []
        import datetime

        for p in (settings.MEDIA_ROOT / "WireGeometry/archive").iterdir():
            if p.is_file():
                # print(p.name)
                filename = p.name
                if not filename.endswith(".json.bz2"):
                    continue
                try:
                    detector = filename.split("-")[0]
                    detector = detMap.get(detector, "unknown")
                except:
                    detector = "unknown"
                mtime = p.stat().st_mtime
                files.append(
                    {
                        "name": p.name,
                        "detector": detector,
                        "mtime": datetime.datetime.fromtimestamp(mtime).strftime(
                            "%Y-%m-%d"
                        ),
                        "size": round(p.stat().st_size / 1024),
                    }
                )
        return render(
            request,
            "events/wires_archive.html",
            {
                "files": sorted(files, key=lambda f: f["name"]),
            },
        )
    else:
        exp = detMap.get(exp, "uboone")
        # if (exp == 'unknown'):
        #     return HttpResponse('Unknown detector.')
        if file != None:
            filename = settings.MEDIA_ROOT / "WireGeometry/archive" / file
            data = bz2.open(filename, "r").read()
        else:
            filename = settings.MEDIA_ROOT / "WireGeometry" / f"{exp}.json"
            data = open(filename).read()

    # print(request.headers)
    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        return HttpResponse(data)
    else:
        data = json.loads(data)
        return render(
            request,
            "events/wires.html",
            {
                "exp": exp,
                "anodes": data["Store"]["anodes"],
                "faces": data["Store"]["anodes"][0]["Anode"]["faces"],
                "planes": [0, 1, 2],
            },
        )
