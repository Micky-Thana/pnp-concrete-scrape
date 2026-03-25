import os
import pandas as pd
from datetime import datetime
import re
from pathlib import Path

TODAY_STR = datetime.now().strftime("%Y%m%d")

# Keywords for rejection - business types not relevant to concrete suppliers
REJECT_KEYWORDS_THAI = [
    "ให้เช่า", "ขายบ้าน", "ขายคอนโด", "โกดังให้เช่า", "โรงงานให้เช่า",
    "ร้านอาหาร", "ธนาคาร", "โรงพยาบาล", "มหาวิทยาลัย", "วิทยาลัย",
    "ห้างสรรพสินค้า", "ศูนย์การค้า", "เฟอร์นิเจอร์", "ร้านค้า",
    "ขนส่ง", "โลจิสติกส์", "คลังสินค้า", "ประกันภัย"
]

REJECT_KEYWORDS_ENG = [
    "for rent", "for lease", "for sale", "hotel", "hospital", "university",
    "college", "shopping mall", "restaurant", "furniture", "logistics",
    "warehouse management", "insurance", "bank", "school"
]

# Delivery radius locations
DELIVERY_RADIUS_THAI = [
    "ปทุมธานี", "นนทบุรี", "กรุงเทพ", "สมุทรปราการ", "นครปฐม",
    "อยุธยา", "พระนครศรีอยุธยา", "มีนบุรี", "ลาดกระบัง", "รังสิต",
    "ลำลูกกา", "คลองหลวง", "ธัญบุรี", "สายไหม", "บางเขน",
    "ดอนเมือง", "หลักสี่", "บางพลี", "บางนา", "พระประแดง"
]

DELIVERY_RADIUS_ENG = [
    "pathum thani", "nonthaburi", "bangkok", "samut prakan", "nakhon pathom",
    "ayutthaya", "minburi", "lad krabang", "rangsit", "lam luang",
    "khlong luang", "thanyaburi", "saiyai", "bang khen", "don muang",
    "khlong sam", "bang pli", "bang na", "phra pradaeng"
]

# Contractor keywords
CONTRACTOR_KEYWORDS_THAI = [
    "รับเหมา", "ก่อสร้าง", "วิศวกร", "โยธา", "สร้างบ้าน", "ต่อเติม",
    "ฐานราก", "เข็มเจาะ", "ผู้รับเหมา", "รับสร้าง", "งานโยธา",
    "อสังหาริมทรัพย์", "พัฒนาที่ดิน", "ดีเวลลอปเม้นต์"
]

CONTRACTOR_KEYWORDS_ENG = [
    "construction", "contractor", "engineering", "civil", "builder",
    "developer", "infrastructure", "foundation", "pile", "structural"
]

# Active project keywords
PROJECT_KEYWORDS_THAI = [
    "โครงการ", "กำลังก่อสร้าง", "เฟส", "แบ่งเฟส", "ก่อสร้างโรงงาน",
    "ก่อสร้างอาคาร", "นิคมอุตสาหกรรม", "สร้างใหม่"
]

PROJECT_KEYWORDS_ENG = [
    "project", "under construction", "phase", "new development", "estate",
    "pre-sale", "presale"
]

# Pre-verified sources (auto-pass Step 4)
PRE_VERIFIED_SOURCES = [
    "e-GP Government", "EIA Database", "BMA Permit", "Drive-by", "Developer Project Page"
]


def find_latest_leads_file():
    """Find the most recent leads_*.csv file."""
    current_dir = Path(".")
    leads_files = sorted(current_dir.glob("leads_*.csv"), reverse=True)
    if not leads_files:
        raise FileNotFoundError("No leads_*.csv file found in current directory")
    return leads_files[0]


def contains_any_keyword(text, keywords):
    """Check if text contains any keyword (case-insensitive)."""
    if not isinstance(text, str) or not text:
        return False
    text_lower = text.lower()
    return any(keyword.lower() in text_lower for keyword in keywords)


def step1_reject_irrelevant(df):
    """Reject businesses that are not construction-related."""
    rejected = []
    keep_indices = []

    for idx, row in df.iterrows():
        name = str(row.get("contractor_name", ""))
        location = str(row.get("business_location", ""))
        combined = f"{name} {location}".lower()

        # Check if combined text has ก่อสร้าง (construction keyword)
        # If it does, allow even if has reject keywords
        if "ก่อสร้าง" in combined or "construction" in combined:
            keep_indices.append(idx)
            continue

        # Check for reject keywords
        if contains_any_keyword(name, REJECT_KEYWORDS_THAI + REJECT_KEYWORDS_ENG) or \
           contains_any_keyword(location, REJECT_KEYWORDS_THAI + REJECT_KEYWORDS_ENG):
            rejected.append({**row.to_dict(), "reject_reason": "Irrelevant business type"})
        else:
            keep_indices.append(idx)

    return df.iloc[keep_indices].reset_index(drop=True), rejected


def step2_require_phone(df):
    """Reject entries without contact number."""
    rejected = []
    keep_indices = []

    for idx, row in df.iterrows():
        phone = str(row.get("contact_number", "")).strip()
        if not phone or phone == "nan":
            rejected.append({**row.to_dict(), "reject_reason": "No phone number"})
        else:
            keep_indices.append(idx)

    return df.iloc[keep_indices].reset_index(drop=True), rejected


def step3_check_radius(df):
    """Reject locations outside delivery radius."""
    rejected = []
    keep_indices = []

    for idx, row in df.iterrows():
        location = str(row.get("business_location", "")).lower()

        # Check if location contains any target province
        if contains_any_keyword(location, DELIVERY_RADIUS_THAI + DELIVERY_RADIUS_ENG):
            keep_indices.append(idx)
        else:
            rejected.append({**row.to_dict(), "reject_reason": "Outside delivery radius"})

    return df.iloc[keep_indices].reset_index(drop=True), rejected


def step4_check_contractor_or_project(df):
    """Reject entries that are not contractors or active projects."""
    rejected = []
    keep_indices = []

    for idx, row in df.iterrows():
        source = str(row.get("source", ""))

        # Auto-pass if from pre-verified source
        if source in PRE_VERIFIED_SOURCES:
            keep_indices.append(idx)
            continue

        # Otherwise check for contractor or project keywords
        name = str(row.get("contractor_name", ""))
        notes = str(row.get("notes", ""))
        combined = f"{name} {notes}".lower()

        # Check for contractor or project keywords
        has_contractor = contains_any_keyword(combined, CONTRACTOR_KEYWORDS_THAI + CONTRACTOR_KEYWORDS_ENG)
        has_project = contains_any_keyword(combined, PROJECT_KEYWORDS_THAI + PROJECT_KEYWORDS_ENG)

        if has_contractor or has_project:
            keep_indices.append(idx)
        else:
            rejected.append({**row.to_dict(), "reject_reason": "Not a contractor or active project"})

    return df.iloc[keep_indices].reset_index(drop=True), rejected


def calculate_priority_score(row):
    """Calculate priority score for a qualified lead."""
    score = 0

    # +3 if verified active
    if row.get("verified_active") == True or str(row.get("verified_active")).lower() == "true":
        score += 3
    elif row.get("source") in PRE_VERIFIED_SOURCES:
        score += 3

    # +2 if commercial/industrial/infrastructure project
    ptype = str(row.get("project_type_guess", "")).lower()
    if any(t in ptype for t in ["commercial", "industrial", "infrastructure"]):
        score += 2

    # +2 if has contact number
    phone = str(row.get("contact_number", "")).strip()
    if phone and phone != "nan":
        score += 2

    # +1 if Developer Project
    if "Developer" in str(row.get("source", "")):
        score += 1

    # +1 if has email
    email = str(row.get("email_address", "")).strip()
    if email and email != "nan" and "@" in email:
        score += 1

    # +1 if notes mention budget or size
    notes = str(row.get("notes", "")).lower()
    if any(word in notes for word in ["budget", "งบประมาณ", "million", "large", "scale"]):
        score += 1

    return min(score, 10)  # Cap at 10


def filter_leads():
    """Main filter logic."""
    print("Loading leads file...")

    # Find and load latest leads file
    leads_file = find_latest_leads_file()
    df = pd.read_csv(leads_file)

    print(f"Loaded {len(df)} leads from {leads_file.name}")

    initial_count = len(df)
    all_rejected = []

    # Step 1: Reject irrelevant businesses
    print("Step 1: Filtering irrelevant business types...")
    df, rejected1 = step1_reject_irrelevant(df)
    all_rejected.extend(rejected1)
    print(f"  → Removed {len(rejected1)}, {len(df)} remaining")

    # Step 2: Require phone
    print("Step 2: Checking for contact numbers...")
    df, rejected2 = step2_require_phone(df)
    all_rejected.extend(rejected2)
    print(f"  → Removed {len(rejected2)}, {len(df)} remaining")

    # Step 3: Check delivery radius
    print("Step 3: Checking delivery radius...")
    df, rejected3 = step3_check_radius(df)
    all_rejected.extend(rejected3)
    print(f"  → Removed {len(rejected3)}, {len(df)} remaining")

    # Step 4: Check contractor or project
    print("Step 4: Checking for contractor/project...")
    df, rejected4 = step4_check_contractor_or_project(df)
    all_rejected.extend(rejected4)
    print(f"  → Removed {len(rejected4)}, {len(df)} remaining")

    # Calculate priority scores
    print("Calculating priority scores...")
    df["priority_score"] = df.apply(calculate_priority_score, axis=1)
    df = df.sort_values("priority_score", ascending=False).reset_index(drop=True)
    df["call_priority_rank"] = range(1, len(df) + 1)

    # Reorder columns to put priority columns first
    cols = df.columns.tolist()
    priority_cols = ["call_priority_rank", "priority_score"]
    other_cols = [c for c in cols if c not in priority_cols]
    df = df[priority_cols + other_cols]

    # Save qualified leads
    qualified_file = f"qualified_leads_{TODAY_STR}.csv"
    df.to_csv(qualified_file, index=False, encoding="utf-8-sig")
    print(f"✓ Saved {len(df)} qualified leads to {qualified_file}")

    # Save rejected leads
    if all_rejected:
        df_rejected = pd.DataFrame(all_rejected)
        rejected_file = f"rejected_leads_{TODAY_STR}.csv"
        df_rejected.to_csv(rejected_file, index=False, encoding="utf-8-sig")
        print(f"✓ Saved {len(all_rejected)} rejected leads to {rejected_file}")

    # Print summary
    print("\n" + "=" * 60)
    print("FILTER RESULTS")
    print("=" * 60)
    print(f"Total input: {initial_count} rows")
    print(f"Step 1 - Irrelevant businesses removed: {len(rejected1)}")
    print(f"Step 2 - No phone number removed: {len(rejected2)}")
    print(f"Step 3 - Outside radius removed: {len(rejected3)}")
    print(f"Step 4 - Not contractor or project removed: {len(rejected4)}")
    print("-" * 60)
    qualified_pct = (len(df) / initial_count * 100) if initial_count > 0 else 0
    print(f"QUALIFIED: {len(df)} leads ready to call ({qualified_pct:.1f}% of total)")
    print("=" * 60)

    # Print top 15
    if len(df) > 0:
        print("\nTOP 15 TO CALL FIRST:")
        print("-" * 100)
        for idx, row in df.head(15).iterrows():
            rank = row["call_priority_rank"]
            name = str(row.get("contractor_name", ""))[:30].ljust(30)
            location = str(row.get("business_location", ""))[:20].ljust(20)
            phone = str(row.get("contact_number", ""))[:15].ljust(15)
            score = row["priority_score"]
            source = str(row.get("source", ""))[:20].ljust(20)
            print(f"#{rank:2d} | {name} | {location} | {phone} | Score:{score:2d} | {source}")
        print("-" * 100)

    print(f"\n✓ Filter complete. See {qualified_file} for full list.")


if __name__ == "__main__":
    filter_leads()
