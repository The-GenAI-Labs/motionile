from urllib.parse import urlsplit

from motionile.modules.publishing.providers.errors import ProviderRejectedError
from motionile.modules.publishing.providers.sites import InvalidSiteUrlError, normalize_site_url

SITE_URL_MESSAGES = {
    "site_url_length": "Enter the site address, for example https://example.com.",
    "site_url_malformed": "The site address is not a valid URL.",
    "site_url_not_https": "The site address must start with https://.",
    "site_url_credentials": "Remove the username and password from the site address.",
    "site_url_query": "Remove the query string and the fragment from the site address.",
    "site_url_port": "Only the standard https port is supported.",
    "site_url_ip_literal": "Use the domain name of the site, not an IP address.",
    "site_url_internal_host": "The site address must be a public domain name.",
    "site_url_path": "The site address contains an invalid path.",
    "site_url_host": "The site address has an invalid domain name.",
}
HTTPS_PORT = 443
REDIRECTED_CODE = "site_url_redirected"


def checked_site_url(value: str) -> str:
    try:
        return normalize_site_url(value)
    except InvalidSiteUrlError as error:
        message = SITE_URL_MESSAGES.get(error.reason, "The site address is not acceptable.")
        raise ProviderRejectedError(error.reason, message) from None


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def stays_on_site(url: str, site: str) -> bool:
    return host_of(url) == host_of(site)


def redirected_elsewhere(final_url: str) -> ProviderRejectedError:
    try:
        suggestion = normalize_site_url(f"https://{host_of(final_url)}")
    except InvalidSiteUrlError:
        return ProviderRejectedError(REDIRECTED_CODE, "The site redirects to a different address; enter that address.")
    return ProviderRejectedError(
        REDIRECTED_CODE, f"The site redirects to {suggestion}. Enter that address as the site address."
    )


def same_origin_endpoint(candidate: str, site: str) -> bool:
    parts = urlsplit(candidate)
    site_parts = urlsplit(site)
    try:
        port = parts.port
    except ValueError:
        return False
    site_path = site_parts.path.rstrip("/")
    path = parts.path or "/"
    inside_site = not site_path or path == site_path or path.startswith(f"{site_path}/")
    return (
        parts.scheme == "https"
        and bool(parts.hostname)
        and parts.hostname.lower() == (site_parts.hostname or "")
        and port in (None, HTTPS_PORT)
        and not parts.username
        and not parts.password
        and not parts.fragment
        and inside_site
    )
