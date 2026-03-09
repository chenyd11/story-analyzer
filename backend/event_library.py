"""
事件素材库 — Excel 模板生成 & 上传解析
"""

import io
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side


COLUMNS = [
    ("事件类型", 12, "打压 或 好转"),
    ("人物关系", 18, "如：母女、婆媳、夫妻、姑嫂、兄妹"),
    ("施压者/好转者", 14, "执行打压或带来好转的角色，如：母亲、婆婆"),
    ("承受者", 12, "被打压或受益的角色，如：女儿、儿媳"),
    ("场景", 16, "发生的场景，如：家庭聚餐、学校、医院"),
    ("具体事件描述", 40, "详细描述发生了什么，越具体越好"),
    ("情绪触发点", 25, "读者产生强烈共鸣的关键细节"),
    ("标签", 18, "分类标签，多个用逗号隔开，如：偏心,暴力,冷暴力"),
    ("来源", 20, "素材来源，如：原创、某小说、某电视剧"),
]

EXAMPLE_ROWS = [
    ["打压", "母女（偏袒弟弟）", "母亲", "姐姐",
     "姐姐的生日聚会",
     "姐姐过生日，弟弟把手伸进蛋糕搞破坏，姐姐拍了弟弟手一下，母亲冲过来扇了姐姐一巴掌，说「他还小你不知道让着点？」",
     "生日本该是开心的日子，却因偏袒被打，巨大的反差让读者愤怒",
     "偏心,暴力,生日", "原创"],
    ["打压", "婆媳", "婆婆", "儿媳",
     "家族年夜饭",
     "儿媳做了一桌子菜，婆婆一筷子没动，当众说「我们家以前请保姆做的都比这好吃」，全桌人沉默",
     "付出被当众否定的屈辱感",
     "当众羞辱,家务,过年", "原创"],
    ["打压", "夫妻", "丈夫", "妻子",
     "妻子生病住院",
     "妻子发烧39度住院，打电话让丈夫来送衣服，丈夫说「我在打游戏走不开，你让护士帮忙吧」",
     "最需要依靠的人表现出冷漠",
     "冷暴力,生病,忽视", "原创"],
    ["好转", "闺蜜", "闺蜜", "主角",
     "主角被赶出家门的夜晚",
     "主角半夜被婆婆赶出门，大雨中只拎了一个包，闺蜜接到电话二话不说开车来接，把自己的备用房间钥匙塞给她",
     "在最绝望时有人无条件帮助的温暖",
     "雪中送炭,友情,庇护", "原创"],
    ["好转", "贵人（上司）", "上司", "主角",
     "公司会议室",
     "主角的方案被同事剽窃并在会上展示，上司翻出邮件时间戳，当场指出谁是原作者，给主角升了项目负责人",
     "公正的力量带来的振奋感",
     "正义,职场,翻盘", "原创"],
    ["打压", "父女", "父亲", "女儿",
     "大学录取通知书到达那天",
     "女儿收到985大学录取通知书，兴高采烈拿给父亲看，父亲看了一眼说「女孩子读这么多书有什么用，学费留给你弟上高中吧」",
     "人生高光时刻被最亲的人泼冷水",
     "重男轻女,教育,否定", "原创"],
]


def generate_template() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "事件素材库"

    header_font = Font(name="微软雅黑", size=11, bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
    header_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
    thin_border = Border(
        left=Side(style="thin"), right=Side(style="thin"),
        top=Side(style="thin"), bottom=Side(style="thin"),
    )

    for ci, (name, width, _) in enumerate(COLUMNS, 1):
        cell = ws.cell(row=1, column=ci, value=name)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_align
        cell.border = thin_border
        ws.column_dimensions[cell.column_letter].width = width

    desc_font = Font(name="微软雅黑", size=9, italic=True, color="808080")
    desc_fill = PatternFill(start_color="D9E2F3", end_color="D9E2F3", fill_type="solid")
    for ci, (_, _, desc) in enumerate(COLUMNS, 1):
        cell = ws.cell(row=2, column=ci, value=desc)
        cell.font = desc_font
        cell.fill = desc_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = thin_border

    body_font = Font(name="微软雅黑", size=10)
    body_align = Alignment(vertical="top", wrap_text=True)
    sup_fill = PatternFill(start_color="FCE4EC", end_color="FCE4EC", fill_type="solid")
    imp_fill = PatternFill(start_color="E8F5E9", end_color="E8F5E9", fill_type="solid")

    for ri, row_data in enumerate(EXAMPLE_ROWS, 3):
        fill = sup_fill if row_data[0] == "打压" else imp_fill
        for ci, val in enumerate(row_data, 1):
            cell = ws.cell(row=ri, column=ci, value=val)
            cell.font = body_font
            cell.alignment = body_align
            cell.fill = fill
            cell.border = thin_border

    ws.row_dimensions[2].height = 30
    for ri in range(3, 3 + len(EXAMPLE_ROWS)):
        ws.row_dimensions[ri].height = 50

    ws.auto_filter.ref = f"A1:I{2 + len(EXAMPLE_ROWS)}"
    ws.freeze_panes = "A3"

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def parse_uploaded_excel(file_bytes: bytes) -> list[dict]:
    wb = load_workbook(io.BytesIO(file_bytes), read_only=True)
    ws = wb.active

    field_keys = [
        "event_type", "relationship", "role_a", "role_b",
        "scene", "description", "emotional_trigger", "tags", "source",
    ]

    events = []
    for ri, row in enumerate(ws.iter_rows(min_row=3, values_only=True), 3):
        if not row or not row[0]:
            continue
        vals = list(row[:len(field_keys)])
        while len(vals) < len(field_keys):
            vals.append("")
        record = {}
        for k, v in zip(field_keys, vals):
            record[k] = str(v).strip() if v else ""
        if not record["description"]:
            continue
        if record["event_type"] not in ("打压", "好转"):
            record["event_type"] = "打压"
        events.append(record)

    wb.close()
    return events
