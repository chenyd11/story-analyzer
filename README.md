# Story Analyzer — AI 短篇小说创作工具

一站式短篇付费小说分析与创作平台，集成 AI 大模型能力，覆盖从爆文拆解、结构分析到全文创作的完整工作流。

## 功能概览

### 1. 结构分析
- 导入已标注结构的爆文原文（支持文本粘贴）
- AI 自动拆解章节结构，识别打压/好转/转折事件及冲突等级
- 识别付费卡点位置和悬念设计
- 分析结果可一键收录至结构库

### 2. 结构库
- 收录多篇爆文的结构模板
- 每篇包含章节数、事件分布、付费点位置
- 支持一键复制章节梗概
- 创作时可选择结构模板作为参考框架

### 3. 素材库（情节库）
- 管理打压/好转类型的情节素材
- 支持文字输入、截图 OCR、Excel 批量导入
- 自动标注来源、人物关系、出现频次
- 新素材自动标注 `new`，高频素材显示出现次数

### 4. 导语 & 创作
三步创作流程：

**第 1 步：导语** — 直接撰写或 AI 改写，支持多版本对比

**第 2 步：选结构 + 填情节**
- 选择文章类型（世情文/追妻文）和风格（爽文/虐文）
- 选择结构模板（默认或结构库中的爆文模板）
- AI 生成候选情节卡片池（打压/好转/转折），用户自行拖选到各章节
- 付费点前后分别生成候选情节
- 支持编辑、增删、重新生成

**第 3 步：正文** — 基于确认的结构流式生成全文

## 技术栈

| 层级 | 技术 |
|------|------|
| 前端 | React 19 + Vite 6 |
| 后端 | Python FastAPI + Uvicorn |
| 数据库 | SQLite |
| AI 模型 | OpenAI API / Anthropic Claude（可切换） |

## 项目结构

```
story-analyzer/
├── backend/
│   ├── main.py              # FastAPI 路由入口
│   ├── ai_summary.py        # AI 提示词与 LLM 调用逻辑
│   ├── database.py          # SQLite 数据层
│   ├── analyzer.py          # 文本分析工具
│   ├── event_library.py     # 素材库管理
│   ├── export_docx.py       # Word 导出
│   └── requirements.txt     # Python 依赖
├── frontend/
│   ├── src/
│   │   ├── App.jsx          # 主应用组件
│   │   └── App.css          # 样式
│   ├── package.json         # Node 依赖
│   └── vite.config.js       # Vite 配置
└── README.md
```

## 快速开始

### 环境要求
- Python 3.10+
- Node.js 18+
- OpenAI 或 Anthropic API Key

### 1. 克隆项目

```bash
git clone https://github.com/<your-username>/story-analyzer.git
cd story-analyzer
```

### 2. 启动后端

```bash
cd backend
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000
```

### 3. 启动前端

```bash
cd frontend
npm install
npm run dev
```

### 4. 访问

浏览器打开 **http://localhost:3000**

首次使用需在页面顶部设置 AI 模型提供商和 API Key。

## 设计思路

### 创作流程设计
传统 AI 写作工具是「AI 一键生成全文」，质量不可控。本工具采用**人机协作**的分步创作模式：

1. **结构先行**：先确定章节框架和付费点位置，而非直接写正文
2. **抽卡填情节**：AI 生成大量候选情节卡片，用户自主选择组装，避免 AI 强行凑梗
3. **付费前后分离**：付费前以打压为主制造紧张感，付费后以好转/转折为主满足读者

### Prompt 工程
- 严格区分打压/好转/转折三种事件类型
- 冲突等级分大/中/小，控制节奏起伏
- 禁止偷懒桥段（如"请私家侦探调查"）
- 情节库作为灵感参考而非强制使用，避免硬凑梗

## License

MIT
