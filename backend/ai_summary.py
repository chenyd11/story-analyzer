"""
AI 摘要生成模块 — 结构化输出版本
节奏分析（打压/好转）改为 JSON 结构化输出，供前端直接使用
"""

import json
import re
from openai import OpenAI
import anthropic


# ──────────── 提供商映射 ────────────

PROVIDER_MAP = {
    "OpenAI": {"type": "openai", "base_url": None},
    "Claude":  {"type": "anthropic", "base_url": None},
    "Gemini":  {"type": "openai", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai"},
    "Kimi":    {"type": "openai", "base_url": "https://api.moonshot.cn/v1"},
    "DeepSeek":{"type": "openai", "base_url": "https://api.deepseek.com"},
}


def resolve_provider(provider: str, custom_base_url: str | None = None):
    if provider in PROVIDER_MAP:
        cfg = PROVIDER_MAP[provider]
        return cfg["type"], cfg["base_url"]
    return "openai", custom_base_url or None


def _parse_json_lenient(text):
    """Parse JSON with tolerance for truncation and trailing commas."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    cleaned = re.sub(r',\s*([}\]])', r'\1', text)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    # Try to fix truncated JSON by closing open brackets
    fixed = cleaned.rstrip()
    open_braces = fixed.count('{') - fixed.count('}')
    open_brackets = fixed.count('[') - fixed.count(']')
    if fixed.endswith(','):
        fixed = fixed[:-1]
    # Remove trailing incomplete string/value
    for _ in range(3):
        try:
            fixed += ']' * open_brackets + '}' * open_braces
            return json.loads(fixed)
        except json.JSONDecodeError:
            # Strip back to last complete item
            last_brace = max(fixed.rfind('}'), fixed.rfind(']'))
            if last_brace > 0:
                fixed = fixed[:last_brace + 1]
                open_braces = fixed.count('{') - fixed.count('}')
                open_brackets = fixed.count('[') - fixed.count(']')
            else:
                break
    raise ValueError(f"无法解析 AI 返回的 JSON（长度 {len(text)} 字符）")


# ──────────── LLM 调用 ────────────

def _call_llm(
    messages: list[dict],
    api_key: str,
    model: str,
    provider_type: str = "openai",
    base_url: str | None = None,
    max_tokens: int = 4096,
    temperature: float = 0.3,
) -> str:
    if provider_type == "anthropic":
        return _call_anthropic(messages, api_key, model, max_tokens, temperature)
    return _call_openai(messages, api_key, model, base_url, max_tokens, temperature)


def _call_openai(messages, api_key, model, base_url, max_tokens, temperature):
    kwargs = {"api_key": api_key}
    if base_url:
        kwargs["base_url"] = base_url
    client = OpenAI(**kwargs)
    resp = client.chat.completions.create(
        model=model, messages=messages,
        temperature=temperature, max_tokens=max_tokens,
    )
    if resp.choices[0].finish_reason == "length":
        print(f"[WARN] OpenAI response truncated (max_tokens={max_tokens}), output may be incomplete")
    return resp.choices[0].message.content


def _call_anthropic(messages, api_key, model, max_tokens, temperature):
    client = anthropic.Anthropic(api_key=api_key)
    system_msg = ""
    user_messages = []
    for m in messages:
        if m["role"] == "system":
            system_msg = m["content"]
        else:
            user_messages.append(m)
    resp = client.messages.create(
        model=model, max_tokens=max_tokens, temperature=temperature,
        system=system_msg, messages=user_messages,
    )
    if resp.stop_reason == "max_tokens":
        print(f"[WARN] Anthropic response truncated (max_tokens={max_tokens}), output may be incomplete")
    return resp.content[0].text


def _stream_llm(messages, api_key, model, provider_type="openai",
                base_url=None, max_tokens=8192, temperature=0.7):
    if provider_type == "anthropic":
        yield from _stream_anthropic(messages, api_key, model, max_tokens, temperature)
    else:
        yield from _stream_openai(messages, api_key, model, base_url, max_tokens, temperature)


def _stream_openai(messages, api_key, model, base_url, max_tokens, temperature):
    kwargs = {"api_key": api_key}
    if base_url:
        kwargs["base_url"] = base_url
    client = OpenAI(**kwargs)
    stream = client.chat.completions.create(
        model=model, messages=messages,
        temperature=temperature, max_tokens=max_tokens, stream=True,
    )
    for chunk in stream:
        delta = chunk.choices[0].delta if chunk.choices else None
        if delta and delta.content:
            yield delta.content


def _stream_anthropic(messages, api_key, model, max_tokens, temperature):
    client = anthropic.Anthropic(api_key=api_key)
    system_msg = ""
    user_messages = []
    for m in messages:
        if m["role"] == "system":
            system_msg = m["content"]
        else:
            user_messages.append(m)
    with client.messages.stream(
        model=model, max_tokens=max_tokens, temperature=temperature,
        system=system_msg, messages=user_messages,
    ) as stream:
        for text in stream.text_stream:
            yield text


# ──────────── Vision LLM 调用（图片+文字） ────────────

def _call_llm_vision(
    text_prompt: str,
    image_b64: str,
    media_type: str,
    api_key: str,
    model: str,
    provider_type: str = "openai",
    base_url: str | None = None,
    system_prompt: str = "",
    max_tokens: int = 4096,
    temperature: float = 0.3,
) -> str:
    if provider_type == "anthropic":
        return _call_anthropic_vision(
            text_prompt, image_b64, media_type, api_key, model,
            system_prompt, max_tokens, temperature,
        )
    return _call_openai_vision(
        text_prompt, image_b64, media_type, api_key, model, base_url,
        system_prompt, max_tokens, temperature,
    )


def _call_openai_vision(text_prompt, image_b64, media_type, api_key, model,
                         base_url, system_prompt, max_tokens, temperature):
    kwargs = {"api_key": api_key}
    if base_url:
        kwargs["base_url"] = base_url
    client = OpenAI(**kwargs)
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({
        "role": "user",
        "content": [
            {"type": "image_url", "image_url": {"url": f"data:{media_type};base64,{image_b64}"}},
            {"type": "text", "text": text_prompt},
        ],
    })
    resp = client.chat.completions.create(
        model=model, messages=messages,
        temperature=temperature, max_tokens=max_tokens,
    )
    return resp.choices[0].message.content


def _call_anthropic_vision(text_prompt, image_b64, media_type, api_key, model,
                            system_prompt, max_tokens, temperature):
    client = anthropic.Anthropic(api_key=api_key)
    messages = [{
        "role": "user",
        "content": [
            {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": image_b64}},
            {"type": "text", "text": text_prompt},
        ],
    }]
    resp = client.messages.create(
        model=model, max_tokens=max_tokens, temperature=temperature,
        system=system_prompt or "", messages=messages,
    )
    return resp.content[0].text


# ──────────── API Key 验证 ────────────

def verify_api_key(api_key, model, provider_type, base_url):
    try:
        reply = _call_llm(
            [{"role": "user", "content": "Hi, reply OK"}],
            api_key, model, provider_type, base_url,
            max_tokens=10, temperature=0,
        )
        return True, f"OK - {reply.strip()[:30]}"
    except Exception as e:
        err = str(e)
        if "auth" in err.lower() or "api key" in err.lower() or "401" in err:
            return False, "API Key invalid"
        if "model" in err.lower() or "404" in err:
            return False, f"Model {model} not available"
        return False, f"Error: {err[:200]}"


# ──────────── Prompt 模板 ────────────

SYSTEM_PROMPT = (
    "你是一位专业的文学评论家和小说分析师。"
    "请严格按照要求的格式输出，使用中文回答。"
)

CORE_SUMMARY_PROMPT = (
    "请阅读以下短篇小说全文，按照下面的结构严格输出分析。使用 Markdown 格式。\n\n"
    "## 一句话核心冲突\n"
    "（用一句话概括整篇小说的核心冲突，格式为：「谁 + 在什么处境下 + 面对什么核心矛盾/对抗」。"
    "例如：父亲中奖五百万后，主角面对亲戚们蜂拥而来的索取和家庭内部的利益撕裂，"
    "在亲情与自保之间艰难抉择。）\n\n"
    "## 主角\n"
    "（写明主角是谁，一句话概括主角的身份和处境）\n\n"
    "## 主角周边人物关系\n"
    "以主角为中心，逐一列出与主角有关的所有重要人物。每个人物用一行，格式为：\n"
    "- **人物名/称呼**（与主角的关系）：此人在故事中的角色定位，"
    "对主角是正面（支持/帮助）还是负面（打压/对抗），用一句话说明此人对主角做了什么\n\n"
    "示例格式：\n"
    "- **母亲**（主角的母亲）：负面。中奖后率先向主角索要钱财，并联合其他亲戚施压\n"
    "- **大舅**（主角的舅舅）：负面。以长辈身份道德绑架主角，要求资助买房\n"
    "- **妻子**（主角的妻子）：正面。始终站在主角一边，支持主角断绝不合理的亲戚要求\n\n"
    "## 核心冲突展开\n"
    "- **外部冲突**：人物与人物之间、人物与环境/社会之间的对抗\n"
    "- **内部冲突**：主角内心的矛盾与挣扎\n\n"
    "## 冲突演变\n"
    "按时间线简述：冲突如何引发 → 如何激化 → 最终如何解决（或未解决）\n\n"
    "## 主题提炼\n"
    "一句话概括小说想要表达的核心主题\n\n"
    "---\n\n小说全文：\n\n{text}"
)

MODULE_SUMMARY_PROMPT = (
    "请阅读以下短篇小说的第 {module_id} 章内容，结合全文背景，"
    "写一段简洁的本章剧情梗概（150-250字）。\n\n"
    "梗概要求：\n"
    "1. 用叙事口吻概括本章的完整剧情线（谁做了什么，发生了什么结果）\n"
    "2. 包含：主要事件、涉及的人物、人物的动机、关键转折/冲突\n"
    "3. 如果有对话推动的重要情节，简要提及对话的核心内容\n"
    "4. 标注本章在整体故事中的作用（如：埋伏笔、推进冲突、制造高潮等）\n\n"
    "全文背景概要：\n{context}\n\n---\n\n"
    "第 {module_id} 章内容：\n\n{content}"
)

MODULE_RHYTHM_PROMPT = (
    "你是一位小说节奏分析师。请仔细阅读以下短篇小说的第 {module_id} 章，"
    "按时间顺序逐一列出主角经历的每个【打压】【好转】和【转折】事件。\n\n"
    "===== 打压的定义 =====\n"
    "主角遭受的、来自外部的负面事件。每一次独立的打压行为算一次。\n"
    "包括：被他人责骂/批评/嘲讽/羞辱、遭遇挫折/失败、被误解/冤枉、"
    "被孤立/排挤、遭受身体或精神伤害、被威胁/要挟、困境恶化等。\n\n"
    "===== 好转的定义（严格标准）=====\n"
    "好转必须是【外部环境发生了实际的、客观的正面改变】，而非主角单方面的心态变化或自我行动。\n\n"
    "【算好转】的例子：\n"
    "- 主角赚到了大钱/获得了经济回报\n"
    "- 有贵人/外部力量主动帮助主角\n"
    "- 真相被曝光，主角得到公正对待\n"
    "- 反派/施压者受到了惩罚\n"
    "- 原本敌对/冷漠的人主动认错、道歉、改变态度\n"
    "- 主角获得外部机会（升职、录取等）\n"
    "- 社会舆论/群体态度转向支持主角\n\n"
    "===== 转折的定义 =====\n"
    "转折是主角自发的觉醒、决定或关键行动，预示剧情走向即将发生根本性变化。\n"
    "它既不是外部打压，也不是外部好转，而是主角内在驱动的转折点。\n\n"
    "【算转折】的例子：\n"
    "- 主角内心觉醒，下定决心不再忍让（如'从今天起，我只为自己活'）\n"
    "- 主角主动采取反击行动（拉黑亲戚、拿刀威胁、报警、搬走）\n"
    "- 主角制定反击/翻盘计划\n"
    "- 主角公开撕破脸、摊牌\n"
    "- 主角揭露真相或秘密\n\n"
    "【不算转折】的例子：\n"
    "- 单纯的哭泣、沮丧等情绪反应（这只是打压的aftermath）\n"
    "- 没有明确决定或行动的内心独白\n\n"
    "===== 冲突等级（仅对打压适用）=====\n"
    "你必须根据该事件对主角的实际伤害影响范围和深度来严格区分大中小，"
    "不能全部标大！一章中通常只有1-2个大冲突，其余应为中或小。\n\n"
    "- 大冲突：直接威胁主角核心利益或生存基础的事件。"
    "例如：被逐出家门、当众羞辱导致社会性死亡、重大财产被夺、"
    "核心关系彻底破裂（如离婚/断绝关系）、人身安全受到威胁、被报警/起诉等。"
    "特征：不可逆或很难挽回，影响范围广（公开场合、涉及多人）。\n\n"
    "- 中冲突：明显伤害但主角尚能承受、不致命的事件。"
    "例如：被当面责骂/批评、被冷暴力对待、小额财物损失、"
    "被某个人排挤或孤立、遭到冤枉但尚未公开化、被威胁但未实施等。"
    "特征：有痛感但可以消化，影响范围较小（私下场合、1-2人之间）。\n\n"
    "- 小冲突：轻微不适、影响有限的事件。"
    "例如：阴阳怪气的讽刺、暗示性的挑衅、不痛不痒的嘲笑、"
    "小摩擦/口角、被忽视/被冷落片刻等。"
    "特征：主角不需要特别应对就能过去。\n\n"
    "===== 梗的识别 =====\n"
    "每个事件如果运用了某种常见的爆文「梗」（套路/桥段），请识别并标注。\n"
    "梗是可复用的叙事套路，如：明码标价、道德绑架、私车公用、替身梗、当众打脸等。\n"
    "一个事件可能对应 0-2 个梗。如果没有明确的梗，tropes_used 写空数组。\n\n"
    "{trope_ref}\n\n"
    "请严格按照以下 JSON 格式输出，不要输出任何其他内容，只输出 JSON：\n\n"
    "```json\n"
    '{{\n'
    '  "overall_trend": "打压为主 或 好转为主 或 打压与好转交织 或 持续低谷无好转",\n'
    '  "overall_summary": "一句话总结本章的整体走向",\n'
    '  "events": [\n'
    '    {{\n'
    '      "type": "打压 或 好转 或 转折",\n'
    '      "level": "大 或 中 或 小（仅打压需要，好转和转折留空）",\n'
    '      "event": "一句话描述具体发生了什么（如：婆婆当众撕毁女主的嫁妆清单）",\n'
    '      "source": "谁施加的/谁带来的（转折类写主角自己）",\n'
    '      "impact": "对主角/剧情的影响（1句话）",\n'
    '      "tropes_used": ["使用的梗名称（没有就留空数组）"]\n'
    '    }}\n'
    '  ]\n'
    '}}\n'
    "```\n\n"
    "注意：\n"
    "- events 按故事发生顺序排列\n"
    "- 有几个事件就写几条，实事求是\n"
    "- 好转的判定要非常严格，宁可少判不要多判\n"
    "- 好转和转折的 level 留空字符串\n"
    "- 转折通常出现在连续打压之后，标志主角开始反击或改变，每章最多1-2个转折\n"
    "- 梗的识别要准确，不确定的宁可不标\n\n"
    "全文背景概要：\n{context}\n\n---\n\n"
    "第 {module_id} 部分内容：\n\n{content}"
)


QUICK_SUMMARY_PROMPT = (
    "请阅读以下短篇小说全文，提取核心信息，严格按以下 JSON 格式输出，只输出 JSON：\n\n"
    "```json\n"
    '{{\n'
    '  "one_line_conflict": "一句话概括核心冲突（格式：谁+在什么处境下+面对什么核心矛盾）",\n'
    '  "protagonist": {{"name": "主角姓名或称呼", "identity": "主角的身份和处境(一句话)"}},\n'
    '  "characters": [\n'
    '    {{\n'
    '      "name": "人物姓名或称呼",\n'
    '      "relation": "与主角的关系（如母亲、妻子、舅舅、同事、邻居）",\n'
    '      "role": "打压 或 好转 或 中立",\n'
    '      "description": "此人在故事中对主角做了什么(一句话)"\n'
    '    }}\n'
    '  ],\n'
    '  "paywall": {{\n'
    '    "after_chapter": 0,\n'
    '    "hook": "付费卡点悬念——必须基于已发生的具体事件写（如：主角拿刀架在脖子上威胁舅舅，读者想知道她能否脱身）"\n'
    '  }}\n'
    '}}\n'
    "```\n\n"
    "role 的判定规则：\n"
    "- 打压：此人对主角施加了负面影响（责骂、索取、嘲讽、阻碍、伤害等）\n"
    "- 好转：此人帮助主角改善了外部处境（提供资源、主持公道、主动认错等）\n"
    "- 中立：此人对主角既无明显打压也无明显帮助\n\n"
    "paywall 的判定规则：\n"
    "- after_chapter：判断这篇小说的付费卡点设在第几章末尾。通常在冲突最激烈、悬念最大的地方断开，"
    "让读者必须付费才能继续阅读。一般在全文 30%-50% 的位置。如果文中有明确标注（如「付费点」「以下为付费内容」），"
    "直接按标注的位置。如果没有标注，根据剧情节奏判断最合适的付费卡点位置。\n"
    "- hook：必须基于付费点前最后发生的具体事件来写。描述主角正在做什么/即将做什么，读者已经知道了什么信息，"
    "接下来最想知道的结果是什么。例如：'主角拿刀架在自己脖子上威胁舅舅，读者想知道她能否脱身'，"
    "而不是空泛地写'主角的命运将如何'。\n\n"
    "注意：characters 数组按出场顺序列出所有重要人物，不要遗漏。\n\n"
    "---\n\n小说全文：\n\n{text}"
)


# ──────────── 改写相关 Prompt ────────────

REWRITE_SYSTEM = (
    "你是一位经验丰富的网络小说改写专家。你的核心改写原则如下：\n\n"
    "【原则一：结构对齐，情节创新】\n"
    "改写只需保持「打压/好转」的节奏结构一致（第几章有几次打压、几次好转），"
    "但具体打压和好转的方式必须完全不同于原文。\n"
    "错误示范：原文是「母亲去小区闹事」→ 改写也是「某人去小区闹事」。\n"
    "正确示范：原文是「母亲去小区闹事」→ 改写可以是「婆婆在家族聚会上当众羞辱」。\n"
    "改写的情节要根据新人物关系自然推导，而非逐句翻译原文情节。\n\n"
    "【原则二：世界观一致性】\n"
    "改写的所有情节必须在同一个世界观/时代背景下展开。\n"
    "如果设定是现代都市，则不能出现王爷、宫廷等古代元素。\n"
    "如果参考古代作品的人物关系，需将其完全移植到改写的世界观中。\n"
    "例如：参考红楼梦的人物关系改写成现代家庭剧，"
    "则「王爷」应替换为「家族企业董事长」，「府邸」应替换为「别墅/豪宅」。\n\n"
    "【原则三：合理性与连贯性】\n"
    "每个角色的行为动机必须在其人设范围内合理。\n"
    "前后情节之间保持因果关系的连贯。\n"
    "角色的社会身份、职业、经济条件等细节前后要一致。"
)

SUGGEST_CHARACTERS_PROMPT = (
    "根据以下小说的人物分析，设计 10 套完全不同的改写方案，供用户选择。\n\n"
    "原文人物信息：\n{characters_json}\n\n"
    "## 要求\n"
    "1. 一共 10 个方案，分为两类：\n"
    "   - 前 5 个标记为「原创」：完全虚构的全新人物关系场景\n"
    "   - 后 5 个标记为「参考」：参考真实的小说、电视剧、电影或其他文艺作品中的经典人物关系，"
    "并标注参考的作品名和类型（如小说/电视剧/电影）\n"
    "2. 每个方案的人物数量和原文保持一致\n"
    "3. 每个人物的角色功能（打压/好转/中立）保持不变\n"
    "4. 核心冲突类型不变（如原文是争财产就还是争财产，是出轨就还是出轨）\n"
    "5. 10 个方案之间要有明显差异，涵盖不同的家庭/社会/职场/古代/现代等场景\n"
    "6. 参考作品的方案要忠实于该作品中的人物关系特点，让熟悉作品的人能看出关联\n\n"
    "严格按以下 JSON 数组格式输出，只输出 JSON：\n"
    "```json\n"
    "[\n"
    '  {{\n'
    '    "scenario": "一句话描述改写后的故事背景设定",\n'
    '    "source": "原创",\n'
    '    "source_detail": "",\n'
    '    "protagonist": {{"original_name": "原主角名", "new_name": "新主角名", "new_identity": "新身份"}},\n'
    '    "mapping": [\n'
    '      {{"original_name": "原人物名", "new_name": "新人物名", "new_relation": "与主角关系", "role": "打压/好转/中立", "new_behavior": "行为简述"}}\n'
    '    ]\n'
    '  }},\n'
    '  {{\n'
    '    "scenario": "一句话描述",\n'
    '    "source": "参考",\n'
    '    "source_detail": "参考《作品名》（电视剧/电影/小说）中的XX关系",\n'
    '    "protagonist": {{"original_name": "原主角名", "new_name": "新主角名", "new_identity": "新身份"}},\n'
    '    "mapping": [...]\n'
    '  }}\n'
    "]\n"
    "```"
)

GENERATE_OUTLINE_PROMPT = (
    "根据原文分析和新人物设定，生成改写版小说的大纲。\n\n"
    "## 原文核心信息\n{original_info}\n\n"
    "## 新人物映射\n{char_mapping_text}\n\n"
    "## 要求\n"
    "1. 核心冲突类型保持不变（如争财产还是争财产，出轨还是出轨）\n"
    "2. 用新人物关系重新构建冲突，情节细节必须全新，不照搬原文的具体事件\n"
    "3. 保持原文的整体情感张力走向，但具体发生的事情要根据新人设自然推导\n"
    "4. 确保所有人物、场景、事件处于同一世界观下（如果是现代剧就全是现代元素，不能混入古代元素）\n"
    "5. 角色行为要符合其身份和关系逻辑，不能出现明显不合理的情节\n\n"
    "严格按以下 JSON 格式输出，只输出 JSON：\n"
    "```json\n"
    '{{\n'
    '  "core_conflict": "一句话概括改写版核心冲突（谁+处境+矛盾）",\n'
    '  "theme": "主题提炼（一句话）",\n'
    '  "protagonist": {{"name": "主角名称", "identity": "身份与处境"}},\n'
    '  "characters": [\n'
    '    {{"name": "人物名", "relation": "与主角关系", "role": "打压/好转/中立", "description": "在故事中做了什么"}}\n'
    '  ],\n'
    '  "conflict_arc": "冲突弧线：引发→激化→高潮→解决（2-3句话描述）"\n'
    '}}\n'
    "```"
)

GENERATE_CHAPTER_OUTLINES_PROMPT = (
    "根据确认的大纲和原文各模块节奏数据，为每章生成详细章纲。\n\n"
    "## 已确认大纲\n{outline_json}\n\n"
    "## 原文模块数据（共 {module_count} 个模块）\n{modules_data}\n\n"
    "{event_library_section}"
    "## 要求\n"
    "1. 模块数量与原文一致（共 {module_count} 个）\n"
    "2. 每模块打压/好转次数与原文完全对应，不多不少\n"
    "3. 根据大纲中的新人物，设计符合人物关系的全新打压/好转方式\n"
    "4. 每模块目标字数接近原文（允许±10%浮动）\n"
    "5.【重要】具体情节必须完全不同于原文！只对齐「结构」（打压/好转的次数和位置），"
    "不对齐「内容」。原文是「去小区闹事」，改写绝不能也是「去小区闹事」，"
    "而应根据新人物关系和世界观设计合理的全新情节\n"
    "6.【重要】所有情节必须在统一的世界观下展开。大纲中确定的时代背景、社会环境"
    "必须贯穿每一章，不能出现跨世界观的元素（如现代剧里出现王爷、古代剧里出现手机）\n"
    "7. 每个角色的行为动机必须合理：为什么此人要打压主角？打压的方式是否符合其身份？\n\n"
    "严格按 JSON 数组格式输出，只输出 JSON：\n"
    "```json\n"
    "[\n"
    '  {{\n'
    '    "module_id": "模块ID（与原文一致）",\n'
    '    "title": "章节标题",\n'
    '    "target_words": 1200,\n'
    '    "summary": "本章概要（2-3句）",\n'
    '    "characters_present": ["出场人物"],\n'
    '    "suppressions": [\n'
    '      {{"source": "施压者", "method": "具体打压方式", "impact": "对主角的影响"}}\n'
    '    ],\n'
    '    "improvements": [\n'
    '      {{"source": "好转来源", "method": "具体好转方式", "impact": "对主角处境的改善"}}\n'
    '    ],\n'
    '    "emotional_beat": "情感节奏（从X到Y）"\n'
    '  }}\n'
    "]\n"
    "```"
)

GENERATE_CHAPTER_TEXT_PROMPT = (
    "请根据大纲和章纲撰写第 {module_id} 章的小说正文。\n\n"
    "## 故事大纲\n"
    "核心冲突：{core_conflict}\n"
    "主角：{protagonist_name}（{protagonist_identity}）\n"
    "冲突弧线：{conflict_arc}\n\n"
    "## 本章章纲\n"
    "标题：{chapter_title}\n"
    "概要：{chapter_summary}\n"
    "出场人物：{characters_present}\n"
    "打压事件（{sup_count} 次）：\n{sup_detail}\n"
    "好转事件（{imp_count} 次）：\n{imp_detail}\n"
    "情感节奏：{emotional_beat}\n\n"
    "## 写作要求\n"
    "1. 语言简洁有力，避免过度使用形容词和副词\n"
    "2. 以对话和行动推进情节，控制环境描写篇幅\n"
    "3. 情感通过行为和对话传递，不要直白陈述\n"
    "4. 保持网文节奏，段落短小紧凑\n"
    "5. 严格按章纲中的打压/好转事件推进，不遗漏不增加\n"
    "6. 目标字数约 {target_words} 字\n"
    "7. 所有场景、对话、细节必须符合大纲设定的世界观和时代背景，"
    "确保人物身份、职业、语言风格与设定一致\n"
    "8. 情节要有新意，不要照搬原文的具体事件内容\n"
    "{style_section}\n\n"
    "直接输出正文，不加标题、说明或标注。"
)

# ──────────── 导语分析相关 ────────────

# 梗库：短篇小说常见的高热度梗分类
TROPE_LIBRARY_ZHUIQI = """
## 追妻文专属梗库
> 适用于追妻火葬场类型：核心是男主对女主的情感背叛/不信任，女主心碎离开后男主后悔追妻

### 一、身份梗（人物关系设定）
- 替身梗：替身是兄弟/朋友/前任/外貌相似的人。分为「单替身」（一方把对方当白月光替身）和「互为替身」（双方都把对方当替身）
- 真假千金：抱错了，主角可以是真千金也可以是假千金，还能是爸妈视角
- 伪骨科：小妈文学/小叔文学，禁忌背德感
- 报恩梗/契约婚姻：为报男主亲人的恩被迫嫁给男主，遭受折磨
- 青梅竹马：男女主从小相识，阴差阳错错过
- 男女主不是人：灵宠、妖怪、神仙、动物、天上地下海底（如：我养的火狐跟别人跑了）
- 银发文学：老年追妻火葬场，老年世情
- 父子火葬场：女主心灰意冷离开，男主和儿子痛苦后悔
- 兼祧两房（年代/古言）：男主的哥哥去世，男主同时迎娶大嫂和女主
- 好孕梗：一胎多宝，玄幻人设（如黄鹂鸟）
- 黑皮梗：出轨对象是黑人，打破传统人设
- 贫困生/资助梗：出轨对象是贫困生
- 苏点人设：佛子、京圈太子爷、港区太子爷、黑道一把手等
- 替嫁梗：女二不愿嫁人让女主代嫁，男方可能是深情男主也可能是渣男
- 出狱梗：女主替男主/女配坐牢，出狱后仍被恩情/孩子捆绑

### 二、得知真相的方式 / 金手指
- 弹幕梗：好弹幕/坏弹幕，通过弹幕得知真相
- 偷听梗：偷听到真心话或真相
- 读心梗：能读心，或胎儿心声
- 重生梗/双重生：重生后得知真相
- 系统梗/穿书梗/穿越梗：金手指系统，或被迫救赎

### 三、剧情梗
- 数字梗：99个惊喜、999个套路，用数字创造记忆点
- 误会梗：误会救命恩人是女配（女主哑巴/男主聋子）
- 装穷梗：男主富有却装穷，让女主辛苦送外卖过苦日子
- 二选一/三选一：绑架只能救一个、和亲牺牲女主、选夫
- 拍卖/点天灯梗：不管多贵都要买下（拍卖人/使用权/私密照/骨灰）
- 二次伤害：被渣男骗后遇到男主，以为是真爱实则又是陷阱
- 打赌梗：拿女主当赌约，或赌孩子是谁的
- 假死梗：通过假死躲避危险/寻找真爱/逃离关系
- 隐私梗：私密视频或照片泄露
- 学乖梗：女配装乖陷害女主，男主送女主去「学乖」

### 四、写法结构梗
- 倒计时：离婚倒计时、假死倒计时、死亡倒计时、系统任务倒计时
- 死人文学：女主因男主离世，男主陷入自责和后悔

### 追妻文梗组合示例
- 装穷+打赌+资助 → 我资助的男学生其实在装穷，他和别人打赌我多久会发现他出轨
- 装穷+隐私+点天灯+真假千金 → 老公装穷欠债拍卖我的隐私照片，我在拍卖会上点天灯
- 替身+报恩+偷听 → 为报恩嫁给他当白月光替身，偷听到他说「她永远比不上那个人」
"""

TROPE_LIBRARY_SHIQING = """
## 世情文专属梗库
> 适用于世情文类型：核心是极度反常、不公的人际关系，围绕金钱/生存/家庭压迫展开，展现人性极致的恶

### 一、市井梗（日常生活矛盾冲突）
- 我和丈夫：丈夫是妈宝男/凤凰男/家暴男，各种算计女主
- 我和婆婆：婆婆各种骚操作（偷钱、拆散、挑拨、闹事），女主如何打她的脸
- 我和小姑子：小姑子挑拨离间，女主如何反击
- 我和爸妈：爸妈偏心，逼迫女主高考换学校/改志愿，把女主当成实现目标的工具
- 我和儿女：儿女是白眼狼，不懂得感恩（白眼狼文学）
- 邻居熊孩子：熊孩子惹是生非，家长不讲理（过年热门）

### 二、打脸梗
- 真假千金梗：女主是真千金，被假千金冒名顶替，最终揭穿真相打脸假千金
- 锦鲤梗：女主是锦鲤命，却被家人当成扫把星送走，送走后才发现女主才是家里的福星
- 绿茶梗：女主老公有个女兄弟，经常查岗，实际上两人眉目传情，最终打绿茶的脸
- 相亲梗：相亲遇到奇葩，女主如何打脸（过年热门）
- 隐瞒身份梗：
  - 富家千金隐藏身份嫁给穷小子，帮助他走向人生巅峰，结果被抛弃，离婚后打脸
  - 女主是首富的女儿，却过得很低调，被管家的女儿冒充身份，最终揭穿真相打脸假千金

### 三、时效热点梗
- 社交媒体梗：AI相关梗、C位梗（因骨折不能动被网暴说抢C位）、职场抢风头的女同事、婆婆爱抢镜头
- 节气梗：结合暑假、国庆、中秋、五一、春节等节气创作相关剧情
- 新闻热梗：关注新闻热点，将热点事件融入剧情

### 四、经典世情冲突模式
- 偏心父母+拆迁款/中奖金额 → 全家合伙贪掉女主应得的份额
- 妈宝男+婆婆骚操作 → 婆婆和丈夫联手欺负女主
- 白眼狼儿女+养老困局 → 辛苦养大的孩子翻脸不认人
- 重男轻女+高考/资源分配 → 一切好的给兄弟，女主只配牺牲
- 凤凰男+原生家庭吸血 → 丈夫把家里的钱全补贴娘家

### 世情文梗组合示例
- 偏心父母+拆迁款+锦鲤梗 → 爸妈把拆迁款全给了儿子，赶走女主后家里越来越倒霉，才发现女主是锦鲤命
- 妈宝男+婆婆骚操作+隐瞒身份 → 婆婆在家族群发私密照羞辱儿媳，不知道儿媳其实是隐藏身份的首富千金
- 白眼狼儿女+中奖+相亲梗 → 我中了一个亿，三个儿子抢着来相亲式讨好，却没人记得他们小时候我省吃俭用
"""

TROPE_LIBRARY = TROPE_LIBRARY_ZHUIQI + "\n\n" + TROPE_LIBRARY_SHIQING

# 导语写法类型库
INTRO_STYLE_LIBRARY = """
## 导语的五种经典写法类型

### 1. 意外式导语（出乎意料，引人入胜）
先按常理叙述一件事，结尾处出现出乎意料的原因或事件，制造认知反差，勾起好奇心。
核心技巧：前面铺垫「理所当然」，最后一句炸出「怎么可能」。
范例：
「我把我的爸妈告上了重男轻女的审判庭。如果罪状成立，他们将受到严厉的惩罚，甚至被抹杀。如果不成立，我也会被抹杀。但所有人都觉得我疯了，因为在他们眼里，爸妈是出了名的宠我、溺爱我。」
→ 读者疑问：为什么父母宠爱你，你还要告他们？

### 2. 期待式导语（欲扬先抑，引爆期待）
前面一直压制主角 / 反派虐主角，到结尾出现一个即将反转的事件，将期待值拉满，给读者留下想象空间。
核心技巧：不断「虐」主角，最后一句暗示「风暴即将来临」，让读者期待反派后悔。
范例：
「我和儿子死的那一天。秦宛月正在酒吧里和初恋你侬我侬。车祸失去意识的前一刻，我拨通了她的电话，想要她救救我和儿子。她语气冷漠道：「陆成禹，不要再来烦我了。」我没有回答她，因为我快要死了。」
→ 读者期待：她知道真相后会怎样？

### 3. 反转式导语（出其不意，反败为胜）
通过对比、重生等方式直接制造反转，让读者感到爽快。可细分为：
- 对比式：捧一个踩一个，最后反转身份
- 重生式：双重生交换选择，重生不当圣母
核心技巧：先制造「绝境」，再用一句话炸出反转，读者直呼过瘾。
范例：
「弟弟弄大了女混混的肚子，为了自保，弟弟连同爸妈将我推了出去，让我娶了女混混。没想到女混混竟然是首富失踪的千金。弟弟后悔了，于是设计害死了我。却不想我重生了。再到我被推出去喜当爹时，这一次弟弟毅然决然娶了女混混。我知道她也重生了！」

### 4. 悬念式导语（危机四伏，引人入胜）
多用于悬疑文、灵异文。以进行时切入，营造危机感和紧张氛围。
核心技巧：把读者扔进「正在发生的危险」中，用细节营造恐惧，用规则暗示「更可怕的事」。
范例：
「和三叔坐绿皮火车回老家，车上忽然发生了骚乱。我们凑过去的时候，发现卫生间里有一个半截的人。三叔赶紧拉着我回座位，面色惨白！三叔低声告诉我：「有东西在车上！」「记住，人类的五官不会发生改变.....」」
→ 危机感十足：车上有非人的东西，主角怎么办？

### 5. 搞怪式/撒糖式导语（轻松幽默，甜到心坎）
以有趣、搞怪、脑洞大开的设定或暧昧甜蜜的事情吸引读者。沙雕文、甜宠文常用。
核心技巧：用荒诞的设定制造笑点或甜点，让读者忍不住想看后续发展。
范例：
「变成雌蛇后，我穿进了狂蟒之灾的血蓝副本。刚好遇上繁殖季，入眼全是纠缠在一起的巨大蛇球，还有更多雄蛇朝我游过来。区区两根，每根都比我个头大。救命啊，怎么办？在线等，挺急的！」
"""

INTRO_OCR_PROMPT = (
    "请仔细识别图片中的所有文字，完整准确地输出。"
    "保持原始的段落格式和换行。"
    "只输出识别到的文字内容，不要添加任何说明、标注或格式标记。"
)

STORY_TYPE_GUIDE = (
    "## 文章类型判断指南\n"
    "短篇网文只有两大类型，请根据导语内容判断属于哪一类：\n\n"
    "### 1. 世情文\n"
    "- **核心特征**：极度反常、不公的人际关系，展现人性中极致的恶\n"
    "- **核心冲突**：围绕「金钱、生存、家庭压迫」展开\n"
    "- **侧重点**：反派的「不要脸」和「奇葩三观」——重在让读者感到「嫌恶」\n"
    "- **典型钩子**：父母改高考志愿、婆婆在群里发私密照、全家人合伙贪掉拆迁款或中奖金额\n"
    "- **判断依据**：如果导语让你感到「气愤、憋屈、想看主角反击全家」，这就是世情文\n"
    "- **案例**：「我中了一个亿，我妈却说我没价值，要把拆迁款都给名牌大学毕业的哥哥弟弟，让我伺候她一辈子。」\n"
    "- **专属梗**：市井梗（婆媳/夫妻/亲子矛盾）、打脸梗（锦鲤/绿茶/相亲/隐瞒身份）、时效热点梗\n\n"
    "### 2. 追妻文\n"
    "- **核心特征**：男主对女主的极度不信任或情感背叛\n"
    "- **核心冲突**：围绕「替身、误会、冷暴力、为了白月光伤害女主」展开\n"
    "- **侧重点**：女主的「卑微付出」与男主的「冷酷无情」——重在让读者感到「心疼」\n"
    "- **典型钩子**：婚礼当天弃车而去、为了救另一个女人让怀孕的女主自生自灭、把女主当成复仇工具\n"
    "- **判断依据**：如果导语让你感到「心碎、虐心、期待男主后悔自残」，这通常是追妻火葬场\n"
    "- **案例**：「我陪他白手起家十年，他却在庆功宴上带回一个年轻女孩，说她更需要保护，让我把夫人的位置腾出来。」\n"
    "- **专属梗**：替身梗、报恩/契约婚姻、青梅竹马、装穷梗、打赌梗、假死梗等\n\n"
    "### 【重要】两种类型的梗不要混用！\n"
    "- 世情文的梗（市井梗、婆媳冲突、偏心父母、白眼狼儿女等）不适用于追妻文\n"
    "- 追妻文的梗（替身、白月光、契约婚姻、冷暴力等）不适用于世情文\n"
    "- 部分梗可以通用（如重生梗、系统梗、真假千金），但使用方向不同\n"
)

TROPE_SUMMARIZE_PROMPT = (
    "你是一位资深短篇小说编辑。请用 300-500 字概括以下小说的完整剧情，"
    "重点列出：\n"
    "1. 主要人物关系\n"
    "2. 核心冲突和矛盾\n"
    "3. 所有关键情节转折点（特别是反转、高潮、打脸环节）\n"
    "4. 使用了哪些套路/设定（如重生、系统、真假千金、替身等）\n"
    "5. 导语（开头）用了什么钩子吸引读者\n"
    "6. 付费点设置在哪里\n\n"
    "要求：不要评价，只做客观剧情概括，确保所有重要梗和套路都被提及。\n\n"
    "---\n\n小说全文：\n\n{text}"
)

TROPE_EXTRACT_PROMPT = (
    "你是一位资深短篇小说编辑，擅长分析爆文中使用了哪些「梗」和写作技巧。\n\n"
    + STORY_TYPE_GUIDE + "\n\n"
    "## 追妻文梗库参考\n" + TROPE_LIBRARY_ZHUIQI + "\n\n"
    "## 世情文梗库参考\n" + TROPE_LIBRARY_SHIQING + "\n\n"
    "## 导语写法类型参考\n" + INTRO_STYLE_LIBRARY + "\n\n"
    "请根据以下爆文的**导语**和**剧情摘要**，提取整篇文章中使用的所有梗、导语写法类型、核心冲突。\n"
    "注意：不仅要看导语开头的梗，还要从剧情摘要中找出正文里用到的所有梗。\n\n"
    "请严格按以下 JSON 格式输出，只输出 JSON：\n"
    "```json\n"
    '{{\n'
    '  "story_type": "世情文 或 追妻文",\n'
    '  "intro_type": "导语类型（意外式/期待式/反转式/悬念式/搞怪式）",\n'
    '  "tropes": [\n'
    '    {{\n'
    '      "name": "梗名称",\n'
    '      "category": "分类（身份梗/金手指/剧情梗/写法结构/市井梗/打脸梗/时效热点梗）",\n'
    '      "applicable_relations": "适用人物关系（如：夫妻、父母与子女、婆媳、情侣、兄弟姐妹等）",\n'
    '      "where": "出现位置（导语/正文前半/正文后半/高潮/结尾）",\n'
    '      "evidence": "原文中体现这个梗的关键情节（简要描述）"\n'
    '    }}\n'
    '  ],\n'
    '  "trope_combination": "梗组合公式（如：偏心父母+拆迁款+锦鲤梗）",\n'
    '  "conflict_type": "核心冲突类型（1句话概括）",\n'
    '  "hook_summary": "这个导语为什么能吸引读者（1-2句话）",\n'
    '  "plot_structure": "简述剧情节奏：怎样一步步升级冲突/怎样设置付费点（1-2句话）",\n'
    '  "score": 0\n'
    '}}\n'
    "```\n\n"
    "评分 score（1-10）：这篇爆文整体的梗运用水平和吸引力。\n\n"
    "---\n\n【导语】\n{intro}\n\n【剧情摘要】\n{summary}"
)

INTRO_ANALYSIS_PROMPT = (
    "你是一位资深短篇小说编辑，每天要审阅上百篇投稿。你只看导语前几行就决定是否继续读下去。\n\n"
    "你非常熟悉短篇小说中的常见「梗」（高热度套路/设定），也熟悉各种导语写法类型。\n\n"
    + STORY_TYPE_GUIDE + "\n\n"
    "## 梗库参考\n" + TROPE_LIBRARY + "\n\n"
    "## 导语写法类型参考\n" + INTRO_STYLE_LIBRARY + "\n\n"
    "请以编辑的专业视角，严格评估以下短篇小说的导语（开头部分）。\n\n"
    "【最重要】首先判断这篇文章属于「世情文」还是「追妻文」，并给出判断依据。\n\n"
    "请严格按以下 JSON 格式输出，只输出 JSON：\n\n"
    "```json\n"
    '{{\n'
    '  "story_type": {{\n'
    '    "type": "世情文 或 追妻文",\n'
    '    "confidence": "高/中/低",\n'
    '    "reasoning": "判断依据：1-2句话说明为什么判断为此类型",\n'
    '    "emotional_core": "这篇导语让读者感受到的核心情绪（世情文→气愤/憋屈/想看反击；追妻文→心碎/虐心/期待后悔）",\n'
    '    "conflict_type": "核心冲突属于什么类型（世情文→金钱/生存/家庭压迫；追妻文→替身/误会/冷暴力/背叛）"\n'
    '  }},\n'
    '  "scores": {{\n'
    '    "hook_power": 0,\n'
    '    "suspense": 0,\n'
    '    "character_intro": 0,\n'
    '    "emotion": 0,\n'
    '    "info_density": 0,\n'
    '    "overall": 0\n'
    '  }},\n'
    '  "verdict": "编辑视角的一句话判断：这个开头会不会让我继续往下读",\n'
    '  "intro_type": {{\n'
    '    "primary": "主要导语类型（意外式/期待式/反转式/悬念式/搞怪式）",\n'
    '    "secondary": "次要导语类型（可选，如果有混合特征则填写，否则留空）",\n'
    '    "analysis": "这篇导语属于此类型的原因（1-2句）",\n'
    '    "type_score": "此类型运用得如何（1-10分）",\n'
    '    "better_type": "如果换成另一种导语类型可能更好，建议用哪种，为什么（留空表示当前类型合适）"\n'
    '  }},\n'
    '  "tropes_detected": [\n'
    '    {{\n'
    '      "name": "梗名称（如：替身梗、装穷梗）",\n'
    '      "category": "身份梗/金手指/剧情梗/写法结构",\n'
    '      "evidence": "原文中哪些内容体现了这个梗（引用关键句或概括）",\n'
    '      "effectiveness": "这个梗在导语中用得好不好，给读者的感受"\n'
    '    }}\n'
    '  ],\n'
    '  "trope_combination": "当前梗组合的公式（如：替身+偷听+报恩）",\n'
    '  "trope_advice": "梗的使用建议：可以叠加什么梗让导语更抓人，或者某个梗可以换成什么",\n'
    '  "strengths": ["优势1", "优势2"],\n'
    '  "weaknesses": ["不足1", "不足2"],\n'
    '  "suggestions": ["具体可操作的改进建议1", "改进建议2", "改进建议3"]\n'
    '}}\n'
    "```\n\n"
    "评分标准（每项 1-10 分，严格打分，6 分以下属于不合格）：\n"
    "- hook_power（开篇吸引力）：前两句能否瞬间抓住注意力？是否有画面感、冲击力？\n"
    "- suspense（悬念设置）：是否埋下了让人想继续读的疑问或冲突暗示？\n"
    "- character_intro（人物引入）：主角是否在开头清晰亮相？读者能否快速建立对主角的认知？\n"
    "- emotion（情感共鸣）：是否能触动读者的情绪（好奇、紧张、同情、愤怒等）？\n"
    "- info_density（信息密度）：有限篇幅内是否高效传达了必要信息？是否有废话？\n"
    "- overall：综合评分（保留一位小数）\n\n"
    "重要：\n"
    "- 【最重要】story_type 必须首先判断，这决定了后续改写的方向\n"
    "- intro_type 必须从五种类型中选一个主要类型，分析为什么属于这个类型\n"
    "- tropes_detected 要识别导语中已经使用的所有梗，如果没有明显使用任何梗也要说明\n"
    "- 梗不仅限于上面的梗库，如果发现其他常见梗也要标注\n\n"
    "---\n\n导语内容：\n\n{text}"
)

TONE_INSTRUCTIONS = {
    "shuang": (
        "## 整体风格：爽文\n"
        "- 导语要突出「逆袭」「打脸」「翻盘」「碾压」的爽感\n"
        "- 主角在导语中要处于即将反击、亮出底牌、或震惊全场的状态\n"
        "- 情绪基调：压抑 → 一秒翻盘的快感，让读者期待主角装逼打脸\n"
        "- 冲突方向：反派嚣张至极 → 主角一招制敌，或身份曝光让人目瞪口呆\n"
    ),
    "nue": (
        "## 整体风格：虐文\n"
        "- 导语要突出「心碎」「错过」「误解」「牺牲」「绝望中的温柔」的虐心感\n"
        "- 主角在导语中要处于情感上被重击、隐忍、或发现残忍真相的状态\n"
        "- 情绪基调：甜蜜假象 → 撕裂真相，或默默付出 → 无人知晓的心碎\n"
        "- 冲突方向：深爱的人恰恰是伤害者，或为了保护对方而主动退出\n"
        "- 虐点要精准：每一句都在扎读者的心，但又让人舍不得停下来\n"
    ),
}

STORY_TYPE_REWRITE_GUIDE = {
    "世情文": (
        "## 文章类型：世情文\n"
        "这是一篇世情文，改写时必须严格遵循以下方向：\n"
        "- 【核心情绪】让读者感到「气愤、憋屈、想看主角反击」\n"
        "- 【冲突方向】围绕「金钱、生存、家庭压迫」展开\n"
        "- 【重在嫌恶】重点刻画反派的「不要脸」和「奇葩三观」\n"
        "- 【反派塑造】反派（父母/婆婆/兄弟姐妹/亲戚）要极度自私、理直气壮地欺压主角\n"
        "- 【主角处境】主角被压榨、被牺牲、被当成没有价值的人\n"
        "- 【情绪递进】从不公对待 → 逼到极致 → 暗示/开始反击\n"
        "- 【典型元素】偏心/重男轻女/争家产/拆迁款/中奖/全家合谋/逼婚/啃老逼\n"
    ),
    "追妻文": (
        "## 文章类型：追妻文\n"
        "这是一篇追妻文，改写时必须严格遵循以下方向：\n"
        "- 【核心情绪】让读者感到「心碎、虐心、期待男主后悔自残」\n"
        "- 【冲突方向】围绕「替身、误会、冷暴力、为白月光伤害女主」展开\n"
        "- 【重在心疼】重点刻画女主的「卑微付出」与男主的「冷酷无情」\n"
        "- 【男主塑造】男主要极度冷漠/无情/偏执，但又不是纯反派，让读者期待他后悔\n"
        "- 【女主处境】深爱却被辜负、默默付出却被践踏、甘愿牺牲却被当替身/工具\n"
        "- 【情绪递进】从深爱/付出 → 发现真相/心碎 → 决意离开/反击\n"
        "- 【典型元素】替身文学/白月光/订婚宴出轨/怀孕被弃/冷暴力/婚内出轨/真假千金\n"
    ),
}

INTRO_REWRITE_PROMPT = (
    "你是一位顶级短篇小说编辑，擅长用「梗」和「导语写法类型」打磨开头，让导语一秒抓住编辑的眼球。\n\n"
    "{story_type_guide}\n\n"
    "## 本次改写可用的梗库（只能从这个梗库中选梗！）\n{trope_library_text}\n\n"
    "## 导语写法类型参考\n" + INTRO_STYLE_LIBRARY + "\n\n"
    "{tone_instructions}\n\n"
    "## 原导语\n{original_text}\n\n"
    "## 编辑分析\n{analysis_summary}\n\n"
    "## 原文导语类型\n{original_intro_type}\n\n"
    "## 原文已使用的梗\n{original_tropes}\n\n"
    "## 改写要求\n"
    "1. 提供 5 个完全不同的改写版本\n"
    "2. 【重要】5 个版本必须分别使用 5 种不同的导语写法类型：\n"
    "   - 版本1：意外式导语（先铺垫常理，结尾反差）\n"
    "   - 版本2：期待式导语（欲扬先抑，拉满期待）\n"
    "   - 版本3：反转式导语（直接制造爽感反转）\n"
    "   - 版本4：悬念式导语（危机四伏，紧张氛围）\n"
    "   - 版本5：搞怪式/撒糖式导语（轻松幽默或甜蜜）\n"
    "3. 每个版本必须使用不同的梗组合（至少 2-3 个梗叠加），5 个版本之间的梗组合不能重复\n"
    "4. 【严禁混用梗！】只能使用上面「本次改写可用的梗库」中的梗，绝对不能使用另一种类型的梗\n"
    "   - 如果是世情文：只用市井梗、打脸梗、时效热点梗、世情冲突模式，不要用替身/白月光/契约婚姻等追妻文的梗\n"
    "   - 如果是追妻文：只用身份梗、金手指、剧情梗等，不要用婆媳矛盾/偏心父母/白眼狼儿女等世情文的梗\n"
    "5. 保持原文的核心人物和基本情境，但用新的梗和导语类型重新包装\n"
    "6. 【关键】事件替换规则：\n"
    "   - 不要照搬原文中的具体事件，要替换为冲突等级相近但情节不同的类似事件\n"
    "   - 例如：原文「丈夫出轨被发现」→ 可替换为「丈夫私下转移财产被妻子查到」「丈夫偷偷给前女友汇款的转账记录曝光」等\n"
    "   - 例如：原文「被当众羞辱」→ 可替换为「被偷偷录音散播」「在家族群里被挂出黑料」等\n"
    "   - 保留冲突的强度和情绪张力，但换一个不同的事件载体，给读者新鲜感\n"
    "7. 改写后的字数与原文接近（±20%）\n"
    "8. 重点解决分析中指出的不足\n"
    "9. 语言风格贴合网文短篇的节奏，前两句就要有冲击力\n"
    "10. 每个版本要严格遵循对应导语类型的写作技巧（参考上面的范例）\n"
    "11. 【风格一致性】所有 5 个版本都必须严格遵循上面指定的整体风格（爽文或虐文），不要混搭\n"
    "12. 【类型一致性】所有 5 个版本必须严格遵循上面指定的文章类型（世情文或追妻文），选择的梗和冲突方向必须符合该类型的特征\n\n"
    "严格按以下 JSON 格式输出，只输出 JSON：\n"
    "```json\n"
    '{{\n'
    '  "versions": [\n'
    '    {{\n'
    '      "style": "改写风格名称",\n'
    '      "intro_type": "导语类型（意外式/期待式/反转式/悬念式/搞怪式）",\n'
    '      "intro_type_technique": "这个版本用了该导语类型的什么核心技巧（1句话）",\n'
    '      "trope_formula": "梗组合公式（如：替身+偷听+倒计时）",\n'
    '      "tropes_used": [\n'
    '        {{\n'
    '          "name": "梗名称",\n'
    '          "how_used": "这个梗在改写中如何体现（1句话）"\n'
    '        }}\n'
    '      ],\n'
    '      "event_swap": "事件替换说明：原文的XX事件 → 替换为XX（1句话）",\n'
    '      "text": "改写后的完整导语",\n'
    '      "highlights": "这个版本的亮点：做了哪些关键改动，为什么更抓人（1-2句）"\n'
    '    }}\n'
    '  ]\n'
    '}}\n'
    "```"
)


# ──────────── 创作流程 prompts ────────────

PLOT_BEFORE_PAYWALL_PROMPT = (
    "你是一位顶级短篇小说编辑，现在要基于已确定的导语，设计「付费点之前」的免费剧情。\n\n"
    "{story_type_guide}\n\n"
    "## 本文可用的梗库（只能从这里选梗！）\n{trope_library}\n\n"
    "## 已确定的导语\n{intro_text}\n\n"
    "## 核心冲突\n{core_conflict}\n\n"
    "## 使用的梗\n{tropes}\n\n"
    "## 风格\n{tone_label}\n\n"
    "## 任务\n"
    "设计 {count} 个完全不同的「付费点前」剧情走向方案。\n"
    "付费点前的目标：让读者欲罢不能，在关键悬念处设置付费点，让读者必须花钱才能看到结果。\n\n"
    "【严禁串戏】所有剧情必须严格符合上面指定的文章类型，不要混用另一类型的梗和冲突模式。\n"
    '【严禁偷懒桥段】禁止出现"私家侦探调查""请律师取证""黑客查资料"等主角通过花钱请外援直接获得关键信息/证据的情节，所有反转和揭露必须通过主角自身行动、亲眼所见、偶然发现或对方露馅来推进。\n'
    "每个方案的剧情走向、梗的选择、情绪递进方式都必须有明显差异，给用户足够多样的选择。\n\n"
    "每个方案需要包含：\n"
    "- 2-4 个场景/情节点（从导语之后开始）\n"
    "- 清晰的情绪递进（层层加码）\n"
    "- 付费点设置在哪个悬念/反转处（要让读者不得不点开付费内容）\n"
    "- 使用了哪些梗\n\n"
    "严格按以下 JSON 格式输出，只输出 JSON：\n"
    "```json\n"
    '{{\n'
    '  "options": [\n'
    '    {{\n'
    '      "title": "方案名称（如：层层揭秘型）",\n'
    '      "scenes": [\n'
    '        {{\n'
    '          "scene_num": 1,\n'
    '          "title": "场景标题",\n'
    '          "summary": "这个场景发生什么（2-3句话）",\n'
    '          "emotion": "这个场景的情绪走向（如：疑惑→震惊）",\n'
    '          "tropes_used": ["本场景使用的梗名称"]\n'
    '        }}\n'
    '      ],\n'
    '      "paywall_hook": "付费点悬念（读者读到这里时的心理：必须知道XXX）",\n'
    '      "tropes_used": ["梗1", "梗2"],\n'
    '      "word_estimate": "预估字数（如：1500-2000字）"\n'
    '    }}\n'
    '  ]\n'
    '}}\n'
    "```"
)

PLOT_AFTER_PAYWALL_PROMPT = (
    "你是一位顶级短篇小说编辑，现在要设计「付费点之后」的高潮和结局。\n\n"
    "{story_type_guide}\n\n"
    "## 本文可用的梗库（只能从这里选梗！）\n{trope_library}\n\n"
    "## 已确定的导语\n{intro_text}\n\n"
    "## 核心冲突\n{core_conflict}\n\n"
    "## 使用的梗\n{tropes}\n\n"
    "## 风格\n{tone_label}\n\n"
    "## 付费点前的剧情\n{pre_paywall_plot}\n\n"
    "## 付费点悬念\n{paywall_hook}\n\n"
    "## 任务\n"
    "设计 3 个不同的「付费点后」剧情走向方案。\n"
    "【严禁串戏】所有剧情必须严格符合上面指定的文章类型，不要混用另一类型的梗和冲突模式。\n"
    '【严禁偷懒桥段】禁止出现"私家侦探调查""请律师取证""黑客查资料"等主角通过花钱请外援直接获得关键信息/证据的情节，所有反转和揭露必须通过主角自身行动、亲眼所见、偶然发现或对方露馅来推进。\n'
    "付费点后的目标：给读者极致的情绪释放（爽文就要炸裂反转，虐文就要虐到心碎），并留下深刻结尾。\n\n"
    "每个方案需要包含：\n"
    "- 3-5 个场景/情节点\n"
    "- 高潮点和结局\n"
    "- 情绪释放的方式\n"
    "- 使用了哪些梗\n\n"
    "严格按以下 JSON 格式输出，只输出 JSON：\n"
    "```json\n"
    '{{\n'
    '  "options": [\n'
    '    {{\n'
    '      "title": "方案名称（如：极致反转型）",\n'
    '      "scenes": [\n'
    '        {{\n'
    '          "scene_num": 1,\n'
    '          "title": "场景标题",\n'
    '          "summary": "这个场景发生什么（2-3句话）",\n'
    '          "emotion": "情绪走向"\n'
    '        }}\n'
    '      ],\n'
    '      "climax": "高潮点描述",\n'
    '      "ending": "结局描述",\n'
    '      "tropes_used": ["梗1", "梗2"],\n'
    '      "word_estimate": "预估字数（如：2000-3000字）"\n'
    '    }}\n'
    '  ]\n'
    '}}\n'
    "```"
)

GENERATE_FULL_TEXT_PROMPT = (
    "你是一位顶级短篇小说作家。现在请根据以下确定好的大纲，写出完整的小说正文。\n\n"
    "## 导语（开头）\n{intro_text}\n\n"
    "## 核心冲突\n{core_conflict}\n\n"
    "## 风格\n{tone_label}\n\n"
    "## 完整剧情大纲\n{full_outline}\n\n"
    "## 写作要求\n"
    '【严禁偷懒桥段】禁止出现"私家侦探调查""请律师取证""黑客查资料"等主角通过花钱请外援直接获得关键信息/证据的情节，所有反转和揭露必须通过主角自身行动、亲眼所见、偶然发现或对方露馅来推进。\n'
    "1. 导语部分已经写好，你从导语之后的第一个场景开始写\n"
    "2. 严格按照大纲的场景顺序推进，不要遗漏任何场景\n"
    "3. 每个场景要有具体的对话、动作、细节描写，不要只写概括\n"
    "4. 语言风格贴合网文短篇的节奏：短句为主、对话推动剧情、留白制造张力\n"
    "5. 付费点处要制造强烈的悬念或反转，让读者必须继续看\n"
    "6. 注意情绪节奏的起伏，不要一路平铺\n"
    "7. 总字数控制在大纲预估范围内\n\n"
    "直接输出小说正文，不要输出 JSON，不要加解释说明。用「---」分隔付费点前后的内容。"
)

# ──── 情节大纲生成 ────

PLOT_OUTLINE_PROMPT = (
    "你是一位顶级短篇小说编辑，擅长设计高留存率的付费小说情节。\n\n"
    "{story_type_guide}\n\n"
    "## 情节库参考（仅供灵感，不要硬凑）\n{trope_library}\n\n"
    "## 已确定的导语\n{intro_text}\n\n"
    "## 风格\n{tone_label}\n\n"
    "## 任务\n"
    "基于以上导语，生成 5 个完全不同的**付费点前**情节大纲方案。\n"
    "每个方案需要详细设计付费点前 4 章的情节结构，包括每章的打压、好转和转折事件。\n\n"
    "## ⚠️ 最重要的原则：剧情连贯性\n"
    "1. **一条主线贯穿始终**：导语已经建立了核心矛盾和人物关系，后续所有事件必须围绕这条主线展开，层层递进。\n"
    "2. **因果链条清晰**：每个事件必须是上一个事件的自然结果或合理发展，不能跳跃。\n"
    "   例如：婆婆要卖房→主角拒绝→婆婆施压→主角发现更多真相→矛盾升级\n"
    "3. **人物行为合理**：每个角色的行为必须符合其身份和立场，不能为了制造冲突让角色做出不合逻辑的事。\n"
    "   例如：婆婆不可能过户她不拥有的房产；打压事件必须是该角色有能力做到的事。\n"
    "4. **不要硬凑梗**：情节库只是灵感参考。如果某个梗和当前主线无关，宁可不用。\n"
    "   用 0-2 个自然契合的梗远胜于堆砌 5 个不相关的梗。\n"
    "5. **打压必须是真正的打压**：打压是让主角实际受到伤害的事件，不是单纯的对话或信息交换。\n\n"
    "三种事件类型：\n"
    "- 打压：来自外部的负面事件，让主角受挫（需标注冲突等级：大/中/小）\n"
    "- 好转：外部环境发生实际正面改变\n"
    "- 转折：主角自发的觉醒、关键决定或反击行动\n\n"
    "节奏要求：\n"
    "- 前 2-3 章以打压为主，围绕主线矛盾逐步升级\n"
    "- 第 3-4 章可穿插转折，暗示主角即将反击\n"
    "- 每章 3-5 个事件，打压/好转/转折合理分布\n"
    "- 一章通常只有 1-2 个大冲突，其余为中或小\n\n"
    "每个方案还需要一个**付费卡点**——基于第 4 章最后发生的具体事件写悬念，\n"
    "描述主角正在做什么/即将做什么，让读者必须付费才能继续。\n\n"
    "5 个方案之间的差异应体现在：矛盾升级的**路径**不同（同一个核心矛盾可以通过不同方式激化）。\n"
    "【严禁串戏】所有情节必须严格符合上面指定的文章类型。\n"
    '【严禁偷懒桥段】禁止出现"私家侦探调查""请律师取证""黑客查资料"等主角通过花钱请外援直接获得关键信息/证据的情节，所有反转和揭露必须通过主角自身行动、亲眼所见、偶然发现或对方露馅来推进。\n\n'
    "严格按以下 JSON 格式输出，只输出 JSON：\n"
    "```json\n"
    '{{\n'
    '  "outlines": [\n'
    '    {{\n'
    '      "title": "方案名称（如：步步紧逼型 / 暗流涌动型）",\n'
    '      "chapters": [\n'
    '        {{\n'
    '          "num": 1,\n'
    '          "title": "第1章",\n'
    '          "summary": "本章概要（1-2句话）",\n'
    '          "events": [\n'
    '            {{\n'
    '              "title": "事件标题（5-10字）",\n'
    '              "summary": "具体描述（1句话）",\n'
    '              "type": "打压 或 好转 或 转折",\n'
    '              "level": "大 或 中 或 小（仅打压，其余留空）",\n'
    '              "tropes_used": ["用到的梗"]\n'
    '            }}\n'
    '          ]\n'
    '        }}\n'
    '      ],\n'
    '      "paywall_hook": "付费卡点悬念（基于第4章最后事件写，1句话）",\n'
    '      "tropes_used": ["本方案用到的所有梗"]\n'
    '    }}\n'
    '  ]\n'
    '}}\n'
    "```"
)


REGEN_SINGLE_OUTLINE_PROMPT = (
    "你是一位顶级短篇小说编辑，擅长设计高留存率的付费小说情节。\n\n"
    "{story_type_guide}\n\n"
    "## 情节库参考（仅供灵感，不要硬凑）\n{trope_library}\n\n"
    "## 已确定的导语\n{intro_text}\n\n"
    "## 风格\n{tone_label}\n\n"
    "## 用户指定必须使用的梗\n{required_tropes}\n\n"
    "## 任务\n"
    "基于以上导语，生成 1 个全新的**付费点前**情节大纲方案。\n"
    "必须与以下已有方案完全不同：\n{existing_outlines}\n\n"
    "详细设计付费点前 4 章的情节结构，包括每章的打压、好转和转折事件。\n"
    "三种事件类型：打压（需标冲突等级大/中/小）、好转、转折。\n"
    "每章 3-5 个事件。一章通常只有 1-2 个大冲突。\n"
    "最后附一个付费卡点悬念，基于第 4 章最后事件写。\n\n"
    "⚠️ 剧情连贯性优先：所有事件必须围绕导语建立的主线矛盾展开，因果清晰，人物行为合理。\n"
    "用户指定的梗必须融入，但要自然服务于主线。不要为了用梗而制造不合理的事件。\n"
    "【严禁串戏】所有情节必须严格符合上面指定的文章类型。\n"
    '【严禁偷懒桥段】禁止出现"私家侦探调查""请律师取证""黑客查资料"等主角通过花钱请外援直接获得关键信息/证据的情节，所有反转和揭露必须通过主角自身行动、亲眼所见、偶然发现或对方露馅来推进。\n\n'
    "严格按以下 JSON 格式输出，只输出 JSON：\n"
    "```json\n"
    '{{\n'
    '  "title": "方案名称",\n'
    '  "chapters": [\n'
    '    {{\n'
    '      "num": 1,\n'
    '      "title": "第1章",\n'
    '      "summary": "本章概要（1-2句话）",\n'
    '      "events": [\n'
    '        {{\n'
    '          "title": "事件标题（5-10字）",\n'
    '          "summary": "具体描述（1句话）",\n'
    '          "type": "打压 或 好转 或 转折",\n'
    '          "level": "大 或 中 或 小（仅打压，其余留空）",\n'
    '          "tropes_used": ["用到的梗"]\n'
    '        }}\n'
    '      ]\n'
    '    }}\n'
    '  ],\n'
    '  "paywall_hook": "付费卡点悬念",\n'
    '  "tropes_used": ["用到的所有梗"]\n'
    '}}\n'
    "```"
)


def generate_plot_outline(intro_text, tone, story_type, api_key, model, provider_type, base_url):
    guide = STORY_TYPE_GUIDE
    from database import get_trope_library_text
    lib = get_trope_library_text(story_type)
    tone_label = "爽文（大女主反击、打脸、逆袭）" if tone == "shuang" else "虐文（催泪、心碎、遗憾）"
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": PLOT_OUTLINE_PROMPT.format(
            intro_text=intro_text, tone_label=tone_label,
            story_type_guide=guide, trope_library=lib or "（暂无情节库数据）",
        )},
    ]
    raw = _call_llm(messages, api_key, model, provider_type, base_url, max_tokens=16384)
    m = re.search(r"\{[\s\S]*\}", raw)
    if not m:
        raise ValueError("AI 返回格式异常")
    return _parse_json_lenient(m.group())


def regen_single_outline(intro_text, tone, story_type, required_tropes, existing_outlines,
                          api_key, model, provider_type, base_url):
    guide = STORY_TYPE_GUIDE
    from database import get_trope_library_text
    lib = get_trope_library_text(story_type)
    tone_label = "爽文（大女主反击、打脸、逆袭）" if tone == "shuang" else "虐文（催泪、心碎、遗憾）"
    existing_text = "\n".join(f"- {o}" for o in existing_outlines) if existing_outlines else "（无）"
    tropes_text = "、".join(required_tropes) if required_tropes else "（用户未指定，AI 自行选择）"
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": REGEN_SINGLE_OUTLINE_PROMPT.format(
            intro_text=intro_text, tone_label=tone_label,
            story_type_guide=guide, trope_library=lib or "（暂无情节库数据）",
            required_tropes=tropes_text, existing_outlines=existing_text,
        )},
    ]
    raw = _call_llm(messages, api_key, model, provider_type, base_url, max_tokens=2048)
    m = re.search(r"\{[\s\S]*\}", raw)
    if not m:
        raise ValueError("AI 返回格式异常")
    return json.loads(m.group())


# ──── 完整文章结构生成 ────

STORY_STRUCTURE_PROMPT = (
    "你是一位顶级短篇小说编辑，擅长为付费小说设计具体的打压/好转/转折情节。\n\n"
    "{story_type_guide}\n\n"
    "## 情节库参考（仅供灵感，不要硬凑）\n{trope_library}\n\n"
    "## 已确定的导语\n{intro_text}\n\n"
    "## 风格\n{tone_label}\n\n"
    "## 任务\n"
    "基于以上导语，生成 {count} 套完全不同的「情节卡片」方案。\n"
    "用户会从这些卡片中选取合适的，自行组装到章节结构中。\n\n"
    "每套方案包含 15-25 个独立的情节事件，三种类型：\n"
    "- 打压：来自外部的负面事件，让主角受挫。按影响程度分三级：\n"
    "  - 大：直接威胁主角核心利益（逐出家门、当众羞辱、核心关系破裂等），不可逆\n"
    "  - 中：明显伤害但尚可承受（被责骂、被冷暴力、小额损失等）\n"
    "  - 小：轻微不适（冷嘲热讽、小摩擦、被忽视等）\n"
    "- 好转：外部环境客观改善（真相揭露、外援帮助、反派受惩等）\n"
    "- 转折：主角自发的觉醒、关键决定或反击行动\n\n"
    "## 核心原则\n"
    "1. **围绕导语主线**：所有事件必须围绕导语建立的核心矛盾展开\n"
    "2. **人物行为合理**：每个角色的行为必须符合其身份和能力\n"
    "3. **梗要自然融入**：情节库只是灵感参考，用 0-2 个自然契合的梗远胜于堆砌不相关的梗\n"
    "4. **事件独立可用**：每个事件应该足够独立，用户可以灵活组合到任何章节\n"
    "5. **打压是真正的打压**：让主角实际受到伤害，不是单纯的对话或信息交换\n\n"
    "每套方案应该提供不同方向的情节选择（如方案1偏重家庭内部矛盾，方案2偏重外部压力等）。\n\n"
    "【严禁串戏】所有剧情必须严格符合上面指定的文章类型。\n"
    '【严禁偷懒桥段】禁止出现"私家侦探调查""请律师取证""黑客查资料"等主角通过花钱请外援直接获得关键信息/证据的情节。\n\n'
    "严格按以下 JSON 格式输出，只输出 JSON：\n"
    "```json\n"
    '{{\n'
    '  "options": [\n'
    '    {{\n'
    '      "title": "方案名称（如：层层揭秘型 / 双线反转型）",\n'
    '      "conflicts": [\n'
    '        {{\n'
    '          "id": 1,\n'
    '          "title": "事件标题（5-10字）",\n'
    '          "summary": "具体发生什么（2-3句话）",\n'
    '          "rhythm": "打压 或 好转 或 转折",\n'
    '          "level": "大 或 中 或 小（仅打压需要，好转和转折留空字符串）",\n'
    '          "emotion": "情绪走向（如：平静→愤怒）",\n'
    '          "tropes_used": ["使用的梗名称，没有则为空数组"],\n'
    '          "applicable_relations": "涉及的人物关系（如：夫妻、婆媳）"\n'
    '        }}\n'
    '      ],\n'
    '      "tropes_used": ["本方案使用的全部梗"]\n'
    '    }}\n'
    '  ]\n'
    '}}\n'
    "```"
)


def generate_story_structure(intro_text, outline, tone, story_type,
                              api_key, model, provider_type, base_url, count=3):
    guide = STORY_TYPE_GUIDE
    from database import get_trope_library_text
    lib = get_trope_library_text(story_type)
    tone_label = "爽文（大女主反击、打脸、逆袭）" if tone == "shuang" else "虐文（催泪、心碎、遗憾）"
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": STORY_STRUCTURE_PROMPT.format(
            intro_text=intro_text,
            tone_label=tone_label, count=count,
            story_type_guide=guide, trope_library=lib or "（暂无情节库数据）",
        )},
    ]
    raw = _call_llm(messages, api_key, model, provider_type, base_url, max_tokens=8192)
    m = re.search(r"\{[\s\S]*\}", raw)
    if not m:
        raise ValueError("AI 返回格式异常")
    return _parse_json_lenient(m.group())


# ──── 付费后情节生成 ────

POST_PAYWALL_PROMPT = (
    "你是一位顶级短篇小说编辑，擅长设计付费点后的反转和高潮情节。\n\n"
    "{story_type_guide}\n\n"
    "## 情节库参考（仅供灵感，不要硬凑）\n{trope_library}\n\n"
    "## 已确定的导语\n{intro_text}\n\n"
    "## 付费点前已确定的剧情\n{pre_paywall_structure}\n\n"
    "## 付费卡点\n{paywall_hook}\n\n"
    "## 用户期望的付费后走向\n{post_direction}\n\n"
    "## 风格\n{tone_label}\n\n"
    "## 任务\n"
    "基于以上已有的付费前剧情和用户期望的走向，生成 {count} 套完全不同的「付费后情节卡片」方案。\n"
    "用户会从这些卡片中选取，自行组装到付费后的章节中。\n\n"
    "每套方案包含 15-25 个独立的情节事件，三种类型：\n"
    "- 打压：付费后仍可有打压，但频率低于付费前，起到制造紧张感的作用\n"
    "- 好转：真相揭露、外援帮助、反派受惩、关系修复等正面事件\n"
    "- 转折：主角的关键决定、反击行动、身份揭示等\n\n"
    "## 核心原则\n"
    "1. **承接付费前剧情**：所有事件必须是付费前剧情的自然延续，因果清晰\n"
    "2. **符合走向**：围绕用户给出的走向展开，但可以有创意性延伸\n"
    "3. **付费后节奏**：好转和转折应该明显多于打压，让读者看到主角的成长和逆袭\n"
    "4. **高潮和结局**：方案中应包含适合做高潮和结局的事件\n"
    "5. **人物行为合理**：角色行为符合其身份，不能强行制造巧合\n\n"
    "【严禁串戏】所有剧情必须严格符合文章类型。\n"
    '【严禁偷懒桥段】禁止出现"私家侦探调查""请律师取证""黑客查资料"等偷懒情节。\n\n'
    "严格按以下 JSON 格式输出，只输出 JSON：\n"
    "```json\n"
    '{{\n'
    '  "options": [\n'
    '    {{\n'
    '      "title": "方案名称",\n'
    '      "conflicts": [\n'
    '        {{\n'
    '          "id": 1,\n'
    '          "title": "事件标题（5-10字）",\n'
    '          "summary": "具体发生什么（2-3句话）",\n'
    '          "rhythm": "打压 或 好转 或 转折",\n'
    '          "level": "大 或 中 或 小（仅打压需要，好转和转折留空字符串）",\n'
    '          "emotion": "情绪走向",\n'
    '          "tropes_used": [],\n'
    '          "applicable_relations": "涉及的人物关系"\n'
    '        }}\n'
    '      ],\n'
    '      "tropes_used": ["本方案使用的全部梗"]\n'
    '    }}\n'
    '  ]\n'
    '}}\n'
    "```"
)


def generate_post_paywall_structure(intro_text, pre_paywall_structure, paywall_hook,
                                     post_direction, tone, story_type,
                                     api_key, model, provider_type, base_url, count=3):
    guide = STORY_TYPE_GUIDE
    from database import get_trope_library_text
    lib = get_trope_library_text(story_type)
    tone_label = "爽文（大女主反击、打脸、逆袭）" if tone == "shuang" else "虐文（催泪、心碎、遗憾）"
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": POST_PAYWALL_PROMPT.format(
            intro_text=intro_text,
            pre_paywall_structure=pre_paywall_structure or "（暂无）",
            paywall_hook=paywall_hook or "（暂无）",
            post_direction=post_direction or "（用户未指定，请自行发挥）",
            tone_label=tone_label, count=count,
            story_type_guide=guide, trope_library=lib or "（暂无情节库数据）",
        )},
    ]
    raw = _call_llm(messages, api_key, model, provider_type, base_url, max_tokens=8192)
    m = re.search(r"\{[\s\S]*\}", raw)
    if not m:
        raise ValueError("AI 返回格式异常")
    return _parse_json_lenient(m.group())


# ──── 爆文结构分析 ────

ANALYZE_STRUCTURE_PROMPT = (
    "你是一位资深短篇小说编辑，擅长拆解爆文的结构。\n\n"
    + STORY_TYPE_GUIDE + "\n\n"
    "## 梗库参考\n" + TROPE_LIBRARY + "\n\n"
    "用户提供了一篇已标注结构的爆文原文，其中用【导语】【第X章】【付费点】等标记了结构。\n"
    "请仔细分析这篇文章：\n\n"
    "1. 判断文章类型（世情文/追妻文）\n"
    "2. 提取导语摘要\n"
    "3. 分析每一章的内容，按时间顺序列出每章中的打压、好转和转折事件，以及使用了哪些梗\n"
    "4. 找出付费点的位置和悬念——悬念必须基于付费点前最后发生的具体事件来写：主角正在做什么/即将做什么，读者已知什么信息，最想知道什么结果。不要写空泛的话。\n\n"
    "打压、好转、转折三种事件类型：\n"
    "- 打压：来自外部的负面事件，让主角受挫、让读者气愤/心疼\n"
    "- 好转：外部环境发生实际正面改变（真相揭露、外援帮助、反派受惩等）\n"
    "- 转折：主角自发的觉醒、关键决定或行动，预示剧情走向即将根本性变化。\n"
    "  例如：主角下定决心不再忍让（'从今天起我只为自己活'）、主角拉黑亲戚断绝关系、主角采取反击行动、主角揭露秘密摊牌等。\n"
    "  注意：单纯的哭泣/沮丧等情绪反应不算转折，必须有明确的决定或行动。\n\n"
    "打压事件的冲突等级（好转和转折不需要标等级）：\n"
    "- 大：直接威胁主角核心利益（逐出家门、当众羞辱、核心关系破裂、重大财产损失等），不可逆或影响面广\n"
    "- 中：明显伤害但尚可承受（被责骂、被冷暴力、小额损失、被孤立等），有痛感但可消化\n"
    "- 小：轻微不适（冷嘲热讽、小摩擦、被忽视等），不需特别应对\n"
    "注意：一章通常只有1-2个大冲突，其余应为中或小，请严格区分！\n"
    "转折通常出现在连续打压之后，标志主角开始反击或改变，每章最多1-2个转折。\n\n"
    "严格按以下 JSON 格式输出，只输出 JSON：\n"
    "```json\n"
    '{{\n'
    '  "title": "文章标题或概括（10字以内）",\n'
    '  "story_type": "世情文 或 追妻文",\n'
    '  "intro_summary": "导语概要（2-3句话）",\n'
    '  "paywall_after": 4,\n'
    '  "paywall_hook": "基于付费点前最后具体事件的悬念（如：主角拿刀架在脖子上威胁舅舅，读者想知道她能否脱身）",\n'
    '  "chapters": [\n'
    '    {{\n'
    '      "num": 1,\n'
    '      "title": "第1章",\n'
    '      "summary": "本章概要（1-2句话）",\n'
    '      "conflicts": [\n'
    '        {{\n'
    '          "title": "事件标题（5-10字）",\n'
    '          "summary": "具体描述（1-2句话）",\n'
    '          "level": "大 或 中 或 小（仅打压需要，好转和转折留空字符串）",\n'
    '          "rhythm": "打压 或 好转 或 转折",\n'
    '          "tropes_used": ["使用的梗"],\n'
    '          "applicable_relations": "人物关系"\n'
    '        }}\n'
    '      ]\n'
    '    }}\n'
    '  ]\n'
    '}}\n'
    "```\n\n"
    "---\n\n【原文】\n{text}"
)


def analyze_article_structure(text, api_key, model, provider_type, base_url):
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": ANALYZE_STRUCTURE_PROMPT.format(text=text)},
    ]
    raw = _call_llm(messages, api_key, model, provider_type, base_url, max_tokens=8192)
    m = re.search(r"\{[\s\S]*\}", raw)
    if not m:
        raise ValueError("AI 返回格式异常")
    return json.loads(m.group())


EXTRACT_STYLE_PROMPT = (
    "对比 AI 生成的原文和用户修改后的版本，总结用户的写作风格偏好。\n\n"
    "## AI 原文\n{original}\n\n"
    "## 用户修改后\n{revised}\n\n"
    "请总结 3-5 条具体、可执行的写作偏好规则，每条一行，以「- 」开头。\n"
    "示例格式：\n"
    "- 避免使用「仿佛」「宛如」等比喻词\n"
    "- 对话简短直接，每句不超过20字\n"
    "- 不需要天气和环境描写\n"
    "- 用动作和对话代替心理独白"
)


# ──────────── JSON 解析 ────────────

def _parse_rhythm_json(text: str):
    """从 AI 响应中提取结构化 JSON（支持对象和数组）"""
    # 1) 代码块提取（支持 3~6 个反引号、各种空白）
    for pat in [
        r'`{3,}(?:json)?\s*\n([\s\S]*?)\n\s*`{3,}',
        r'`{3,}(?:json)?\s*([\s\S]*?)`{3,}',
    ]:
        m = re.search(pat, text)
        if m:
            try:
                return json.loads(m.group(1).strip())
            except json.JSONDecodeError:
                pass

    # 2) 整段解析
    try:
        return json.loads(text.strip())
    except json.JSONDecodeError:
        pass

    # 3) 提取最外层 {}（对象）—— 优先于数组，因为大部分返回都是对象
    m = re.search(r'\{[\s\S]*\}', text)
    if m:
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            pass

    # 4) 提取最外层 []（数组）
    m = re.search(r'\[[\s\S]*\]', text)
    if m:
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            pass

    return {
        "overall_trend": "未能解析",
        "overall_summary": text[:200],
        "suppressions": [],
        "improvements": [],
    }


# ──────────── 生成函数 ────────────

def generate_core_summary(full_text, api_key, model, provider_type, base_url):
    t = full_text
    if len(t) > 60000:
        t = t[:30000] + "\n\n...[省略]...\n\n" + t[-30000:]
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": CORE_SUMMARY_PROMPT.format(text=t)},
    ]
    return _call_llm(messages, api_key, model, provider_type, base_url, max_tokens=4096)


def generate_module_summary(content, module_id, context, api_key, model, ptype, burl):
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": MODULE_SUMMARY_PROMPT.format(
            module_id=module_id, context=context, content=content[:15000],
        )},
    ]
    return _call_llm(messages, api_key, model, ptype, burl, max_tokens=1024)


def generate_module_rhythm(content, module_id, context, api_key, model, ptype, burl, story_type=""):
    from database import get_trope_library_text
    lib = get_trope_library_text(story_type)
    trope_ref = f"## 梗库参考（优先从中识别）\n{lib}" if lib else "（暂无梗库参考，请自行识别常见梗）"
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": MODULE_RHYTHM_PROMPT.format(
            module_id=module_id, context=context, content=content[:15000],
            trope_ref=trope_ref,
        )},
    ]
    raw = _call_llm(messages, api_key, model, ptype, burl, max_tokens=3000)
    return _parse_rhythm_json(raw)


def generate_quick_summary(full_text, api_key, model, provider_type, base_url):
    t = full_text
    if len(t) > 60000:
        t = t[:30000] + "\n\n...[省略]...\n\n" + t[-30000:]
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": QUICK_SUMMARY_PROMPT.format(text=t)},
    ]
    raw = _call_llm(messages, api_key, model, provider_type, base_url, max_tokens=2048)
    parsed = _parse_rhythm_json(raw)
    # 兜底确保字段存在
    if "one_line_conflict" not in parsed:
        parsed["one_line_conflict"] = parsed.get("overall_summary", "")
    if "protagonist" not in parsed:
        parsed["protagonist"] = {"name": "主角", "identity": ""}
    if "characters" not in parsed:
        parsed["characters"] = []
    return parsed


# ──────────── 改写函数 ────────────

def suggest_new_characters(quick_summary: dict, api_key, model, provider, custom_base_url=None):
    ptype, burl = resolve_provider(provider, custom_base_url)
    chars_info = {
        "protagonist": quick_summary.get("protagonist", {}),
        "one_line_conflict": quick_summary.get("one_line_conflict", ""),
        "characters": quick_summary.get("characters", []),
    }
    messages = [
        {"role": "system", "content": REWRITE_SYSTEM},
        {"role": "user", "content": SUGGEST_CHARACTERS_PROMPT.format(
            characters_json=json.dumps(chars_info, ensure_ascii=False, indent=2)
        )},
    ]
    raw = _call_llm(messages, api_key, model, ptype, burl, max_tokens=8192)
    parsed = _parse_rhythm_json(raw)
    if isinstance(parsed, list):
        return parsed
    if isinstance(parsed, dict):
        for key in ("suggestions", "plans", "schemes"):
            if key in parsed and isinstance(parsed[key], list):
                return parsed[key]
        return [parsed]
    return []


def _build_mapping_text(char_mapping: dict) -> tuple[str, str, str]:
    """返回 (old_protagonist, new_protagonist, new_identity, mapping_lines)"""
    proto = char_mapping.get("protagonist", {})
    old_p = proto.get("original_name", "主角")
    new_p = proto.get("new_name", "主角")
    new_id = proto.get("new_identity", "")
    lines = []
    for m in char_mapping.get("mapping", []):
        lines.append(f"- {m['original_name']} → {m['new_name']}（{m.get('new_relation', '')}）：{m.get('new_behavior', '')}")
    return old_p, new_p, new_id, "\n".join(lines)


def _format_events(events: list[dict], label: str) -> str:
    if not events:
        return f"  （本模块无{label}事件）"
    parts = []
    for i, e in enumerate(events, 1):
        desc = e.get('method') or e.get('content', '')
        parts.append(f"  {i}. [{e.get('source', '?')}] {desc} → {e.get('impact', '')}")
    return "\n".join(parts)


def generate_rewrite_outline(quick_summary, char_mapping, api_key, model, provider, custom_base_url=None):
    ptype, burl = resolve_provider(provider, custom_base_url)
    original_info = json.dumps({
        "one_line_conflict": quick_summary.get("one_line_conflict", ""),
        "protagonist": quick_summary.get("protagonist", {}),
        "characters": quick_summary.get("characters", []),
    }, ensure_ascii=False, indent=2)
    _, _, _, mapping_lines = _build_mapping_text(char_mapping)
    proto = char_mapping.get("protagonist", {})
    mapping_text = (
        f"主角：{proto.get('original_name', '主角')} → "
        f"{proto.get('new_name', '?')}（{proto.get('new_identity', '')}）\n{mapping_lines}"
    )
    messages = [
        {"role": "system", "content": REWRITE_SYSTEM},
        {"role": "user", "content": GENERATE_OUTLINE_PROMPT.format(
            original_info=original_info, char_mapping_text=mapping_text,
        )},
    ]
    raw = _call_llm(messages, api_key, model, ptype, burl, max_tokens=2048)
    return _parse_rhythm_json(raw)


def generate_chapter_outlines(outline, original_modules, original_summaries,
                              api_key, model, provider, custom_base_url=None,
                              event_library=None, event_source_mode="ai"):
    ptype, burl = resolve_provider(provider, custom_base_url)
    summary_map = {ms["module_id"]: ms for ms in original_summaries}
    modules_data = []
    for mod in original_modules:
        mid = mod["module_id"]
        ms = summary_map.get(mid, {})
        rhythm = ms.get("rhythm", {})
        wc = mod.get("word_count", {})
        cn = wc.get("chinese_chars", 0) if isinstance(wc, dict) else 0
        modules_data.append({
            "module_id": mid,
            "title": mod.get("title", ""),
            "chinese_chars": cn,
            "suppressions_count": len(rhythm.get("suppressions", [])),
            "improvements_count": len(rhythm.get("improvements", [])),
            "summary": ms.get("summary", ""),
        })
    event_section = ""
    if event_library and event_source_mode in ("library", "mixed"):
        event_section = "## 可参考的真实事件素材库\n"
        event_section += "以下是用户提供的真实生活中的打压/好转事件素材。"
        if event_source_mode == "library":
            event_section += "请**优先**使用这些素材来设计情节，根据人物关系适配到改写的角色上。"
        else:
            event_section += "可以参考这些素材获取灵感，也可以结合自己的创意，让情节更真实、更有细节。"
        event_section += "\n\n"
        for ev in event_library:
            event_section += (
                f"- 【{ev['event_type']}】{ev['relationship']}｜"
                f"{ev['role_a']}→{ev['role_b']}｜"
                f"场景：{ev.get('scene', '')}｜"
                f"事件：{ev['description']}｜"
                f"情绪点：{ev.get('emotional_trigger', '')}\n"
            )
        event_section += "\n"

    messages = [
        {"role": "system", "content": REWRITE_SYSTEM},
        {"role": "user", "content": GENERATE_CHAPTER_OUTLINES_PROMPT.format(
            outline_json=json.dumps(outline, ensure_ascii=False, indent=2),
            module_count=len(modules_data),
            modules_data=json.dumps(modules_data, ensure_ascii=False, indent=2),
            event_library_section=event_section,
        )},
    ]
    raw = _call_llm(messages, api_key, model, ptype, burl, max_tokens=8192)
    print(f"[DEBUG gen_chapter_outlines] raw LLM response length={len(raw)}, first 800 chars: {raw[:800]}")
    parsed = _parse_rhythm_json(raw)
    print(f"[DEBUG gen_chapter_outlines] parsed type={type(parsed).__name__}")
    if isinstance(parsed, list):
        print(f"[DEBUG gen_chapter_outlines] parsed is list, len={len(parsed)}")
        return parsed
    if isinstance(parsed, dict):
        print(f"[DEBUG gen_chapter_outlines] parsed is dict, keys={list(parsed.keys())}")
        for key in ("chapters", "modules", "chapter_outlines"):
            if key in parsed and isinstance(parsed[key], list):
                return parsed[key]
    print(f"[DEBUG gen_chapter_outlines] FAILED TO PARSE! Returning empty list. Raw last 500 chars: {raw[-500:]}")
    return []


def generate_chapter_text(outline, chapter_outline, style_notes,
                          api_key, model, provider, custom_base_url=None,
                          event_library=None, event_source_mode="ai"):
    ptype, burl = resolve_provider(provider, custom_base_url)
    sups = chapter_outline.get("suppressions", [])
    imps = chapter_outline.get("improvements", [])
    style_section = ""
    if style_notes and style_notes.strip():
        style_section = f"\n## 用户写作风格偏好（严格遵守）\n{style_notes}"
    if event_library and event_source_mode in ("library", "mixed"):
        style_section += "\n\n## 真实事件素材参考\n"
        style_section += "写作时请参考以下素材的细节质感，让情节更真实、更有画面感：\n"
        for ev in event_library:
            style_section += f"- {ev['description']}（情绪点：{ev.get('emotional_trigger', '')}）\n"
    messages = [
        {"role": "system", "content": REWRITE_SYSTEM},
        {"role": "user", "content": GENERATE_CHAPTER_TEXT_PROMPT.format(
            module_id=chapter_outline.get("module_id", "?"),
            core_conflict=outline.get("core_conflict", ""),
            protagonist_name=outline.get("protagonist", {}).get("name", ""),
            protagonist_identity=outline.get("protagonist", {}).get("identity", ""),
            conflict_arc=outline.get("conflict_arc", ""),
            chapter_title=chapter_outline.get("title", ""),
            chapter_summary=chapter_outline.get("summary", ""),
            characters_present="、".join(chapter_outline.get("characters_present", [])),
            sup_count=len(sups),
            sup_detail=_format_events(sups, "打压"),
            imp_count=len(imps),
            imp_detail=_format_events(imps, "好转"),
            emotional_beat=chapter_outline.get("emotional_beat", ""),
            target_words=chapter_outline.get("target_words", 1000),
            style_section=style_section,
        )},
    ]
    return _call_llm(messages, api_key, model, ptype, burl, max_tokens=8192, temperature=0.7)


def extract_style_preferences(original_text, revised_text,
                              api_key, model, provider, custom_base_url=None):
    ptype, burl = resolve_provider(provider, custom_base_url)
    messages = [
        {"role": "system", "content": REWRITE_SYSTEM},
        {"role": "user", "content": EXTRACT_STYLE_PROMPT.format(
            original=original_text[:3000], revised=revised_text[:3000],
        )},
    ]
    return _call_llm(messages, api_key, model, ptype, burl, max_tokens=512)


# ──────────── 导语分析函数 ────────────

def extract_text_from_image(image_b64, media_type, api_key, model, provider_type, base_url):
    return _call_llm_vision(
        INTRO_OCR_PROMPT, image_b64, media_type,
        api_key, model, provider_type, base_url,
        max_tokens=4096, temperature=0.1,
    )


def analyze_introduction(text, api_key, model, provider_type, base_url):
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": INTRO_ANALYSIS_PROMPT.format(text=text)},
    ]
    raw = _call_llm(messages, api_key, model, provider_type, base_url, max_tokens=2048)
    parsed = _parse_rhythm_json(raw)
    for key in ("scores", "verdict", "strengths", "weaknesses", "suggestions"):
        if key not in parsed:
            parsed[key] = {} if key == "scores" else ([] if key != "verdict" else "")
    return parsed


def rewrite_introduction(text, analysis, api_key, model, provider_type, base_url, tone="shuang", custom_prompt="", story_type=""):
    analysis_summary = f"综合评分：{analysis.get('scores', {}).get('overall', '?')}/10\n"
    analysis_summary += f"判断：{analysis.get('verdict', '')}\n"
    analysis_summary += "不足：" + "；".join(analysis.get("weaknesses", [])) + "\n"
    analysis_summary += "建议：" + "；".join(analysis.get("suggestions", []))

    tropes = analysis.get("tropes_detected", [])
    if tropes:
        original_tropes = analysis.get("trope_combination", "")
        original_tropes += "\n详细：\n"
        for t in tropes:
            name = t.get("name", "")
            evidence = t.get("evidence", "")
            effectiveness = t.get("effectiveness", "")
            original_tropes += f"- {name}：{evidence}（{effectiveness}）\n"
    else:
        original_tropes = "原文未使用明显的梗"

    intro_type = analysis.get("intro_type", {})
    if intro_type:
        original_intro_type = (
            f"类型：{intro_type.get('primary', '未识别')}"
            f"（{intro_type.get('analysis', '')}）"
        )
        if intro_type.get("better_type"):
            original_intro_type += f"\n建议：{intro_type['better_type']}"
    else:
        original_intro_type = "未识别导语类型"

    tone_instructions = TONE_INSTRUCTIONS.get(tone, TONE_INSTRUCTIONS["shuang"])

    resolved_type = story_type or analysis.get("story_type", {}).get("type", "世情文")
    story_type_guide = STORY_TYPE_REWRITE_GUIDE.get(resolved_type, STORY_TYPE_REWRITE_GUIDE["世情文"])
    trope_library_text = TROPE_LIBRARY_SHIQING if resolved_type == "世情文" else TROPE_LIBRARY_ZHUIQI

    prompt_text = INTRO_REWRITE_PROMPT.format(
        original_text=text,
        analysis_summary=analysis_summary,
        original_intro_type=original_intro_type,
        original_tropes=original_tropes,
        tone_instructions=tone_instructions,
        story_type_guide=story_type_guide,
        trope_library_text=trope_library_text,
    )

    if custom_prompt and custom_prompt.strip():
        prompt_text += (
            "\n\n## 【用户额外要求 — 最高优先级】\n"
            "以下是用户的自定义改写要求，必须严格遵守，优先级高于上面的默认规则：\n"
            f"{custom_prompt.strip()}\n"
        )

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": prompt_text},
    ]
    raw = _call_llm(messages, api_key, model, provider_type, base_url, max_tokens=8192, temperature=0.7)
    parsed = _parse_rhythm_json(raw)
    if isinstance(parsed, dict) and "versions" in parsed:
        return parsed["versions"]
    if isinstance(parsed, list) and len(parsed) > 0 and isinstance(parsed[0], dict) and "text" in parsed[0]:
        return parsed

    # 专用回退：从 raw 中逐层尝试提取 versions
    for extract_fn in [
        lambda t: json.loads(t.strip()),
        lambda t: json.loads(re.search(r'\{[\s\S]*\}', t).group(0)),
        lambda t: json.loads(re.search(r'\[[\s\S]*\]', t).group(0)),
    ]:
        try:
            obj = extract_fn(raw)
            if isinstance(obj, dict) and "versions" in obj:
                return obj["versions"]
            if isinstance(obj, list) and len(obj) > 0 and isinstance(obj[0], dict):
                return obj
        except Exception:
            continue

    return [{"style": "改写版", "trope_formula": "", "tropes_used": [], "text": raw, "highlights": ""}]


def _extract_options(raw):
    """从 AI 返回中提取 options 列表"""
    parsed = _parse_rhythm_json(raw)
    if isinstance(parsed, dict) and "options" in parsed:
        return parsed["options"]
    if isinstance(parsed, list) and len(parsed) > 0 and isinstance(parsed[0], dict):
        return parsed
    for fn in [
        lambda t: json.loads(t.strip()),
        lambda t: json.loads(re.search(r'\{[\s\S]*\}', t).group(0)),
    ]:
        try:
            obj = fn(raw)
            if isinstance(obj, dict) and "options" in obj:
                return obj["options"]
        except Exception:
            continue
    return [{"title": "方案", "scenes": [], "tropes_used": [], "word_estimate": "", "error": raw[:500]}]


def _resolve_type_assets(story_type):
    st = story_type or "世情文"
    guide = STORY_TYPE_REWRITE_GUIDE.get(st, STORY_TYPE_REWRITE_GUIDE["世情文"])
    lib = TROPE_LIBRARY_SHIQING if st == "世情文" else TROPE_LIBRARY_ZHUIQI
    return guide, lib


def generate_plot_before_paywall(intro_text, core_conflict, tropes, tone, api_key, model, provider_type, base_url, count=10, story_type="", hot_tropes_ref=""):
    tone_label = "爽文（逆袭打脸、翻盘碾压）" if tone == "shuang" else "虐文（虐心催泪、错过牺牲）"
    guide, lib = _resolve_type_assets(story_type)
    if hot_tropes_ref:
        lib = lib + "\n\n" + hot_tropes_ref
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": PLOT_BEFORE_PAYWALL_PROMPT.format(
            intro_text=intro_text, core_conflict=core_conflict,
            tropes=tropes, tone_label=tone_label, count=count,
            story_type_guide=guide, trope_library=lib,
        )},
    ]
    max_tok = 4096 if count <= 3 else 8192
    raw = _call_llm(messages, api_key, model, provider_type, base_url, max_tokens=max_tok, temperature=0.7)
    return _extract_options(raw)


REGEN_SINGLE_PRE_PLOT_PROMPT = (
    "你是一位顶级短篇小说编辑，现在要基于已确定的导语，设计 1 个新的「付费点之前」剧情方案。\n\n"
    "{story_type_guide}\n\n"
    "## 本文可用的梗库（只能从这里选梗！）\n{trope_library}\n\n"
    "## 已确定的导语\n{intro_text}\n\n"
    "## 核心冲突\n{core_conflict}\n\n"
    "## 使用的梗\n{tropes}\n\n"
    "## 风格\n{tone_label}\n\n"
    "## 已有的方案（你必须避开这些方案的思路，生成完全不同的新方案）\n{existing_summaries}\n\n"
    "## 任务\n"
    "设计 1 个与上述方案完全不同的「付费点前」剧情走向。\n"
    "【严禁串戏】所有剧情必须严格符合上面指定的文章类型，不要混用另一类型的梗和冲突模式。\n"
    '【严禁偷懒桥段】禁止出现"私家侦探调查""请律师取证""黑客查资料"等主角通过花钱请外援直接获得关键信息/证据的情节，所有反转和揭露必须通过主角自身行动、亲眼所见、偶然发现或对方露馅来推进。\n'
    "要求：剧情走向、梗的选择、情绪递进方式都必须和已有方案有明显差异。\n\n"
    "严格按以下 JSON 格式输出，只输出 JSON：\n"
    "```json\n"
    '{{\n'
    '  "title": "方案名称",\n'
    '  "scenes": [\n'
    '    {{\n'
    '      "scene_num": 1,\n'
    '      "title": "场景标题",\n'
    '      "summary": "这个场景发生什么（2-3句话）",\n'
    '      "emotion": "情绪走向",\n'
    '      "tropes_used": ["本场景使用的梗名称"]\n'
    '    }}\n'
    '  ],\n'
    '  "paywall_hook": "付费点悬念",\n'
    '  "tropes_used": ["梗1", "梗2"],\n'
    '  "word_estimate": "预估字数"\n'
    '}}\n'
    "```"
)

PRE_PAYWALL_OUTLINE_PROMPT = (
    "你是一位顶级短篇小说编辑。根据以下素材，将付费点前的内容规划成**恰好 4 个章节**。\n\n"
    "{story_type_guide}\n\n"
    "## 已确定的导语\n{intro_text}\n\n"
    "## 核心冲突\n{core_conflict}\n\n"
    "## 风格\n{tone_label}\n\n"
    "## 用户选定的剧情方案（必须严格按此剧情写！）\n{selected_plots}\n\n"
    "## 任务\n"
    "**必须严格按照「用户选定的剧情方案」中的场景顺序和内容来规划章节**，不要自行编造新的剧情线。\n"
    "将以上剧情拆分为**恰好 4 个章节**（不多不少）。导语已写好不算在内，从导语之后开始。\n"
    "你可以在场景之间适当补充过渡和铺垫，但核心事件和场景必须与用户选定的方案一致。\n"
    "最后一章必须停在付费点悬念处。\n"
    "全文总目标 5000-6000 字，所以每章 target_words 必须设为 1400。\n\n"
    "严格按以下 JSON 输出，只输出 JSON：\n"
    "```json\n"
    '{{\n'
    '  "chapters": [\n'
    '    {{\n'
    '      "chapter_num": 1,\n'
    '      "title": "章节标题",\n'
    '      "content_outline": "本章要写的具体内容（3-5句话，包含关键对话和动作）",\n'
    '      "emotion_arc": "情绪走向（如：平静→疑惑→不安）",\n'
    '      "target_words": 1400\n'
    '    }}\n'
    '  ]\n'
    '}}\n'
    "```"
)

PRE_PAYWALL_CHAPTER_PROMPT = (
    "你是一位顶级短篇小说作家，现在要写第 {chapter_num} 章的正文。\n\n"
    "{story_type_guide}\n\n"
    "## 已确定的导语（参考人物、背景和叙述人称，不要重写导语）\n{intro_text}\n\n"
    "## 核心冲突\n{core_conflict}\n\n"
    "## 风格\n{tone_label}\n\n"
    "## 完整章节规划\n{full_outline}\n\n"
    "## 本章任务\n"
    "章节标题：{chapter_title}\n"
    "本章内容规划：{chapter_outline}\n"
    "情绪走向：{emotion_arc}\n"
    "目标字数：{target_words} 字\n\n"
    "{prev_context}"
    "{paywall_note}"
    "## 人称要求（铁律！）\n"
    "**必须使用女主角第一人称「我」来叙述**。全文以女主视角展开，用「我」讲故事。\n"
    "参考导语中的人称和口吻，保持一致。绝对禁止使用第三人称「她」来指代女主。\n\n"
    "## 剧情一致性（铁律！）\n"
    "**你只能写「本章内容规划」中描述的事件**，禁止自行编造新的剧情、新的人物或新的事件。\n"
    "本章内容规划写了什么，你就写什么，一字不差地还原场景意图。\n\n"
    "## 字数要求\n"
    "本章目标 {target_words} 字左右，允许范围 {target_words}~{target_words}+200 字。\n\n"
    "## 文风铁律\n"
    "- 禁止堆砌形容词、副词\n"
    "- 禁止大段心理描写和抒情，内心感受一句话带过\n"
    "- 对话推动剧情，70% 以上是对话 + 动作\n"
    "- 短句为主，一句不超 20 字\n"
    "- 动作代替形容：不写「我很生气」，写「我把杯子摔在桌上」\n"
    "- 网文快节奏叙事风格\n\n"
    "直接输出本章正文（以「第{chapter_num}章 {chapter_title}」开头），不要输出 JSON，不要加解释。"
)


def regen_single_pre_plot(intro_text, core_conflict, tropes, tone,
                          existing_plots, api_key, model, provider_type, base_url, story_type="", hot_tropes_ref=""):
    tone_label = "爽文（逆袭打脸、翻盘碾压）" if tone == "shuang" else "虐文（虐心催泪、错过牺牲）"
    guide, lib = _resolve_type_assets(story_type)
    if hot_tropes_ref:
        lib = lib + "\n\n" + hot_tropes_ref
    summaries = []
    for i, p in enumerate(existing_plots):
        scenes_txt = "; ".join(f"{s.get('title','')}: {s.get('summary','')}" for s in (p.get("scenes") or []))
        summaries.append(f"方案{i+1}「{p.get('title','')}」: {scenes_txt}")
    existing_summaries = "\n".join(summaries) if summaries else "暂无"

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": REGEN_SINGLE_PRE_PLOT_PROMPT.format(
            intro_text=intro_text, core_conflict=core_conflict,
            tropes=tropes, tone_label=tone_label,
            existing_summaries=existing_summaries,
            story_type_guide=guide, trope_library=lib,
        )},
    ]
    raw = _call_llm(messages, api_key, model, provider_type, base_url, max_tokens=2048, temperature=0.8)
    parsed = _parse_rhythm_json(raw)
    if isinstance(parsed, dict) and "title" in parsed:
        return parsed
    if isinstance(parsed, dict) and "options" in parsed and parsed["options"]:
        return parsed["options"][0]
    if isinstance(parsed, list) and parsed:
        return parsed[0]
    return {"title": "新方案", "scenes": [], "paywall_hook": "", "tropes_used": [], "word_estimate": ""}


def generate_pre_paywall_text(intro_text, core_conflict, tone, selected_plots,
                              api_key, model, provider_type, base_url, story_type="",
                              progress_cb=None):
    """分章生成付费点前正文：先规划章节，再逐章写作"""
    tone_label = "爽文（逆袭打脸、翻盘碾压）" if tone == "shuang" else "虐文（虐心催泪、错过牺牲）"
    guide, _ = _resolve_type_assets(story_type)
    plots_text = ""
    for i, p in enumerate(selected_plots):
        plots_text += f"\n### 方案{i+1}：{p.get('title', '')}\n"
        for s in (p.get("scenes") or []):
            plots_text += f"- 场景{s.get('scene_num','')}: {s.get('title','')}\n  {s.get('summary','')}\n  情绪：{s.get('emotion','')}\n"
        plots_text += f"付费点悬念：{p.get('paywall_hook','')}\n"
        plots_text += f"使用的梗：{', '.join(p.get('tropes_used', []))}\n"

    if progress_cb:
        progress_cb("正在规划章节结构...")

    outline_msgs = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": PRE_PAYWALL_OUTLINE_PROMPT.format(
            intro_text=intro_text, core_conflict=core_conflict,
            tone_label=tone_label, selected_plots=plots_text,
            story_type_guide=guide,
        )},
    ]
    outline_raw = _call_llm(outline_msgs, api_key, model, provider_type, base_url, max_tokens=2048, temperature=0.5)
    outline = _parse_rhythm_json(outline_raw)
    chapters = outline.get("chapters", []) if isinstance(outline, dict) else []
    if not chapters:
        chapters = [
            {"chapter_num": 1, "title": "开端", "content_outline": "承接导语，展开主线矛盾", "emotion_arc": "平静→不安", "target_words": 1400},
            {"chapter_num": 2, "title": "升级", "content_outline": "矛盾加剧，新的冲突出现", "emotion_arc": "不安→愤怒", "target_words": 1400},
            {"chapter_num": 3, "title": "转折", "content_outline": "意外转折，局面失控", "emotion_arc": "愤怒→震惊", "target_words": 1400},
            {"chapter_num": 4, "title": "悬念", "content_outline": "推向高潮，停在付费点", "emotion_arc": "震惊→欲罢不能", "target_words": 1400},
        ]

    chapters = chapters[:4]
    for ch in chapters:
        ch["target_words"] = max(ch.get("target_words", 1400), 1400)

    outline_text = ""
    for ch in chapters:
        outline_text += f"第{ch['chapter_num']}章 {ch['title']}：{ch['content_outline']}（{ch['emotion_arc']}，必须写满{ch.get('target_words', 1400)}字以上）\n"

    all_chapters = []
    for idx, ch in enumerate(chapters):
        if progress_cb:
            progress_cb(f"正在写第 {ch['chapter_num']}/{len(chapters)} 章：{ch['title']}...")

        prev_context = ""
        if all_chapters:
            last_text = all_chapters[-1]
            tail = last_text[-500:] if len(last_text) > 500 else last_text
            prev_context = f"## 上一章结尾（请自然衔接）\n...{tail}\n\n"

        ch_msgs = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": PRE_PAYWALL_CHAPTER_PROMPT.format(
                chapter_num=ch["chapter_num"],
                chapter_title=ch["title"],
                chapter_outline=ch["content_outline"],
                emotion_arc=ch.get("emotion_arc", ""),
                target_words=ch.get("target_words", 1000),
                intro_text=intro_text,
                core_conflict=core_conflict,
                tone_label=tone_label,
                full_outline=outline_text,
                story_type_guide=guide,
                prev_context=prev_context,
            )},
        ]
        ch_raw = _call_llm(ch_msgs, api_key, model, provider_type, base_url, max_tokens=4096, temperature=0.7)
        all_chapters.append(ch_raw.strip())

    return "\n\n".join(all_chapters)


def generate_plot_after_paywall(intro_text, core_conflict, tropes, tone,
                                pre_paywall_plot, paywall_hook,
                                api_key, model, provider_type, base_url, story_type=""):
    tone_label = "爽文（逆袭打脸、翻盘碾压）" if tone == "shuang" else "虐文（虐心催泪、错过牺牲）"
    guide, lib = _resolve_type_assets(story_type)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": PLOT_AFTER_PAYWALL_PROMPT.format(
            intro_text=intro_text, core_conflict=core_conflict,
            tropes=tropes, tone_label=tone_label,
            pre_paywall_plot=pre_paywall_plot, paywall_hook=paywall_hook,
            story_type_guide=guide, trope_library=lib,
        )},
    ]
    raw = _call_llm(messages, api_key, model, provider_type, base_url, max_tokens=4096, temperature=0.7)
    return _extract_options(raw)


def generate_full_story(intro_text, core_conflict, tone, full_outline,
                        api_key, model, provider_type, base_url):
    tone_label = "爽文（逆袭打脸、翻盘碾压）" if tone == "shuang" else "虐文（虐心催泪、错过牺牲）"
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": GENERATE_FULL_TEXT_PROMPT.format(
            intro_text=intro_text, core_conflict=core_conflict,
            tone_label=tone_label, full_outline=full_outline,
        )},
    ]
    return _call_llm(messages, api_key, model, provider_type, base_url, max_tokens=16384, temperature=0.7)


def stream_full_story(intro_text, core_conflict, tone, full_outline,
                      api_key, model, provider_type, base_url):
    tone_label = "爽文（逆袭打脸、翻盘碾压）" if tone == "shuang" else "虐文（虐心催泪、错过牺牲）"
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": GENERATE_FULL_TEXT_PROMPT.format(
            intro_text=intro_text, core_conflict=core_conflict,
            tone_label=tone_label, full_outline=full_outline,
        )},
    ]
    yield from _stream_llm(messages, api_key, model, provider_type, base_url, max_tokens=16384, temperature=0.7)


def generate_all_summaries(full_text, modules, api_key, model, provider, custom_base_url=None):
    """返回结构化分析结果"""
    ptype, burl = resolve_provider(provider, custom_base_url)

    # 速览（一句话冲突 + 人物角色）
    quick_summary = generate_quick_summary(full_text, api_key, model, ptype, burl)

    core_summary = generate_core_summary(full_text, api_key, model, ptype, burl)
    ctx = core_summary[:2000]

    module_results = []
    for mod in modules:
        mid = mod["module_id"]

        summary = generate_module_summary(
            mod["content"], mid, ctx, api_key, model, ptype, burl
        )
        rhythm = generate_module_rhythm(
            mod["content"], mid, ctx, api_key, model, ptype, burl
        )

        module_results.append({
            "module_id": mid,
            "title": mod["title"],
            "summary": summary,
            "rhythm": rhythm,
        })

    return {
        "quick_summary": quick_summary,
        "core_summary": core_summary,
        "module_summaries": module_results,
    }


def extract_tropes_from_intro(text, api_key, model, provider_type, base_url):
    """只分析导语文本（短文本，不需要先摘要）"""
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": TROPE_EXTRACT_PROMPT.format(intro=text, summary="（无完整剧情摘要，仅根据导语分析）")},
    ]
    raw = _call_llm(messages, api_key, model, provider_type, base_url, max_tokens=2048)
    return _normalize_trope_result(raw)


def extract_tropes_full(full_text, api_key, model, provider_type, base_url):
    """两步走：先用全文生成剧情摘要，再从导语+摘要中提取全部梗"""
    intro = full_text[:800]

    # Step 1: 全文 → 剧情摘要
    messages_s = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": TROPE_SUMMARIZE_PROMPT.format(text=full_text)},
    ]
    summary = _call_llm(messages_s, api_key, model, provider_type, base_url, max_tokens=1500)

    # Step 2: 导语 + 摘要 → 提取梗
    messages_e = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": TROPE_EXTRACT_PROMPT.format(intro=intro, summary=summary)},
    ]
    raw = _call_llm(messages_e, api_key, model, provider_type, base_url, max_tokens=2048)
    result = _normalize_trope_result(raw)
    result["plot_summary"] = summary
    return result


def _normalize_trope_result(raw):
    parsed = _parse_rhythm_json(raw)
    if not isinstance(parsed, dict):
        parsed = {}
    for key in ("story_type", "intro_type", "trope_combination", "conflict_type", "hook_summary", "plot_structure"):
        if key not in parsed:
            parsed[key] = ""
    if "tropes" not in parsed:
        parsed["tropes"] = []
    if "score" not in parsed:
        parsed["score"] = 0
    return parsed


EXTRACT_TROPES_FROM_TEXT_PROMPT = (
    "你是一位资深短篇小说编辑，擅长分析「梗」。\n\n"
    "以下文本可能是：\n"
    "1. 编辑的收文要求/热梗推荐\n"
    "2. 一段导语/故事片段\n"
    "3. 梗的列表或说明\n\n"
    "请从中提取出所有可以用于短篇网文创作的「梗」。\n\n"
    + STORY_TYPE_GUIDE + "\n\n"
    "请严格按以下 JSON 格式输出，只输出 JSON：\n"
    "```json\n"
    '{{\n'
    '  "tropes": [\n'
    '    {{\n'
    '      "name": "梗的简称（2-6字）",\n'
    '      "category": "分类（身份梗/金手指/剧情梗/写法结构/市井梗/打脸梗/时效热点梗）",\n'
    '      "description": "这个梗的含义和用法（1-2句话）",\n'
    '      "story_type": "适用类型（世情文/追妻文/通用）",\n'
    '      "applicable_relations": "适用人物关系（如：夫妻、父母与子女、婆媳、情侣等）"\n'
    '    }}\n'
    '  ]\n'
    '}}\n'
    "```\n\n"
    "---\n\n文本内容：\n\n{text}"
)


def extract_tropes_from_text(text, api_key, model, provider_type, base_url):
    """从任意文本中提取梗（用于小红书截图OCR后的文字、编辑收文要求等）"""
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": EXTRACT_TROPES_FROM_TEXT_PROMPT.format(text=text)},
    ]
    raw = _call_llm(messages, api_key, model, provider_type, base_url, max_tokens=2048)
    parsed = _parse_rhythm_json(raw)
    if not isinstance(parsed, dict):
        parsed = {"tropes": []}
    if "tropes" not in parsed:
        parsed["tropes"] = []
    return parsed
