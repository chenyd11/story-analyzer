"""
FastAPI 后端 — 短篇小说分析工具
"""

import json
import asyncio

from fastapi import FastAPI, UploadFile, File, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from fastapi.responses import Response
from sse_starlette.sse import EventSourceResponse
from analyzer import read_file, analyze
from ai_summary import (
    verify_api_key, resolve_provider,
    generate_quick_summary, generate_core_summary,
    generate_module_summary, generate_module_rhythm,
    suggest_new_characters, generate_rewrite_outline,
    generate_chapter_outlines, generate_chapter_text, extract_style_preferences,
    extract_text_from_image, analyze_introduction, rewrite_introduction,
    generate_plot_before_paywall, regen_single_pre_plot, generate_pre_paywall_text,
    generate_plot_after_paywall, generate_full_story,
    extract_tropes_from_intro, extract_tropes_full,
    extract_tropes_from_text,
    generate_story_structure,
    analyze_article_structure,
)
from export_docx import generate_docx
from feishu import create_feishu_doc
from event_library import generate_template as gen_event_template, parse_uploaded_excel
import database as db

app = FastAPI(title="Story Analyzer API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ──────────── 文件上传 & 解析 ────────────

@app.post("/api/upload")
async def upload_file(file: UploadFile = File(...)):
    data = await file.read()
    try:
        text = read_file(file_bytes=data, file_name=file.filename)
    except Exception as e:
        raise HTTPException(400, str(e))

    result = analyze(text)
    modules_out = []
    for m in result["modules"]:
        modules_out.append({
            "module_id": m["module_id"],
            "title": m["title"],
            "content": m["content"],
            "word_count": m["word_count"],
        })

    return {
        "filename": file.filename,
        "full_text": text,
        "total_word_count": result["total_word_count"],
        "modules": modules_out,
    }


# ──────────── API Key 验证 ────────────

class VerifyRequest(BaseModel):
    provider: str
    api_key: str
    model: str
    base_url: str | None = None


@app.post("/api/verify")
async def verify_key(req: VerifyRequest):
    ptype, burl = resolve_provider(req.provider, req.base_url)
    ok, msg = verify_api_key(req.api_key, req.model, ptype, burl)
    return {"success": ok, "message": msg}


# ──────────── AI 分析 ────────────

class AnalyzeRequest(BaseModel):
    full_text: str
    modules: list[dict]
    provider: str
    api_key: str
    model: str
    base_url: str | None = None


@app.post("/api/analyze")
async def analyze_ai(req: AnalyzeRequest):
    ptype, burl = resolve_provider(req.provider, req.base_url)
    ak, mdl = req.api_key, req.model
    modules = req.modules
    total_steps = 2 + len(modules) * 2  # quick_summary + core_summary + per-module (summary + rhythm)

    def _event(step: int, label: str, data=None):
        return json.dumps({
            "step": step, "total": total_steps, "label": label,
            "data": data,
        }, ensure_ascii=False)

    async def event_stream():
        step = 0
        try:
            step += 1
            yield {"event": "progress", "data": _event(step, "提取人物关系与核心冲突...")}
            qs = generate_quick_summary(req.full_text, ak, mdl, ptype, burl)

            story_type = ""
            if qs and isinstance(qs, dict):
                st = qs.get("story_type")
                if isinstance(st, dict):
                    story_type = st.get("type", "")
                elif isinstance(st, str):
                    story_type = st

            step += 1
            yield {"event": "progress", "data": _event(step, "生成核心内容总结...")}
            core = generate_core_summary(req.full_text, ak, mdl, ptype, burl)
            ctx = core[:2000]

            module_results = []
            for i, mod in enumerate(modules):
                mid = mod["module_id"]

                step += 1
                yield {"event": "progress", "data": _event(step, f"模块 {mid} — 生成梗概...")}
                summary = generate_module_summary(mod["content"], mid, ctx, ak, mdl, ptype, burl)

                step += 1
                yield {"event": "progress", "data": _event(step, f"模块 {mid} — 分析打压/好转 & 识别梗...")}
                rhythm = generate_module_rhythm(mod["content"], mid, ctx, ak, mdl, ptype, burl, story_type=story_type)

                module_results.append({
                    "module_id": mid,
                    "title": mod["title"],
                    "summary": summary,
                    "rhythm": rhythm,
                })

            tropes_collected = 0
            for mr in module_results:
                events = mr.get("rhythm", {}).get("events", [])
                for ev in events:
                    ev_name = (ev.get("event") or "").strip()
                    if not ev_name or ev_name in ("打压", "好转", "事件"):
                        continue
                    ev_rhythm = ev.get("type", "")
                    ev_level = ev.get("level", "")
                    tropes = ev.get("tropes_used", [])
                    category = "、".join(t for t in tropes if t) if tropes else ""
                    db.add_trope(
                        name=ev_name,
                        category=category,
                        description=ev.get("impact", ""),
                        story_type=story_type,
                        heat=3,
                        source="结构分析",
                        applicable_relations=ev.get("source", ""),
                        rhythm=ev_rhythm,
                        level=ev_level,
                    )
                    tropes_collected += 1

            result = {
                "quick_summary": qs,
                "core_summary": core,
                "module_summaries": module_results,
                "tropes_collected": tropes_collected,
            }
            yield {"event": "done", "data": json.dumps(result, ensure_ascii=False)}
        except Exception as e:
            yield {"event": "error", "data": json.dumps({"message": str(e)[:300]}, ensure_ascii=False)}

    return EventSourceResponse(event_stream())


# ──────────── 保存分析结果 ────────────

class SaveRequest(BaseModel):
    filename: str
    full_text: str
    total_word_count: dict
    modules: list[dict]
    core_summary: str
    module_summaries: list[dict]
    quick_summary: dict | None = None


@app.post("/api/save")
async def save_result(req: SaveRequest):
    try:
        article_id = db.save_article(
            filename=req.filename,
            full_text=req.full_text,
            total_word_count=req.total_word_count,
            modules=req.modules,
            core_summary=req.core_summary,
            module_summaries=req.module_summaries,
            quick_summary=req.quick_summary,
        )
        return {"id": article_id, "message": "saved"}
    except Exception as e:
        raise HTTPException(500, f"Save failed: {str(e)[:300]}")


# ──────────── 历史记录 ────────────

@app.get("/api/articles")
async def list_articles():
    return db.list_articles()


@app.get("/api/articles/{article_id}")
async def get_article(article_id: int):
    art = db.get_article(article_id)
    if not art:
        raise HTTPException(404, "Article not found")
    return art


@app.delete("/api/articles/{article_id}")
async def delete_article(article_id: int):
    db.delete_article(article_id)
    return {"message": "deleted"}


# ──────────── 横向对比 ────────────

@app.get("/api/compare")
async def compare_articles(ids: str = Query(..., description="逗号分隔的文章 ID")):
    try:
        id_list = [int(x.strip()) for x in ids.split(",") if x.strip()]
    except ValueError:
        raise HTTPException(400, "Invalid ID format")
    if len(id_list) < 2:
        raise HTTPException(400, "Need at least 2 articles to compare")
    return db.get_articles_for_compare(id_list)


# ──────────── 改写 ────────────

class SuggestCharsRequest(BaseModel):
    quick_summary: dict
    provider: str
    api_key: str
    model: str
    base_url: str | None = None


@app.post("/api/suggest-characters")
async def suggest_chars(req: SuggestCharsRequest):
    try:
        result = suggest_new_characters(
            quick_summary=req.quick_summary,
            api_key=req.api_key,
            model=req.model,
            provider=req.provider,
            custom_base_url=req.base_url,
        )
        return result
    except Exception as e:
        raise HTTPException(500, f"Character suggestion failed: {str(e)[:300]}")


class OutlineRequest(BaseModel):
    quick_summary: dict
    char_mapping: dict
    provider: str
    api_key: str
    model: str
    base_url: str | None = None


@app.post("/api/rewrite/outline")
async def gen_outline(req: OutlineRequest):
    try:
        return generate_rewrite_outline(
            quick_summary=req.quick_summary,
            char_mapping=req.char_mapping,
            api_key=req.api_key, model=req.model,
            provider=req.provider, custom_base_url=req.base_url,
        )
    except Exception as e:
        raise HTTPException(500, f"Outline generation failed: {str(e)[:300]}")


class ChapterOutlinesRequest(BaseModel):
    outline: dict
    original_modules: list[dict]
    original_summaries: list[dict]
    provider: str
    api_key: str
    model: str
    base_url: str | None = None
    event_source_mode: str = "ai"


@app.post("/api/rewrite/chapter-outlines")
async def gen_chapter_outlines(req: ChapterOutlinesRequest):
    try:
        event_lib = None
        if req.event_source_mode in ("library", "mixed"):
            event_lib = db.get_events_for_rewrite(limit=30)
        result = generate_chapter_outlines(
            outline=req.outline,
            original_modules=req.original_modules,
            original_summaries=req.original_summaries,
            api_key=req.api_key, model=req.model,
            provider=req.provider, custom_base_url=req.base_url,
            event_library=event_lib, event_source_mode=req.event_source_mode,
        )
        return result
    except Exception as e:
        raise HTTPException(500, f"Chapter outline generation failed: {str(e)[:300]}")


class ChapterTextRequest(BaseModel):
    outline: dict
    chapter_outline: dict
    style_notes: str = ""
    provider: str
    api_key: str
    model: str
    base_url: str | None = None
    event_source_mode: str = "ai"


@app.post("/api/rewrite/chapter-text")
async def gen_chapter_text(req: ChapterTextRequest):
    try:
        event_lib = None
        if req.event_source_mode in ("library", "mixed"):
            event_lib = db.get_events_for_rewrite(limit=15)
        text = generate_chapter_text(
            outline=req.outline,
            chapter_outline=req.chapter_outline,
            style_notes=req.style_notes,
            api_key=req.api_key, model=req.model,
            provider=req.provider, custom_base_url=req.base_url,
            event_library=event_lib, event_source_mode=req.event_source_mode,
        )
        return {"text": text}
    except Exception as e:
        raise HTTPException(500, f"Text generation failed: {str(e)[:300]}")


class ExtractStyleRequest(BaseModel):
    original_text: str
    revised_text: str
    provider: str
    api_key: str
    model: str
    base_url: str | None = None


@app.post("/api/rewrite/extract-style")
async def extract_style(req: ExtractStyleRequest):
    try:
        notes = extract_style_preferences(
            original_text=req.original_text,
            revised_text=req.revised_text,
            api_key=req.api_key, model=req.model,
            provider=req.provider, custom_base_url=req.base_url,
        )
        return {"notes": notes}
    except Exception as e:
        raise HTTPException(500, f"Style extraction failed: {str(e)[:300]}")


# ──────────── 导出 ────────────

class ExportDocxRequest(BaseModel):
    filename: str
    total_word_count: dict
    modules: list[dict]
    core_summary: str
    module_summaries: list[dict]


@app.post("/api/export/docx")
async def export_docx(req: ExportDocxRequest):
    try:
        docx_bytes = generate_docx(req.model_dump())
        safe_name = req.filename.rsplit(".", 1)[0] if "." in req.filename else req.filename
        return Response(
            content=docx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="{safe_name}_analysis.docx"'},
        )
    except Exception as e:
        raise HTTPException(500, f"Export failed: {str(e)[:300]}")


class ExportFeishuRequest(BaseModel):
    app_id: str
    app_secret: str
    folder_token: str | None = None
    filename: str
    total_word_count: dict
    modules: list[dict]
    core_summary: str
    module_summaries: list[dict]


@app.post("/api/export/feishu")
async def export_feishu(req: ExportFeishuRequest):
    try:
        result = create_feishu_doc(
            app_id=req.app_id,
            app_secret=req.app_secret,
            data=req.model_dump(),
            folder_token=req.folder_token,
        )
        return result
    except Exception as e:
        raise HTTPException(500, f"Feishu export failed: {str(e)[:300]}")


# ──────────── 导语分析 ────────────

class IntroOcrRequest(BaseModel):
    image_b64: str
    media_type: str = "image/png"
    provider: str
    api_key: str
    model: str
    base_url: str | None = None


@app.post("/api/intro/ocr")
async def intro_ocr(req: IntroOcrRequest):
    ptype, burl = resolve_provider(req.provider, req.base_url)
    try:
        text = extract_text_from_image(
            req.image_b64, req.media_type,
            req.api_key, req.model, ptype, burl,
        )
        return {"text": text}
    except Exception as e:
        raise HTTPException(500, f"图片识别失败: {str(e)[:300]}")


class IntroAnalyzeRequest(BaseModel):
    text: str
    provider: str
    api_key: str
    model: str
    base_url: str | None = None


@app.post("/api/intro/analyze")
async def intro_analyze(req: IntroAnalyzeRequest):
    ptype, burl = resolve_provider(req.provider, req.base_url)
    try:
        result = analyze_introduction(req.text, req.api_key, req.model, ptype, burl)
        return result
    except Exception as e:
        raise HTTPException(500, f"导语分析失败: {str(e)[:300]}")


class IntroRewriteRequest(BaseModel):
    text: str
    analysis: dict
    provider: str
    api_key: str
    model: str
    base_url: str | None = None
    tone: str = "shuang"
    custom_prompt: str = ""
    story_type: str = ""


@app.post("/api/intro/rewrite")
async def intro_rewrite(req: IntroRewriteRequest):
    ptype, burl = resolve_provider(req.provider, req.base_url)
    try:
        versions = rewrite_introduction(
            req.text, req.analysis,
            req.api_key, req.model, ptype, burl,
            tone=req.tone,
            custom_prompt=req.custom_prompt,
            story_type=req.story_type,
        )
        return {"versions": versions}
    except Exception as e:
        raise HTTPException(500, f"导语改写失败: {str(e)[:300]}")


# ──────────── 创作流程 ────────────

class PlotBeforePaywallRequest(BaseModel):
    intro_text: str
    core_conflict: str
    tropes: str
    tone: str = "shuang"
    story_type: str = ""
    provider: str
    api_key: str
    model: str
    base_url: str | None = None


class PlotAfterPaywallRequest(BaseModel):
    intro_text: str
    core_conflict: str
    tropes: str
    tone: str = "shuang"
    story_type: str = ""
    pre_paywall_plot: str
    paywall_hook: str
    provider: str
    api_key: str
    model: str
    base_url: str | None = None


class GenerateFullStoryRequest(BaseModel):
    intro_text: str
    core_conflict: str
    tone: str = "shuang"
    full_outline: str
    provider: str
    api_key: str
    model: str
    base_url: str | None = None


class PlotOutlineRequest(BaseModel):
    intro_text: str
    tone: str = "shuang"
    story_type: str = ""
    provider: str
    api_key: str
    model: str
    base_url: str | None = None


@app.post("/api/story/generate-outline")
async def story_outline(req: PlotOutlineRequest):
    from ai_summary import generate_plot_outline
    ptype, burl = resolve_provider(req.provider, req.base_url)
    try:
        result = generate_plot_outline(
            req.intro_text, req.tone, req.story_type,
            req.api_key, req.model, ptype, burl,
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class RegenSingleOutlineRequest(BaseModel):
    intro_text: str
    tone: str = "shuang"
    story_type: str = ""
    required_tropes: list[str] = []
    existing_outlines: list[str] = []
    provider: str
    api_key: str
    model: str
    base_url: str | None = None


@app.post("/api/story/regen-single-outline")
async def regen_outline_single(req: RegenSingleOutlineRequest):
    from ai_summary import regen_single_outline
    ptype, burl = resolve_provider(req.provider, req.base_url)
    try:
        result = regen_single_outline(
            req.intro_text, req.tone, req.story_type,
            req.required_tropes, req.existing_outlines,
            req.api_key, req.model, ptype, burl,
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class StoryStructureRequest(BaseModel):
    intro_text: str
    outline: dict = {}
    tone: str = "shuang"
    story_type: str = ""
    provider: str
    api_key: str
    model: str
    base_url: str | None = None
    count: int = 3


@app.post("/api/story/generate-structure")
async def story_structure(req: StoryStructureRequest):
    ptype, burl = resolve_provider(req.provider, req.base_url)
    try:
        result = generate_story_structure(
            req.intro_text, req.outline, req.tone, req.story_type,
            req.api_key, req.model, ptype, burl, count=req.count,
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class PostPaywallRequest(BaseModel):
    intro_text: str
    pre_paywall_structure: str = ""
    paywall_hook: str = ""
    post_direction: str = ""
    tone: str = "shuang"
    story_type: str = ""
    provider: str
    api_key: str
    model: str
    base_url: str | None = None
    count: int = 3


@app.post("/api/story/generate-post-paywall")
async def story_post_paywall(req: PostPaywallRequest):
    from ai_summary import generate_post_paywall_structure
    ptype, burl = resolve_provider(req.provider, req.base_url)
    try:
        result = generate_post_paywall_structure(
            req.intro_text, req.pre_paywall_structure, req.paywall_hook,
            req.post_direction, req.tone, req.story_type,
            req.api_key, req.model, ptype, burl, count=req.count,
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/story/plot-before-paywall")
async def plot_before_paywall(req: PlotBeforePaywallRequest):
    ptype, burl = resolve_provider(req.provider, req.base_url)
    hot_ref = db.get_trope_library_text(story_type=req.story_type)
    try:
        options = generate_plot_before_paywall(
            req.intro_text, req.core_conflict, req.tropes, req.tone,
            req.api_key, req.model, ptype, burl, count=10,
            story_type=req.story_type, hot_tropes_ref=hot_ref,
        )
        return {"options": options}
    except Exception as e:
        raise HTTPException(500, f"生成付费点前剧情失败: {str(e)[:300]}")


class RegenSinglePrePlotRequest(BaseModel):
    intro_text: str
    core_conflict: str
    tropes: str
    tone: str = "shuang"
    story_type: str = ""
    existing_plots: list
    provider: str
    api_key: str
    model: str
    base_url: str | None = None


@app.post("/api/story/regen-pre-plot-single")
async def regen_pre_plot_single(req: RegenSinglePrePlotRequest):
    ptype, burl = resolve_provider(req.provider, req.base_url)
    hot_ref = db.get_trope_library_text(story_type=req.story_type)
    try:
        option = regen_single_pre_plot(
            req.intro_text, req.core_conflict, req.tropes, req.tone,
            req.existing_plots,
            req.api_key, req.model, ptype, burl,
            story_type=req.story_type, hot_tropes_ref=hot_ref,
        )
        return {"option": option}
    except Exception as e:
        raise HTTPException(500, f"重新生成方案失败: {str(e)[:300]}")


class GenPrePaywallTextRequest(BaseModel):
    intro_text: str
    core_conflict: str
    tone: str = "shuang"
    story_type: str = ""
    selected_plots: list
    provider: str
    api_key: str
    model: str
    base_url: str | None = None


@app.post("/api/story/generate-pre-text")
async def gen_pre_paywall_text(req: GenPrePaywallTextRequest):
    ptype, burl = resolve_provider(req.provider, req.base_url)
    import json as _json
    from starlette.responses import StreamingResponse

    def _sse(data_dict):
        return f"data: {_json.dumps(data_dict, ensure_ascii=False)}\n\n"

    async def event_stream():
        try:
            tone_label = "爽文（逆袭打脸、翻盘碾压）" if req.tone == "shuang" else "虐文（虐心催泪、错过牺牲）"
            from ai_summary import (
                PRE_PAYWALL_CHAPTER_PROMPT,
                SYSTEM_PROMPT, _call_llm, _resolve_type_assets,
            )
            guide, _ = _resolve_type_assets(req.story_type)

            all_scenes = []
            paywall_hook = ""
            for p in req.selected_plots:
                for s in (p.get("scenes") or []):
                    all_scenes.append(s)
                if p.get("paywall_hook"):
                    paywall_hook = p["paywall_hook"]

            if not all_scenes:
                yield _sse({"error": "没有选定的场景"})
                return

            total_target = 5000
            per_chapter = total_target // len(all_scenes)
            per_chapter = max(per_chapter, 800)
            per_chapter = min(per_chapter, 1500)

            outline_text = ""
            for i, sc in enumerate(all_scenes):
                outline_text += f"第{i+1}章 {sc.get('title', '')}：{sc.get('summary', '')}（情绪：{sc.get('emotion', '')}，约{per_chapter}字）\n"
            if paywall_hook:
                outline_text += f"付费点悬念：{paywall_hook}\n"

            yield _sse({"msg": f"共 {len(all_scenes)} 个场景 = {len(all_scenes)} 章，开始逐章写作..."})

            loop = asyncio.get_event_loop()
            all_chapters = []
            for idx, sc in enumerate(all_scenes):
                ch_num = idx + 1
                is_last = (idx == len(all_scenes) - 1)
                title = sc.get("title", f"第{ch_num}章")
                summary = sc.get("summary", "")
                emotion = sc.get("emotion", "")

                yield _sse({"msg": f"正在写第 {ch_num}/{len(all_scenes)} 章：{title}..."})

                prev_context = ""
                if all_chapters:
                    last_text = all_chapters[-1]
                    tail = last_text[-400:] if len(last_text) > 400 else last_text
                    prev_context = f"## 上一章结尾（请自然衔接，不要重复）\n...{tail}\n\n"

                paywall_note = ""
                if is_last and paywall_hook:
                    paywall_note = f"\n**本章是最后一章，必须在结尾停在付费点悬念处：「{paywall_hook}」**\n让读者产生强烈的「不得不付费继续看」的冲动。\n"

                ch_msgs = [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": PRE_PAYWALL_CHAPTER_PROMPT.format(
                        chapter_num=ch_num,
                        chapter_title=title,
                        chapter_outline=summary,
                        emotion_arc=emotion,
                        target_words=per_chapter,
                        intro_text=req.intro_text,
                        core_conflict=req.core_conflict,
                        tone_label=tone_label,
                        full_outline=outline_text,
                        story_type_guide=guide,
                        prev_context=prev_context,
                        paywall_note=paywall_note,
                    )},
                ]
                ch_raw = await loop.run_in_executor(
                    None, lambda msgs=ch_msgs: _call_llm(msgs, req.api_key, req.model, ptype, burl, max_tokens=4096, temperature=0.7)
                )
                all_chapters.append(ch_raw.strip())

                yield _sse({
                    "chapter_num": ch_num,
                    "total": len(all_scenes),
                    "title": title,
                    "text": ch_raw.strip(),
                })

            full_text = "\n\n".join(all_chapters)
            yield _sse({"text": full_text})

        except Exception as e:
            yield _sse({"error": str(e)[:300]})

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@app.post("/api/story/plot-after-paywall")
async def plot_after_paywall(req: PlotAfterPaywallRequest):
    ptype, burl = resolve_provider(req.provider, req.base_url)
    try:
        options = generate_plot_after_paywall(
            req.intro_text, req.core_conflict, req.tropes, req.tone,
            req.pre_paywall_plot, req.paywall_hook,
            req.api_key, req.model, ptype, burl,
            story_type=req.story_type,
        )
        return {"options": options}
    except Exception as e:
        raise HTTPException(500, f"生成付费点后剧情失败: {str(e)[:300]}")


@app.post("/api/story/generate-full")
async def gen_full_story(req: GenerateFullStoryRequest):
    from ai_summary import stream_full_story
    from starlette.responses import StreamingResponse
    ptype, burl = resolve_provider(req.provider, req.base_url)

    def event_stream():
        try:
            for chunk in stream_full_story(
                req.intro_text, req.core_conflict, req.tone, req.full_outline,
                req.api_key, req.model, ptype, burl,
            ):
                yield f"data: {json.dumps({'t': chunk}, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'error': str(e)[:300]}, ensure_ascii=False)}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


# ──────────── 事件素材库 ────────────

@app.get("/api/events/template")
async def download_event_template():
    data = gen_event_template()
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="event_library_template.xlsx"'},
    )


@app.post("/api/events/upload")
async def upload_events(file: UploadFile = File(...)):
    if not file.filename.endswith((".xlsx", ".xls")):
        raise HTTPException(400, "请上传 .xlsx 格式的 Excel 文件")
    data = await file.read()
    try:
        events = parse_uploaded_excel(data)
    except Exception as e:
        raise HTTPException(400, f"Excel 解析失败: {str(e)[:200]}")
    if not events:
        raise HTTPException(400, "未找到有效事件数据，请检查 Excel 格式")
    count = db.save_events(events)
    return {"imported": count, "total": db.event_stats()["total"]}


@app.get("/api/events")
async def list_events(event_type: str | None = None, relationship: str | None = None):
    return db.list_events(event_type, relationship)


@app.get("/api/events/stats")
async def event_stats():
    return db.event_stats()


@app.delete("/api/events/{event_id}")
async def delete_event(event_id: int):
    db.delete_event(event_id)
    return {"ok": True}


@app.delete("/api/events")
async def clear_events():
    db.clear_events()
    return {"ok": True}


# ──────────── 爆文梗资料库 ────────────

INTRO_CHAR_LIMIT = 800


def _auto_collect_tropes(result, is_recent=False):
    """从爆文分析结果中自动收录新梗到梗库。is_recent=True 时热度设为5"""
    tropes = result.get("tropes", [])
    story_type = result.get("story_type", "")
    if not tropes:
        return 0
    heat = 5 if is_recent else 2
    to_add = []
    for t in tropes:
        if not isinstance(t, dict):
            continue
        name = t.get("name", "").strip()
        if not name:
            continue
        to_add.append({
            "name": name,
            "category": t.get("category", ""),
            "description": t.get("evidence", "") or t.get("description", ""),
            "story_type": story_type or "",
            "heat": heat,
            "source": "近期爆文" if is_recent else "AI分析",
            "applicable_relations": t.get("applicable_relations", ""),
        })
    return db.batch_add_tropes(to_add) if to_add else 0


@app.post("/api/trope-db/upload")
async def trope_db_upload(
    file: UploadFile = File(...),
    provider: str = Query(...),
    api_key: str = Query(...),
    model: str = Query(...),
    base_url: str = Query(None),
    is_recent: bool = Query(False),
):
    """上传爆文文件 → 全文摘要 → 导语+摘要提取梗 → 存入资料库"""
    ptype, burl = resolve_provider(provider, base_url)
    raw_bytes = await file.read()
    try:
        full_text = read_file(file_bytes=raw_bytes, file_name=file.filename)
    except Exception as e:
        raise HTTPException(400, f"文件读取失败: {str(e)[:200]}")

    if len(full_text.strip()) < 50:
        raise HTTPException(400, "文件内容太短，无法分析")

    intro_text = full_text[:INTRO_CHAR_LIMIT]

    try:
        result = extract_tropes_full(full_text, api_key, model, ptype, burl)
    except Exception as e:
        raise HTTPException(500, f"AI分析失败: {str(e)[:300]}")

    db.save_trope_entry(
        filename=file.filename,
        story_type=result.get("story_type", ""),
        intro_text=intro_text,
        intro_type=result.get("intro_type", ""),
        tropes=result.get("tropes", []),
        trope_combination=result.get("trope_combination", ""),
        conflict_type=result.get("conflict_type", ""),
        hook_summary=result.get("hook_summary", ""),
        score=result.get("score", 0),
        plot_summary=result.get("plot_summary", ""),
        plot_structure=result.get("plot_structure", ""),
    )
    new_tropes = _auto_collect_tropes(result, is_recent=is_recent)
    return {"ok": True, "result": result, "filename": file.filename, "char_count": len(full_text), "new_tropes_added": new_tropes}


class TropeDbTextRequest(BaseModel):
    text: str
    filename: str = "手动输入"
    provider: str
    api_key: str
    model: str
    base_url: str | None = None
    is_recent: bool = False


@app.post("/api/trope-db/analyze-text")
async def trope_db_analyze_text(req: TropeDbTextRequest):
    """直接粘贴文本 → 智能判断长短 → 提取梗 → 存入资料库"""
    ptype, burl = resolve_provider(req.provider, req.base_url)
    text = req.text.strip()
    if len(text) < 20:
        raise HTTPException(400, "文本太短，无法分析")

    try:
        if len(text) > 1500:
            result = extract_tropes_full(text, req.api_key, req.model, ptype, burl)
        else:
            result = extract_tropes_from_intro(text, req.api_key, req.model, ptype, burl)
    except Exception as e:
        raise HTTPException(500, f"AI分析失败: {str(e)[:300]}")

    intro_text = text[:INTRO_CHAR_LIMIT]
    db.save_trope_entry(
        filename=req.filename,
        story_type=result.get("story_type", ""),
        intro_text=intro_text,
        intro_type=result.get("intro_type", ""),
        tropes=result.get("tropes", []),
        trope_combination=result.get("trope_combination", ""),
        conflict_type=result.get("conflict_type", ""),
        hook_summary=result.get("hook_summary", ""),
        score=result.get("score", 0),
        plot_summary=result.get("plot_summary", ""),
        plot_structure=result.get("plot_structure", ""),
    )
    _auto_collect_tropes(result, is_recent=req.is_recent)
    return {"ok": True, "result": result}


@app.post("/api/trope-db/batch-upload")
async def trope_db_batch_upload(
    files: list[UploadFile] = File(...),
    provider: str = Query(...),
    api_key: str = Query(...),
    model: str = Query(...),
    base_url: str = Query(None),
    is_recent: bool = Query(False),
):
    """批量上传多个爆文文件 → 每篇全文分析提取梗"""
    ptype, burl = resolve_provider(provider, base_url)
    results = []
    for file in files:
        raw_bytes = await file.read()
        try:
            full_text = read_file(file_bytes=raw_bytes, file_name=file.filename)
            if len(full_text.strip()) < 50:
                results.append({"filename": file.filename, "ok": False, "error": "内容太短"})
                continue
            intro_text = full_text[:INTRO_CHAR_LIMIT]
            result = extract_tropes_full(full_text, api_key, model, ptype, burl)
            db.save_trope_entry(
                filename=file.filename,
                story_type=result.get("story_type", ""),
                intro_text=intro_text,
                intro_type=result.get("intro_type", ""),
                tropes=result.get("tropes", []),
                trope_combination=result.get("trope_combination", ""),
                conflict_type=result.get("conflict_type", ""),
                hook_summary=result.get("hook_summary", ""),
                score=result.get("score", 0),
                plot_summary=result.get("plot_summary", ""),
                plot_structure=result.get("plot_structure", ""),
            )
            _auto_collect_tropes(result, is_recent=is_recent)
            results.append({"filename": file.filename, "ok": True, "result": result})
        except Exception as e:
            results.append({"filename": file.filename, "ok": False, "error": str(e)[:200]})
    return {"results": results, "total": len(results), "success": sum(1 for r in results if r["ok"])}


@app.get("/api/trope-db/list")
async def trope_db_list():
    return {"entries": db.list_trope_entries()}


@app.get("/api/trope-db/stats")
async def trope_db_stats():
    return db.trope_stats()


@app.get("/api/trope-db/{entry_id}")
async def trope_db_detail(entry_id: int):
    entry = db.get_trope_entry(entry_id)
    if not entry:
        raise HTTPException(404, "未找到")
    return entry


@app.delete("/api/trope-db/{entry_id}")
async def trope_db_delete(entry_id: int):
    db.delete_trope_entry(entry_id)
    return {"ok": True}


# ──────────── 梗库 ────────────

@app.get("/api/trope-library/list")
async def trope_lib_list(story_type: str = None, category: str = None):
    return {"tropes": db.list_tropes(story_type=story_type, category=category)}


@app.get("/api/trope-library/stats")
async def trope_lib_stats():
    return db.trope_library_stats()


class AddTropeRequest(BaseModel):
    name: str
    category: str = ""
    description: str = ""
    story_type: str = ""
    heat: int = 3
    source: str = "手动"
    applicable_relations: str = ""
    rhythm: str = ""
    level: str = ""


@app.post("/api/trope-library/add")
async def trope_lib_add(req: AddTropeRequest):
    tid = db.add_trope(req.name, req.category, req.description, req.story_type, req.heat, req.source, req.applicable_relations, req.rhythm, req.level)
    return {"ok": True, "id": tid}


class BatchAddTropesRequest(BaseModel):
    tropes: list


@app.post("/api/trope-library/batch-add")
async def trope_lib_batch_add(req: BatchAddTropesRequest):
    added = db.batch_add_tropes(req.tropes)
    return {"ok": True, "added": added}


class UpdateTropeRequest(BaseModel):
    name: str | None = None
    category: str | None = None
    description: str | None = None
    story_type: str | None = None
    heat: int | None = None
    source: str | None = None
    applicable_relations: str | None = None


@app.put("/api/trope-library/{trope_id}")
async def trope_lib_update(trope_id: int, req: UpdateTropeRequest):
    db.update_trope(trope_id, **{k: v for k, v in req.model_dump().items() if v is not None})
    return {"ok": True}


@app.delete("/api/trope-library/{trope_id}")
async def trope_lib_delete(trope_id: int):
    db.delete_trope(trope_id)
    return {"ok": True}


class FillRelationsRequest(BaseModel):
    provider: str
    api_key: str
    model: str
    base_url: str | None = None


@app.post("/api/trope-library/fill-relations")
async def trope_lib_fill_relations(req: FillRelationsRequest):
    """用 AI 批量补全缺失人物关系的梗"""
    provider_type, base_url = resolve_provider(req.provider, req.base_url)
    tropes = db.list_tropes()
    missing = [t for t in tropes if not (t.get("applicable_relations") or "").strip()]
    if not missing:
        return {"ok": True, "filled": 0}

    batch_text = "\n".join(
        f"- {t['name']}（{t['category']}，{t['story_type']}）：{t['description']}"
        for t in missing
    )
    prompt = (
        "你是一位资深短篇小说编辑。以下是一批短篇网文「梗」，请为每个梗判断它最适用的人物关系。\n"
        "人物关系示例：夫妻、情侣、父母与子女、婆媳、姑嫂、兄弟姐妹、同事、上下级、邻里、朋友、主仆 等。\n"
        "一个梗可以有多个适用关系，用中文顿号「、」分隔。\n\n"
        "请严格按 JSON 数组输出，每个元素包含 name 和 applicable_relations：\n"
        "```json\n"
        "[\n"
        '  {"name": "梗名称", "applicable_relations": "夫妻、情侣"}\n'
        "]\n"
        "```\n\n"
        f"梗列表：\n{batch_text}"
    )
    from ai_summary import _call_llm, SYSTEM_PROMPT
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ]
    raw = _call_llm(messages, req.api_key, req.model, provider_type, base_url, max_tokens=4096)
    import re
    m = re.search(r"\[[\s\S]*\]", raw)
    if not m:
        return {"ok": False, "error": "AI 返回格式异常"}
    items = json.loads(m.group())
    filled = 0
    name_to_id = {t["name"]: t["id"] for t in missing}
    for item in items:
        name = item.get("name", "").strip()
        rel = item.get("applicable_relations", "").strip()
        if name in name_to_id and rel:
            db.update_trope(name_to_id[name], applicable_relations=rel)
            filled += 1
    return {"ok": True, "filled": filled, "total_missing": len(missing)}


class ImportTropesFromTextRequest(BaseModel):
    text: str = ""
    image_b64: str = ""
    media_type: str = "image/png"
    provider: str
    api_key: str
    model: str
    base_url: str | None = None


@app.post("/api/trope-library/import-smart")
async def trope_lib_import_smart(req: ImportTropesFromTextRequest):
    """截图OCR或文字 → AI提取梗 → 入库（默认热度5）"""
    ptype, burl = resolve_provider(req.provider, req.base_url)

    text = req.text.strip()
    if req.image_b64 and not text:
        try:
            text = extract_text_from_image(req.image_b64, req.media_type, req.api_key, req.model, ptype, burl)
        except Exception as e:
            raise HTTPException(500, f"图片识别失败: {str(e)[:300]}")
    if not text or len(text) < 5:
        raise HTTPException(400, "无有效文本内容")

    try:
        result = extract_tropes_from_text(text, req.api_key, req.model, ptype, burl)
    except Exception as e:
        raise HTTPException(500, f"AI提取梗失败: {str(e)[:300]}")

    tropes = result.get("tropes", [])
    src_label = "截图" if req.image_b64 else "文字采集"
    to_add = []
    for t in tropes:
        if not isinstance(t, dict) or not t.get("name", "").strip():
            continue
        to_add.append({
            "name": t["name"].strip(),
            "category": t.get("category", ""),
            "description": t.get("description", ""),
            "story_type": t.get("story_type", ""),
            "heat": 5,
            "source": src_label,
            "applicable_relations": t.get("applicable_relations", ""),
        })
    added = db.batch_add_tropes(to_add) if to_add else 0
    return {"ok": True, "ocr_text": text, "tropes_found": len(tropes), "new_added": added, "tropes": tropes}


# ──────────── 爆文结构库 ────────────

class AnalyzeStructureRequest(BaseModel):
    text: str
    provider: str
    api_key: str
    model: str
    base_url: str | None = None


@app.post("/api/structures/analyze")
async def structures_analyze(req: AnalyzeStructureRequest):
    ptype, burl = resolve_provider(req.provider, req.base_url)
    try:
        result = analyze_article_structure(req.text, req.api_key, req.model, ptype, burl)
    except Exception as e:
        raise HTTPException(500, f"分析失败: {str(e)[:300]}")

    tropes_collected = 0
    stype = result.get("story_type", "")
    for ch in result.get("chapters", []):
        for cf in ch.get("conflicts", []):
            cf_title = (cf.get("title") or "").strip()
            if not cf_title or cf_title in ("打压", "好转", "事件"):
                continue
            tropes = cf.get("tropes_used", [])
            category = "、".join(t for t in tropes if t) if tropes else ""
            db.add_trope(
                name=cf_title,
                category=category,
                description=cf.get("summary", ""),
                story_type=stype,
                heat=3,
                source="结构分析",
                applicable_relations=cf.get("applicable_relations", ""),
                rhythm=cf.get("rhythm", ""),
                level=cf.get("level", ""),
            )
            tropes_collected += 1

    return {"ok": True, "structure": result, "tropes_collected": tropes_collected}


class SaveStructureRequest(BaseModel):
    title: str
    story_type: str = ""
    intro_summary: str = ""
    paywall_after: int = 4
    chapters: list = []
    source_preview: str = ""


@app.post("/api/structures/save")
async def structures_save(req: SaveStructureRequest):
    sid = db.save_structure(req.title, req.story_type, req.intro_summary,
                            req.paywall_after, req.chapters, req.source_preview)
    return {"ok": True, "id": sid}


@app.get("/api/structures/list")
async def structures_list():
    return {"structures": db.list_structures()}


@app.get("/api/structures/{sid}")
async def structures_get(sid: int):
    s = db.get_structure(sid)
    if not s:
        raise HTTPException(404, "结构不存在")
    return s


@app.delete("/api/structures/{sid}")
async def structures_delete(sid: int):
    db.delete_structure(sid)
    return {"ok": True}


@app.post("/api/structures/collect-events")
async def structures_collect_events():
    """从结构库中直接收录所有冲突/好转事件到情节库"""
    structures = db.list_structures()
    if not structures:
        return {"ok": True, "added": 0, "message": "结构库为空"}

    total_added = 0
    total_skipped = 0
    for s in structures:
        stype = s.get("story_type", "")
        for ch in (s.get("chapters") or []):
            for cf in (ch.get("conflicts") or []):
                title = cf.get("title", "").strip()
                if not title or title in ("打压", "好转", "事件"):
                    continue
                rhythm = cf.get("rhythm", "")
                level = cf.get("level", "")
                summary = cf.get("summary", "")
                relations = cf.get("applicable_relations", "")
                tropes = cf.get("tropes_used", [])
                category = "、".join(tropes) if tropes else ""
                tid = db.add_trope(
                    name=title,
                    category=category,
                    description=summary,
                    story_type=stype,
                    heat=3,
                    source="结构分析",
                    applicable_relations=relations,
                    rhythm=rhythm,
                    level=level,
                )
                if tid:
                    total_added += 1
                else:
                    total_skipped += 1

    return {"ok": True, "added": total_added, "skipped": total_skipped, "message": f"已收录 {total_added} 个情节"}
