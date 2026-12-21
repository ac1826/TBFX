from __future__ import annotations

import argparse
import gzip
import json
import math
import re
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import openpyxl
import pandas as pd

try:
    from tools.product_classification import is_excluded_pork_pie, repair_product_rows, OVERRIDES as PRODUCT_OVERRIDES
except ModuleNotFoundError:
    from product_classification import is_excluded_pork_pie, repair_product_rows, OVERRIDES as PRODUCT_OVERRIDES


REPO_ROOT = Path(__file__).resolve().parents[1]
STATIC_DIR = REPO_ROOT / "streamlit_html_portal" / "static"
SALES_STATIC = STATIC_DIR / "2026-sales-dashboard.html.gz"
YOY_STATIC = STATIC_DIR / "2026-vs-2025-yoy-dashboard.html.gz"

F_DIR = Path("F:/llqdocument/大成文件/客户贡献分析")
SOURCE_2026_NAME = "PFS 26年毛利表1-11月含电商 TOP20新版.xlsx"
SOURCE_2025_NAME = "PFS 25年毛利表1-11月 含电商 TOP20 -品项实际 新版.xlsx"
# Compare only periods supported by both annual workbooks.
YOY_MONTH_ORDER = [f"{month}月" for month in range(1, 12)]
YOY_CHANNEL_ORDER = ["烘焙", "休闲", "团膳", "宴席", "零售", "KA", "鲜食工厂", "其他"]
CUSTOMER_MASTER_NAME = "10月客户明细及合并.xlsx"
CHANNEL_CLASSIFICATION_NAME = "渠道分类.xlsx"
ORG_MASTER_NAME = "销售办事处组织架构及渠道.xlsx"
CUSTOMER_LIST_NAME = "客户清单_11.xlsx"
CUSTOMER_MAPPING_SUPPLEMENT_NAME = "清单1.xlsx"
KA_CUSTOMER_MERGE_SUPPLEMENT = REPO_ROOT / "streamlit_html_portal/static/ka-customer-merge.json"
SEPTEMBER_CUSTOMER_MASTER = REPO_ROOT / "streamlit_html_portal/static/customer-master-september.json"
REFERENCE_HTML_NAME = "2026年1-6月主次渠道分析仪表盘.html"
SALES_SOURCE_HTML = F_DIR / "2026年1-10月数据分析仪表盘.html"
YOY_SOURCE_HTML = F_DIR / "26年与25年_1-10月数据对比分析.html"

BAD_CODES = {"CA2428001", "CC1131011"}
DELETE_MARKER = "删"
UNMAPPED = "未映射"
UNMAPPED_OUTPUT = F_DIR / "未映射明细.xlsx"
# November 9 workbook revision: 19 August rows and 7 September rows.
OFFICE_ADJUSTMENT_EXPECTED_ROWS = 26
OFFICE_ADJUSTMENT_EXPECTED_NET_MARGIN_K = -123.55915


def read_dashboard_html(path: Path) -> str:
    return gzip.decompress(path.read_bytes()).decode("utf-8", errors="replace")

# Explicit location supplements confirmed from public records or by the user.
# These are keyed by customer ID; office names are never used to infer geography.
RESEARCHED_GEO: dict[str, dict[str, str]] = {
    "274843": {"p": "上海市", "ct": "上海", "source": "用户确认：上海市静安区"},
    "274844": {"p": "上海市", "ct": "上海", "source": "用户确认：上海市黄浦区"},
    "274845": {"p": "江苏省", "ct": "苏州", "source": "用户确认：江苏省苏州市苏州工业园区"},
    "274861": {"p": "山东省", "ct": "烟台", "source": "企查查：烟台市绿博园食品有限公司，https://top.qcc.com/tc/40cbe09d9691.html"},
    "274865": {"p": "陕西省", "ct": "西安", "source": "企查查：西安沃购贸易有限公司，https://top.qcc.com/tc/305c098b18ee.html"},
    "299156": {"p": "台湾省", "source": "用户确认：中国台湾地区，2026-11-06"},
    "261172": {"p": "广东省", "ct": "广州", "source": "用户确认：广州经济技术开发区东区联广路333号，2026-11-06"},
    "274829": {"p": "陕西省", "ct": "安康", "source": "用户确认：陕西省安康市高新技术产业开发区安康智慧物流园，2026-11-06"},
    "274723": {"p": "上海市", "ct": "上海", "source": "用户确认：上海，2026-09-08"},
    "274745": {"p": "辽宁省", "ct": "沈阳", "source": "用户确认：辽宁沈阳，2026-09-08"},
    "274747": {"p": "江苏省", "ct": "常州", "source": "用户确认：江苏省常州市，2026-09-08"},
    "274751": {"p": "江苏省", "ct": "无锡", "source": "用户确认：江苏宜兴；地级市汇总为无锡，2026-09-08"},
    "274772": {"p": "江苏省", "ct": "苏州", "source": "用户确认：苏州市高新区，2026-09-08"},
    "274773": {"p": "江苏省", "ct": "苏州", "source": "用户确认：苏州市，2026-09-08"},
    "274774": {"p": "江苏省", "ct": "苏州", "source": "用户确认：苏州市，2026-09-08"},
    "274776": {"p": "江苏省", "ct": "苏州", "source": "用户确认：苏州市，2026-09-08"},
    "274777": {"p": "江苏省", "ct": "苏州", "source": "用户确认：苏州市，2026-09-08"},
    "274779": {"p": "江苏省", "ct": "苏州", "source": "用户确认：苏州市，2026-09-08"},
    "274780": {"p": "江苏省", "ct": "苏州", "source": "用户确认：苏州市，2026-09-08"},
    "274786": {"p": "江苏省", "ct": "苏州", "source": "用户确认：苏州市，2026-09-08"},
    "274787": {"p": "江苏省", "ct": "苏州", "source": "用户确认：苏州市，2026-09-08"},
    "274788": {"p": "浙江省", "ct": "宁波", "source": "用户确认：浙江宁波，2026-09-08"},
    "274790": {"p": "江苏省", "ct": "南京", "source": "用户确认：江苏南京，2026-09-08"},
    "274748": {"p": "江苏省", "ct": "无锡", "source": "https://file.smejs.cn/file/group1/M00/00/35/rBIAAWbxGKCAcAueAI0Jwal2TMk471.pdf"},
    "274750": {"p": "上海市", "ct": "上海", "source": "https://www.shuididp.cn/yp-2068e4c36daaf6e5c4fe820f0fb6fd01.html"},
    "274752": {"p": "江苏省", "ct": "苏州", "source": "https://www.shuididp.cn/yp-917cf92f0f96b521aa652bf1b01d9701.html"},
    "274778": {"p": "江苏省", "ct": "苏州", "source": "https://www.shuididp.cn/yp-110359d6d2eae4334795d2e43503d801.html"},
    "274784": {"p": "江苏省", "ct": "苏州", "source": "https://www.shuididp.cn/yp-830c0e3f7a927560ec4571b5b6df2b01.html"},
    "GBR0000": {"p": "香港特别行政区", "ct": "中国香港", "source": "用户明确规则"},
    "274055": {"p": "广东省", "ct": "东莞", "source": "https://www.evirthfood.com/news.html"},
    "GW15": {"p": "辽宁省", "ct": "大连", "source": "https://www.dfa3999.com/sc/responsibility_news_details.php?id=36"},
    "299149": {"p": "广东省", "ct": "广州", "source": "https://www.gz.gov.cn/attachment/7/7972/7972121/10684809.pdf"},
    "262906": {"p": "河南省", "ct": "南阳", "source": "客户完整工商名称（南阳市天禄商贸有限公司）"},
    "262907": {"p": "江西省", "source": "客户完整工商名称（江西特源贸易有限公司）"},
    "262908": {"p": "河南省", "ct": "漯河", "source": "客户完整工商名称（漯河元粒食品有限公司）"},
    "274620": {"p": "江苏省", "ct": "昆山", "source": "https://m.zhipin.com/companys/061ebf4222b1ee0f03x73tW-GVI~.html"},
    "274732": {"p": "甘肃省", "ct": "庆阳", "source": "https://www.shuididp.cn/yp-21fa6738f82d709caa3d2daf0fb5a001.html"},
    "274740": {"p": "云南省", "source": "客户完整工商名称（云南吉满福供应链管理有限公司）"},
    "275929": {"p": "广东省", "source": "客户完整工商名称（广东唐馆食品有限公司）"},
    "275930": {"p": "海南省", "source": "客户完整工商名称（海南蓝天浩瀚食品有限公司）"},
    "275932": {"p": "广东省", "ct": "汕尾", "source": "客户完整工商名称（陆丰市甲子镇炜灿食品）"},
    "275933": {"p": "广东省", "ct": "佛山", "source": "https://www.qiyeku.cn/b2b/4705594.html"},
    "285002": {"p": "山东省", "ct": "德州", "source": "https://static1.tianyancha.com/companyHonorLabel/gov-notice/file/edaeb37bc25ae80fccf6b6bbdad0ea87.pdf"},
}


def find_source_file(name: str) -> Path:
    for root in (F_DIR, Path("E:/")):
        if not root.exists():
            continue
        for path in root.rglob(name):
            if path.is_file():
                return path
    raise FileNotFoundError(f"Cannot find source workbook: {name}")


def copy_sources_to_f_dir() -> tuple[Path, Path]:
    F_DIR.mkdir(parents=True, exist_ok=True)
    src_2026 = find_source_file(SOURCE_2026_NAME)
    src_2025 = find_source_file(SOURCE_2025_NAME)
    dst_2026 = F_DIR / SOURCE_2026_NAME
    dst_2025 = F_DIR / SOURCE_2025_NAME
    if src_2026.resolve() != dst_2026.resolve():
        shutil.copy2(src_2026, dst_2026)
    if src_2025.resolve() != dst_2025.resolve():
        shutil.copy2(src_2025, dst_2025)
    return dst_2026, dst_2025


def extract_app_data(text: str) -> tuple[int, int, dict[str, Any]]:
    match = re.search(r"(?:const|let|var)\s+APP_DATA\s*=\s*", text)
    if not match:
        raise ValueError("APP_DATA assignment not found")

    start = match.end()
    while start < len(text) and text[start].isspace():
        start += 1
    if start >= len(text) or text[start] not in "{[":
        raise ValueError("APP_DATA does not start with an object or array")

    stack: list[str] = []
    in_string = False
    quote = ""
    escaped = False
    for pos in range(start, len(text)):
        char = text[pos]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                in_string = False
            continue
        if char in ('"', "'"):
            in_string = True
            quote = char
        elif char in "[{":
            stack.append("}" if char == "{" else "]")
        elif char in "]}":
            if not stack or char != stack[-1]:
                raise ValueError("Unbalanced APP_DATA JSON")
            stack.pop()
            if not stack:
                raw = text[start : pos + 1]
                return start, pos + 1, json.loads(raw)
    raise ValueError("APP_DATA JSON end not found")


def sync_available_periods(data: dict[str, Any]) -> None:
    """Keep sales period options tied to the shipped detail, never a fixed cutoff."""
    periods = {str(row.get("mo", "")) for row in data["records"]}
    if any(re.fullmatch(r"\d{4}\.\d{2}", period) for period in periods):
        data["monthOrder"] = sorted(
            period for period in periods if re.fullmatch(r"\d{4}\.\d{2}", period)
        )


def replace_app_data(path: Path, data: dict[str, Any]) -> None:
    if any(is_excluded_pork_pie(row.get("pc"), row.get("pn"), row.get("cat"), row.get("item"))
           for row in data["records"]):
        raise ValueError("Excluded mushroom pork pie found in dashboard records")
    repaired = repair_product_rows(data["records"])
    unresolved = {row.get("pc", "") for row in data["records"] if row["cat"] == "未映射"}
    if unresolved:
        raise ValueError(f"Missing product classifications: {sorted(unresolved)}")
    data.setdefault("quality", {})["product_classification_overrides"] = PRODUCT_OVERRIDES
    # Keep source filenames without exposing workstation directories.
    for key, value in data["quality"].items():
        if isinstance(value, str) and re.match(r"^[A-Za-z]:[/\\]", value):
            data["quality"][key] = re.split(r"[/\\]", value)[-1]
    if repaired:
        data["quality"]["product_classification_repairs"] = repaired
    if path == SALES_STATIC:
        latest_year = max(str(row["mo"])[:4] for row in data["records"])
        current = [row for row in data["records"] if str(row["mo"]).startswith(latest_year + ".")]
        data["quality"]["category_cnt"] = len({row["cat"] for row in current})
        data["quality"]["item_cnt"] = len({row["item"] for row in current})
    sync_available_periods(data)
    text = gzip.decompress(path.read_bytes()).decode("utf-8", errors="replace")
    # The browser also derives sales options from detail to tolerate stale metadata.
    if path == SALES_STATIC:
        text = text.replace(
            "const MONTH_ORDER = APP_DATA.monthOrder;",
            "const MONTH_ORDER = [...new Set(RAW.map(row => String(row.mo || '')))"
            ".values()].filter(period => /^\\d{4}\\.\\d{2}$/.test(period)).sort();",
        )
    if path == YOY_STATIC:
        text = text.replace(
            "。2025年明细截至8月，同比仅比较双方都有数据的1—8月。", "",
        )
        text = re.sub(r"2026年1-\d{1,2}月累计同比2025年分析",
                      f"2026年1-{len(YOY_MONTH_ORDER)}月累计同比2025年分析", text)
    start, end, _ = extract_app_data(text)
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    path.write_bytes(gzip.compress((text[:start] + payload + text[end:]).encode("utf-8"), mtime=0))


def sales_rows_from_yoy(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for row in records:
        if row.get("y") != "2025":
            continue
        month_no = int(str(row.get("mo", "")).removesuffix("月"))
        rows.append({
            "mo": f"2025.{month_no:02d}",
            "mr": f"250{month_no}" if month_no < 10 else f"25{month_no}",
            "o": row.get("o", ""), "nr": row.get("nr", ""), "ch": row.get("ch", ""),
            "cid": row.get("mcid", ""), "cn": row.get("mcn", ""),
            "mcid": row.get("mcid", ""), "mcn": row.get("mcn", ""),
            "p": row.get("p", ""), "ct": row.get("ct", ""),
            "pc": row.get("pc", ""), "pn": row.get("pn", ""),
            "cat": row.get("cat", ""), "item": row.get("item", ""),
            "v": row.get("v", 0), "inc": row.get("inc", 0), "dt": row.get("dt", 0),
            "am": row.get("am", 0), "fr": row.get("fr", 0),
            "ad": row.get("ad", 0), "nm": row.get("nm", 0), "ni": row.get("ni", 0),
        })
    return rows


def inject_standalone_customer_yoy(html: str) -> str:
    # This tool is also run directly from tools/, where the repo root is not on sys.path.
    sys.path.insert(0, str(REPO_ROOT))
    try:
        from streamlit_html_portal.customer_yoy import inject_customer_yoy

        return inject_customer_yoy(html)
    finally:
        sys.path.pop(0)


def load_app_data(path: Path) -> dict[str, Any]:
    text = gzip.decompress(path.read_bytes()).decode("utf-8", errors="replace")
    _, _, data = extract_app_data(text)
    return data


def clean_str(value: Any) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)) or pd.isna(value):
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def clean_code(value: Any) -> str:
    text = clean_str(value)
    if text.endswith(".0"):
        return text[:-2]
    return text


def supplement_customer_merges(
    existing: dict[str, str], customer_master: dict[str, dict[str, Any]]
) -> dict[str, str]:
    merged = dict(existing)
    for customer, details in customer_master.items():
        customer = clean_code(customer)
        merge_id = clean_code(details.get("mcid"))
        if customer and merge_id:
            merged.setdefault(customer, merge_id)
    return merged


def promotion_customer_merges(records: list[dict[str, Any]]) -> dict[str, str]:
    """Accept explicit promotion mappings, including intentional self mappings."""
    merged: dict[str, str] = {}
    for row in records:
        customer = clean_code(row.get("客户编码"))
        target = clean_code(row.get("合并-促销"))
        if not customer or not target:
            continue
        if customer in merged and merged[customer] != target:
            raise ValueError(f"Conflicting promotion merges for customer {customer}")
        merged[customer] = target
    return merged


def num(value: Any) -> float:
    if value is None or pd.isna(value):
        return 0.0
    parsed = pd.to_numeric(value, errors="coerce")
    if pd.isna(parsed):
        return 0.0
    return float(parsed)


def first_present(row: dict[str, Any], *names: str) -> Any:
    """Return the value from the first source column that exists."""
    for name in names:
        if name in row:
            return row.get(name)
    return None


def k(value: float, digits: int = 6) -> float:
    result = value / 1000.0
    if abs(result) < 0.0000005:
        return 0.0
    return round(result, digits)


def month_2026(value: Any) -> tuple[str, str]:
    raw = clean_code(value)
    if not raw:
        return "", ""
    if raw.startswith("26") and len(raw) >= 4:
        month = int(raw[-2:])
        return f"2026.{month:02d}", f"26{month:02d}"
    month = int(float(raw))
    return f"2026.{month:02d}", f"26{month:02d}"


def month_cn(value: Any, year: str) -> str:
    raw = clean_str(value).removesuffix("月").strip()
    if not raw:
        return ""
    code = clean_code(raw)
    if code.startswith(year) and len(code) >= 6:
        month = int(code[-2:])
    elif code.startswith(year[-2:]) and len(code) >= 4:
        month = int(code[-2:])
    else:
        month = int(float(code))
    if not 1 <= month <= 12:
        raise ValueError(f"Invalid month value for {year}: {value}")
    return f"{month}月"


def most_common_lookup(records: list[dict[str, Any]], key: str, fields: tuple[str, ...]) -> dict[str, dict[str, str]]:
    buckets: dict[str, Counter[tuple[str, ...]]] = defaultdict(Counter)
    for record in records:
        key_value = clean_code(record.get(key))
        if not key_value:
            continue
        values = tuple(clean_str(record.get(field)) for field in fields)
        if any(values):
            buckets[key_value][values] += 1
    return {item_key: dict(zip(fields, counter.most_common(1)[0][0])) for item_key, counter in buckets.items()}


PROVINCE_NAMES = (
    "内蒙古", "黑龙江", "北京", "天津", "上海", "重庆", "河北", "山西", "辽宁", "吉林",
    "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南", "湖北", "湖南", "广东",
    "广西", "海南", "四川", "贵州", "云南", "西藏", "陕西", "甘肃", "青海", "宁夏", "新疆",
    "台湾", "香港", "澳门",
)
MUNICIPALITIES = {"北京", "天津", "上海", "重庆"}
AUTONOMOUS_REGIONS = {"内蒙古": "内蒙古自治区", "广西": "广西壮族自治区", "西藏": "西藏自治区", "宁夏": "宁夏回族自治区", "新疆": "新疆维吾尔自治区"}


def province_from_sales_region(value: Any) -> str:
    """Read a province only when it is explicitly named in the sales-region field."""
    text = clean_str(value).replace(" ", "")
    for name in PROVINCE_NAMES:
        if text.startswith(name):
            if name in MUNICIPALITIES:
                return f"{name}市"
            return AUTONOMOUS_REGIONS.get(name, f"{name}省")
    return ""


def city_aliases(value: Any) -> set[str]:
    """Build conservative aliases for an explicitly supplied city/district name."""
    text = clean_str(value).replace(" ", "")
    if not text:
        return set()
    aliases = {text}
    for province in PROVINCE_NAMES:
        if text.startswith(province) and len(text) > len(province):
            aliases.add(text[len(province):])
    for suffix in ("市区", "地区", "自治州", "盟", "市", "县", "区"):
        for alias in list(aliases):
            if alias.endswith(suffix) and len(alias) > len(suffix):
                aliases.add(alias[:-len(suffix)])
    return {alias for alias in aliases if len(alias) >= 2}


def normalise_sdst(value: Any) -> str:
    code = clean_code(value)
    return code.zfill(6) if code.isdigit() and len(code) <= 6 else code


def _city_name_from_area(value: Any, province: str) -> str:
    text = clean_str(value).replace(" ", "").replace("（省级）", "").replace("(省级)", "")
    if not text or "省级" in text:
        return ""
    province_stems = [province]
    for suffix in ("壮族自治区", "回族自治区", "维吾尔自治区", "自治区", "特别行政区", "省", "市"):
        if province.endswith(suffix):
            province_stems.append(province.removesuffix(suffix))
    for stem in sorted(set(province_stems), key=len, reverse=True):
        if stem and text.startswith(stem):
            text = text[len(stem):]
            break
    text = text.lstrip("省市")
    if not text:
        return province.removesuffix("市") if province.removesuffix("市") in MUNICIPALITIES else ""
    match = re.match(r"^(.+?)(?:市|地区|自治州|盟)(?:.*)?$", text)
    if match:
        return match.group(1)
    if not re.search(r"县|区|旗", text):
        return text
    return ""


def city_from_sales_region(value: Any, sales_region_to_city: dict[str, str] | None = None) -> str:
    """Read the explicitly encoded city from a sales-region label without office-name inference."""
    aliases = city_aliases(value)
    if sales_region_to_city:
        cities = {sales_region_to_city[alias] for alias in aliases if alias in sales_region_to_city}
        if len(cities) == 1:
            return next(iter(cities))
    province = province_from_sales_region(value)
    if not province:
        return ""
    if province.removesuffix("市") in MUNICIPALITIES:
        return province.removesuffix("市")
    return _city_name_from_area(value, province)


def load_org_customer_supplements(
    path: Path,
) -> tuple[dict[str, dict[str, str]], dict[str, str], dict[str, str]]:
    relationships = pd.read_excel(path, sheet_name="客户对应关系", header=1, engine="openpyxl")
    customers: dict[str, dict[str, str]] = {}
    for row in relationships.to_dict("records"):
        customer = clean_code(row.get("售达方"))
        if not customer:
            continue
        customers[customer] = {
            "channel": clean_str(row.get("渠道")),
            "region": clean_str(row.get("大区")),
            "city": clean_str(row.get("城市")),
        }

    cities = pd.read_excel(path, sheet_name="城市", engine="openpyxl")
    city_rows = cities.to_dict("records")
    names_by_code = {
        normalise_sdst(row.get("SDst")): clean_str(row.get("地区名字"))
        for row in city_rows
        if normalise_sdst(row.get("SDst")) and clean_str(row.get("地区名字"))
    }
    code_to_province: dict[str, str] = {}
    current_province = ""
    for row in city_rows:
        code = normalise_sdst(row.get("SDst"))
        name = clean_str(row.get("地区名字"))
        if not code or not name:
            continue
        if code.endswith("0000") and "省级" in name:
            current_province = province_from_sales_region(name.replace("(省级)", ""))
        if current_province:
            code_to_province[code] = current_province
    alias_votes: dict[str, set[str]] = {}
    city_votes: dict[str, set[str]] = {}
    for row in city_rows:
        code = normalise_sdst(row.get("SDst"))
        province = code_to_province.get(code, "")
        if not province:
            continue
        area_name = clean_str(row.get("地区名字"))
        for alias in city_aliases(area_name):
            alias_votes.setdefault(alias, set()).add(province)
        if province.removesuffix("市") in MUNICIPALITIES:
            city = province.removesuffix("市")
        else:
            parent_name = names_by_code.get(f"{code[:4]}00", "") if len(code) == 6 else ""
            city = _city_name_from_area(parent_name, province) if parent_name and "省级" not in parent_name else ""
            if not city and code.endswith("00") and "省级" not in area_name:
                city = _city_name_from_area(area_name, province)
        if city:
            for alias in city_aliases(area_name):
                city_votes.setdefault(alias, set()).add(city)
    # Only retain aliases that identify exactly one province; ambiguous names are not guessed.
    sales_region_to_province = {
        alias: next(iter(provinces))
        for alias, provinces in alias_votes.items()
        if len(provinces) == 1
    }
    sales_region_to_city = {
        alias: next(iter(city_names))
        for alias, city_names in city_votes.items()
        if len(city_names) == 1
    }
    return customers, sales_region_to_province, sales_region_to_city


def province_from_city(value: Any, city_to_province: dict[str, str]) -> str:
    provinces = {
        city_to_province[alias]
        for alias in city_aliases(value)
        if alias in city_to_province
    }
    return next(iter(provinces)) if len(provinces) == 1 else ""


# Exact values in the November master for previously unresolved customer IDs.
# These are geography aliases, not guesses from customer or office names.
NOVEMBER_CITY_ALIASES = {
    "昆山": ("江苏省", "苏州"), "杭州": ("浙江省", "杭州"),
    "武汉": ("湖北省", "武汉"), "九江": ("江西省", "九江"),
    "廊坊": ("河北省", "廊坊"), "太原": ("山西省", "太原"),
    "西安": ("陕西省", "西安"), "滨州": ("山东省", "滨州"),
    "菏泽": ("山东省", "菏泽"), "玉溪": ("云南省", "玉溪"),
    "北京朝阳": ("北京市", "北京"), "运城": ("山西省", "运城"),
    "广州": ("广东省", "广州"), "深圳": ("广东省", "深圳"),
    "重庆大渡口": ("重庆市", "重庆"), "上海松江": ("上海市", "上海"),
    "苏州": ("江苏省", "苏州"), "徐州": ("江苏省", "徐州"),
}
NOVEMBER_CUSTOMERS = frozenset({
    "249275", "262924", "262935", "274520", "274827", "274843", "274844",
    "274845", "274861", "274864", "274865", "274866", "274869", "274870",
    "274871", "274873", "274874", "274876", "274877", "275944", "275945",
    "275946", "279896", "279897", "279898",
})


def load_reference_html_maps(path: Path) -> dict[str, dict[str, str]]:
    """Read only unambiguous customer-ID mappings explicitly embedded in the reference dashboard."""
    if not path.exists():
        return {}
    _, _, data = extract_app_data(path.read_text(encoding="utf-8"))
    votes: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for row in data.get("records", []):
        customer = clean_code(row.get("cid"))
        if not customer:
            continue
        for field in ("mcid", "mcn", "ch", "p", "ct", "nr"):
            value = clean_str(row.get(field))
            if value and value not in {UNMAPPED, "未识别省份"}:
                votes[customer][field].add(value)
    return {
        customer: {
            field: next(iter(values))
            for field, values in fields.items()
            if len(values) == 1
        }
        for customer, fields in votes.items()
    }


REGION_LABELS = {
    "东北区", "华北区", "西北区", "西南区", "华中区", "华东区", "华南区", "烘焙南区",
    "MKA", "RKA", "出口", "电商", "GKA", "BKA",
}
EXPLICIT_REGION_OVERRIDES = {
    "7363": "华北区",
    "7556": "华东区",
}


def load_26_01_region_map(path: Path) -> dict[str, str]:
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True, keep_links=False)
    mapping: dict[str, str] = {}
    try:
        sheets = [ws for ws in workbook.worksheets if "26年1月" in ws.title]
        if not sheets:
            raise ValueError(f"{path} does not contain the 26年1月 sheet")
        for ws in sheets:
            current_region = ""
            for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 2000), values_only=True):
                raw_region = clean_str(row[1] if len(row) > 1 else None).replace("大区", "区").replace("部门", "")
                if raw_region in REGION_LABELS:
                    current_region = raw_region
                office = clean_str(row[2] if len(row) > 2 else None)
                code = office_code(office)
                if not code or not current_region:
                    continue
                previous = mapping.get(code)
                if previous and previous != current_region:
                    raise ValueError(f"Office {code} has conflicting regions: {previous} / {current_region}")
                mapping[code] = current_region
    finally:
        workbook.close()
    mapping.update(EXPLICIT_REGION_OVERRIDES)
    return mapping


def build_lookup_context(region_master: Path, customer_master: Path | None = None) -> dict[str, Any]:
    customer_master = customer_master or F_DIR / CUSTOMER_MASTER_NAME
    profitability_root = REPO_ROOT.parent / "pfs-profitability-dashboard"
    sys.path.insert(0, str(profitability_root))
    from src.pipeline import (
        build_name_consensus_dimension_index,
        build_strict_dimension_maps,
        USER_CONFIRMED_RKA_2026,
        USER_CONFIRMED_GEO_2026,
        resolve_name_consensus_dimensions,
        comparable_region_2026,
        load_tastien_brand_customers,
    )

    canonical_channel, _ = build_strict_dimension_maps(
        F_DIR / ORG_MASTER_NAME,
        customer_master,
        channel_classification_files=[
            F_DIR / CHANNEL_CLASSIFICATION_NAME,
            F_DIR / CUSTOMER_LIST_NAME,
            F_DIR / CUSTOMER_MAPPING_SUPPLEMENT_NAME,
        ],
        region_master_path=region_master,
    )
    canonical_region = load_26_01_region_map(region_master)
    name_dimension_index = build_name_consensus_dimension_index(
        [F_DIR / CUSTOMER_LIST_NAME]
    )
    org_customers, org_sales_region_provinces, org_sales_region_cities = load_org_customer_supplements(
        F_DIR / ORG_MASTER_NAME
    )
    reference_maps = load_reference_html_maps(F_DIR / REFERENCE_HTML_NAME)
    classification = pd.read_excel(F_DIR / CHANNEL_CLASSIFICATION_NAME, engine="openpyxl")
    canonical_geo: dict[str, dict[str, str]] = {}
    sales_regions: dict[str, str] = {}
    for row in classification.to_dict("records"):
        customer = clean_code(row.get("客户"))
        if not customer:
            continue
        city = (
            clean_str(row.get("Unnamed: 28"))
            or clean_str(row.get("城市"))
            or city_from_sales_region(row.get("销售地区"), org_sales_region_cities)
        )
        sales_region = clean_str(row.get("销售地区"))
        province = province_from_sales_region(sales_region) or org_sales_region_provinces.get(sales_region, "")
        geo = canonical_geo.setdefault(customer, {})
        if city and not geo.get("ct"):
            geo["ct"] = city
        if province and not geo.get("p"):
            geo["p"] = province
        if sales_region and customer not in sales_regions:
            sales_regions[customer] = sales_region

    customer_base = pd.read_excel(
        customer_master,
        sheet_name="基础2渠道类型",
        engine="openpyxl",
    )
    customer_names = {
        clean_code(row.get("客户")): clean_str(row.get("客户名称"))
        for row in customer_base.to_dict("records")
        if clean_code(row.get("客户"))
    }
    customer_cities = {
        clean_code(row.get("客户")): clean_str(row.get("城市"))
        for row in customer_base.to_dict("records")
        if clean_code(row.get("客户")) and clean_str(row.get("城市"))
    }
    master_geo = {}
    if customer_master.name == "客户渠道及合并11月.xlsx":
        for customer in NOVEMBER_CUSTOMERS:
            pair = NOVEMBER_CITY_ALIASES.get(customer_cities.get(customer, ""))
            if pair:
                master_geo[customer] = {"p": pair[0], "ct": pair[1]}
    merge_sheet = pd.read_excel(
        customer_master,
        sheet_name="基础3客户合并",
        engine="openpyxl",
    )
    merged_customers = promotion_customer_merges(merge_sheet.to_dict("records"))
    if KA_CUSTOMER_MERGE_SUPPLEMENT.exists():
        ka_merges = json.loads(KA_CUSTOMER_MERGE_SUPPLEMENT.read_text(encoding="utf-8"))
        for customer, merge in ka_merges.items():
            customer = clean_code(customer)
            merged_id = clean_code(merge.get("mcid"))
            merged_name = clean_str(merge.get("mcn"))
            if customer and merged_id and merged_name:
                merged_customers[customer] = merged_id
                customer_names.setdefault(merged_id, merged_name)
    # Search the whole customer master by exact customer ID. For customers with an
    # explicit promotion merge, the merged customer's city is an allowed fallback.
    for customer, city in customer_cities.items():
        geo = canonical_geo.setdefault(customer, {})
        if city and not geo.get("ct"):
            geo["ct"] = city
        province = province_from_city(city, org_sales_region_provinces)
        if province and not geo.get("p"):
            geo["p"] = province
    customer_list = pd.read_excel(F_DIR / CUSTOMER_LIST_NAME, engine="openpyxl")
    listed_names = {
        clean_code(row.get("客户")): clean_str(row.get("客户编号1"))
        for row in customer_list.to_dict("records")
        if clean_code(row.get("客户"))
    }
    listed_offices = {
        clean_code(row.get("客户")): clean_code(row.get("SOff."))
        for row in customer_list.to_dict("records")
        if clean_code(row.get("客户")) and clean_code(row.get("SOff."))
    }
    mapping_supplement = pd.read_excel(F_DIR / CUSTOMER_MAPPING_SUPPLEMENT_NAME, engine="openpyxl")
    for row in mapping_supplement.to_dict("records"):
        customer = clean_code(row.get("客户"))
        if not customer:
            continue
        customer_name = clean_str(row.get("客户编号1"))
        office = clean_code(row.get("SOff."))
        city = clean_str(row.get("城市")) or city_from_sales_region(
            row.get("销售地区"), org_sales_region_cities
        )
        sales_region = clean_str(row.get("销售地区"))
        province = province_from_sales_region(sales_region) or province_from_city(
            city, org_sales_region_provinces
        )
        if customer_name and customer not in listed_names:
            listed_names[customer] = customer_name
        if office and customer not in listed_offices:
            listed_offices[customer] = office
        if sales_region and customer not in sales_regions:
            sales_regions[customer] = sales_region
        geo = canonical_geo.setdefault(customer, {})
        if city and not geo.get("ct"):
            geo["ct"] = city
        if province and not geo.get("p"):
            geo["p"] = province
    # The current customer list supplies explicit geography by customer ID.
    for row in customer_list.to_dict("records"):
        customer = clean_code(row.get("客户"))
        if not customer:
            continue
        sales_region = clean_str(row.get("销售地区"))
        city = clean_str(row.get("城市")) or city_from_sales_region(sales_region, org_sales_region_cities)
        province = province_from_sales_region(sales_region) or province_from_city(city, org_sales_region_provinces)
        geo = canonical_geo.setdefault(customer, {})
        if city:
            geo["ct"] = city
        if province:
            geo["p"] = province
        if sales_region:
            sales_regions[customer] = sales_region
    if SEPTEMBER_CUSTOMER_MASTER.exists():
        september_customers = json.loads(SEPTEMBER_CUSTOMER_MASTER.read_text(encoding="utf-8"))
        merged_customers = supplement_customer_merges(merged_customers, september_customers)
        for customer, details in september_customers.items():
            customer = clean_code(customer)
            if not customer:
                continue
            name = clean_str(details.get("name"))
            city = clean_str(details.get("city"))
            channel = clean_str(details.get("channel"))
            office = clean_code(details.get("office"))
            merge_id = clean_code(details.get("mcid"))
            merge_name = clean_str(details.get("mcn"))
            if name:
                customer_names.setdefault(customer, name)
                listed_names.setdefault(customer, name)
            if city:
                customer_cities[customer] = city
                geo = canonical_geo.setdefault(customer, {})
                if not geo.get("ct"):
                    geo["ct"] = city
                province = province_from_city(city, org_sales_region_provinces)
                if province and not geo.get("p"):
                    geo["p"] = province
            if channel and customer not in canonical_channel:
                canonical_channel[customer] = channel
            if office:
                listed_offices[customer] = office
            if merge_id and merge_name:
                customer_names.setdefault(merge_id, merge_name)
    return {
        "canonical_channel": canonical_channel,
        "user_rka_2026": USER_CONFIRMED_RKA_2026,
        "user_confirmed_geo_2026": USER_CONFIRMED_GEO_2026,
        "canonical_region": canonical_region,
        "comparable_region_2026": comparable_region_2026,
        "tastien_customers": load_tastien_brand_customers(customer_master),
        "canonical_geo": canonical_geo,
        "master_geo": master_geo,
        "customer_names": customer_names,
        "customer_cities": customer_cities,
        "merged_customers": merged_customers,
        "listed_names": listed_names,
        "listed_offices": listed_offices,
        "sales_regions": sales_regions,
        "org_customers": org_customers,
        "reference_maps": reference_maps,
        "name_dimension_index": name_dimension_index,
        "resolve_name_dimensions": resolve_name_consensus_dimensions,
    }


def office_code(value: Any) -> str:
    match = re.search(r"(?<!\d)(\d{4})(?!\d)", clean_str(value))
    return match.group(1) if match else ""


def read_workbook(path: Path, sheet: str) -> pd.DataFrame:
    required = {"月份", "销售办事处", "客户编码", "物料号", "销量KG", "销售额", "品类", "品项"}
    with pd.ExcelFile(path, engine="openpyxl") as workbook:
        preview = workbook.parse(sheet, header=None, nrows=8)
        headers = [i for i, row in preview.iterrows() if required <= {str(value).strip() for value in row}]
        if len(headers) != 1:
            raise ValueError(f"{path.name}: expected one TOP20 detail header, found {headers}")
        frame = workbook.parse(sheet, header=headers[0])
        if sheet == "26" and "实际出厂边贡" not in frame.columns:
            frame.rename(columns={"出厂边贡": "实际出厂边贡"}, inplace=True)
        return frame


def has_delete_marker(*values: Any) -> bool:
    return any(DELETE_MARKER in clean_str(value) for value in values)


def office_3005_mask(df: pd.DataFrame) -> pd.Series:
    if "列1" in df.columns:
        office = df["列1"].map(clean_code)
    elif "销售办事处" in df.columns:
        office = df["销售办事处"].map(clean_code)
    else:
        return pd.Series(False, index=df.index)
    return office.str.startswith("3005", na=False)


def _source_blank(value: Any) -> bool:
    return clean_str(value) in {"", "-"}


def split_office_adjustments_2026(df: pd.DataFrame, year: int = 2026) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Separate office/month-only net-contribution adjustments from rankable detail."""
    dimension_columns = ["客户编码", "客户描述", "物料号", "物料描述", "品类", "品项"]
    missing = [column for column in dimension_columns if column not in df.columns]
    if missing:
        raise ValueError(f"2026 source is missing adjustment dimensions: {', '.join(missing)}")

    allocated_column = next((name for name in ("分摊折让", "分摊后折让", "分摊的折让") if name in df.columns), None)
    direct_column = next((name for name in ("扣除折让运费净边贡", "扣除折让运费的净边贡") if name in df.columns), None)
    if allocated_column is None or direct_column is None:
        raise ValueError("2026 source is missing office-adjustment amount columns")

    blank_dimensions = pd.Series(True, index=df.index)
    for column in dimension_columns:
        blank_dimensions &= df[column].map(_source_blank)
    direct_net = df[direct_column].map(num)
    allocated = df[allocated_column].map(num)
    candidate = blank_dimensions & (direct_net.abs().gt(1e-9) | allocated.abs().gt(1e-9))

    office_present = df["销售办事处"].map(lambda value: not _source_blank(value))
    month_present = df["月份"].map(lambda value: not _source_blank(value))
    zero_business = pd.Series(True, index=df.index)
    for column in ("销量KG", "销售额", "销售收入", "折让合计", "实际出厂边贡", "实际边贡", "运费合计", "运费"):
        if column in df.columns:
            zero_business &= df[column].map(num).abs().le(1e-9)
    amounts_reconcile = (direct_net + allocated).abs().le(1e-6)
    valid = candidate & office_present & month_present & direct_net.abs().gt(1e-9) & allocated.abs().gt(1e-9) & zero_business & amounts_reconcile
    malformed = candidate & ~valid
    if malformed.any():
        rows = [str(int(index) + 3) for index in df.index[malformed][:10]]
        raise ValueError(f"Malformed office net-contribution adjustments at source rows: {', '.join(rows)}")
    return df.loc[~valid].copy(), df.loc[valid].copy()


def fake_product_mask(df: pd.DataFrame) -> pd.Series:
    code = df["物料号"].map(clean_code)
    label_mask = df.apply(
        lambda row: (
            has_delete_marker(row.get("物料描述"), row.get("品类"), row.get("品项"))
            or is_excluded_pork_pie(row.get("物料号"), row.get("物料描述"), row.get("品类"), row.get("品项"))
        ),
        axis=1,
    )
    return code.isin(BAD_CODES) | label_mask


def filter_2026(df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, Any]]:
    fake_mask = fake_product_mask(df)
    office_mask = office_3005_mask(df)
    kept = df[~fake_mask & ~office_mask].copy()
    return kept, {
        "raw_rows": int(len(df)),
        "kept_gross_income_k": k(kept["销售额"].map(num).sum()),
        "excluded_fake_product_rows": int(fake_mask.sum()),
        "excluded_fake_product_income_k": k(df.loc[fake_mask, "销售额"].map(num).sum()),
        "excluded_fake_product_net_margin_k": k(df.loc[fake_mask, "扣除折让运费净边贡"].map(num).sum()),
        "excluded_fake_product_volume_ton": k(df.loc[fake_mask, "销量KG"].map(num).sum()),
        "excluded_3005_rows": int((~fake_mask & office_mask).sum()),
        "excluded_3005_income_k": k(df.loc[~fake_mask & office_mask, "销售额"].map(num).sum()),
        "excluded_3005_net_margin_k": k(df.loc[~fake_mask & office_mask, "扣除折让运费净边贡"].map(num).sum()),
        "excluded_3005_volume_ton": k(df.loc[~fake_mask & office_mask, "销量KG"].map(num).sum()),
    }


def filter_2025(df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, Any]]:
    fake_mask = fake_product_mask(df)
    office_mask = office_3005_mask(df)
    kept = df[~fake_mask & ~office_mask].copy()
    return kept, {
        "raw_rows": int(len(df)),
        "excluded_fake_product_rows": int(fake_mask.sum()),
        "excluded_fake_product_income_k": k(df.loc[fake_mask, "销售额"].map(num).sum()),
        "excluded_fake_product_net_margin_k": k(df.loc[fake_mask, "扣除折让运费的净边贡"].map(num).sum()),
        "excluded_fake_product_volume_ton": k(df.loc[fake_mask, "销量KG"].map(num).sum()),
        "excluded_3005_rows": int((~fake_mask & office_mask).sum()),
        "excluded_3005_income_k": k(df.loc[~fake_mask & office_mask, "销售额"].map(num).sum()),
        "excluded_3005_net_margin_k": k(df.loc[~fake_mask & office_mask, "扣除折让运费的净边贡"].map(num).sum()),
        "excluded_3005_volume_ton": k(df.loc[~fake_mask & office_mask, "销量KG"].map(num).sum()),
    }


def resolve_merged_customer(
    customer_id: str, customer_name: str, context: dict[str, Any]
) -> tuple[str, str]:
    """Share the sales dashboard's customer identity with other report builders."""
    cid = clean_code(customer_id)
    reference = context["reference_maps"].get(cid) or {}
    merged_id = context["merged_customers"].get(cid) or reference.get("mcid") or cid
    merged_name = (
        context["customer_names"].get(merged_id)
        or context["listed_names"].get(merged_id)
        or reference.get("mcn")
        or (clean_str(customer_name) if merged_id == cid else UNMAPPED)
    )
    return merged_id, merged_name


def enrich_sales(record: dict[str, Any], context: dict[str, Any], year: int = 2026) -> dict[str, str]:
    cid = clean_code(record.get("客户编码"))
    cn = clean_str(record.get("客户描述"))
    office = clean_str(record.get("销售办事处"))
    geo = context["canonical_geo"].get(cid) or {}
    org_customer = context["org_customers"].get(cid) or {}
    reference = context["reference_maps"].get(cid) or {}
    researched = RESEARCHED_GEO.get(cid) or {}
    master_geo = context.get("master_geo", {}).get(cid, {})
    # The 2026 customer geography is the canonical comparison mapping.  Apply
    # it to both years so a customer does not move between province/city solely
    # because the source workbook is 2025 or 2026.
    confirmed_geo = context.get("user_confirmed_geo_2026", {}).get(cid, {})
    code = office_code(office)
    canonical_region = context["canonical_region"].get(code, "")
    merged_id, merged_name = resolve_merged_customer(cid, cn, context)
    merged_geo = context["canonical_geo"].get(merged_id) or {}
    merged_org_customer = context["org_customers"].get(merged_id) or {}
    primary_city = (
        confirmed_geo.get("city")
        or master_geo.get("ct")
        or researched.get("ct")
        or geo.get("ct")
        or context["customer_cities"].get(cid)
        or org_customer.get("city")
        or merged_geo.get("ct")
        or context["customer_cities"].get(merged_id)
        or merged_org_customer.get("city")
        or reference.get("ct")
        or researched.get("ct")
    )
    primary_province = (
        "山东省"
        if code == "7420"
        else confirmed_geo.get("province") or master_geo.get("p") or researched.get("p") or geo.get("p") or merged_geo.get("p") or reference.get("p")
    )
    primary_channel = (
        "电商"
        if code.startswith("3005")
        else "KA"
        if code == "7420"
        else context["canonical_channel"].get(cid)
        or org_customer.get("channel")
        or reference.get("ch")
    )
    if cid in context.get("user_rka_2026", ()) and not code.startswith("3005"):
        primary_channel = "KA"
    name_match = {"status": "not_needed"}
    if not primary_city or not primary_province or not primary_channel:
        name_match = context["resolve_name_dimensions"](
            cn,
            context["name_dimension_index"],
        )
    city = primary_city or (name_match.get("city") if name_match["status"] == "mapped" else "") or UNMAPPED
    province = (
        primary_province
        or (name_match.get("province") if name_match["status"] == "mapped" else "")
        or "未识别省份"
    )
    channel = (
        primary_channel
        or (name_match.get("channel") if name_match["status"] == "mapped" else "")
        or UNMAPPED
    )
    if code == "7420":
        city = "德州"
    region = canonical_region or UNMAPPED
    region_resolver = context.get("comparable_region_2026")
    if region_resolver is not None:
        region = region_resolver(year, code, cid, region, context.get("tastien_customers", set()))
    return {
        "p": province,
        "ct": city,
        "ch": channel,
        "nr": region,
        "mcid": merged_id,
        "mcn": merged_name,
        "name_match_status": name_match["status"],
    }


def enrich_yoy(customer_id: str, customer_name: str, office: str, context: dict[str, Any], year: int = 2026) -> dict[str, str]:
    enriched = enrich_sales({"客户编码": customer_id, "客户描述": customer_name, "销售办事处": office}, context, year)
    return {
        "p": enriched["p"],
        "ct": enriched["ct"],
        "ch": enriched["ch"],
        "nr": enriched["nr"],
        "mcid": enriched["mcid"],
        "mcn": enriched["mcn"],
    }


def build_sales_records(df: pd.DataFrame, context: dict[str, Any]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for row in df.to_dict("records"):
        mo, mr = month_2026(row.get("月份"))
        enriched = enrich_sales(row, context)
        records.append({
            "mo": mo,
            "mr": mr,
            "o": clean_str(row.get("销售办事处")),
            "nr": enriched["nr"],
            "ch": enriched["ch"],
            "cid": clean_code(row.get("客户编码")),
            "cn": clean_str(row.get("客户描述")),
            "mcid": enriched["mcid"],
            "mcn": enriched["mcn"],
            "p": enriched["p"],
            "ct": enriched["ct"],
            "pc": clean_code(row.get("物料号")),
            "pn": clean_str(row.get("物料描述")),
            "cat": clean_str(row.get("品类")),
            "item": clean_str(row.get("品项")),
            "v": k(num(row.get("销量KG"))),
            "inc": k(num(row.get("销售额"))),
            "dt": k(num(row.get("返利"))),
            "am": k(num(row.get("实际出厂边贡"))),
            "fr": k(num(row.get("运费合计"))),
            "ad": k(num(first_present(row, "分摊折让", "分摊后折让"))),
            "nm": k(num(row.get("扣除折让运费净边贡"))),
            "ni": k(num(row.get("销售收入"))),
        })
    return records


def build_office_adjustments_2026(df: pd.DataFrame, context: dict[str, Any], year: int = 2026) -> list[dict[str, Any]]:
    adjustments: list[dict[str, Any]] = []
    for row in df.to_dict("records"):
        office = clean_str(row.get("销售办事处"))
        code = office_code(office)
        region = context["canonical_region"].get(code, "")
        if not region:
            raise ValueError(f"Office adjustment has no region mapping: {office}")
        month_label = month_cn(row.get("月份"), str(year))
        month_value = f"{year}.{int(month_label.removesuffix('月')):02d}"
        month_raw = clean_str(row.get("月份"))
        adjustments.append({
            "y": str(year),
            "mo": month_label,
            "mr": month_value,
            "mraw": month_raw,
            "o": office,
            "nr": region,
            "nm": k(num(first_present(row, "扣除折让运费净边贡", "扣除折让运费的净边贡"))),
            "ad": k(num(first_present(row, "分摊折让", "分摊后折让", "分摊的折让"))),
        })
    adjustments.sort(key=lambda item: (item["mr"], item["nr"], item["o"]))
    return adjustments


def build_yoy_rows_2025(df: pd.DataFrame, context: dict[str, Any]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for row in df.to_dict("records"):
        customer_id = clean_code(row.get("客户编码"))
        customer_name = clean_str(row.get("客户描述"))
        office = clean_str(row.get("销售办事处"))
        enriched = enrich_yoy(customer_id, customer_name, office, context, 2025)
        records.append({
            "y": "2025",
            "mo": month_cn(row.get("月份"), "2025"),
            "cat": clean_str(row.get("品类")),
            "item": clean_str(row.get("品项")),
            "ch": enriched["ch"],
            "nr": enriched["nr"],
            "p": enriched["p"],
            "ct": enriched["ct"],
            "mcid": enriched["mcid"],
            "mcn": enriched["mcn"],
            "pc": clean_code(row.get("物料号")),
            "pn": clean_str(row.get("物料描述")),
            "o": office,
            "src": 1,
            "v": k(num(row.get("销量KG"))),
            "inc": k(num(row.get("销售额"))),
            "ad": k(num(row.get("分摊的折让"))),
            "nm": k(num(row.get("扣除折让运费的净边贡"))),
            "ni": k(num(row.get("销售收入"))),
        })
    return records


def build_yoy_rows_2026(df: pd.DataFrame, context: dict[str, Any]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for row in df.to_dict("records"):
        customer_id = clean_code(row.get("客户编码"))
        customer_name = clean_str(row.get("客户描述"))
        office = clean_str(row.get("销售办事处"))
        enriched = enrich_yoy(customer_id, customer_name, office, context)
        records.append({
            "y": "2026",
            "mo": month_cn(row.get("月份"), "2026"),
            "cat": clean_str(row.get("品类")),
            "item": clean_str(row.get("品项")),
            "ch": enriched["ch"],
            "nr": enriched["nr"],
            "p": enriched["p"],
            "ct": enriched["ct"],
            "mcid": enriched["mcid"],
            "mcn": enriched["mcn"],
            "pc": clean_code(row.get("物料号")),
            "pn": clean_str(row.get("物料描述")),
            "o": office,
            "src": 1,
            "v": k(num(row.get("销量KG"))),
            "inc": k(num(row.get("销售额"))),
            "ad": k(num(first_present(row, "分摊折让", "分摊后折让"))),
            "nm": k(num(row.get("扣除折让运费净边贡"))),
            "ni": k(num(row.get("销售收入"))),
        })
    return records


def aggregate_yoy(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    dims = ("y", "mo", "cat", "item", "ch", "nr", "p", "ct", "mcid", "mcn", "pc", "pn", "o")
    grouped: dict[tuple[Any, ...], dict[str, Any]] = {}
    for record in records:
        key = tuple(record[dim] for dim in dims)
        if key not in grouped:
            grouped[key] = {dim: record[dim] for dim in dims}
            grouped[key].update({"src": 0, "v": 0.0, "inc": 0.0, "ad": 0.0, "nm": 0.0, "ni": 0.0})
        target = grouped[key]
        target["src"] += int(record.get("src") or 1)
        target["v"] += float(record.get("v") or 0)
        target["inc"] += float(record.get("inc") or 0)
        target["ad"] += float(record.get("ad") or 0)
        target["nm"] += float(record.get("nm") or 0)
        target["ni"] += float(record.get("ni") or 0)
    result = list(grouped.values())
    for record in result:
        record["v"] = round(record["v"], 6)
        record["inc"] = round(record["inc"], 6)
        record["ad"] = round(record["ad"], 6)
        record["nm"] = round(record["nm"], 6)
        record["ni"] = round(record["ni"], 6)
    result.sort(key=lambda item: (item["y"], item["mo"], item["cat"], item["item"], item["ch"], item["p"], item["ct"], item["mcid"], item["pc"], item["o"]))
    return result


def totals(records: list[dict[str, Any]]) -> dict[str, float]:
    volume = sum(float(record.get("v") or 0) for record in records)
    income = sum(float(record.get("inc") or 0) for record in records)
    net_income = sum(float(record.get("ni") or 0) for record in records)
    allocated_discount = sum(float(record.get("ad") or 0) for record in records)
    net_margin = sum(float(record.get("nm") or 0) for record in records)
    net_margin_base = net_income - allocated_discount
    return {
        "volume_ton": round(volume, 6),
        "income_k": round(income, 6),
        "net_income_k": round(net_income, 6),
        "allocated_discount_k": round(allocated_discount, 6),
        "net_margin_base_k": round(net_margin_base, 6),
        "net_margin_k": round(net_margin, 6),
        "net_margin_rate": net_margin / net_margin_base if net_margin_base else 0.0,
    }


def totals_with_adjustments(records: list[dict[str, Any]], adjustments: list[dict[str, Any]]) -> dict[str, float]:
    result = totals(records)
    result["net_margin_k"] = round(
        result["net_margin_k"] + sum(float(row.get("nm") or 0) for row in adjustments),
        6,
    )
    return result


def build_unmapped_rows(df: pd.DataFrame, year: int, context: dict[str, Any]) -> list[dict[str, str]]:
    output: dict[tuple[str, ...], dict[str, str]] = {}
    for row in df.to_dict("records"):
        customer_id = clean_code(row.get("客户编码"))
        customer_name = clean_str(row.get("客户描述"))
        office = clean_str(row.get("销售办事处"))
        code = office_code(office)
        enriched = enrich_sales(row, context, year)
        missing: list[str] = []
        if enriched["ch"] == UNMAPPED:
            missing.append("渠道")
        if not code.startswith("3005") and enriched["ct"] == UNMAPPED:
            missing.append("城市")
        if not code.startswith("3005") and enriched["p"] in {UNMAPPED, "未识别省份"}:
            missing.append("省份")
        if not missing:
            continue
        month_label = month_cn(row.get("月份"), str(year))
        month = int(month_label.removesuffix("月")) if month_label else 0
        key = (str(year), str(month), customer_id, customer_name, office, "、".join(missing))
        output[key] = {
            "适用报表": "PFS管理仪表板" if code.startswith("3005") else "全部三个报表",
            "年份": str(year),
            "来源月份": f"{year}-{month:02d}",
            "客户编码": customer_id,
            "客户名称": customer_name,
            "销售办事处": office,
            "销售地区": context["sales_regions"].get(customer_id, ""),
            "缺失字段": "、".join(missing),
        }
    return list(output.values())


def name_consensus_quality(
    frames: list[tuple[int, pd.DataFrame]],
    context: dict[str, Any],
) -> dict[str, Any]:
    """Count unique source customer/name pairs evaluated by the safe name fallback."""
    seen: set[tuple[int, str, str]] = set()
    counts = Counter()
    mapped_customers: set[str] = set()
    for year, frame in frames:
        for row in frame.to_dict("records"):
            customer_id = clean_code(row.get("客户编码"))
            customer_name = clean_str(row.get("客户描述"))
            key = (year, customer_id, customer_name)
            if key in seen:
                continue
            seen.add(key)
            enriched = enrich_sales(row, context, year)
            status = enriched["name_match_status"]
            if status in {"mapped", "conflict", "incomplete"}:
                counts["candidate_hits"] += 1
            if status == "mapped":
                counts["successful_mappings"] += 1
                mapped_customers.add(customer_id)
            elif status == "conflict":
                counts["conflicts"] += 1
            elif status == "incomplete":
                counts["incomplete_candidates"] += 1
            if enriched["ch"] == UNMAPPED or enriched["ct"] == UNMAPPED or enriched["p"] == "未识别省份":
                counts["remaining_unmapped"] += 1
    return {
        "grain": "year × customer code × source customer name",
        "candidate_hits": counts["candidate_hits"],
        "successful_mappings": counts["successful_mappings"],
        "conflicts": counts["conflicts"],
        "incomplete_candidates": counts["incomplete_candidates"],
        "remaining_unmapped": counts["remaining_unmapped"],
        "mapped_customer_codes": sorted(mapped_customers),
        "rule": "normalised name prefix >=10 characters; all candidates agree on complete channel/province/city",
    }


def build_region_unmapped_rows(
    records: list[dict[str, Any]],
    source_report: str,
    region_map: dict[str, str],
    year_field: str,
    sales_field: str,
) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for record in records:
        office = clean_str(record.get("o"))
        code = office_code(office)
        if code in region_map:
            continue
        year = clean_str(record.get(year_field))
        key = (source_report, year, code or "未提取", office)
        row = grouped.setdefault(
            key,
            {
                "来源报表": source_report,
                "年份": year,
                "销售办公室编码": code or "未提取",
                "销售办公室": office,
                "记录数": 0,
                "销售额": 0.0,
            },
        )
        row["记录数"] += 1
        row["销售额"] += float(record.get(sales_field) or 0)
    return list(grouped.values())


def write_unmapped_report(
    rows: list[dict[str, str]],
    region_rows: list[dict[str, Any]] | None = None,
) -> None:
    columns = ["适用报表", "年份", "来源月份", "客户编码", "客户名称", "销售办事处", "销售地区", "缺失字段"]
    detail = pd.DataFrame(rows, columns=columns).sort_values(columns, kind="stable")
    summary = (
        detail.assign(缺失字段=detail["缺失字段"].str.split("、"))
        .explode("缺失字段")
        .groupby(["适用报表", "年份", "缺失字段"], dropna=False)
        .size()
        .reset_index(name="记录数")
    )
    with pd.ExcelWriter(UNMAPPED_OUTPUT, engine="openpyxl") as writer:
        detail.to_excel(writer, sheet_name="未映射明细", index=False)
        summary.to_excel(writer, sheet_name="汇总", index=False)
        pd.DataFrame(
            region_rows or [],
            columns=["来源报表", "年份", "销售办公室编码", "销售办公室", "记录数", "销售额"],
        ).sort_values(
            ["来源报表", "年份", "销售办公室编码"], kind="stable"
        ).to_excel(writer, sheet_name="大区未映射", index=False)


def update_quality_sales(data: dict[str, Any], records: list[dict[str, Any]], adjustments: list[dict[str, Any]], source_2026: Path, stats_2026: dict[str, Any]) -> None:
    quality = data.setdefault("quality", {})
    quality["comparable_region_rule"] = "两年统一2026年RKA范围：7350、7559及塔斯汀品牌账户归RKA；7550其他客户不迁移；3005及7420特殊口径不变"
    quality["period"] = "2026.01-2026.10"
    quality["source"] = source_2026.name
    quality["income_metric_source"] = "销售额（含税销额）"
    quality["gross_income_metric_source"] = "销售额（含税销额）"
    quality["net_margin_rate_formula"] = "扣除折让运费后的净边贡 / (销售收入 - 分摊后折让)"
    quality["net_income_metric_source"] = "销售收入（未税收入）"
    quality["rows"] = len(records)
    quality["month_order"] = sorted({row["mo"] for row in records})
    quality["sku_cnt"] = len({record["pc"] for record in records if record.get("pc")})
    quality["customer_cnt"] = len({record["cid"] for record in records if record.get("cid")})
    quality["merged_customer_cnt"] = len({record["mcid"] for record in records if record.get("mcid")})
    quality["category_cnt"] = len({record["cat"] for record in records if record.get("cat")})
    quality["item_cnt"] = len({record["item"] for record in records if record.get("item")})
    quality["channel_cnt"] = len({record["ch"] for record in records if record.get("ch")})
    total_volume = sum(float(record.get("v") or 0) for record in records)
    total_income = sum(float(record.get("inc") or 0) for record in records)
    total_net_income = sum(float(record.get("ni") or 0) for record in records)
    total_allocated_discount = sum(float(record.get("ad") or 0) for record in records)
    total_net_margin = sum(float(record.get("nm") or 0) for record in records)
    total_net_margin_base = total_net_income - total_allocated_discount
    quality["total_volume_ton"] = round(total_volume, 6)
    quality["total_gross_income_k"] = stats_2026["kept_gross_income_k"]
    quality["total_income_k"] = round(total_income, 6)
    quality["total_net_income_k"] = round(total_net_income, 6)
    quality["total_allocated_discount_k"] = round(total_allocated_discount, 6)
    quality["total_net_margin_base_k"] = round(total_net_margin_base, 6)
    adjustment_net_margin = sum(float(record.get("nm") or 0) for record in adjustments)
    quality["detail_net_margin_k"] = round(total_net_margin, 6)
    quality["office_adjustment_rows"] = len(adjustments)
    quality["office_adjustment_net_margin_k"] = round(adjustment_net_margin, 6)
    quality["office_adjustment_allocated_discount_k"] = round(sum(float(record.get("ad") or 0) for record in adjustments), 6)
    quality["total_net_margin_k"] = round(total_net_margin + adjustment_net_margin, 6)
    quality["net_margin_rate"] = total_net_margin / total_net_margin_base if total_net_margin_base else 0.0
    quality["excluded_fake_product_rows"] = stats_2026["excluded_fake_product_rows"]
    quality["excluded_fake_product_income_k"] = stats_2026["excluded_fake_product_income_k"]
    quality["excluded_fake_product_volume_ton"] = stats_2026["excluded_fake_product_volume_ton"]
    quality["excluded_fake_product_net_margin_k"] = stats_2026["excluded_fake_product_net_margin_k"]
    quality["excluded_3005_rows"] = stats_2026["excluded_3005_rows"]
    quality["excluded_3005_income_k"] = stats_2026["excluded_3005_income_k"]
    quality["excluded_3005_volume_ton"] = stats_2026["excluded_3005_volume_ton"]
    quality["excluded_3005_net_margin_k"] = stats_2026["excluded_3005_net_margin_k"]
    quality["missing_customer_cnt"] = len({record["cid"] for record in records if record.get("p") == "未识别"})


def update_quality_yoy(data: dict[str, Any], records: list[dict[str, Any]], adjustments: list[dict[str, Any]], source_2025: Path, source_2026: Path, stats_2025: dict[str, Any], stats_2026: dict[str, Any]) -> None:
    quality = data.setdefault("quality", {})
    quality["comparable_region_rule"] = "两年统一2026年RKA范围：7350、7559及塔斯汀品牌账户归RKA；7550其他客户不迁移；3005及7420特殊口径不变"
    quality["source_2025"] = source_2025.name
    quality["source_2026"] = source_2026.name
    quality["income_metric_source_2026"] = "销售额（含税销额）"
    quality["income_metric_source_2025"] = "销售额（含税销额）"
    quality["gross_income_metric_source_2026"] = "销售额（含税销额）"
    quality["gross_income_metric_source_2025"] = "销售额（含税销额）"
    quality["net_margin_rate_formula"] = "扣除折让运费后的净边贡 / (销售收入 - 分摊后折让)"
    column_map = quality.setdefault("metric_column_map", {})
    column_map.setdefault("2026", {})["income"] = "销售额 / 1000（含税销额）"
    column_map.setdefault("2026", {})["gross_income"] = "销售额 / 1000（含税销额）"
    column_map.setdefault("2026", {})["net_income"] = "销售收入 / 1000（未税收入，用于净边贡率分母）"
    column_map.setdefault("2025", {})["income"] = "销售额 / 1000（含税销额）"
    column_map.setdefault("2025", {})["gross_income"] = "销售额 / 1000（含税销额）"
    column_map.setdefault("2025", {})["net_income"] = "销售收入 / 1000（未税收入，用于净边贡率分母）"
    quality["aggregated_rows"] = len(records)
    quality["category_cnt"] = len({record["cat"] for record in records if record.get("cat")})
    quality["detail_totals"] = {
        "2025": totals([record for record in records if record.get("y") == "2025"]),
        "2026": totals([record for record in records if record.get("y") == "2026"]),
    }
    quality["totals"] = {
        "2025": totals_with_adjustments(
            [record for record in records if record.get("y") == "2025"], [row for row in adjustments if row["y"] == "2025"]
        ),
        "2026": totals_with_adjustments(
            [record for record in records if record.get("y") == "2026"], [row for row in adjustments if row["y"] == "2026"]
        ),
    }
    quality["office_adjustment_rows"] = len(adjustments)
    quality["office_adjustment_net_margin_k"] = round(sum(float(record.get("nm") or 0) for record in adjustments), 6)
    quality["office_adjustment_allocated_discount_k"] = round(sum(float(record.get("ad") or 0) for record in adjustments), 6)
    quality["raw_rows_2025"] = stats_2025["raw_rows"]
    quality["excluded_fake_product_rows_2025"] = stats_2025["excluded_fake_product_rows"]
    quality["excluded_fake_product_income_k_2025"] = stats_2025["excluded_fake_product_income_k"]
    quality["excluded_fake_product_net_margin_k_2025"] = stats_2025["excluded_fake_product_net_margin_k"]
    quality["excluded_fake_product_volume_ton_2025"] = stats_2025["excluded_fake_product_volume_ton"]
    quality["excluded_3005_rows_2025"] = stats_2025["excluded_3005_rows"]
    quality["excluded_3005_income_k_2025"] = stats_2025["excluded_3005_income_k"]
    quality["excluded_3005_net_margin_k_2025"] = stats_2025["excluded_3005_net_margin_k"]
    quality["excluded_3005_volume_ton_2025"] = stats_2025["excluded_3005_volume_ton"]
    quality["raw_rows_2026"] = stats_2026["raw_rows"]
    quality["excluded_fake_product_rows_2026"] = stats_2026["excluded_fake_product_rows"]
    quality["excluded_fake_product_income_k_2026"] = stats_2026["excluded_fake_product_income_k"]
    quality["excluded_fake_product_net_margin_k_2026"] = stats_2026["excluded_fake_product_net_margin_k"]
    quality["excluded_fake_product_volume_ton_2026"] = stats_2026["excluded_fake_product_volume_ton"]
    quality["excluded_3005_rows_2026"] = stats_2026["excluded_3005_rows"]
    quality["excluded_3005_income_k_2026"] = stats_2026["excluded_3005_income_k"]
    quality["excluded_3005_net_margin_k_2026"] = stats_2026["excluded_3005_net_margin_k"]
    quality["excluded_3005_volume_ton_2026"] = stats_2026["excluded_3005_volume_ton"]
    quality["excluded_3005_rows"] = stats_2026["excluded_3005_rows"]
    quality["excluded_3005_income_k"] = stats_2026["excluded_3005_income_k"]
    quality["excluded_3005_net_margin_k"] = stats_2026["excluded_3005_net_margin_k"]
    quality["excluded_3005_volume_ton"] = stats_2026["excluded_3005_volume_ton"]


def main() -> None:
    global UNMAPPED_OUTPUT
    parser = argparse.ArgumentParser(description="按26年1月销售办公室主数据生成TBFX看板")
    parser.add_argument("--region-master", required=True, type=Path, help="包含26年1月Sheet的销售办公室主数据")
    parser.add_argument("--current", type=Path, default=F_DIR / SOURCE_2026_NAME)
    parser.add_argument("--customer-master", type=Path, default=F_DIR / CUSTOMER_MASTER_NAME)
    parser.add_argument("--prior", type=Path, default=F_DIR / SOURCE_2025_NAME)
    parser.add_argument("--html-output", type=Path, help="可选：本地 HTML 预览输出目录")
    parser.add_argument(
        "--unmapped-output",
        type=Path,
        default=UNMAPPED_OUTPUT,
        help="未映射明细输出路径（默认写入统一源文件目录）",
    )
    args = parser.parse_args()
    UNMAPPED_OUTPUT = args.unmapped_output
    source_2026, source_2025 = args.current, args.prior
    print("Loading dashboard templates and mapping tables...", flush=True)
    sales_data = load_app_data(SALES_STATIC)
    yoy_data = load_app_data(YOY_STATIC)
    context = build_lookup_context(args.region_master, args.customer_master)

    print("Reading annual TOP20 workbooks...", flush=True)
    df_2026 = read_workbook(source_2026, "26")
    df_2025 = read_workbook(source_2025, "25")
    clean_2026, stats_2026 = filter_2026(df_2026)
    clean_2025, stats_2025 = filter_2025(df_2025)
    print("Rebuilding detail, adjustments and unmapped report...", flush=True)

    detail_2026, adjustment_rows_2026 = split_office_adjustments_2026(clean_2026)
    adjustments = build_office_adjustments_2026(adjustment_rows_2026, context)
    if len(adjustments) != OFFICE_ADJUSTMENT_EXPECTED_ROWS:
        raise ValueError(f"Expected {OFFICE_ADJUSTMENT_EXPECTED_ROWS} office adjustments, found {len(adjustments)}")
    adjustment_total = round(sum(float(record["nm"]) for record in adjustments), 6)
    if not math.isclose(adjustment_total, OFFICE_ADJUSTMENT_EXPECTED_NET_MARGIN_K, abs_tol=1e-6):
        raise ValueError(
            f"Office adjustment total mismatch: expected {OFFICE_ADJUSTMENT_EXPECTED_NET_MARGIN_K}, found {adjustment_total}"
        )

    sales_records = build_sales_records(detail_2026, context)
    detail_2025, adjustment_rows_2025 = split_office_adjustments_2026(clean_2025, 2025)
    adjustments_2025 = build_office_adjustments_2026(adjustment_rows_2025, context, 2025)
    if len(adjustments_2025) != 66 or not math.isclose(sum(row["nm"] for row in adjustments_2025), 407.9597, abs_tol=1e-6):
        raise ValueError(
            f"2025 office adjustments: rows={len(adjustments_2025)}, "
            f"net={sum(row['nm'] for row in adjustments_2025)}; expected 66 rows / 407.9597 thousand"
        )
    yoy_adjustments = adjustments_2025 + adjustments
    yoy_raw = build_yoy_rows_2025(detail_2025, context) + build_yoy_rows_2026(detail_2026, context)
    yoy_raw = [row for row in yoy_raw if row["mo"] in YOY_MONTH_ORDER]
    yoy_adjustments = [row for row in yoy_adjustments if row["mo"] in YOY_MONTH_ORDER]
    yoy_records = aggregate_yoy(yoy_raw)

    pfs_2025 = df_2025.loc[~fake_product_mask(df_2025)].copy()
    pfs_2025, _ = split_office_adjustments_2026(pfs_2025, 2025)
    pfs_2026 = df_2026.loc[~fake_product_mask(df_2026)].copy()
    pfs_2026_detail, _ = split_office_adjustments_2026(pfs_2026)
    name_mapping_quality = name_consensus_quality(
        [(2025, pfs_2025), (2026, pfs_2026_detail)],
        context,
    )
    unmapped_rows = build_unmapped_rows(pfs_2025, 2025, context) + build_unmapped_rows(
        pfs_2026_detail, 2026, context
    )
    region_unmapped_rows = build_region_unmapped_rows(
        sales_records,
        "2026销售报表",
        context["canonical_region"],
        "mo",
        "inc",
    ) + build_region_unmapped_rows(
        yoy_records,
        "2025/2026同比报表",
        context["canonical_region"],
        "y",
        "inc",
    )
    write_unmapped_report(unmapped_rows, region_unmapped_rows)

    sales_data["records"] = sales_records
    sales_data["netContributionAdjustments"] = adjustments
    # The sales dashboard can inspect either year's monthly detail.  Keep the
    # 2025 rows in the prior-year payload while exposing both years in the filter.
    # replace_app_data derives monthOrder after both annual detail sets are joined.
    sales_data["channelOrder"] = YOY_CHANNEL_ORDER
    region_order = list(sales_data.get("newRegionOrder") or [])
    if "GKA" not in region_order:
        region_order.append("GKA")
    sales_data["newRegionOrder"] = region_order
    update_quality_sales(sales_data, sales_records, adjustments, source_2026, stats_2026)
    sales_data["quality"]["name_consensus_mapping"] = name_mapping_quality
    yoy_data["records"] = yoy_records
    yoy_data["netContributionAdjustments"] = yoy_adjustments
    yoy_data["monthOrder"] = YOY_MONTH_ORDER
    yoy_data["channelOrder"] = YOY_CHANNEL_ORDER
    update_quality_yoy(yoy_data, yoy_records, yoy_adjustments, source_2025, source_2026, stats_2025, stats_2026)
    yoy_data["quality"]["name_consensus_mapping"] = name_mapping_quality

    prior_sales_records = sales_rows_from_yoy(yoy_records)
    sales_data["records"] = prior_sales_records + sales_records
    prior_adjustments = [
        {**row, "mr": f"2025.{int(str(row['mo']).removesuffix('月')):02d}"}
        for row in adjustments_2025
    ]
    sales_data["netContributionAdjustments"] = prior_adjustments + adjustments
    sales_data["quality"]["prior_year_rows"] = len(prior_sales_records)
    sales_data["quality"]["prior_year_source"] = source_2025.name

    for path, data in ((SALES_STATIC, sales_data), (YOY_STATIC, yoy_data)):
        replace_app_data(path, data)

    if args.html_output:
        args.html_output.mkdir(parents=True, exist_ok=True)
        sales_html = gzip.decompress(SALES_STATIC.read_bytes()).decode("utf-8")
        (args.html_output / SALES_STATIC.stem).write_text(inject_standalone_customer_yoy(sales_html), encoding="utf-8")
        (args.html_output / YOY_STATIC.stem).write_bytes(gzip.decompress(YOY_STATIC.read_bytes()))

    print(json.dumps({
        "source_2026": str(source_2026),
        "source_2025": str(source_2025),
        "sales_records": len(sales_records),
        "yoy_records": len(yoy_records),
        "sales_detail_totals": totals(sales_records),
        "sales_totals": totals_with_adjustments(sales_records, adjustments),
        "office_adjustments": {
            "rows": len(adjustments),
            "net_margin_k": adjustment_total,
            "allocated_discount_k": round(sum(float(record["ad"]) for record in adjustments), 6),
        },
        "yoy_totals": yoy_data["quality"]["totals"],
        "stats_2026": stats_2026,
        "stats_2025": stats_2025,
        "unmapped_report": str(UNMAPPED_OUTPUT),
        "unmapped_records": len(unmapped_rows),
        "name_consensus_mapping": name_mapping_quality,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
