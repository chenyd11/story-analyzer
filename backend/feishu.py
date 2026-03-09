"""
飞书文档 API 集成
使用飞书开放平台 API 创建在线文档并写入分析内容

配置步骤：
1. 前往 https://open.feishu.cn/ 创建企业自建应用
2. 在「权限管理」中开通:
   - docx:document:create (创建文档)
   - docx:document (读写文档内容)
3. 发布应用并获取 app_id 和 app_secret
4. 在本工具设置中填入 app_id 和 app_secret
"""

import httpx

BASE = "https://open.feishu.cn/open-apis"


def _get_tenant_token(app_id: str, app_secret: str) -> str:
    resp = httpx.post(
        f"{BASE}/auth/v3/tenant_access_token/internal",
        json={"app_id": app_id, "app_secret": app_secret},
        timeout=15,
    )
    data = resp.json()
    if data.get("code") != 0:
        raise Exception(f"飞书认证失败: {data.get('msg', resp.text)}")
    return data["tenant_access_token"]


def _headers(token: str):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def _text_el(text: str, bold=False, color=None):
    """构建一个 text_run 元素"""
    el = {"text_run": {"content": text}}
    style = {}
    if bold:
        style["bold"] = True
    if color:
        style["text_color"] = color
    if style:
        el["text_run"]["text_element_style"] = style
    return el


def _text_block(block_type, elements, level=None):
    """构建文本类 block"""
    block = {
        "block_type": _block_type_id(block_type),
        block_type: {"elements": elements},
    }
    if level is not None and block_type == "heading":
        block["heading"] = {"elements": elements, "level": level}
        block["block_type"] = _block_type_id("heading")
    return block


# 飞书 block_type 数字映射
_TYPE_MAP = {
    "text": 2,
    "heading": 4,
    "bullet": 12,
    "ordered": 13,
    "divider": 22,
    "callout": 19,
}

def _block_type_id(name):
    return _TYPE_MAP.get(name, 2)


def _heading_block(text, level=2):
    return {
        "block_type": 4,
        "heading": {
            "elements": [_text_el(text, bold=True)],
            "level": level,
        },
    }


def _para_block(text, bold=False, color=None):
    return {
        "block_type": 2,
        "text": {"elements": [_text_el(text, bold=bold, color=color)]},
    }


def _bullet_block(text):
    return {
        "block_type": 12,
        "bullet": {"elements": [_text_el(text)]},
    }


def _divider_block():
    return {"block_type": 22, "divider": {}}


def _build_blocks(data: dict) -> list:
    """根据分析数据构建飞书文档 block 列表"""
    blocks = []

    # 概览
    blocks.append(_heading_block("概览", 1))
    twc = data.get("total_word_count", {})
    modules = data.get("modules", [])
    ms_list = data.get("module_summaries", [])

    total_sup = sum(len(m.get("rhythm", {}).get("suppressions", [])) for m in ms_list)
    total_imp = sum(len(m.get("rhythm", {}).get("improvements", [])) for m in ms_list)
    emo = f"{total_sup / total_imp:.1f}" if total_imp > 0 else ("\u221e" if total_sup > 0 else "0")

    blocks.append(_bullet_block(f"总字数（中文）：{twc.get('chinese_chars', 0):,}"))
    blocks.append(_bullet_block(f"模块数：{len(modules)}"))
    blocks.append(_bullet_block(f"打压总次数：{total_sup}"))
    blocks.append(_bullet_block(f"好转总次数：{total_imp}"))
    blocks.append(_bullet_block(f"情绪系数：{emo}（系数越大，情绪释放越强烈）"))

    blocks.append(_divider_block())

    # 核心总结
    blocks.append(_heading_block("核心内容总结（人物关系 + 冲突）", 1))
    core = data.get("core_summary", "")
    for line in core.split("\n"):
        s = line.strip()
        if not s or s == "---":
            continue
        if s.startswith("### "):
            blocks.append(_heading_block(s[4:], 3))
        elif s.startswith("## "):
            blocks.append(_heading_block(s[3:], 2))
        elif s.startswith("# "):
            blocks.append(_heading_block(s[2:], 2))
        elif s.startswith("- "):
            blocks.append(_bullet_block(s[2:]))
        else:
            blocks.append(_para_block(s))

    blocks.append(_divider_block())

    # 模块分析
    blocks.append(_heading_block("模块分析", 1))
    rhythm_map = {m.get("module_id"): m for m in ms_list}

    for mod in modules:
        mid = mod.get("module_id", "")
        chars = mod.get("word_count", mod).get("chinese_chars", mod.get("chinese_chars", 0))
        title_text = mod.get("title", f"第 {mid} 部分")

        blocks.append(_heading_block(f"{title_text}（{chars:,} 字）", 2))

        ms = rhythm_map.get(mid, {})
        rhythm = ms.get("rhythm", {})

        if ms.get("summary"):
            blocks.append(_para_block(f"梗概：{ms['summary']}"))

        if rhythm.get("overall_trend"):
            blocks.append(_para_block(
                f"整体走向：{rhythm['overall_trend']} — {rhythm.get('overall_summary', '')}",
                bold=True,
            ))

        sups = rhythm.get("suppressions", [])
        if sups:
            blocks.append(_para_block(f"▼ 打压事件（{len(sups)} 次）", bold=True, color=5))
            for i, s in enumerate(sups):
                blocks.append(_bullet_block(
                    f"#{i+1} [{s.get('source', '?')}] {s.get('content', '')} → {s.get('impact', '')}"
                ))

        imps = rhythm.get("improvements", [])
        if imps:
            blocks.append(_para_block(f"▲ 好转事件（{len(imps)} 次）", bold=True, color=3))
            for i, s in enumerate(imps):
                blocks.append(_bullet_block(
                    f"#{i+1} [{s.get('source', '?')}] {s.get('content', '')} → {s.get('impact', '')}"
                ))

        blocks.append(_divider_block())

    return blocks


def create_feishu_doc(app_id: str, app_secret: str, data: dict, folder_token: str | None = None) -> dict:
    """
    在飞书中创建文档并写入分析内容。
    返回 {"document_id": "...", "url": "..."}
    """
    token = _get_tenant_token(app_id, app_secret)
    h = _headers(token)

    # 1) 创建文档
    title = f"{data.get('filename', '小说')} — 分析报告"
    create_body = {"title": title}
    if folder_token:
        create_body["folder_token"] = folder_token

    resp = httpx.post(f"{BASE}/docx/v1/documents", json=create_body, headers=h, timeout=15)
    resp_data = resp.json()
    if resp_data.get("code") != 0:
        raise Exception(f"创建文档失败: {resp_data.get('msg', resp.text)}")

    doc_info = resp_data["data"]["document"]
    document_id = doc_info["document_id"]

    # 2) 构建 blocks
    blocks = _build_blocks(data)

    # 3) 批量写入（飞书限制每次 50 个 block）
    for i in range(0, len(blocks), 50):
        batch = blocks[i:i+50]
        body = {"children": batch, "index": -1}
        resp = httpx.post(
            f"{BASE}/docx/v1/documents/{document_id}/blocks/{document_id}/children",
            json=body, headers=h, timeout=30,
        )
        r = resp.json()
        if r.get("code") != 0:
            raise Exception(f"写入内容失败(batch {i}): {r.get('msg', resp.text)}")

    url = f"https://feishu.cn/docx/{document_id}"
    return {"document_id": document_id, "url": url}
