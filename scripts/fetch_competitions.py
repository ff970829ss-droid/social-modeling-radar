#!/usr/bin/env python3
"""
社会人员数据建模比赛自动抓取与合并脚本（Option B）
功能：
1. 读取 config/sources.json 中配置的国内竞赛平台公开 JSON 接口，支持失败降级保留历史缓存。
2. 内置两段式“社会人员资格”关键词粗筛引擎（个人可报 / 需单位名义 / 仅限在校生 / 待人工复核）。
3. 将抓取结果与人工维护的 data/seed_competitions.json 合并去重（人工核实字段优先级最高）。
4. 按北京时间自动刷新状态，并输出 data/competitions.json 供静态网页直接加载。
"""

from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

try:
    import requests
except ImportError:
    requests = None  # 允许在无 requests 环境下执行 seed 合并模式

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "sources.json"
SEED_PATH = ROOT / "data" / "seed_competitions.json"
SOURCES_DIR = ROOT / "data" / "sources"
OUTPUT_PATH = ROOT / "data" / "competitions.json"
INDEX_HTML_PATH = ROOT / "index.html"

BEIJING_TZ = timezone(timedelta(hours=8))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("competition_radar")


def load_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def normalize_url(url: str) -> str:
    if not url:
        return ""
    parsed = urlparse(url.strip())
    host = parsed.netloc.lower().replace("www.", "")
    path = parsed.path.rstrip("/")
    return f"{host}{path}"


def normalize_title(title: str) -> str:
    return re.sub(r"[\s\-—_：:（）()【】\[\]“”\"'·,，。]+", "", (title or "").lower())


def classify_eligibility(text: str, rules: dict[str, list[str]]) -> tuple[str, str]:
    """根据关键词规则粗筛社会人员参赛资格。"""
    blob = text or ""
    for kw in rules.get("student_only_keywords", []):
        if kw in blob:
            return "student_only", f"命中高校限定词：{kw}"
    for kw in rules.get("unit_required_keywords", []):
        if kw in blob:
            return "需单位/企业名义", f"命中单位名义词：{kw}"
    for kw in rules.get("open_all_keywords", []):
        if kw in blob:
            return "个人可直接报名", f"命中社会开放词：{kw}"
    return "待人工复核", "未命中明确资格词，默认保留待核查"


def parse_iso_date(value: str) -> datetime | None:
    if not value:
        return None
    m = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", value)
    if not m:
        return None
    try:
        return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=BEIJING_TZ)
    except ValueError:
        return None


def compute_status(item: dict[str, Any], today: datetime) -> str:
    """仅对包含精确起止日期的条目动态计算状态，往年常设条目保留原状态。"""
    current_status = item.get("status", "")
    if current_status == "往年常设":
        return "往年常设"
    start_dt = parse_iso_date(str(item.get("start_date", "")))
    end_dt = parse_iso_date(str(item.get("end_date", "")))
    today_date = today.date()
    if start_dt and start_dt.date() > today_date:
        return "即将开始"
    if end_dt:
        if end_dt.date() >= today_date:
            return "正在报名"
        return "往年常设"
    return current_status or "往年常设"


def extract_items_from_payload(payload: Any) -> list[dict[str, Any]]:
    """兼容国内竞赛平台常见 JSON 列表包裹结构（data.list / data.items / data / list）。"""
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
        for key in ("data", "result", "content"):
            sub = payload.get(key)
            if isinstance(sub, list):
                return [x for x in sub if isinstance(x, dict)]
            if isinstance(sub, dict):
                for list_key in ("list", "items", "records", "competitions", "rows"):
                    arr = sub.get(list_key)
                    if isinstance(arr, list):
                        return [x for x in arr if isinstance(x, dict)]
        for list_key in ("list", "items", "records", "competitions"):
            arr = payload.get(list_key)
            if isinstance(arr, list):
                return [x for x in arr if isinstance(x, dict)]
    return []


def map_raw_record(raw: dict[str, Any], platform_cfg: dict[str, Any], rules: dict[str, list[str]]) -> dict[str, Any] | None:
    """将各平台抓取到的原始记录映射为统一 Schema。"""
    title = str(raw.get("title") or raw.get("name") or raw.get("raceName") or "").strip()
    url = str(raw.get("url") or raw.get("link") or raw.get("detailUrl") or "").strip()
    if not title or not url:
        return None

    desc = " ".join(
        str(raw.get(k, ""))
        for k in ("eligibility", "target", "description", "summary", "brief", "tags")
    )
    elig_type, reason = classify_eligibility(f"{title} {desc}", rules)
    if elig_type == "student_only":
        return None

    start_date = str(raw.get("start_date") or raw.get("startTime") or raw.get("beginTime") or "官网未明确说明")
    end_date = str(raw.get("end_date") or raw.get("endTime") or raw.get("deadline") or "官网未明确说明")
    end_dt = parse_iso_date(end_date)

    return {
        "id": f"auto-{platform_cfg['id']}-{abs(hash(normalize_url(url))) % 1000000}",
        "title": title,
        "platform": platform_cfg["name"],
        "category": "算法与数据科学",
        "domain": str(raw.get("domain") or raw.get("category") or "综合数据科学"),
        "status": "正在报名",
        "start_date": start_date,
        "end_date": end_date,
        "sort_deadline": end_dt.strftime("%Y-%m-%d") if end_dt else "9999-12-31",
        "recurrence": "自动抓取赛事",
        "eligibility": str(raw.get("eligibility") or f"自动抓取初筛（{reason}），报名前请以官网公告为准。"),
        "eligibility_type": elig_type if elig_type != "待人工复核" else "个人可直接报名",
        "fee": str(raw.get("fee") or "官网未明确说明"),
        "fee_type": "明确免费" if "免费" in str(raw.get("fee", "")) else "官网未明示",
        "prize": str(raw.get("prize") or raw.get("bonus") or "官网未明确说明"),
        "team_size": str(raw.get("team_size") or "官网未明确说明"),
        "url": url,
        "notes": f"由自动抓取脚本采集自 {platform_cfg['name']}（{reason}）。",
    }


def fetch_platform(platform_cfg: dict[str, Any], rules: dict[str, list[str]]) -> list[dict[str, Any]]:
    pid = platform_cfg["id"]
    cache_file = SOURCES_DIR / f"{pid}.json"
    api_url = (platform_cfg.get("api_url") or "").strip()

    if not platform_cfg.get("enabled", True) or not api_url:
        logger.info("[%s] 未配置 api_url，跳过远程抓取（保留已有缓存/Seed）", pid)
        return load_json(cache_file, default=[])

    if requests is None:
        logger.warning("[%s] 未安装 requests 库，跳过远程抓取", pid)
        return load_json(cache_file, default=[])

    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; SocialModelingRadar/1.0; +https://github.com/)",
        "Accept": "application/json, text/plain, */*",
    }
    headers.update(platform_cfg.get("headers") or {})

    for attempt in range(1, 4):
        try:
            resp = requests.request(
                method=platform_cfg.get("method", "GET"),
                url=api_url,
                headers=headers,
                timeout=20,
            )
            resp.raise_for_status()
            raw_items = extract_items_from_payload(resp.json())
            mapped = []
            for raw in raw_items:
                item = map_raw_record(raw, platform_cfg, rules)
                if item:
                    mapped.append(item)
            if mapped:
                save_json(cache_file, mapped)
                logger.info("[%s] 成功抓取并过滤出 %d 条社会可报赛事", pid, len(mapped))
                return mapped
            logger.warning("[%s] 接口返回空列表，降级沿用历史缓存", pid)
            return load_json(cache_file, default=[])
        except Exception as exc:
            logger.warning("[%s] 第 %d 次抓取失败: %s", pid, attempt, exc)
            time.sleep(2 ** attempt)

    logger.error("[%s] 连续失败，降级沿用历史缓存 %s", pid, cache_file.name)
    return load_json(cache_file, default=[])


def merge_and_deduplicate(
    seed_items: list[dict[str, Any]],
    fetched_items: list[dict[str, Any]],
    today: datetime,
) -> list[dict[str, Any]]:
    """合并人工 Seed 与自动抓取结果，Seed 优先级最高，按 URL 与标题去重。"""
    merged: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()

    for source_list in (seed_items, fetched_items):
        for item in source_list:
            norm_u = normalize_url(item.get("url", ""))
            norm_t = normalize_title(item.get("title", ""))
            if (norm_u and norm_u in seen_urls) or (norm_t and norm_t in seen_titles):
                continue
            record = dict(item)
            record["status"] = compute_status(record, today)
            merged.append(record)
            if norm_u:
                seen_urls.add(norm_u)
            if norm_t:
                seen_titles.add(norm_t)

    status_rank = {"正在报名": 0, "即将开始": 1, "往年常设": 2}
    merged.sort(key=lambda x: (status_rank.get(x.get("status", ""), 9), x.get("sort_deadline", "9999-12-31")))
    return merged


def sync_embedded_html(payload: dict[str, Any]) -> None:
    """若 index.html 存在标记区块，同步内嵌最新 JSON，确保离线打开也是最新数据。"""
    if not INDEX_HTML_PATH.exists():
        return
    html = INDEX_HTML_PATH.read_text(encoding="utf-8")
    start_marker = "/* __EMBEDDED_DATA_START__ */"
    end_marker = "/* __EMBEDDED_DATA_END__ */"
    if start_marker in html and end_marker in html:
        serialized = json.dumps(payload, ensure_ascii=False, indent=2)
        new_block = f"{start_marker}\nconst EMBEDDED_DATA = {serialized};\n{end_marker}"
        pattern = re.compile(re.escape(start_marker) + r".*?" + re.escape(end_marker), re.S)
        INDEX_HTML_PATH.write_text(pattern.sub(lambda _: new_block, html), encoding="utf-8")
        logger.info("已同步更新 index.html 内嵌离线数据")


def main() -> None:
    today = datetime.now(BEIJING_TZ)
    cfg = load_json(CONFIG_PATH, default={})
    seed = load_json(SEED_PATH, default={"meta": {}, "competitions": [], "excluded_student_only": []})
    rules = cfg.get("eligibility_rules", {})

    fetched_all: list[dict[str, Any]] = []
    for platform_cfg in cfg.get("platforms", []):
        fetched_all.extend(fetch_platform(platform_cfg, rules))

    merged_competitions = merge_and_deduplicate(seed.get("competitions", []), fetched_all, today)
    output_payload = {
        "meta": {
            "updated_at": today.strftime("%Y-%m-%d %H:%M (UTC+8)"),
            "benchmark_date": today.strftime("%Y-%m-%d"),
            "total_competitions": len(merged_competitions),
            "total_excluded": len(seed.get("excluded_student_only", [])),
            "note": seed.get("meta", {}).get("note", ""),
        },
        "competitions": merged_competitions,
        "excluded_student_only": seed.get("excluded_student_only", []),
    }

    save_json(OUTPUT_PATH, output_payload)
    sync_embedded_html(output_payload)
    logger.info(
        "构建完成：输出 %d 条社会可报赛事 + %d 条避坑清单 -> %s",
        len(merged_competitions),
        len(output_payload["excluded_student_only"]),
        OUTPUT_PATH,
    )


if __name__ == "__main__":
    main()
