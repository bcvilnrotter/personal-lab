import argparse
from utils.daily_media_consumption import push_daily_media_consumption_to_notion

parser = argparse.ArgumentParser(add_help=False)
parser.add_argument(
    '--dry_run',action='store_true',default=False)
parser.add_argument(
    '--notion_mal_records_dbid',default='NOTION_MAL_RECORDS_DBID')
parser.add_argument(
    '--notion_raw_playtime_dbid',default='NOTION_RAW_PLAYTIME_DBID')
parser.add_argument(
    '--notion_daily_media_consumption_db_uri',
    default='DAILY_MEDIA_CONSUMPTION_DB_URI')
args = parser.parse_args()

if __name__ == "__main__":
    push_daily_media_consumption_to_notion(**vars(args))