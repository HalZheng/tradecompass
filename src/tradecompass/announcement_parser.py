# SPDX-License-Identifier: MIT
"""Local fund-announcement PDF/HTML text extraction and candidate fields."""

from __future__ import annotations

import hashlib
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from .corporate_actions import CORPORATE_ACTION_FIELDS
from .io import write_csv_rows, write_json

CANDIDATE_META_FIELDS = [
    "source_file",
    "source_type",
    "source_name",
    "source_url",
    "source_sha256",
    "status",
    "confidence",
    "missing_fields",
    "parser_notes",
]
CANDIDATE_FIELDS = CANDIDATE_META_FIELDS + CORPORATE_ACTION_FIELDS
CN_DIGITS = {
    "〇": "0",
    "零": "0",
    "一": "1",
    "二": "2",
    "三": "3",
    "四": "4",
    "五": "5",
    "六": "6",
    "七": "7",
    "八": "8",
    "九": "9",
}
DATE_TOKEN = (
    r"[0-9二〇零一二三四五六七八九十]{4,12}"
    r"[年\-/][0-9一二三四五六七八九十]{1,3}"
    r"[月\-/][0-9一二三四五六七八九十]{1,3}日?"
)


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in {"script", "style"}:
            self.skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in {"script", "style"} and self.skip_depth > 0:
            self.skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self.skip_depth == 0 and data.strip():
            self.parts.append(data.strip())


def _html_text(path: Path) -> str:
    parser = _TextExtractor()
    parser.feed(path.read_text(encoding="utf-8", errors="ignore"))
    return " ".join(parser.parts)


def _pdf_text(path: Path) -> str:
    try:
        import pdfplumber
    except ImportError as exc:
        raise RuntimeError(
            "PDF text extraction requires the optional 'announcements' extra: "
            "pip install -e '.[announcements]'"
        ) from exc
    pages: list[str] = []
    with pdfplumber.open(path) as document:
        for page in document.pages:
            pages.append(page.extract_text() or "")
    return " ".join(pages)


def _load_source(path: Path) -> tuple[str, str, str]:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        text = _pdf_text(path)
        source_type = "pdf"
    elif suffix in {".html", ".htm"}:
        text = _html_text(path)
        source_type = "html"
    elif suffix == ".txt":
        text = path.read_text(encoding="utf-8", errors="ignore")
        source_type = "text"
    else:
        raise ValueError(f"unsupported announcement file type: {suffix}")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return text, source_type, digest


def _cn_int(value: str) -> int | None:
    value = value.strip()
    if not value:
        return None
    if "十" in value:
        left, right = value.split("十", 1)
        tens = 1 if not left else int("".join(CN_DIGITS.get(ch, "") for ch in left) or "1")
        ones = 0 if not right else int("".join(CN_DIGITS.get(ch, "") for ch in right) or "0")
        return tens * 10 + ones
    digits = "".join(CN_DIGITS.get(ch, ch) for ch in value)
    return int(digits) if digits.isdigit() else None


def _normalize_date(segment: str) -> str | None:
    match = re.search(
        r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})", segment
    )
    if match:
        return f"{int(match.group(1)):04d}-{int(match.group(2)):02d}-{int(match.group(3)):02d}"
    match = re.search(
        r"([二〇零一二三四五六七八九]{4})年"
        r"([一二三四五六七八九十]{1,3})月"
        r"([一二三四五六七八九十]{1,3})日",
        segment,
    )
    if match:
        year = _cn_int(match.group(1))
        month = _cn_int(match.group(2))
        day = _cn_int(match.group(3))
        if year and month and day:
            return f"{year:04d}-{month:02d}-{day:02d}"
    return None


def _date_after_label(text: str, labels: list[str]) -> str | None:
    for label in labels:
        pattern = re.compile(re.escape(label) + r"[^0-9二〇零一二三四五六七八九十]{0,16}")
        for match in pattern.finditer(text):
            segment = text[match.end():match.end() + 48]
            normalized = _normalize_date(segment)
            if normalized:
                return normalized
    return None


def _date_after_prefix(text: str, pattern: str) -> str | None:
    match = re.search(pattern, text)
    if not match:
        return None
    return _normalize_date(match.group(1))


def _number(text: str, patterns: list[str]) -> float | None:
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return float(match.group(1))
    return None


def _symbol(text: str) -> str | None:
    patterns = [
        r"基金主代码\s*[:：]?\s*(\d{6})",
        r"二级市场交易代码\s*[:：]?\s*(\d{6})",
        r"证券代码\s*[:：]?\s*(\d{6})",
        r"基金代码\s*[:：]?\s*(\d{6})",
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return match.group(1)
    return None


def _announcement_date(text: str) -> str | None:
    return _date_after_label(text, ["公告送出日期", "公告日期", "发布时间"])


def _cash_dividend_fields(text: str) -> tuple[dict[str, str], list[str]]:
    fields: dict[str, str] = {}
    notes: list[str] = []
    fields["record_date"] = _date_after_label(text, ["权益登记日"]) or ""
    fields["ex_date"] = _date_after_label(text, ["除息日"]) or ""
    fields["cash_payment_date"] = _date_after_label(text, ["现金红利发放日"]) or ""
    per_ten = _number(text, [
        r"本次分红方案（?单位：?元/10份基金份额）?\s*(\d+(?:\.\d+)?)",
        r"分红方案[^0-9]{0,80}?(\d+(?:\.\d+)?)\s*元?\s*/\s*10\s*份",
        r"分红方案[^0-9]{0,40}?元\s*/?\s*10\s*份[^0-9]{0,40}?(\d+(?:\.\d+)?)",
        r"每\s*10\s*份[^0-9]{0,50}?(\d+(?:\.\d+)?)\s*元",
    ])
    if per_ten is not None:
        fields["cash_per_share"] = str(round(per_ten / 10.0, 10))
        notes.append("公告元/10份已换算为 cash_per_share=元/份")
    else:
        fields["cash_per_share"] = ""
    return fields, notes


def _prelisting_conversion_fields(text: str) -> tuple[dict[str, str], list[str]]:
    fields: dict[str, str] = {}
    notes: list[str] = []
    fields["conversion_date"] = _date_after_prefix(
        text,
        r"确定\s*(" + DATE_TOKEN + r")[^。]{0,40}折算日",
    ) or _date_after_label(text, ["折算日"]) or ""
    fields["registration_date"] = _date_after_prefix(
        text,
        r"于\s*(" + DATE_TOKEN + r")[^。]{0,30}变更登记",
    ) or _date_after_label(text, ["变更登记日"]) or ""
    fields["listing_date"] = _date_after_label(
        text, ["上市交易日期", "上市日期", "上市日"]
    ) or ""
    ratio = _number(text, [
        r"折算比例为?\s*(\d+(?:\.\d+)?)",
        r"折算比例\s*[:：]\s*(\d+(?:\.\d+)?)",
    ])
    nav_before = _number(text, [r"折算前基金份额净值为?\s*(\d+(?:\.\d+)?)"])
    nav_after = _number(text, [r"折算后基金份额净值为?\s*(\d+(?:\.\d+)?)"])
    fields["ratio_new_per_old"] = str(ratio) if ratio is not None else ""
    fields["nav_before"] = str(nav_before) if nav_before is not None else ""
    fields["nav_after"] = str(nav_after) if nav_after is not None else ""
    notes.append("上市日可能来自另一份上市交易公告书，缺失时不补造")
    return fields, notes


def _in_life_conversion_fields(text: str) -> tuple[dict[str, str], list[str]]:
    fields: dict[str, str] = {}
    notes: list[str] = []
    fields["effective_date"] = _date_after_label(
        text, ["份额拆分日", "拆分日", "折算日"]
    ) or ""
    ratio: float | None = None
    split_match = re.search(r"按\s*1\s*[:：]\s*(\d+(?:\.\d+)?)\s*的拆分比例", text)
    if split_match:
        ratio = float(split_match.group(1))
    else:
        ratio_pattern = (
            r"拆分比例\s*[:：]?\s*(\d+(?:\.\d+)?)"
            r"\s*[:：]\s*(\d+(?:\.\d+)?)"
        )
        ratio_match = re.search(ratio_pattern, text)
        if ratio_match:
            left = float(ratio_match.group(1))
            right = float(ratio_match.group(2))
            ratio = right / left if left else None
        else:
            divide_match = re.search(r"折算前份额\s*[÷/]\s*(\d+(?:\.\d+)?)", text)
            if divide_match and float(divide_match.group(1)):
                ratio = 1.0 / float(divide_match.group(1))
            else:
                multiply_match = re.search(
                    r"拆分后的基金份额数量\s*[=＝]\s*拆分前基金份额数\s*[×x*]\s*(\d+(?:\.\d+)?)",
                    text,
                )
                if multiply_match:
                    ratio = float(multiply_match.group(1))
    fields["ratio_new_per_old"] = str(ratio) if ratio is not None else ""
    if "截位法" in text:
        fields["rounding_mode"] = "truncate"
    elif "上进位" in text:
        fields["rounding_mode"] = "round_up"
    elif "精确分配" in text:
        fields["rounding_mode"] = "exact"
    else:
        fields["rounding_mode"] = ""
    fields["cash_in_lieu"] = ""
    fields["post_conversion_close"] = ""
    fields["new_shares_override"] = ""
    notes.append("现金差额与折算后参考价未自动推断，需人工确认")
    return fields, notes


def _required_fields(event_type: str) -> list[str]:
    common = ["symbol", "event_type", "announcement_date", "source_name", "source_url"]
    if event_type == "cash_dividend":
        return common + [
            "record_date",
            "ex_date",
            "cash_payment_date",
            "cash_per_share",
        ]
    if event_type == "share_conversion":
        return common + [
            "conversion_date",
            "registration_date",
            "listing_date",
            "ratio_new_per_old",
            "nav_before",
            "nav_after",
        ]
    return common + [
        "effective_date",
        "ratio_new_per_old",
        "rounding_mode",
        "cash_in_lieu",
    ]


def parse_announcement_file(
    path: str | Path,
    *,
    source_name: str,
    source_url: str,
    symbol_override: str | None = None,
) -> dict[str, Any]:
    source_path = Path(path)
    text, source_type, source_sha256 = _load_source(source_path)
    text = re.sub(r"\s+", " ", text)
    candidate: dict[str, Any] = {field: "" for field in CANDIDATE_FIELDS}
    candidate.update({
        "source_file": source_path.name,
        "source_type": source_type,
        "source_name": source_name,
        "source_url": source_url,
        "source_sha256": source_sha256,
        "symbol": symbol_override or _symbol(text) or "",
        "announcement_date": _announcement_date(text) or "",
        "notes": "",
        "parser_notes": "",
    })
    notes = ["本地文本抽取，不含 OCR；需人工核对公告原文"]
    if "分红方案" in text and "权益登记日" in text and "除息日" in text:
        event_type = "cash_dividend"
        fields, extra_notes = _cash_dividend_fields(text)
    elif "份额拆分" in text and "拆分比例" in text:
        event_type = "in_life_conversion"
        fields, extra_notes = _in_life_conversion_fields(text)
    elif "基金份额折算" in text and "折算比例" in text:
        event_type = "share_conversion"
        fields, extra_notes = _prelisting_conversion_fields(text)
    else:
        event_type = "unsupported"
        fields = {}
        extra_notes = ["未识别为现金分红、上市前折算或存续期拆分公告"]
    candidate["event_type"] = event_type
    candidate.update(fields)
    notes.extend(extra_notes)
    if event_type == "unsupported":
        candidate["status"] = "unsupported"
        candidate["confidence"] = 0.0
        candidate["missing_fields"] = "event_type"
    else:
        required = _required_fields(event_type)
        missing = [field for field in required if not str(candidate.get(field, "")).strip()]
        confidence = (len(required) - len(missing)) / len(required)
        candidate["status"] = "complete" if not missing else "incomplete"
        candidate["confidence"] = round(confidence, 4)
        candidate["missing_fields"] = "|".join(missing)
        if missing:
            notes.append("缺失字段不得自动补造")
    candidate["parser_notes"] = " | ".join(notes)
    return candidate


def write_candidate_outputs(
    candidates: list[dict[str, Any]],
    out_dir: str | Path,
) -> list[Path]:
    target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    csv_path = target_dir / "announcement-candidates.csv"
    json_path = target_dir / "announcement-candidates.json"
    write_csv_rows(csv_path, candidates, CANDIDATE_FIELDS)
    write_json(json_path, {
        "schema_version": "0.1",
        "candidate_count": len(candidates),
        "candidates": candidates,
    })
    return [csv_path, json_path]
