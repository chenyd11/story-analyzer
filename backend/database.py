"""
SQLite 数据库模块 — 保存和检索小说分析结果
"""

import sqlite3
import json
import os
from datetime import datetime, timedelta

DB_PATH = os.path.join(os.path.dirname(__file__), "story_analyzer.db")


def _get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = _get_conn()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS articles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filename TEXT NOT NULL,
            created_at TEXT NOT NULL,
            total_chinese_chars INTEGER,
            total_chars INTEGER,
            module_count INTEGER,
            total_suppressions INTEGER,
            total_improvements INTEGER,
            core_summary TEXT,
            quick_summary_json TEXT,
            full_text TEXT
        );

        CREATE TABLE IF NOT EXISTS modules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
            module_id TEXT,
            title TEXT,
            content TEXT,
            chinese_chars INTEGER,
            total_chars INTEGER,
            summary TEXT,
            rhythm_json TEXT
        );

        CREATE TABLE IF NOT EXISTS event_library (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_type TEXT NOT NULL,
            relationship TEXT NOT NULL,
            role_a TEXT NOT NULL,
            role_b TEXT NOT NULL,
            scene TEXT,
            description TEXT NOT NULL,
            emotional_trigger TEXT,
            tags TEXT,
            source TEXT,
            created_at TEXT NOT NULL
        );
    """)
    # 兼容旧库：如果 articles 表已存在但没有 quick_summary_json 列，添加它
    try:
        conn.execute("SELECT quick_summary_json FROM articles LIMIT 1")
    except Exception:
        conn.execute("ALTER TABLE articles ADD COLUMN quick_summary_json TEXT")
        conn.commit()
    conn.commit()
    conn.close()


def save_article(filename, full_text, total_word_count, modules, core_summary, module_summaries, quick_summary=None):
    """保存一篇完整的分析结果，返回 article id"""
    conn = _get_conn()

    total_sup = 0
    total_imp = 0
    rhythm_map = {}
    summary_map = {}
    for ms in module_summaries:
        mid = ms["module_id"]
        summary_map[mid] = ms.get("summary", "")
        rhythm = ms.get("rhythm", {})
        rhythm_map[mid] = rhythm
        events = rhythm.get("events", [])
        if events:
            total_sup += sum(1 for e in events if e.get("type") == "打压")
            total_imp += sum(1 for e in events if e.get("type") == "好转")
        else:
            total_sup += len(rhythm.get("suppressions", []))
            total_imp += len(rhythm.get("improvements", []))

    cur = conn.execute(
        """INSERT INTO articles
           (filename, created_at, total_chinese_chars, total_chars,
            module_count, total_suppressions, total_improvements,
            core_summary, quick_summary_json, full_text)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            filename,
            datetime.now().isoformat(),
            total_word_count.get("chinese_chars", 0),
            total_word_count.get("total_chars", 0),
            len(modules),
            total_sup,
            total_imp,
            core_summary,
            json.dumps(quick_summary or {}, ensure_ascii=False),
            full_text,
        ),
    )
    article_id = cur.lastrowid

    for mod in modules:
        mid = mod["module_id"]
        wc = mod.get("word_count", {})
        conn.execute(
            """INSERT INTO modules
               (article_id, module_id, title, content, chinese_chars, total_chars, summary, rhythm_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                article_id,
                mid,
                mod.get("title", ""),
                mod.get("content", ""),
                wc.get("chinese_chars", 0),
                wc.get("total_chars", 0),
                summary_map.get(mid, ""),
                json.dumps(rhythm_map.get(mid, {}), ensure_ascii=False),
            ),
        )

    conn.commit()
    conn.close()
    return article_id


def list_articles():
    """列出所有文章（不含 full_text 和 content，轻量级）"""
    conn = _get_conn()
    rows = conn.execute(
        """SELECT id, filename, created_at, total_chinese_chars, total_chars,
                  module_count, total_suppressions, total_improvements
           FROM articles ORDER BY created_at DESC"""
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_article(article_id):
    """获取单篇文章的完整分析"""
    conn = _get_conn()
    art = conn.execute("SELECT * FROM articles WHERE id = ?", (article_id,)).fetchone()
    if not art:
        conn.close()
        return None

    mods = conn.execute(
        "SELECT * FROM modules WHERE article_id = ? ORDER BY id", (article_id,)
    ).fetchall()
    conn.close()

    result = dict(art)
    qs = result.get("quick_summary_json")
    result["quick_summary"] = json.loads(qs) if qs else None
    result["modules"] = []
    for m in mods:
        md = dict(m)
        md["rhythm"] = json.loads(md.pop("rhythm_json") or "{}")
        result["modules"].append(md)
    return result


def get_articles_for_compare(ids):
    """获取多篇文章用于对比（含模块信息但不含 full_text / content）"""
    conn = _get_conn()
    placeholders = ",".join("?" for _ in ids)
    arts = conn.execute(
        f"""SELECT id, filename, created_at, total_chinese_chars, total_chars,
                   module_count, total_suppressions, total_improvements,
                   core_summary, quick_summary_json
            FROM articles WHERE id IN ({placeholders})""",
        ids,
    ).fetchall()

    result = []
    for art in arts:
        a = dict(art)
        qs = a.get("quick_summary_json")
        a["quick_summary"] = json.loads(qs) if qs else None
        mods = conn.execute(
            """SELECT module_id, title, chinese_chars, total_chars, summary, rhythm_json
               FROM modules WHERE article_id = ? ORDER BY id""",
            (a["id"],),
        ).fetchall()
        a["modules"] = []
        for m in mods:
            md = dict(m)
            md["rhythm"] = json.loads(md.pop("rhythm_json") or "{}")
            a["modules"].append(md)
        result.append(a)

    conn.close()
    return result


def delete_article(article_id):
    conn = _get_conn()
    conn.execute("DELETE FROM articles WHERE id = ?", (article_id,))
    conn.commit()
    conn.close()


# ──────────── 事件素材库 ────────────

def save_events(events: list[dict]):
    conn = _get_conn()
    now = datetime.now().isoformat()
    count = 0
    for e in events:
        conn.execute(
            """INSERT INTO event_library
               (event_type, relationship, role_a, role_b, scene,
                description, emotional_trigger, tags, source, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                e.get("event_type", "打压"),
                e.get("relationship", ""),
                e.get("role_a", ""),
                e.get("role_b", ""),
                e.get("scene", ""),
                e.get("description", ""),
                e.get("emotional_trigger", ""),
                e.get("tags", ""),
                e.get("source", ""),
                now,
            ),
        )
        count += 1
    conn.commit()
    conn.close()
    return count


def list_events(event_type=None, relationship=None):
    conn = _get_conn()
    sql = "SELECT * FROM event_library WHERE 1=1"
    params = []
    if event_type:
        sql += " AND event_type = ?"
        params.append(event_type)
    if relationship:
        sql += " AND relationship LIKE ?"
        params.append(f"%{relationship}%")
    sql += " ORDER BY created_at DESC"
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_events_for_rewrite(event_type=None, relationship=None, limit=20):
    conn = _get_conn()
    sql = "SELECT event_type, relationship, role_a, role_b, scene, description, emotional_trigger, tags FROM event_library WHERE 1=1"
    params = []
    if event_type:
        sql += " AND event_type = ?"
        params.append(event_type)
    if relationship:
        sql += " AND relationship LIKE ?"
        params.append(f"%{relationship}%")
    sql += " ORDER BY RANDOM() LIMIT ?"
    params.append(limit)
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def delete_event(event_id):
    conn = _get_conn()
    conn.execute("DELETE FROM event_library WHERE id = ?", (event_id,))
    conn.commit()
    conn.close()


def clear_events():
    conn = _get_conn()
    conn.execute("DELETE FROM event_library")
    conn.commit()
    conn.close()


def event_stats():
    conn = _get_conn()
    total = conn.execute("SELECT COUNT(*) FROM event_library").fetchone()[0]
    by_type = conn.execute(
        "SELECT event_type, COUNT(*) as cnt FROM event_library GROUP BY event_type"
    ).fetchall()
    conn.close()
    return {"total": total, "by_type": {r["event_type"]: r["cnt"] for r in by_type}}


# ──────────── 爆文梗资料库 ────────────

def _ensure_trope_db_table():
    conn = _get_conn()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS trope_db (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filename TEXT NOT NULL,
            story_type TEXT,
            intro_text TEXT,
            intro_type TEXT,
            tropes_json TEXT,
            trope_combination TEXT,
            conflict_type TEXT,
            hook_summary TEXT,
            plot_summary TEXT,
            plot_structure TEXT,
            score REAL,
            created_at TEXT NOT NULL
        );
    """)
    for col in ("plot_summary", "plot_structure"):
        try:
            conn.execute(f"SELECT {col} FROM trope_db LIMIT 1")
        except Exception:
            conn.execute(f"ALTER TABLE trope_db ADD COLUMN {col} TEXT")
            conn.commit()
    conn.commit()
    conn.close()


def save_trope_entry(filename, story_type, intro_text, intro_type, tropes,
                     trope_combination, conflict_type, hook_summary, score,
                     plot_summary="", plot_structure=""):
    _ensure_trope_db_table()
    conn = _get_conn()
    conn.execute(
        """INSERT INTO trope_db
           (filename, story_type, intro_text, intro_type, tropes_json,
            trope_combination, conflict_type, hook_summary, plot_summary, plot_structure, score, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (filename, story_type, intro_text, intro_type,
         json.dumps(tropes, ensure_ascii=False),
         trope_combination, conflict_type, hook_summary,
         plot_summary, plot_structure, score,
         datetime.now().isoformat()),
    )
    conn.commit()
    conn.close()


def list_trope_entries():
    _ensure_trope_db_table()
    conn = _get_conn()
    rows = conn.execute(
        "SELECT id, filename, story_type, intro_type, trope_combination, conflict_type, hook_summary, score, created_at FROM trope_db ORDER BY created_at DESC"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_trope_entry(entry_id):
    _ensure_trope_db_table()
    conn = _get_conn()
    row = conn.execute("SELECT * FROM trope_db WHERE id = ?", (entry_id,)).fetchone()
    conn.close()
    if not row:
        return None
    d = dict(row)
    d["tropes"] = json.loads(d.pop("tropes_json") or "[]")
    return d


def delete_trope_entry(entry_id):
    _ensure_trope_db_table()
    conn = _get_conn()
    conn.execute("DELETE FROM trope_db WHERE id = ?", (entry_id,))
    conn.commit()
    conn.close()


def trope_stats():
    """统计梗出现频率、组合频率、类型分布"""
    _ensure_trope_db_table()
    conn = _get_conn()
    total = conn.execute("SELECT COUNT(*) FROM trope_db").fetchone()[0]

    by_story_type = conn.execute(
        "SELECT story_type, COUNT(*) as cnt FROM trope_db GROUP BY story_type"
    ).fetchall()

    by_intro_type = conn.execute(
        "SELECT intro_type, COUNT(*) as cnt FROM trope_db GROUP BY intro_type ORDER BY cnt DESC"
    ).fetchall()

    all_tropes = conn.execute("SELECT tropes_json FROM trope_db").fetchall()
    conn.close()

    trope_freq = {}
    combo_freq = {}
    for row in all_tropes:
        tropes = json.loads(row["tropes_json"] or "[]")
        names = []
        for t in tropes:
            name = t.get("name", "") if isinstance(t, dict) else str(t)
            if name:
                trope_freq[name] = trope_freq.get(name, 0) + 1
                names.append(name)
        if len(names) >= 2:
            combo = " + ".join(sorted(names))
            combo_freq[combo] = combo_freq.get(combo, 0) + 1

    top_tropes = sorted(trope_freq.items(), key=lambda x: -x[1])[:30]
    top_combos = sorted(combo_freq.items(), key=lambda x: -x[1])[:20]

    return {
        "total": total,
        "by_story_type": {r["story_type"]: r["cnt"] for r in by_story_type},
        "by_intro_type": {r["intro_type"]: r["cnt"] for r in by_intro_type},
        "top_tropes": [{"name": n, "count": c} for n, c in top_tropes],
        "top_combos": [{"combo": n, "count": c} for n, c in top_combos],
    }


def get_hot_tropes_text(story_type=None, top_n=15):
    """获取热门梗的文本摘要，可按story_type过滤，用于注入到AI prompt"""
    _ensure_trope_db_table()
    conn = _get_conn()

    if story_type:
        rows = conn.execute("SELECT tropes_json, trope_combination, hook_summary, score FROM trope_db WHERE story_type = ? ORDER BY score DESC", (story_type,)).fetchall()
    else:
        rows = conn.execute("SELECT tropes_json, trope_combination, hook_summary, score FROM trope_db ORDER BY score DESC").fetchall()
    conn.close()

    if not rows:
        return ""

    trope_freq = {}
    combo_examples = []
    for row in rows:
        tropes = json.loads(row["tropes_json"] or "[]")
        for t in tropes:
            name = t.get("name", "") if isinstance(t, dict) else str(t)
            if name:
                trope_freq[name] = trope_freq.get(name, 0) + 1
        if row["trope_combination"]:
            combo_examples.append(f"- {row['trope_combination']}（吸引力 {row['score']}/10）")

    top = sorted(trope_freq.items(), key=lambda x: -x[1])[:top_n]
    lines = ["## 爆文资料库：高频梗参考（基于已分析的爆文数据）"]
    lines.append("出现频率最高的梗：" + "、".join(f"{n}({c}次)" for n, c in top))
    if combo_examples:
        lines.append("\n高分梗组合示例：")
        lines.extend(combo_examples[:10])
    lines.append("\n请参考以上数据中的高频梗来增强剧情吸引力。")
    return "\n".join(lines)


# ──────────── 梗库（Trope Library） ────────────

def _ensure_trope_library_table():
    conn = _get_conn()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS trope_library (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '',
            story_type TEXT NOT NULL DEFAULT '',
            heat INTEGER NOT NULL DEFAULT 3,
            source TEXT NOT NULL DEFAULT '预设',
            created_at TEXT NOT NULL,
            collected_at TEXT,
            heat_modified_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_trope_lib_heat ON trope_library(heat DESC);
        CREATE INDEX IF NOT EXISTS idx_trope_lib_type ON trope_library(story_type);
    """)
    for col, default in [("collected_at", "TEXT"), ("heat_modified_at", "TEXT"), ("hit_count", "INTEGER DEFAULT 1"), ("applicable_relations", "TEXT DEFAULT ''"), ("rhythm", "TEXT DEFAULT ''"), ("level", "TEXT DEFAULT ''")]:
        try:
            conn.execute(f"SELECT {col.split()[0]} FROM trope_library LIMIT 1")
        except Exception:
            conn.execute(f"ALTER TABLE trope_library ADD COLUMN {col} {default}")
            conn.commit()
    conn.commit()
    conn.close()


_PRESET_TROPES = [
    # (name, category, description, story_type, applicable_relations)
    # ── 追妻文 ──
    ("替身梗", "身份梗", "替身是兄弟/朋友/前任/外貌相似的人。分为「单替身」和「互为替身」", "追妻文", "夫妻、情侣"),
    ("真假千金", "身份梗", "抱错了，主角可以是真千金也可以是假千金，还能是爸妈视角", "追妻文", "父母与子女、姐妹"),
    ("伪骨科", "身份梗", "小妈文学/小叔文学，禁忌背德感", "追妻文", "继母与继子、叔嫂"),
    ("报恩梗/契约婚姻", "身份梗", "为报男主亲人的恩被迫嫁给男主，遭受折磨", "追妻文", "夫妻"),
    ("青梅竹马", "身份梗", "男女主从小相识，阴差阳错错过", "追妻文", "青梅竹马、情侣"),
    ("男女主不是人", "身份梗", "灵宠、妖怪、神仙、动物、天上地下海底（如：我养的火狐跟别人跑了）", "追妻文", "主人与灵宠、情侣"),
    ("银发文学", "身份梗", "老年追妻火葬场，老年世情", "追妻文", "老年夫妻"),
    ("父子火葬场", "身份梗", "女主心灰意冷离开，男主和儿子痛苦后悔", "追妻文", "夫妻、父子"),
    ("兼祧两房", "身份梗", "男主的哥哥去世，男主同时迎娶大嫂和女主（年代/古言）", "追妻文", "夫妻、妯娌"),
    ("好孕梗", "身份梗", "一胎多宝，玄幻人设（如黄鹂鸟）", "追妻文", "夫妻、情侣"),
    ("黑皮梗", "身份梗", "出轨对象是黑人，打破传统人设", "追妻文", "夫妻、情侣"),
    ("贫困生/资助梗", "身份梗", "出轨对象是贫困生", "追妻文", "夫妻、恩人与被资助者"),
    ("苏点人设", "身份梗", "佛子、京圈太子爷、港区太子爷、黑道一把手等", "追妻文", "情侣"),
    ("替嫁梗", "身份梗", "女二不愿嫁人让女主代嫁，男方可能是深情男主也可能是渣男", "追妻文", "夫妻、姐妹"),
    ("出狱梗", "身份梗", "女主替男主/女配坐牢，出狱后仍被恩情/孩子捆绑", "追妻文", "夫妻、闺蜜"),
    ("弹幕梗", "金手指", "好弹幕/坏弹幕，通过弹幕得知真相", "追妻文", "夫妻、情侣"),
    ("偷听梗", "金手指", "偷听到真心话或真相", "追妻文", "夫妻、情侣、家人"),
    ("读心梗", "金手指", "能读心，或胎儿心声", "追妻文", "夫妻、母子"),
    ("重生梗/双重生", "金手指", "重生后得知真相", "通用", "夫妻、情侣、家人"),
    ("系统梗/穿书梗/穿越梗", "金手指", "金手指系统，或被迫救赎", "通用", "任意关系"),
    ("数字梗", "剧情梗", "99个惊喜、999个套路，用数字创造记忆点", "追妻文", "夫妻、情侣"),
    ("误会梗", "剧情梗", "误会救命恩人是女配（女主哑巴/男主聋子）", "追妻文", "夫妻、情侣"),
    ("装穷梗", "剧情梗", "男主富有却装穷，让女主辛苦送外卖过苦日子", "追妻文", "夫妻"),
    ("二选一/三选一", "剧情梗", "绑架只能救一个、和亲牺牲女主、选夫", "追妻文", "夫妻、父母与子女"),
    ("拍卖/点天灯梗", "剧情梗", "不管多贵都要买下（拍卖人/使用权/私密照/骨灰）", "追妻文", "夫妻、情侣"),
    ("二次伤害", "剧情梗", "被渣男骗后遇到男主，以为是真爱实则又是陷阱", "追妻文", "情侣"),
    ("打赌梗", "剧情梗", "拿女主当赌约，或赌孩子是谁的", "追妻文", "夫妻、朋友"),
    ("假死梗", "剧情梗", "通过假死躲避危险/寻找真爱/逃离关系", "追妻文", "夫妻、情侣"),
    ("隐私梗", "剧情梗", "私密视频或照片泄露", "追妻文", "夫妻、情侣"),
    ("学乖梗", "剧情梗", "女配装乖陷害女主，男主送女主去「学乖」", "追妻文", "夫妻"),
    ("倒计时", "写法结构", "离婚倒计时、假死倒计时、死亡倒计时、系统任务倒计时", "追妻文", "夫妻、情侣"),
    ("死人文学", "写法结构", "女主因男主离世，男主陷入自责和后悔", "追妻文", "夫妻、情侣"),

    # ── 世情文 ──
    ("我和丈夫", "市井梗", "丈夫是妈宝男/凤凰男/家暴男，各种算计女主", "世情文", "夫妻"),
    ("我和婆婆", "市井梗", "婆婆各种骚操作（偷钱、拆散、挑拨、闹事），女主打她的脸", "世情文", "婆媳"),
    ("我和小姑子", "市井梗", "小姑子挑拨离间，女主如何反击", "世情文", "姑嫂"),
    ("我和爸妈", "市井梗", "爸妈偏心，逼迫女主高考换学校/改志愿，把女主当工具", "世情文", "父母与子女"),
    ("我和儿女", "市井梗", "儿女是白眼狼，不懂得感恩（白眼狼文学）", "世情文", "父母与子女"),
    ("邻居熊孩子", "市井梗", "熊孩子惹是生非，家长不讲理（过年热门）", "世情文", "邻里"),
    ("真假千金梗", "打脸梗", "女主是真千金，被假千金冒名顶替，最终揭穿真相打脸假千金", "世情文", "姐妹、父母与子女"),
    ("锦鲤梗", "打脸梗", "女主是锦鲤命，被家人当扫把星送走，送走后才发现女主是福星", "世情文", "父母与子女"),
    ("绿茶梗", "打脸梗", "老公有个女兄弟，经常查岗，实际上两人眉目传情，打绿茶的脸", "世情文", "夫妻、情敌"),
    ("相亲梗", "打脸梗", "相亲遇到奇葩，女主如何打脸（过年热门）", "世情文", "相亲对象"),
    ("隐瞒身份梗", "打脸梗", "富家千金隐藏身份嫁穷小子被抛弃，离婚后打脸；或首富女儿被管家女儿冒充", "世情文", "夫妻、主仆"),
    ("社交媒体梗", "时效热点梗", "AI相关梗、C位梗、职场抢风头的女同事、婆婆爱抢镜头", "世情文", "同事、婆媳"),
    ("节气梗", "时效热点梗", "结合暑假、国庆、中秋、五一、春节等节气创作相关剧情", "世情文", "家人"),
    ("新闻热梗", "时效热点梗", "关注新闻热点，将热点事件融入剧情", "世情文", "任意关系"),
    ("偏心父母+拆迁款", "经典冲突", "全家合伙贪掉女主应得的拆迁款/中奖金额", "世情文", "父母与子女、兄弟姐妹"),
    ("妈宝男+婆婆骚操作", "经典冲突", "婆婆和丈夫联手欺负女主", "世情文", "夫妻、婆媳"),
    ("白眼狼儿女+养老困局", "经典冲突", "辛苦养大的孩子翻脸不认人", "世情文", "父母与子女"),
    ("重男轻女+资源分配", "经典冲突", "一切好的给兄弟，女主只配牺牲（高考/嫁妆/房产）", "世情文", "父母与子女、兄弟姐妹"),
    ("凤凰男+原生家庭吸血", "经典冲突", "丈夫把家里的钱全补贴娘家", "世情文", "夫妻、婆媳"),
]


def seed_trope_library():
    """将预置梗写入数据库（只在表为空时执行）"""
    _ensure_trope_library_table()
    conn = _get_conn()
    count = conn.execute("SELECT COUNT(*) FROM trope_library").fetchone()[0]
    if count > 0:
        conn.close()
        return
    now = datetime.now().isoformat()
    for name, category, description, story_type, relations in _PRESET_TROPES:
        conn.execute(
            "INSERT INTO trope_library (name, category, description, story_type, heat, source, created_at, collected_at, applicable_relations) VALUES (?,?,?,?,?,?,?,?,?)",
            (name, category, description, story_type, 3, "预设", now, now, relations),
        )
    conn.commit()
    conn.close()


def add_trope(name, category="", description="", story_type="", heat=3, source="手动", applicable_relations="", rhythm="", level=""):
    _ensure_trope_library_table()
    conn = _get_conn()
    existing = conn.execute("SELECT id FROM trope_library WHERE name = ? AND story_type = ?", (name, story_type)).fetchone()
    if existing:
        now = datetime.now().isoformat()
        conn.execute(
            "UPDATE trope_library SET hit_count = COALESCE(hit_count, 1) + 1, collected_at = ? WHERE id = ?",
            (now, existing["id"]),
        )
        conn.commit()
        conn.close()
        return existing["id"]
    now = datetime.now().isoformat()
    cur = conn.execute(
        "INSERT INTO trope_library (name, category, description, story_type, heat, source, created_at, collected_at, hit_count, applicable_relations, rhythm, level) VALUES (?,?,?,?,?,?,?,?,1,?,?,?)",
        (name, category, description, story_type, heat, source, now, now, applicable_relations, rhythm, level),
    )
    conn.commit()
    tid = cur.lastrowid
    conn.close()
    return tid


def batch_add_tropes(tropes_list):
    """批量添加梗；同一批次内按 name+story_type 去重，跨批次重复则 hit_count+1"""
    _ensure_trope_library_table()
    conn = _get_conn()
    now = datetime.now().isoformat()
    added = 0
    seen = set()
    for t in tropes_list:
        name = t.get("name", "").strip()
        if not name:
            continue
        stype = t.get("story_type", "")
        key = (name, stype)
        if key in seen:
            continue
        seen.add(key)
        existing = conn.execute("SELECT id FROM trope_library WHERE name = ? AND story_type = ?", (name, stype)).fetchone()
        if existing:
            conn.execute(
                "UPDATE trope_library SET hit_count = COALESCE(hit_count, 1) + 1, collected_at = ? WHERE id = ?",
                (now, existing["id"]),
            )
            continue
        conn.execute(
            "INSERT INTO trope_library (name, category, description, story_type, heat, source, created_at, collected_at, hit_count, applicable_relations) VALUES (?,?,?,?,?,?,?,?,1,?)",
            (name, t.get("category", ""), t.get("description", ""), stype,
             t.get("heat", 3), t.get("source", "AI分析"), now, now, t.get("applicable_relations", "")),
        )
        added += 1
    conn.commit()
    conn.close()
    return added


def list_tropes(story_type=None, category=None):
    decay_trope_heat()
    _ensure_trope_library_table()
    conn = _get_conn()
    sql = "SELECT * FROM trope_library WHERE 1=1"
    params = []
    if story_type:
        sql += " AND (story_type = ? OR story_type = '通用')"
        params.append(story_type)
    if category:
        sql += " AND category = ?"
        params.append(category)
    sql += " ORDER BY heat DESC, created_at DESC"
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def update_trope(trope_id, **kwargs):
    _ensure_trope_library_table()
    conn = _get_conn()
    allowed = {"name", "category", "description", "story_type", "heat", "source", "applicable_relations", "rhythm", "level"}
    sets = []
    vals = []
    for k, v in kwargs.items():
        if k in allowed and v is not None:
            sets.append(f"{k} = ?")
            vals.append(v)
    if "heat" in kwargs and kwargs["heat"] is not None:
        sets.append("heat_modified_at = ?")
        vals.append(datetime.now().isoformat())
    if not sets:
        conn.close()
        return
    vals.append(trope_id)
    conn.execute(f"UPDATE trope_library SET {', '.join(sets)} WHERE id = ?", vals)
    conn.commit()
    conn.close()


def delete_trope(trope_id):
    _ensure_trope_library_table()
    conn = _get_conn()
    conn.execute("DELETE FROM trope_library WHERE id = ?", (trope_id,))
    conn.commit()
    conn.close()


def get_trope_library_text(story_type=None, top_n=30):
    """获取梗库文本，按热度排序，注入到 AI prompt"""
    _ensure_trope_library_table()
    conn = _get_conn()
    if story_type:
        rows = conn.execute(
            "SELECT name, category, description, heat, story_type, applicable_relations, rhythm, level FROM trope_library WHERE (story_type = ? OR story_type = '通用') ORDER BY heat DESC LIMIT ?",
            (story_type, top_n),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT name, category, description, heat, story_type, applicable_relations, rhythm, level FROM trope_library ORDER BY heat DESC LIMIT ?",
            (top_n,),
        ).fetchall()
    conn.close()

    if not rows:
        return ""

    lines = ["## 情节库（按热度排序，优先使用高热度情节）"]
    for r in rows:
        heat_label = f"🔥热度{r['heat']}" if r['heat'] >= 4 else f"热度{r['heat']}"
        rel = r['applicable_relations'] or ''
        rel_text = f" [适用关系：{rel}]" if rel else ""
        rhythm = r['rhythm'] or ''
        rhythm_text = f" [{rhythm}]" if rhythm else ""
        lvl = r['level'] or ''
        lvl_text = f"[{lvl}]" if lvl else ""
        lines.append(f"- **{r['name']}**{rhythm_text}{lvl_text} [{r['category']}] {heat_label}：{r['description']}（{r['story_type']}）{rel_text}")
    return "\n".join(lines)


def trope_library_stats():
    _ensure_trope_library_table()
    conn = _get_conn()
    total = conn.execute("SELECT COUNT(*) FROM trope_library").fetchone()[0]
    by_type = conn.execute("SELECT story_type, COUNT(*) as cnt FROM trope_library GROUP BY story_type").fetchall()
    by_cat = conn.execute("SELECT category, COUNT(*) as cnt FROM trope_library GROUP BY category ORDER BY cnt DESC").fetchall()
    top_heat = conn.execute("SELECT name, heat, story_type, category FROM trope_library ORDER BY heat DESC LIMIT 10").fetchall()
    conn.close()
    return {
        "total": total,
        "by_type": {r["story_type"]: r["cnt"] for r in by_type},
        "by_category": {r["category"]: r["cnt"] for r in by_cat},
        "top_heat": [dict(r) for r in top_heat],
    }


def decay_trope_heat():
    """收录超过7天、且热度从未被手动修改过的梗，热度自动降为0"""
    _ensure_trope_library_table()
    conn = _get_conn()
    cutoff = (datetime.now() - timedelta(days=7)).isoformat()
    conn.execute(
        """UPDATE trope_library SET heat = 0
           WHERE collected_at IS NOT NULL
             AND collected_at < ?
             AND heat_modified_at IS NULL
             AND heat > 0
             AND source != '预设'""",
        (cutoff,),
    )
    conn.commit()
    conn.close()


# ──────────── 爆文结构库 ────────────

def _ensure_structure_table():
    conn = _get_conn()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS story_structures (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            story_type TEXT NOT NULL DEFAULT '',
            intro_summary TEXT NOT NULL DEFAULT '',
            paywall_after INTEGER NOT NULL DEFAULT 4,
            chapters_json TEXT NOT NULL DEFAULT '[]',
            source_preview TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )
    """)
    conn.commit()
    conn.close()


def save_structure(title, story_type, intro_summary, paywall_after, chapters, source_preview=""):
    _ensure_structure_table()
    conn = _get_conn()
    now = datetime.now().isoformat()
    cur = conn.execute(
        "INSERT INTO story_structures (title, story_type, intro_summary, paywall_after, chapters_json, source_preview, created_at) VALUES (?,?,?,?,?,?,?)",
        (title, story_type, intro_summary, paywall_after, json.dumps(chapters, ensure_ascii=False), source_preview, now),
    )
    conn.commit()
    sid = cur.lastrowid
    conn.close()
    return sid


def list_structures():
    _ensure_structure_table()
    conn = _get_conn()
    rows = conn.execute("SELECT * FROM story_structures ORDER BY created_at DESC").fetchall()
    conn.close()
    result = []
    for r in rows:
        d = dict(r)
        d["chapters"] = json.loads(d.pop("chapters_json", "[]"))
        result.append(d)
    return result


def get_structure(sid):
    _ensure_structure_table()
    conn = _get_conn()
    row = conn.execute("SELECT * FROM story_structures WHERE id = ?", (sid,)).fetchone()
    conn.close()
    if not row:
        return None
    d = dict(row)
    d["chapters"] = json.loads(d.pop("chapters_json", "[]"))
    return d


def delete_structure(sid):
    _ensure_structure_table()
    conn = _get_conn()
    conn.execute("DELETE FROM story_structures WHERE id = ?", (sid,))
    conn.commit()
    conn.close()


# 启动时初始化
init_db()
_ensure_trope_db_table()
_ensure_trope_library_table()
_ensure_structure_table()
seed_trope_library()
_migrate_conn = _get_conn()
_migrate_conn.execute("UPDATE trope_library SET source = '预设' WHERE source = '预置'")
_PRESET_RELATIONS = {t[0]: t[4] for t in _PRESET_TROPES}
for _pname, _prel in _PRESET_RELATIONS.items():
    _migrate_conn.execute(
        "UPDATE trope_library SET applicable_relations = ? WHERE name = ? AND source = '预设' AND (applicable_relations IS NULL OR applicable_relations = '')",
        (_prel, _pname),
    )
_migrate_conn.commit()
_migrate_conn.close()
decay_trope_heat()
