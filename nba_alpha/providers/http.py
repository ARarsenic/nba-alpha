def get_json(http, url, **params):
    response = http.get(url, params=params, timeout=12)
    response.raise_for_status()
    return response.json()
