import http.client
import json
import logging
from urllib.parse import urlencode
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

SITEVERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
TIMEOUT_SECONDS = 5


def verify_turnstile(secret: str, token: str, remote_ip: str | None) -> bool:
    """True only when Cloudflare confirms the challenge. Fails closed on any error."""
    fields = {"secret": secret, "response": token}
    if remote_ip:
        fields["remoteip"] = remote_ip
    request = Request(SITEVERIFY_URL, data=urlencode(fields).encode(), method="POST")
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            answer = json.loads(response.read())
    except (OSError, ValueError, http.client.HTTPException):
        # Network errors and timeouts are OSError, bad JSON is ValueError, and a broken HTTP
        # answer (IncompleteRead, BadStatusLine) is HTTPException. Never log the secret.
        logger.warning("Turnstile verification could not be completed")
        return False
    return isinstance(answer, dict) and answer.get("success") is True
