import ipaddress

from django.conf import settings
from django.http import HttpResponse

from . import views
from .models import log


def listed(address):
    try:
        address = ipaddress.ip_address(address.strip())
    except ValueError:
        return False
    return any(address in network for network in settings.BEE_UPLOAD_FROM)


class UploadsFromListedNetworks:
    """Refuses an upload from outside the networks of settings.BEE_UPLOAD_FROM, before its body is read.

    It must come before CsrfViewMiddleware, which reads the whole body and writes a large one to /tmp.
    The pages leave the upload box out when request.may_upload is false.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # Behind the main web server the visitor's address is in the header that it adds to. A visitor can put
        # more addresses in that header but cannot take one out, so every address has to be a listed one.
        addresses = request.META["REMOTE_ADDR"]
        if request.META.get("HTTP_X_FORWARDED_FOR"):
            addresses += ", " + request.META["HTTP_X_FORWARDED_FOR"]
        request.sender = addresses
        request.may_upload = settings.BEE_UPLOAD_FROM is None or all(listed(a) for a in addresses.split(","))
        return self.get_response(request)

    def process_view(self, request, view, args, kwargs):
        if view is views.upload and not request.may_upload:
            log.warning("upload rejected from=%r reason=not a listed network", request.sender)
            return HttpResponse(
                "Uploads are open only from listed networks, and yours is not one of them.",
                status=403,
                content_type="text/plain",
            )
