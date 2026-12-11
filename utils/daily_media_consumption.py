import json
from utils.basic_functions import *
from utils.notion.basic_functions import *
from utils.notion.database_functions import *
from utils.notion.property_formatting import *
import pandas as pd

def build_notion_relation_page(
        keychain,
        relation_name,
        other_records=None,
        mal_records=None,
        steam_records=None,
    ):
    """
    Builds a Notion page with relations to the MyAnimeList and raw playtime 
    databases.

    Returns:
        dict: A dictionary representing the Notion page with relations.
    """
    timestamp = pd.Timestamp.now().strftime('%Y-%m-%d')
    update_data = {
        "parent": {
            "database_id": keychain['DAILY_MEDIA_CONSUMPTION_DBID'],
        },
        "properties": {
            'Name': {
                'title': [{
                        'text': {
                            'content': f"{timestamp} {relation_name}"
                        }
                }]
            }
        }
    }
    
    if (mal_records) and len(mal_records) > 0:
        update_data[
            'properties'][
                'MyAnimeList Records'] = format_notion_multi_relation(
                    mal_records)
    
    if (steam_records) and len(steam_records) > 0:
        update_data[
            'properties'][
                'Raw Playtime'] = format_notion_multi_relation(
                    steam_records)
    
    if (other_records) and len(other_records) > 0:
        update_data[
            'properties'][
                'Non-Primary Relations'] = format_notion_multi_relation(
                    other_records)

    if len(relation_name) > 0:
        update_data[
            'properties'][
                'Relation Name'] = format_notion_select(relation_name)
    
    return update_data

def push_daily_media_consumption_to_notion(**kwargs):  
    """
    Pushes daily media consumption data to Notion databases.

    Args:
        dry_run (bool):                 If True, the function will simulate the 
                                        operation without making any changes.
        notion_mal_records_dbid (str):  The database ID for the MyAnimeList 
                                        records in Notion.
        notion_raw_playtime_dbid (str): The database ID for the raw playtime 
                                        records in Notion.
        
        notion_daily_media_consumption_db_uri (str): 
            The URI for the daily media consumption database in Notion.
    """
    
    dry_run = kwargs.get('dry_run')
    key_list = [v for k, v in kwargs.items() if k != 'dry_run']
    keychain = get_keychain(['NOTION_TOKEN',*key_list])
    
    dmc_dbid, dmc_viewid = pull_dbid_viewid_from_notion_uri(
        notion_uri=keychain['DAILY_MEDIA_CONSUMPTION_DB_URI'])
    
    keychain.update({
        'DAILY_MEDIA_CONSUMPTION_DBID': dmc_dbid,
        'DAILY_MEDIA_CONSUMPTION_VIEWID': dmc_viewid,
    })
    
    headers = get_notion_header_scalable(
        notion_token=keychain['NOTION_TOKEN'])
    
    daily_records = {
        "MyAnimeList Records":get_recent_pages(
            headers=headers,
            dbid=keychain['NOTION_MAL_RECORDS_DBID'],
            extra_filters=[
                {
                    "property": "Daily Media Consumption",
                    "relation": {"is_empty": True},
                }
            ],
        ),
        "Raw Playtime":get_recent_pages(
            headers=headers,
            dbid=keychain['NOTION_RAW_PLAYTIME_DBID'],
            extra_filters=[
                {
                    "property": "Daily Media Consumption",
                    "relation": {"is_empty": True},
                }
            ],
        )
    }
    
    other_records = []
    if dry_run:
        print(f"Dry Run:\n{json.dumps(daily_records, indent=4)}")
    else:
        for record_type, records in daily_records.items():
            other_records.append(
                new_entry_to_notion_database(
                    headers=headers,
                    data=build_notion_relation_page(
                        keychain=keychain,
                        relation_name=record_type,
                        other_records=other_records,
                        mal_records=[
                            p.get('id') 
                            for p in records
                            if record_type == "MyAnimeList Records"
                        ] if record_type == "MyAnimeList Records" else None,
                        steam_records=[
                            p.get('id') 
                            for p in records
                            if record_type == "Raw Playtime"
                        ] if record_type == "Raw Playtime" else None,
                    )
                )
            )