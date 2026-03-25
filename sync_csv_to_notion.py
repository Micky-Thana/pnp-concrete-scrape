import os
import pandas as pd
from dotenv import load_dotenv
import requests
import logging

# Setup logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
load_dotenv()

NOTION_API_KEY = os.getenv("NOTION_API_KEY")
NOTION_DATABASE_ID = os.getenv("NOTION_DATABASE_ID")

def push_to_notion(row):
    url = "https://api.notion.com/v1/pages"
    headers = {
        "Authorization": f"Bearer {NOTION_API_KEY}",
        "Content-Type": "application/json",
        "Notion-Version": "2022-06-28"
    }
    
    c_name = str(row["contractor_name"]) if pd.notna(row["contractor_name"]) else "Unknown"
    c_loc = str(row["business_location"]) if pd.notna(row["business_location"]) else ""
    c_num = str(row["contact_number"]) if pd.notna(row["contact_number"]) else ""
    s_source = str(row["source"]) if pd.notna(row["source"]) else ""
    c_notes = str(row["notes"]) if pd.notna(row["notes"]) else ""
    
    data = {
        "parent": {"database_id": NOTION_DATABASE_ID},
        "properties": {
            "Contractor Name": {"title": [{"text": {"content": c_name[:2000]}}]},
            "Business Location": {"rich_text": [{"text": {"content": c_loc[:2000]}}] if c_loc else []},
            "Contact Number": {"phone_number": c_num[:100] if c_num else None},
            "Source": {"select": {"name": s_source} if s_source else None},
            "Date Scraped": {"date": {"start": str(row["date_scraped"])}},
            "Notes": {"rich_text": [{"text": {"content": c_notes[:2000]}}] if c_notes else []}
        }
    }
    
    if pd.notna(row["email_address"]) and str(row["email_address"]).strip() != "":
        data["properties"]["Email Address"] = {"email": str(row["email_address"]).strip()[:100]}

    r = requests.post(url, headers=headers, json=data, timeout=10)
    return r.status_code == 200

def main():
    filename = "leads_20260323.csv"
    if not os.path.exists(filename):
        print(f"File {filename} not found!")
        return

    df = pd.read_csv(filename)
    print(f"Found {len(df)} leads in CSV. Starting sync to Notion...")
    
    pushed = 0
    failed = 0
    for idx, row in df.iterrows():
        if push_to_notion(row):
            pushed += 1
            if pushed % 10 == 0:
                print(f"Pushed {pushed}/{len(df)}...")
        else:
            failed += 1
            
    print(f"\n=== SYNC COMPLETE ===")
    print(f"Pushed: {pushed}")
    print(f"Failed: {failed}")

if __name__ == "__main__":
    main()
