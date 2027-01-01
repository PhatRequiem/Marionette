"""HTTP clients for the local model. Neither client inherits proxy settings."""
import json
import urllib.error
import urllib.request

import httpx

REQUEST_TIMEOUT = 120


def local_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def http_client() -> httpx.Client:
    return httpx.Client(trust_env=False, timeout=REQUEST_TIMEOUT)


def open_request(opener: urllib.request.OpenerDirector, url: str, body: dict | None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'})
    try:
        return opener.open(request, timeout=REQUEST_TIMEOUT)
    except urllib.error.HTTPError as error:
        with error:
            detail = error.read().decode(errors='replace')
        raise RuntimeError(f'HTTP {error.code}: {detail}') from error


def read_json(response) -> dict:
    result = json.load(response)
    if 'error' in result:
        raise RuntimeError(str(result['error']))
    return result
