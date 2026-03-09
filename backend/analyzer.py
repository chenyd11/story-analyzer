"""
短篇小说核心分析引擎
负责：文件读取、模块分割、字数统计
"""

import re
import os
import chardet
from docx import Document


# ═══════════════ 文件读取 ═══════════════

def read_file(file_path: str = None, file_bytes: bytes = None, file_name: str = None) -> str:
    if file_path:
        file_name = os.path.basename(file_path)
        with open(file_path, "rb") as f:
            file_bytes = f.read()
    if file_name is None:
        raise ValueError("必须提供 file_name")

    ext = os.path.splitext(file_name)[1].lower()
    if ext == ".docx":
        return _read_docx(file_bytes)
    elif ext in (".txt", ".text", ".md"):
        return _read_text(file_bytes)
    else:
        raise ValueError(f"不支持的文件格式: {ext}，目前支持 .txt 和 .docx")


def _read_docx(data: bytes) -> str:
    import io
    doc = Document(io.BytesIO(data))
    return "\n".join(p.text for p in doc.paragraphs)


def _read_text(data: bytes) -> str:
    detected = chardet.detect(data)
    encoding = detected.get("encoding", "utf-8") or "utf-8"
    return data.decode(encoding, errors="replace")


# ═══════════════ 字数统计 ═══════════════

def count_words(text: str) -> dict:
    chinese_chars = len(re.findall(r"[\u4e00-\u9fff]", text))
    total_no_space = len(re.sub(r"\s", "", text))
    total_with_space = len(text)
    return {
        "chinese_chars": chinese_chars,
        "total_chars": total_no_space,
        "total_chars_with_space": total_with_space,
    }


# ═══════════════ 模块分割（增强版） ═══════════════

_CN_NUM_MAP = {
    "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
    "十一": 11, "十二": 12, "十三": 13, "十四": 14, "十五": 15,
    "十六": 16, "十七": 17, "十八": 18, "十九": 19, "二十": 20,
}

# ── 章节标记正则 ──

# 1) 阿拉伯数字独占一行: "1"  "2."  "3、"
_PAT_ARAB = re.compile(r"^\s*(\d+)\s*[.、．]?\s*$")

# 2) 中文数字独占一行: "一"  "二、"  "三."
_PAT_CN = re.compile(r"^\s*([一二三四五六七八九十]+)\s*[、.．]?\s*$")

# 3) 第X章/节/回/部: "第一章"  "第3章 归来"  "第二节——转折"
_PAT_CHAPTER = re.compile(
    r"^\s*第\s*([一二三四五六七八九十百千\d]+)\s*[章节回部]\s*[：:——\-\s]?\s*(.*)$"
)

# 4) 带括号的章节号: 【第1章】 【1】 [第一章] （第3章）
_PAT_BRACKET = re.compile(
    r"^\s*[【\[（(]\s*第?\s*([一二三四五六七八九十百千\d]+)\s*[章节回部]?\s*[】\]）)]\s*[：:——\-\s]?\s*(.*)$"
)

# 5) 阿拉伯数字带标题同行: "1、归来"  "2.暗流"  "3 转折"  "1：开端"
_PAT_ARAB_TITLE = re.compile(
    r"^\s*(\d+)\s*[.、．：:]\s*(.+)$"
)

# 6) "Chapter X" 英文章节号
_PAT_EN_CHAPTER = re.compile(
    r"^\s*[Cc]hapter\s+(\d+)\s*[：:——\-\s]?\s*(.*)$"
)

# 7) 纯分隔线样式 + 数字: "---1---"  "——2——"  "*** 3 ***"
_PAT_DECORATED = re.compile(
    r"^\s*[-—*=_]{2,}\s*(\d+)\s*[-—*=_]{2,}\s*$"
)

# ── 元数据/文档信息检测 ──

_META_KEYWORDS = re.compile(
    r"(作者[：:]|简介[：:]|平台[：:]|来源[：:]|字数[：:]|标签[：:]|"
    r"分类[：:]|类型[：:]|状态[：:]|更新[：:]|出版[：:]|"
    r"书名[：:]|小说名[：:]|文案[：:]|备注[：:])"
)

_PLATFORM_KEYWORDS = re.compile(
    r"(黑岩|番茄小说|起点中文|晋江文学|飞卢|纵横中文|七猫|"
    r"抖音故事|快手|小红书|公众号|微信号|豆瓣|知乎|"
    r"故事会|阅文|咪咕|掌阅|QQ阅读|书旗|喜马拉雅)"
)


def _parse_cn_num(s: str) -> int | None:
    """中文数字或阿拉伯数字字符串 → int"""
    if s in _CN_NUM_MAP:
        return _CN_NUM_MAP[s]
    try:
        return int(s)
    except ValueError:
        return None


def _find_section_markers(lines: list[str]) -> list[tuple]:
    """
    扫描全文，返回所有章节标记 [(line_idx, section_num, display_title), ...]
    display_title 用于展示（如 "第一章 归来"）
    """
    markers = []

    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue

        # 第X章/节/回（优先级最高，避免被数字模式误匹配）
        m = _PAT_CHAPTER.match(stripped)
        if m:
            num = _parse_cn_num(m.group(1))
            chapter_title = m.group(2).strip() or None
            if num is not None:
                markers.append((i, num, chapter_title))
                continue

        # 【第1章】 [第一章] （第3章）
        m = _PAT_BRACKET.match(stripped)
        if m:
            num = _parse_cn_num(m.group(1))
            chapter_title = m.group(2).strip() or None
            if num is not None:
                markers.append((i, num, chapter_title))
                continue

        # Chapter X
        m = _PAT_EN_CHAPTER.match(stripped)
        if m:
            num = int(m.group(1))
            chapter_title = m.group(2).strip() or None
            markers.append((i, num, chapter_title))
            continue

        # ---1--- 装饰分隔符
        m = _PAT_DECORATED.match(stripped)
        if m:
            markers.append((i, int(m.group(1)), None))
            continue

        # 纯阿拉伯数字独占一行
        m = _PAT_ARAB.match(stripped)
        if m:
            markers.append((i, int(m.group(1)), None))
            continue

        # 纯中文数字独占一行
        m = _PAT_CN.match(stripped)
        if m:
            num = _parse_cn_num(m.group(1))
            if num is not None:
                markers.append((i, num, None))
                continue

        # 阿拉伯数字带标题 "1、归来"（放最后，避免误匹配对话等短行）
        m = _PAT_ARAB_TITLE.match(stripped)
        if m:
            num = int(m.group(1))
            title = m.group(2).strip()
            if num <= 50 and len(title) <= 20:
                markers.append((i, num, title))
                continue

    return markers


def _validate_markers(markers: list[tuple]) -> list[tuple]:
    """
    过滤掉明显不合理的标记。
    规则：标记的编号应大致递增，跳跃不应超过 5。
    """
    if not markers:
        return markers

    valid = [markers[0]]
    for m in markers[1:]:
        prev_num = valid[-1][1]
        curr_num = m[1]
        gap = curr_num - prev_num
        if 0 < gap <= 5:
            valid.append(m)
        elif gap == 0:
            pass
        elif gap < 0:
            pass
        else:
            pass

    return valid


def _is_metadata_line(line: str) -> bool:
    """判断单行是否为元数据（作者、平台、简介等）"""
    s = line.strip()
    if not s:
        return True
    if _META_KEYWORDS.search(s):
        return True
    if _PLATFORM_KEYWORDS.search(s):
        return True
    return False


def _classify_pre_content(text: str) -> tuple[str, str]:
    """
    判断第一个章节标记之前的文本是「文档信息」还是「导语」。
    返回 (type, text):
      ("metadata", original) - 标题/作者/平台等文档信息
      ("intro", narrative)   - 真正的故事导语/引言
      ("empty", "")          - 无内容
    """
    stripped = text.strip()
    if not stripped:
        return "empty", ""

    lines = [l.strip() for l in stripped.split("\n") if l.strip()]

    # 把元数据行和内容行分开
    narrative_lines = []
    for line in lines:
        if _is_metadata_line(line):
            continue
        narrative_lines.append(line)

    narrative_text = "\n".join(narrative_lines).strip()
    chinese_count = len(re.findall(r"[\u4e00-\u9fff]", narrative_text))
    sentence_endings = len(re.findall(r"[。！？]", narrative_text))

    # 判断标准：
    # - 如果去掉元数据后，剩余中文 < 80 字且完整句子 < 2 个 → 是文档信息
    # - 否则 → 是真正的导语（有实质叙事内容）
    if chinese_count < 80 or sentence_endings < 2:
        return "metadata", stripped
    return "intro", stripped


def split_modules(text: str) -> list[dict]:
    """
    将全文按章节标记分割为模块。支持：
    - 阿拉伯数字 (1, 2, 3)
    - 中文数字 (一, 二, 三)
    - 第X章/节/回 (第一章, 第2章, 第三回)
    - 混合编号 (第一章 → 2 → 3 → 4)
    - 智能识别文档信息 vs 真正导语
    """
    lines = text.split("\n")
    markers = _find_section_markers(lines)
    markers = _validate_markers(markers)

    # 没有找到任何标记 → 整篇当一个模块
    if not markers:
        content = text.strip()
        return [{
            "module_id": "全文",
            "title": "全文（未检测到分段标记）",
            "content": content,
            "word_count": count_words(content),
        }]

    modules = []

    # ── 处理第一个标记之前的内容 ──
    first_marker_line = markers[0][0]
    pre_text = "\n".join(lines[:first_marker_line]).strip()

    if pre_text:
        pre_type, pre_content = _classify_pre_content(pre_text)
        if pre_type == "intro":
            modules.append({
                "module_id": "导语",
                "title": "导语 / 引言",
                "content": pre_content,
                "word_count": count_words(pre_content),
            })
        elif pre_type == "metadata":
            modules.append({
                "module_id": "文档信息",
                "title": "文档信息",
                "content": pre_content,
                "word_count": count_words(pre_content),
            })
        # "empty" → 不创建模块

    # ── 处理各章节 ──
    for idx, (line_i, sec_num, chapter_title) in enumerate(markers):
        end_line = markers[idx + 1][0] if idx + 1 < len(markers) else len(lines)
        content = "\n".join(lines[line_i + 1: end_line]).strip()

        original_marker = lines[line_i].strip()
        if chapter_title:
            title = f"第{sec_num}章 · {chapter_title}"
        else:
            title = f"第{sec_num}章"

        modules.append({
            "module_id": str(sec_num),
            "title": title,
            "original_marker": original_marker,
            "content": content,
            "word_count": count_words(content),
        })

    return modules


# ═══════════════ 主入口 ═══════════════

def analyze(text: str) -> dict:
    total_wc = count_words(text)
    modules = split_modules(text)
    return {
        "full_text": text,
        "total_word_count": total_wc,
        "modules": modules,
    }
