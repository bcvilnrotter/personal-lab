import requests, json, ssl, threading, httpx, time
import pandas as pd
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

TIMEOUT = httpx.Timeout(connect=10.0, read=60.0, write=60.0, pool=10.0)
RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_RETRIES = 5
BACKOFF_FACTOR = 1.5

_thread_local = threading.local()

def get_client() -> httpx.Client:
    if not hasattr(_thread_local, "client") or _thread_local.client.is_closed:
        _thread_local.client = httpx.Client(
            http2=True,
            timeout=TIMEOUT,
            limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
        )
    return _thread_local.client

class NotionLookupError(Exception):
    """Raised when a Notion lookup fails for a reason other than 'no match'.

    Callers use these lookups to decide between creating and updating a page.
    A failed query must never be reported as 'no match', or the caller will
    happily create a duplicate.
    """

def query_notion_database(
        headers, dbid, payload=None, context="",
        *, full_response=False, query_url=None):
    """POST a database query and return its results list.

    Raises NotionLookupError on any non-200 response so that transport or
    rate-limit failures are never mistaken for an empty result set.
    """
    query_url = query_url or f"https://api.notion.com/v1/databases/{dbid}/query"
    client = get_client()
    last_exc = None

    for attempt in range(MAX_RETRIES):
        try:
            response = client.post(
                query_url,
                headers=headers,
                json=payload or {},
            )

            if response.status_code == 200:
                data = response.json()
                return data if full_response else data.get("results", [])

            if response.status_code in RETRY_STATUSES and attempt < MAX_RETRIES - 1:
                retry_after = response.headers.get("Retry-After")
                sleep_time = (
                    float(retry_after)
                    if retry_after and retry_after.isdigit()
                    else BACKOFF_FACTOR * (2 ** attempt)
                )
                time.sleep(sleep_time)
                continue

            raise NotionLookupError(
                f"Notion query failed for database {dbid}"
                f"{f' ({context})' if context else ''}: "
                f"{response.status_code} {response.text[:200]}"
            )

        except httpx.RequestError as exc:
            last_exc = exc
            if attempt < MAX_RETRIES - 1:
                time.sleep(BACKOFF_FACTOR * (2 ** attempt))
                continue
            raise NotionLookupError(
                f"Notion transport error for database {dbid}"
                f"{f' ({context})' if context else ''}: {exc}"
            ) from last_exc

def _first_match(results,context=''):
    """Return the first matching page id, or False when there is no match."""
    if not results:
        return False
    if len(results) > 1:
        print(
            f"[!]: {len(results)} pages matched {context or 'lookup'}; "
            f"using {results[0]['id']}. Possible duplicate."
        )
    return results[0]['id']

def get_notion_database_info(headers,database_id,
                             url='https://api.notion.com/v1/databases/'):
    return requests.get(url+database_id,headers=headers)

def get_notion_page_data(headers,pageid):
    response = requests.get(
        f'https://api.notion.com/v1/pages/{pageid}',headers=headers)
    response.raise_for_status()
    return response.json()

def get_notion_page_name(headers,pageid):
    response = requests.get(
        f'https://api.notion.com/v1/pages/{pageid}',headers=headers)
    response.raise_for_status()
    return response.json().get(
        'properties').get(
            'Name').get('title')[0].get('text').get('content')

def get_notion_page_id(page_data):
    return page_data.get('id') if page_data else "empty"
    
def get_recent_pages(headers,dbid,extra_filters=None):
    today = pd.Timestamp.now().normalize()
    yesterday = today - pd.Timedelta(days=1)
    tomorrow = today + pd.Timedelta(days=1)
    
    payload = {
        "filter": {
            "and": [
                {
                    "timestamp": "created_time",
                    "created_time": {
                        "on_or_after": yesterday.isoformat()
                    }
                },
                {
                    "timestamp": "created_time",
                    "created_time": {
                        "before": tomorrow.isoformat()
                    }
                },
                *(extra_filters if extra_filters else []),
            ]
        }
    }
    
    return query_notion_database(
        headers,dbid,payload,f"recent pages for {dbid}")

def search_for_notion_page_by_title(
        headers,dbid,title,
        prop_name="Name",
        lower_case=False):
    title_formatted = title.lower() if lower_case else title
    
    payload = {
        "filter": {
            "property": prop_name,
            "title": {
                "equals": title_formatted
            }
        }
    }

    context = f"{prop_name}=={title_formatted}"
    return _first_match(
        query_notion_database(headers,dbid,payload,context),context)

def search_for_notion_page_by_property(
    headers, dbid, value,
    prop_name,prop_type
):
    payload = {
        "filter": {
            "property": prop_name,
            prop_type: { "equals": value}
        }
    }

    context = f"{prop_name}=={value}"
    return _first_match(
        query_notion_database(headers,dbid,payload,context),context)

def search_for_notion_page_by_datetime(headers,dbid,datetime,firstmatch=True):
    payload = {
        "filter": {
            "property": "datetime",
            "date": {
                "equals": datetime
            }
        }
    }

    context = f"datetime=={datetime}"
    if firstmatch:
        return _first_match(
            query_notion_database(headers,dbid,payload,context),context)    
    return query_notion_database(headers,dbid,payload,context)

def search_for_last_created_notion_page(
        headers,
        dbid,
        title,
        prop_name="Name",
        extra_filters=None):
    """Return the id of the newest page whose `prop_name` equals `title`.

    `extra_filters` is an optional list of Notion filter objects that are
    AND-ed with the title match (e.g. to scope a lookup to one media type).
    """
    title_filter = {
        "property": prop_name,
        "title": {
            "equals": title
        }
    }
    payload = {
        "filter": (
            {"and": [title_filter, *extra_filters]}
            if extra_filters else title_filter
        ),
        "sorts": [
            {
                "timestamp": "created_time", 
                "direction": "descending"
            }
        ]
    }

    results = query_notion_database(
        headers,dbid,payload,f"{prop_name}=={title}")
    return results[0]['id'] if results else False

def get_last_created_notion_page_date(headers,dbid,firstmatch=True):
    payload = {
        "sorts": [
            {
                "timestamp": "created_time", 
                "direction": "descending"
            }
        ]
    }

    results = query_notion_database(headers,dbid,payload,'last created page')
    if firstmatch:
        return results[0]['created_time'] if results else False    
    return results

def archive_page_from_database(headers,page_id):
    response = requests.patch(
        f'https://api.notion.com/v1/pages/{page_id}',
        headers=headers,data={'archived':True})
    
    response.raise_for_status()
    return response

def update_entry_to_notion_database(headers,data,page_id):
    
    try:
        response = requests.patch(
            f'https://api.notion.com/v1/pages/{page_id}',
            headers=headers, json=data)

        response.raise_for_status()
        return response
    except Exception as e:
        print(json.dumps(data,indent=2))
        print(response.status_code)
        print(response.headers)
        print(response.json())

def get_new_empty_notion_page(dbid,title):
    return {
        'parent': {'database_id': dbid},
        'properties': {
            "Name": {
                "title":[{
                    "text":{
                        "content":title
                    }
            }]
        }
    }
}

def new_entry_to_notion_database(headers, data):
    try:
        response = get_client().post(
            "https://api.notion.com/v1/pages",
            headers=headers,
            json=data,
        )
        response.raise_for_status()

        print("... Created new page in Notion.")
        return response.json()["id"]

    except httpx.HTTPStatusError as exc:
        print(
            f"[!]: Notion returned {exc.response.status_code}: "
            f"{exc.response.text[:200]}"
        )
    except httpx.RequestError as exc:
        print(f"[!]: Notion connection error: {exc}")

    return None

def get_records_from_notion_database(header,database_id,paginated=False):
    url = f'https://api.notion.com/v1/databases/{database_id}/query'
    response = requests.post(url, headers=header, json={}, timeout=(10, 60))
    #response = get_session().post(url,headers=header,json={},timeout=TIMEOUT)
    response.raise_for_status()
    if paginated:
        return request_paginated_data(url,header)
    return response

def iter_paginated_data(url, header, page_size=100, payload=None):
    base_payload = dict(payload or {})
    base_payload["page_size"] = min(page_size, 100)
    next_cursor = None

    while True:
        current_payload = dict(base_payload)
        if next_cursor:
            current_payload["start_cursor"] = next_cursor
        else:
            current_payload.pop("start_cursor", None)

        data = query_notion_database(
            header,
            dbid=None,
            payload=current_payload,
            context="paginated query",
            full_response=True,
            query_url=url,
        )

        if not isinstance(data, dict):
            raise NotionLookupError("Expected a full response dictionary")

        if (data.get("request_status") or {}).get("type") == "incomplete":
            raise NotionLookupError("Notion returned incomplete results")

        yield from data["results"]

        if not data["has_more"]:
            return

        next_cursor = data.get("next_cursor")
        if not next_cursor:
            raise NotionLookupError("Notion returned no next cursor")

def request_paginated_data(url, header, page_size=100, payload=None):
    return list(iter_paginated_data(url, header, page_size, payload))

def get_page_name(header,page_id):
    url = f'https://api.notion.com/v1/pages/{page_id}'
    response = requests.get(url,headers=header).json()
    return response.get(
        'properties').get('Name').get('title')[0].get('text').get('content')

def get_page_update_data(dbid,name,properties_dict,cover_image_url=None):
    data = {'parent':{'database_id':dbid}}
    if cover_image_url:
        data['cover']= {
            "type":"external",
            "external":{
                "url":cover_image_url
            }
        }
    data['properties'] = {
        "Name": {
            "title": [{"text": {"content": name}}]},**properties_dict}
    return data
