import { useState, useRef, useEffect, useCallback } from 'react';
import ReactMarkdown from 'react-markdown';

const emotionRatio = (s, i) => i > 0 ? (s / i).toFixed(1) : (s > 0 ? '∞' : '—');

const PROVIDERS = {
  Claude:   { models: ['claude-sonnet-4-20250514','claude-3-5-sonnet-20241022','claude-3-5-haiku-20241022'], default: 'claude-sonnet-4-20250514' },
  Gemini:   { models: ['gemini-2.5-flash','gemini-2.5-pro','gemini-2.0-flash'], default: 'gemini-2.5-flash' },
  Kimi:     { models: ['moonshot-v1-128k','moonshot-v1-32k','moonshot-v1-8k'], default: 'moonshot-v1-32k' },
  OpenAI:   { models: ['gpt-4o','gpt-4o-mini','gpt-4-turbo'], default: 'gpt-4o' },
  DeepSeek: { models: ['deepseek-chat','deepseek-reasoner'], default: 'deepseek-chat' },
};

const LS_KEY = 'story-analyzer-state';
function loadLS(key, fallback) {
  try {
    const root = JSON.parse(localStorage.getItem(LS_KEY) || '{}');
    return root[key] !== undefined ? root[key] : fallback;
  } catch { return fallback; }
}
function saveLS(patch) {
  try {
    const root = JSON.parse(localStorage.getItem(LS_KEY) || '{}');
    Object.assign(root, patch);
    localStorage.setItem(LS_KEY, JSON.stringify(root));
  } catch { /* ignore quota errors */ }
}
function clearLS() {
  try { localStorage.removeItem(LS_KEY); } catch {}
}

export default function App() {
  // ── Navigation ──
  const [page, setPage] = useState(() => loadLS('page', 'analyze'));

  // ── Settings ──
  const [provider, setProvider] = useState(() => loadLS('provider', 'Claude'));
  const [apiKey, setApiKey] = useState(() => loadLS('apiKey', ''));
  const [model, setModel] = useState(() => loadLS('model', PROVIDERS.Claude.default));
  const [verified, setVerified] = useState(() => loadLS('verified', false));
  const [verifyMsg, setVerifyMsg] = useState('');
  const [settingsOpen, setSettingsOpen] = useState(() => !loadLS('verified', false));

  // ── Feishu config ──
  const [feishuAppId, setFeishuAppId] = useState(() => loadLS('feishuAppId', ''));
  const [feishuAppSecret, setFeishuAppSecret] = useState(() => loadLS('feishuAppSecret', ''));
  const [feishuFolder, setFeishuFolder] = useState(() => loadLS('feishuFolder', ''));

  // ── Analyze page state ──
  const [fileName, setFileName] = useState(() => loadLS('fileName', ''));
  const [fileData, setFileData] = useState(() => loadLS('fileData', null));
  const [aiResult, setAiResult] = useState(() => loadLS('aiResult', null));
  const [expanded, setExpanded] = useState(null);
  const [loading, setLoading] = useState({ upload: false, verify: false, analyze: false, save: false });
  const [analyzeProgress, setAnalyzeProgress] = useState(null);
  const analyzeStartRef = useRef(null);
  const [saved, setSaved] = useState(() => loadLS('saved', false));
  const fileRef = useRef();

  // ── Persist key state to localStorage ──
  useEffect(() => { saveLS({ page }); }, [page]);
  useEffect(() => { saveLS({ provider, apiKey, model, verified }); }, [provider, apiKey, model, verified]);
  useEffect(() => { saveLS({ feishuAppId, feishuAppSecret, feishuFolder }); }, [feishuAppId, feishuAppSecret, feishuFolder]);
  useEffect(() => { saveLS({ fileName, saved }); }, [fileName, saved]);
  useEffect(() => { saveLS({ fileData }); }, [fileData]);
  useEffect(() => { saveLS({ aiResult }); }, [aiResult]);

  // ── Library page state ──
  const [articles, setArticles] = useState([]);
  const [selectedIds, setSelectedIds] = useState([]);
  const [viewArticle, setViewArticle] = useState(null);
  const [viewExpanded, setViewExpanded] = useState(null);

  // ── Compare page state ──
  const [compareData, setCompareData] = useState([]);
  const [compareExpanded, setCompareExpanded] = useState(null);

  // ── Handlers ──
  const changeProvider = (p) => {
    setProvider(p);
    setModel(PROVIDERS[p].default);
    setVerified(false);
    setVerifyMsg('');
  };

  const handleVerify = async () => {
    setLoading(s => ({ ...s, verify: true }));
    try {
      const res = await fetch('/api/verify', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ provider, api_key: apiKey, model }),
      });
      const data = await res.json();
      setVerified(data.success);
      setVerifyMsg(data.success ? '验证通过' : data.message);
    } catch { setVerified(false); setVerifyMsg('网络错误'); }
    setLoading(s => ({ ...s, verify: false }));
  };

  const handleUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setLoading(s => ({ ...s, upload: true }));
    setAiResult(null); setExpanded(null); setSaved(false); setStructSaved(false);
    const form = new FormData();
    form.append('file', file);
    try {
      const res = await fetch('/api/upload', { method: 'POST', body: form });
      if (!res.ok) throw new Error((await res.json()).detail);
      const data = await res.json();
      setFileData(data);
      setFileName(data.filename || file.name);
    } catch (e) { alert('文件读取失败: ' + e.message); }
    setLoading(s => ({ ...s, upload: false }));
  };

  const handleAnalyze = async () => {
    if (!fileData) return;
    setLoading(s => ({ ...s, analyze: true }));
    setAnalyzeProgress(null);
    analyzeStartRef.current = Date.now();
    setSaved(false);
    try {
      const res = await fetch('/api/analyze', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          full_text: fileData.full_text, modules: fileData.modules,
          provider, api_key: apiKey, model,
        }),
      });
      if (!res.ok) throw new Error((await res.json()).detail);
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() || '';
        for (const line of lines) {
          if (line.startsWith('event: ')) {
            const eventType = line.slice(7).trim();
            continue;
          }
          if (line.startsWith('data: ')) {
            const raw = line.slice(6);
            try {
              const msg = JSON.parse(raw);
              if (msg.step !== undefined) {
                setAnalyzeProgress({ step: msg.step, total: msg.total, label: msg.label });
              } else if (msg.core_summary !== undefined) {
                setAiResult(msg);
              } else if (msg.message !== undefined) {
                throw new Error(msg.message);
              }
            } catch (parseErr) {
              if (parseErr.message && !parseErr.message.includes('JSON')) throw parseErr;
            }
          }
        }
      }
    } catch (e) { alert('AI 分析失败: ' + e.message); }
    setLoading(s => ({ ...s, analyze: false }));
    setAnalyzeProgress(null);
  };

  const handleSave = async () => {
    if (!fileData || !aiResult) return;
    setLoading(s => ({ ...s, save: true }));
    try {
      const res = await fetch('/api/save', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          filename: fileName,
          full_text: fileData.full_text,
          total_word_count: fileData.total_word_count,
          modules: fileData.modules,
          core_summary: aiResult.core_summary,
          module_summaries: aiResult.module_summaries,
          quick_summary: aiResult.quick_summary || null,
        }),
      });
      if (!res.ok) throw new Error('保存失败');
      setSaved(true);
    } catch (e) { alert(e.message); }
    setLoading(s => ({ ...s, save: false }));
  };

  const handleNewAnalysis = () => {
    setFileData(null);
    setFileName('');
    setAiResult(null);
    setExpanded(null);
    setSaved(false);
    clearRW();
    setPage('analyze');
    if (fileRef.current) fileRef.current.value = '';
  };

  // ── Export helpers ──
  const _buildExportPayload = (source) => {
    if (source?.full_text) {
      return {
        filename: source.filename || fileName,
        total_word_count: source.total_word_count,
        modules: source.modules,
        core_summary: aiResult?.core_summary || source.core_summary || '',
        module_summaries: aiResult?.module_summaries || source.module_summaries || [],
      };
    }
    // from saved article (viewArticle)
    return {
      filename: source.filename,
      total_word_count: { chinese_chars: source.total_chinese_chars, total_chars: source.total_chars },
      modules: source.modules,
      core_summary: source.core_summary || '',
      module_summaries: (source.modules || []).map(m => ({
        module_id: m.module_id, title: m.title,
        summary: m.summary, rhythm: m.rhythm,
      })),
    };
  };

  const handleExportDocx = async (source) => {
    const payload = _buildExportPayload(source);
    try {
      const res = await fetch('/api/export/docx', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!res.ok) throw new Error('导出失败');
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${payload.filename.replace(/\.[^.]+$/, '')}_analysis.docx`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) { alert(e.message); }
  };

  const handleExportFeishu = async (source) => {
    if (!feishuAppId || !feishuAppSecret) {
      alert('请先在设置面板中填写飞书 App ID 和 App Secret');
      setSettingsOpen(true);
      return;
    }
    const payload = _buildExportPayload(source);
    try {
      const res = await fetch('/api/export/feishu', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ...payload,
          app_id: feishuAppId,
          app_secret: feishuAppSecret,
          folder_token: feishuFolder || null,
        }),
      });
      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || '导出失败');
      }
      const data = await res.json();
      window.open(data.url, '_blank');
      alert('飞书文档已创建！');
    } catch (e) { alert('飞书导出失败: ' + e.message); }
  };

  // ── Library ──
  const loadArticles = useCallback(async () => {
    try {
      const res = await fetch('/api/articles');
      setArticles(await res.json());
    } catch { /* ignore */ }
  }, []);

  const openArticle = async (id) => {
    try {
      const res = await fetch(`/api/articles/${id}`);
      setViewArticle(await res.json());
      setViewExpanded(null);
    } catch { alert('加载失败'); }
  };

  const deleteArticle = async (id) => {
    if (!confirm('确认删除？')) return;
    await fetch(`/api/articles/${id}`, { method: 'DELETE' });
    setViewArticle(null);
    loadArticles();
  };

  const loadArticleForRewrite = (article) => {
    setFileData({
      filename: article.filename,
      full_text: article.full_text,
      total_word_count: { chinese_chars: article.total_chinese_chars, total_chars: article.total_chars },
      modules: (article.modules || []).map(m => ({
        module_id: m.module_id, title: m.title, content: m.content,
        word_count: { chinese_chars: m.chinese_chars, total_chars: m.total_chars },
      })),
    });
    setFileName(article.filename);
    setAiResult({
      quick_summary: article.quick_summary,
      core_summary: article.core_summary,
      module_summaries: (article.modules || []).map(m => ({
        module_id: m.module_id, title: m.title, summary: m.summary, rhythm: m.rhythm,
      })),
    });
    setSaved(true);
    setViewArticle(null);
    clearRW();
    setPage('rewrite');
  };

  const toggleSelect = (id) => {
    setSelectedIds(prev => prev.includes(id) ? prev.filter(x => x !== id) : [...prev, id]);
  };

  const handleCompare = async () => {
    if (selectedIds.length < 2) { alert('请至少选择 2 篇文章'); return; }
    try {
      const res = await fetch(`/api/compare?ids=${selectedIds.join(',')}`);
      setCompareData(await res.json());
      setPage('compare');
    } catch { alert('对比加载失败'); }
  };

  useEffect(() => { if (page === 'library') loadArticles(); }, [page, loadArticles]);

  const [structSaved, setStructSaved] = useState(false);
  const handleSaveStructure = async () => {
    if (!fileData || !aiResult) return;
    const modules = fileData.modules || [];
    const summaries = aiResult.module_summaries || [];
    const introMod = modules.find(m => m.module_id === '导语');
    const introSummary = introMod ? (introMod.content || '').slice(0, 200) : '';
    const storyType = aiResult.quick_summary?.story_type?.type || '';

    const chapterModules = modules.filter(m => m.module_id !== '导语' && m.module_id !== '结尾');
    const chapters = chapterModules.map((mod, i) => {
      const ai = summaries.find(s => s.module_id === mod.module_id);
      const evts = getEvents(ai?.rhythm);
      const conflicts = evts.map(ev => ({
        title: ev.event || '事件',
        summary: ev.impact || '',
        level: ev.type === '打压' ? (ev.level || '中') : '',
        rhythm: ev.type,
        emotion: '',
        protagonist_reaction: ev.protagonist_reaction || '',
        tropes_used: ev.tropes_used || [],
        applicable_relations: ev.source || '',
      }));
      return {
        num: i + 1,
        title: mod.title || `第${i + 1}章`,
        summary: ai?.summary || '',
        protagonist_state: ai?.rhythm?.protagonist_state || '',
        conflicts,
      };
    });

    const pwInfo = aiResult.quick_summary?.paywall;
    const paywall = pwInfo?.after_chapter || Math.min(4, Math.max(1, Math.round(chapters.length * 0.4)));

    try {
      await fetch('/api/structures/save', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title: fileName || '未命名',
          story_type: storyType,
          intro_summary: introSummary,
          paywall_after: paywall,
          chapters,
          source_preview: (fileData.full_text || '').slice(0, 200),
        }),
      });
      setStructSaved(true);
      alert('结构已收录到结构库');
    } catch (e) { alert('保存失败：' + e.message); }
  };

  // ── Helpers ──
  const getModuleAi = (moduleId) => aiResult?.module_summaries?.find(m => m.module_id === moduleId);
  const totalSup = aiResult ? aiResult.module_summaries.reduce((n, m) => n + getEvents(m.rhythm).filter(e => e.type === '打压').length, 0) : null;
  const totalImp = aiResult ? aiResult.module_summaries.reduce((n, m) => n + getEvents(m.rhythm).filter(e => e.type === '好转').length, 0) : null;

  return (
    <div className="app">
      {/* ── Header + Nav ── */}
      <header className="header">
        <div className="header-left">
          <span className="logo">📖</span>
          <h1>短篇小说分析工具</h1>
        </div>
        <nav className="nav-tabs">
          <button className={`nav-tab ${page === 'analyze' ? 'active' : ''}`} onClick={() => setPage('analyze')}>📝 结构分析</button>
          <button className={`nav-tab ${page === 'intro' ? 'active' : ''}`} onClick={() => setPage('intro')}>🎯 导语 & 创作</button>
          <button className={`nav-tab ${page === 'trope-lib' ? 'active' : ''}`} onClick={() => setPage('trope-lib')}>🎭 情节库</button>
          <button className={`nav-tab ${page === 'struct-lib' ? 'active' : ''}`} onClick={() => setPage('struct-lib')}>🏗️ 结构</button>
          <button className={`nav-tab ${page === 'trope-db' ? 'active' : ''}`} onClick={() => setPage('trope-db')}>🔥 爆文资料库</button>
          <button className={`nav-tab ${page === 'library' ? 'active' : ''}`} onClick={() => setPage('library')}>📚 历史记录</button>
          {compareData.length > 0 && (
            <button className={`nav-tab ${page === 'compare' ? 'active' : ''}`} onClick={() => setPage('compare')}>📊 对比</button>
          )}
        </nav>
        {(page === 'analyze' || page === 'intro' || page === 'trope-db' || page === 'trope-lib') && (
          <button className="btn-ghost" onClick={() => setSettingsOpen(!settingsOpen)}>
            {settingsOpen ? '收起设置 ▲' : '展开设置 ▼'}
          </button>
        )}
      </header>

      {/* ════════════════ SHARED SETTINGS BAR ════════════════ */}
      {settingsOpen && (page === 'analyze' || page === 'intro' || page === 'trope-db' || page === 'trope-lib' || page === 'struct-lib') && (
        <div className="settings-bar">
          <div className="setting-group">
            <label>服务商</label>
            <div className="provider-tabs">
              {Object.keys(PROVIDERS).map(p => (
                <button key={p} className={`tab ${provider === p ? 'active' : ''}`} onClick={() => changeProvider(p)}>{p}</button>
              ))}
            </div>
          </div>
          <div className="setting-group">
            <label>API Key</label>
            <input type="password" value={apiKey} placeholder="输入 API Key..."
              onChange={e => { setApiKey(e.target.value); setVerified(false); setVerifyMsg(''); }} />
          </div>
          <div className="setting-group">
            <label>模型</label>
            <select value={model} onChange={e => { setModel(e.target.value); setVerified(false); }}>
              {PROVIDERS[provider].models.map(m => <option key={m} value={m}>{m}</option>)}
            </select>
          </div>
          <div className="setting-group">
            <button className="btn-verify" onClick={handleVerify} disabled={!apiKey || loading.verify}>
              {loading.verify ? '验证中...' : '🔑 验证'}
            </button>
            {verifyMsg && <span className={`verify-status ${verified ? 'ok' : 'fail'}`}>{verifyMsg}</span>}
          </div>
          {page === 'analyze' && (
            <>
              <div className="setting-divider" />
              <div className="setting-group">
                <label>飞书 App ID（可选）</label>
                <input type="text" value={feishuAppId} placeholder="cli_xxxx"
                  onChange={e => setFeishuAppId(e.target.value)} />
              </div>
              <div className="setting-group">
                <label>飞书 App Secret（可选）</label>
                <input type="password" value={feishuAppSecret} placeholder="飞书应用密钥"
                  onChange={e => setFeishuAppSecret(e.target.value)} />
              </div>
              <div className="setting-group">
                <label>飞书文件夹 Token（可选）</label>
                <input type="text" value={feishuFolder} placeholder="留空则创建在根目录"
                  onChange={e => setFeishuFolder(e.target.value)} />
              </div>
            </>
          )}
        </div>
      )}

      {/* ════════════════ ANALYZE PAGE ════════════════ */}
      <div style={{ display: page === 'analyze' ? undefined : 'none' }}>
        <main>
            <div className="upload-area" onClick={() => fileRef.current?.click()}>
              <input ref={fileRef} type="file" accept=".txt,.docx,.text,.md" onChange={handleUpload} hidden />
              {loading.upload
                ? <div className="upload-loading"><div className="spinner" />解析中...</div>
                : fileData
                  ? <div className="upload-done">✅ {fileName} 已加载 — 点击重新上传</div>
                  : <div className="upload-hint"><span className="upload-icon">📄</span><p>点击或拖拽上传小说文件</p><p className="sub">支持 .txt / .docx</p></div>
              }
            </div>

            {fileData && (
              <div className="overview-cards">
                <div className="card purple">
                  <div className="card-value">{fileData.total_word_count.chinese_chars.toLocaleString()}</div>
                  <div className="card-label">总字数（中文）</div>
                </div>
                <div className="card blue">
                  <div className="card-value">{fileData.modules.length}</div>
                  <div className="card-label">模块数</div>
                </div>
                <div className="card red">
                  <div className="card-value">{totalSup !== null ? totalSup : '—'}</div>
                  <div className="card-label">打压次数</div>
                </div>
                <div className="card green">
                  <div className="card-value">{totalImp !== null ? totalImp : '—'}</div>
                  <div className="card-label">好转次数</div>
                </div>
                <div className="card orange">
                  <div className="card-value">{totalSup !== null ? emotionRatio(totalSup, totalImp) : '—'}</div>
                  <div className="card-label">情绪系数</div>
                </div>
              </div>
            )}

            {aiResult?.quick_summary && (
              <QuickSummaryCard qs={aiResult.quick_summary} onUpdate={(newQs) => setAiResult(prev => ({ ...prev, quick_summary: newQs }))} />
            )}

            {fileData && (
              <div className="analyze-row">
                <button className="btn-analyze" onClick={handleAnalyze} disabled={!verified || loading.analyze}>
                  {loading.analyze
                    ? <><div className="spinner white" /> 分析中...</>
                    : !verified ? '请先在上方验证 API Key' : '🚀 开始 AI 分析'}
                </button>
              </div>
            )}

            {loading.analyze && analyzeProgress && (() => {
              const { step, total, label } = analyzeProgress;
              const pct = Math.round((step / total) * 100);
              const elapsed = (Date.now() - (analyzeStartRef.current || Date.now())) / 1000;
              const avgPerStep = step > 0 ? elapsed / step : 0;
              const remaining = Math.round(avgPerStep * (total - step));
              const fmtTime = (s) => s >= 60 ? `${Math.floor(s / 60)}分${s % 60}秒` : `${s}秒`;
              return (
                <div className="progress-bar-wrap">
                  <div className="progress-bar-track">
                    <div className="progress-bar-fill" style={{ width: `${pct}%` }} />
                  </div>
                  <div className="progress-info">
                    <span className="progress-label">{label}</span>
                    <span className="progress-pct">{step}/{total}（{pct}%）</span>
                  </div>
                  <div className="progress-time">
                    <span>已用 {fmtTime(Math.round(elapsed))}</span>
                    <span>{remaining > 0 ? `预计还需 ${fmtTime(remaining)}` : '即将完成...'}</span>
                  </div>
                </div>
              );
            })()}

            {/* Save & Export */}
            {aiResult && (
              <div className="action-row">
                <button className="btn-save" onClick={handleSave} disabled={saved || loading.save}>
                  {loading.save ? '保存中...' : saved ? '✅ 已保存到历史记录' : '💾 保存到历史记录'}
                </button>
                <button className="btn-export" onClick={() => handleExportDocx(fileData)}>
                  📥 下载 Word 文档
                </button>
                <button className="btn-export feishu" onClick={() => handleExportFeishu(fileData)}>
                  📝 导出到飞书文档
                </button>
                <button className="btn-new" onClick={handleNewAnalysis}>
                  📄 分析新小说
                </button>
                <button className="btn-export" onClick={handleSaveStructure} disabled={structSaved}>
                  {structSaved ? '✅ 已收录结构' : '🏗️ 收录到结构库'}
                </button>
              </div>
            )}

            {/* Module list */}
            {fileData && <ModuleList
              modules={fileData.modules} getAi={getModuleAi}
              expanded={expanded} setExpanded={setExpanded} loading={loading.analyze}
              paywall={aiResult?.quick_summary?.paywall}
            />}

            {aiResult && (
              <section className="core-section">
                <h2>🎯 核心内容总结（人物关系 + 冲突）</h2>
                <div className="core-content"><ReactMarkdown>{aiResult.core_summary}</ReactMarkdown></div>
              </section>
            )}
          </main>
      </div>

      {/* ════════════════ LIBRARY PAGE ════════════════ */}
      <div style={{ display: page === 'library' ? undefined : 'none' }}>
        <main>
          <div className="library-header">
            <h2>📚 历史记录</h2>
            {selectedIds.length >= 2 && (
              <button className="btn-compare" onClick={handleCompare}>
                📊 对比已选 ({selectedIds.length} 篇)
              </button>
            )}
          </div>

          {articles.length === 0 ? (
            <div className="empty-state">暂无保存的分析记录，去「分析」页面上传小说吧</div>
          ) : (
            <div className="article-table">
              <div className="table-head">
                <span className="col-check"></span>
                <span className="col-name">文件名</span>
                <span className="col-date">日期</span>
                <span className="col-num">字数</span>
                <span className="col-num">模块</span>
                <span className="col-num col-sup">打压</span>
                <span className="col-num col-imp">好转</span>
                <span className="col-num col-emo">情绪系数</span>
                <span className="col-actions">操作</span>
              </div>
              {articles.map(a => {
                return (
                  <div key={a.id} className={`table-row ${selectedIds.includes(a.id) ? 'selected' : ''}`}>
                    <span className="col-check">
                      <input type="checkbox" checked={selectedIds.includes(a.id)} onChange={() => toggleSelect(a.id)} />
                    </span>
                    <span className="col-name clickable" onClick={() => openArticle(a.id)}>{a.filename}</span>
                    <span className="col-date">{a.created_at?.slice(0, 10)}</span>
                    <span className="col-num">{a.total_chinese_chars?.toLocaleString()}</span>
                    <span className="col-num">{a.module_count}</span>
                    <span className="col-num col-sup">{a.total_suppressions}</span>
                    <span className="col-num col-imp">{a.total_improvements}</span>
                    <span className="col-num col-emo">{emotionRatio(a.total_suppressions, a.total_improvements)}</span>
                    <span className="col-actions">
                      <button className="btn-sm" onClick={() => openArticle(a.id)}>查看</button>
                      <button className="btn-sm danger" onClick={() => deleteArticle(a.id)}>删除</button>
                    </span>
                  </div>
                );
              })}
            </div>
          )}

          {/* Article detail modal */}
          {viewArticle && (
            <div className="modal-overlay" onClick={() => setViewArticle(null)}>
              <div className="modal" onClick={e => e.stopPropagation()}>
                <div className="modal-header">
                  <h3>{viewArticle.filename}</h3>
                  <div className="modal-actions">
                    <button className="btn-sm" onClick={() => handleExportDocx(viewArticle)}>📥 Word</button>
                    <button className="btn-sm" onClick={() => handleExportFeishu(viewArticle)}>📝 飞书</button>
                    <button className="btn-ghost" onClick={() => setViewArticle(null)}>✕</button>
                  </div>
                </div>
                <div className="modal-body">
                  <div className="overview-cards compact">
                    <div className="card purple"><div className="card-value">{viewArticle.total_chinese_chars?.toLocaleString()}</div><div className="card-label">字数</div></div>
                    <div className="card blue"><div className="card-value">{viewArticle.module_count}</div><div className="card-label">模块</div></div>
                    <div className="card red"><div className="card-value">{viewArticle.total_suppressions}</div><div className="card-label">打压</div></div>
                    <div className="card green"><div className="card-value">{viewArticle.total_improvements}</div><div className="card-label">好转</div></div>
                    <div className="card orange"><div className="card-value">{emotionRatio(viewArticle.total_suppressions, viewArticle.total_improvements)}</div><div className="card-label">情绪系数</div></div>
                  </div>

                  {viewArticle.quick_summary && (
                    <QuickSummaryCard qs={viewArticle.quick_summary} />
                  )}

                  <ModuleListSaved modules={viewArticle.modules} expanded={viewExpanded} setExpanded={setViewExpanded} />

                  {viewArticle.core_summary && (
                    <section className="core-section" style={{marginTop: 20}}>
                      <h2>🎯 核心总结</h2>
                      <div className="core-content"><ReactMarkdown>{viewArticle.core_summary}</ReactMarkdown></div>
                    </section>
                  )}
                </div>
              </div>
            </div>
          )}
        </main>
      </div>

      {/* ════════════════ COMPARE PAGE ════════════════ */}
      <div style={{ display: page === 'compare' ? undefined : 'none' }}>
        <main>
          <h2 style={{marginTop: 16, marginBottom: 16}}>📊 横向对比（{compareData.length} 篇）</h2>

          {/* Comparison overview table */}
          <div className="compare-table">
            <div className="compare-head">
              <span className="compare-label">指标</span>
              {compareData.map(a => <span key={a.id} className="compare-col">{a.filename}</span>)}
            </div>
            <CompareRow label="总字数" values={compareData.map(a => a.total_chinese_chars?.toLocaleString())} />
            <CompareRow label="模块数" values={compareData.map(a => a.module_count)} />
            <CompareRow label="打压总次数" values={compareData.map(a => a.total_suppressions)} className="sup-text" />
            <CompareRow label="好转总次数" values={compareData.map(a => a.total_improvements)} className="imp-text" />
            <CompareRow label="情绪系数" values={compareData.map(a =>
              emotionRatio(a.total_suppressions, a.total_improvements)
            )} />
          </div>

          {/* Per-module comparison */}
          <h3 style={{marginTop: 24, marginBottom: 12}}>📑 模块级对比</h3>
          <div className="compare-modules">
            {compareData.map(a => (
              <div key={a.id} className="compare-article-col">
                <h4 className="compare-article-title">{a.filename}</h4>
                {a.modules?.map((mod, i) => {
                  const evts = getEvents(mod.rhythm);
                  const sC = evts.filter(e => e.type === '打压').length;
                  const iC = evts.filter(e => e.type === '好转').length;
                  const key = `${a.id}-${mod.module_id}`;
                  const isOpen = compareExpanded === key;
                  return (
                    <div key={key} className={`module-row ${isOpen ? 'open' : ''}`}>
                      <div className="module-bar" onClick={() => setCompareExpanded(isOpen ? null : key)}>
                        <div className="module-name">
                          <span className="module-idx">{mod.module_id === '导语' ? '◇' : mod.module_id}</span>
                          {mod.title}
                        </div>
                        <div className="module-meta">
                          <span className="badge word-count">{mod.chinese_chars?.toLocaleString()} 字</span>
                          <span className="badge suppress">⬇{sC}</span>
                          <span className="badge improve">⬆{iC}</span>
                          <span className="expand-arrow">{isOpen ? '▼' : '▶'}</span>
                        </div>
                      </div>
                      {evts.length > 0 && (
                        <div className="module-events-bar">
                          {evts.map((ev, ei) => <EventTag key={ei} ev={ev} />)}
                        </div>
                      )}
                      {isOpen && <ModuleDetailInner summary={mod.summary} rhythm={mod.rhythm} />}
                    </div>
                  );
                })}
              </div>
            ))}
          </div>

          <button className="btn-ghost" style={{marginTop: 20}} onClick={() => setPage('library')}>← 返回历史记录</button>
        </main>
      </div>

      {/* ════════════════ INTRO ANALYSIS PAGE ════════════════ */}
      <div style={{ display: page === 'intro' ? undefined : 'none' }}>
        <main>
          <IntroPanel provider={provider} apiKey={apiKey} model={model} verified={verified} isActive={page === 'intro'} />
        </main>
      </div>

      {/* ════════════════ TROPE LIBRARY PAGE ════════════════ */}
      <div style={{ display: page === 'trope-lib' ? undefined : 'none' }}>
        <main>
          <TropeLibraryPanel isActive={page === 'trope-lib'} provider={provider} apiKey={apiKey} model={model} verified={verified} />
        </main>
      </div>

      {/* ════════════════ STRUCTURE LIBRARY PAGE ════════════════ */}
      <div style={{ display: page === 'struct-lib' ? undefined : 'none' }}>
        <main>
          <StructureLibraryPanel isActive={page === 'struct-lib'} provider={provider} apiKey={apiKey} model={model} />
        </main>
      </div>

      {/* ════════════════ TROPE DB PAGE ════════════════ */}
      <div style={{ display: page === 'trope-db' ? undefined : 'none' }}>
        <main>
          <TropeDbPanel provider={provider} apiKey={apiKey} model={model} verified={verified} isActive={page === 'trope-db'} />
        </main>
      </div>
    </div>
  );
}


/* ── Extract unified events from rhythm (handles both old & new format) ── */
function getEvents(rhythm) {
  if (!rhythm) return [];
  if (rhythm.events) return rhythm.events;
  const events = [];
  (rhythm.suppressions || []).forEach(s => events.push({ type: '打压', level: '', event: s.content, source: s.source, impact: s.impact }));
  (rhythm.improvements || []).forEach(s => events.push({ type: '好转', level: '', event: s.content, source: s.source, impact: s.impact }));
  return events;
}

function EventTag({ ev }) {
  const cls = ev.type === '打压' ? 'ev-suppress' : ev.type === '转折' ? 'ev-turning' : 'ev-improve';
  const icon = ev.type === '打压' ? '⬇' : ev.type === '转折' ? '⚡' : '⬆';
  return (
    <>
      <div className={`module-event-tag ${cls}`}>
        {ev.type === '打压' && ev.level && <span className={`ev-level ev-level-${ev.level}`}>{ev.level}</span>}
        {ev.type === '转折' && <span className="ev-level ev-level-转折">转折</span>}
        <span className="ev-type-icon">{icon}</span>
        <span className="ev-text">{ev.event}</span>
        {ev.tropes_used?.length > 0 && ev.tropes_used.map((tr, k) => (
          <span key={k} className="ev-trope-tag">{tr}</span>
        ))}
      </div>
    </>
  );
}

/* ── Reusable module list for Analyze page ── */
function ModuleList({ modules, getAi, expanded, setExpanded, loading, paywall }) {
  const isSpecial = (id) => id === '导语' || id === '文档信息' || id === '全文';
  let chapterIdx = 0;
  return (
    <section className="modules-section">
      <h2>📑 章节总览（共 {modules.filter(m => !isSpecial(m.module_id)).length} 章）</h2>
      <div className="module-list">
        {modules.map(mod => {
          const ai = getAi(mod.module_id);
          const isOpen = expanded === mod.module_id;
          const events = getEvents(ai?.rhythm);
          const sC = events.filter(e => e.type === '打压').length;
          const iC = events.filter(e => e.type === '好转').length;
          const tC = events.filter(e => e.type === '转折').length;
          const currentChIdx = isSpecial(mod.module_id) ? null : ++chapterIdx;
          const showPaywall = paywall && paywall.after_chapter && currentChIdx === paywall.after_chapter;
          return (
            <div key={mod.module_id}>
              <div className={`module-row ${isOpen ? 'open' : ''}`}>
                <div className="module-bar" onClick={() => ai && setExpanded(isOpen ? null : mod.module_id)}>
                  <div className="module-name">
                    <span className="module-idx">{isSpecial(mod.module_id) ? '◇' : mod.module_id}</span>
                    {mod.title}
                    {mod.original_marker && !isSpecial(mod.module_id) && (
                      <span className="module-original-marker" title="原文断章标志">({mod.original_marker})</span>
                    )}
                  </div>
                  <div className="module-meta">
                    <span className="badge word-count">{mod.word_count.chinese_chars.toLocaleString()} 字</span>
                    {ai && <span className="badge suppress">⬇ {sC}</span>}
                    {ai && <span className="badge improve">⬆ {iC}</span>}
                    {ai && tC > 0 && <span className="badge turning">⚡ {tC}</span>}
                    {ai && <span className="expand-arrow">{isOpen ? '▼' : '▶'}</span>}
                  </div>
                </div>
                {/* Event list always visible when AI done */}
                {ai && events.length > 0 && (
                  <div className="module-events-bar">
                    {events.map((ev, ei) => <EventTag key={ei} ev={ev} />)}
                  </div>
                )}
                {!ai && !loading && <div className="module-events-bar"><span style={{color:'#aaa',fontSize:'.8em'}}>待分析</span></div>}
                {!ai && loading && <div className="module-events-bar"><span style={{color:'#aaa',fontSize:'.8em'}}>分析中...</span></div>}
                {isOpen && ai && <ModuleDetailInner summary={ai.summary} rhythm={ai.rhythm} />}
              </div>
              {showPaywall && (
                <div className="module-paywall-divider">
                  <span className="module-paywall-icon">💰</span>
                  <span className="module-paywall-label">付费卡点</span>
                  {paywall.hook && <span className="module-paywall-hook">{paywall.hook}</span>}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
}

/* ── Module list for saved/viewed articles ── */
function ModuleListSaved({ modules, expanded, setExpanded }) {
  const isSpecial = (id) => id === '导语' || id === '文档信息' || id === '全文';
  return (
    <section className="modules-section" style={{marginTop: 16}}>
      <h2>📑 章节总览</h2>
      <div className="module-list">
        {modules?.map((mod, i) => {
          const isOpen = expanded === mod.module_id;
          const events = getEvents(mod.rhythm);
          const sC = events.filter(e => e.type === '打压').length;
          const iC = events.filter(e => e.type === '好转').length;
          return (
            <div key={mod.module_id} className={`module-row ${isOpen ? 'open' : ''}`}>
              <div className="module-bar" onClick={() => setExpanded(isOpen ? null : mod.module_id)}>
                <div className="module-name">
                  <span className="module-idx">{isSpecial(mod.module_id) ? '◇' : mod.module_id}</span>
                  {mod.title}
                </div>
                <div className="module-meta">
                  <span className="badge word-count">{mod.chinese_chars?.toLocaleString()} 字</span>
                  <span className="badge suppress">⬇ {sC}</span>
                  <span className="badge improve">⬆ {iC}</span>
                  <span className="expand-arrow">{isOpen ? '▼' : '▶'}</span>
                </div>
              </div>
              {events.length > 0 && (
                <div className="module-events-bar">
                  {events.map((ev, ei) => <EventTag key={ei} ev={ev} />)}
                </div>
              )}
              {isOpen && <ModuleDetailInner summary={mod.summary} rhythm={mod.rhythm} />}
            </div>
          );
        })}
      </div>
    </section>
  );
}

/* ── Module detail (shared by all views) ── */
function ModuleDetailInner({ summary, rhythm }) {
  const events = getEvents(rhythm);
  return (
    <div className="module-detail">
      <div className="detail-section"><h4>📝 梗概</h4><p>{summary}</p></div>
      <div className="detail-section">
        <h4>🎯 整体走向</h4>
        <p className="trend-tag">{rhythm?.overall_trend} — {rhythm?.overall_summary}</p>
      </div>
      {events.length > 0 && (
        <div className="detail-section">
          <h4>📋 事件序列（{events.length} 个）</h4>
          <div className="event-list">
            {events.map((ev, j) => (
              <div key={j} className={`event-card ${ev.type === '打压' ? 'suppress-card' : ev.type === '转折' ? 'turning-card' : 'improve-card'}`}>
                <div className="event-header">
                  <span className={`event-type-badge ${ev.type === '打压' ? 'etb-suppress' : ev.type === '转折' ? 'etb-turning' : 'etb-improve'}`}>
                    {ev.type === '打压' ? '⬇ 打压' : ev.type === '转折' ? '⚡ 转折' : '⬆ 好转'}
                  </span>
                  {ev.type === '打压' && ev.level && (
                    <span className={`event-level-badge elb-${ev.level}`}>{ev.level}冲突</span>
                  )}
                  <span className="event-source">{ev.source}</span>
                </div>
                <div className="event-content">{ev.event}</div>
                <div className="event-impact">{ev.type === '打压' ? '💥' : ev.type === '转折' ? '⚡' : '✨'} {ev.impact}</div>
                {ev.tropes_used?.length > 0 && (
                  <div className="event-tropes-row">
                    {ev.tropes_used.map((tr, k) => <span key={k} className="ev-trope-tag">{tr}</span>)}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
      {events.length === 0 && <p className="muted">本章未检测到明显的打压/好转事件</p>}
    </div>
  );
}

/* ── Original analysis overview (collapsible, shown on rewrite page) ── */
function OriginalOverview({ fileData, aiResult, totalSup, totalImp }) {
  const [open, setOpen] = useState(true);
  const [modOpen, setModOpen] = useState(null);
  return (
    <div className="orig-overview">
      <div className="orig-overview-bar" onClick={() => setOpen(!open)}>
        <h3>📄 原文分析概览</h3>
        <div className="orig-overview-meta">
          <span className="badge word-count">{fileData.total_word_count.chinese_chars.toLocaleString()} 字</span>
          <span className="badge">{fileData.modules.length} 模块</span>
          <span className="badge suppress">⬇ {totalSup}</span>
          <span className="badge improve">⬆ {totalImp}</span>
          <span className="badge emotion">⚡ {emotionRatio(totalSup, totalImp)}</span>
          <span className="expand-arrow">{open ? '▼' : '▶'}</span>
        </div>
      </div>
      {open && (
        <div className="orig-overview-body">
          {aiResult.quick_summary && <QuickSummaryCard qs={aiResult.quick_summary} />}
          <div className="orig-modules-compact">
            {fileData.modules.map((mod, i) => {
              const ai = aiResult.module_summaries?.find(m => m.module_id === mod.module_id);
              const evts = getEvents(ai?.rhythm);
              const sC = evts.filter(e => e.type === '打压').length;
              const iC = evts.filter(e => e.type === '好转').length;
              const isOpen = modOpen === mod.module_id;
              return (
                <div key={mod.module_id} className={`module-row compact ${isOpen ? 'open' : ''}`}>
                  <div className="module-bar" onClick={() => setModOpen(isOpen ? null : mod.module_id)}>
                    <div className="module-name">
                      <span className="module-idx">{mod.module_id === '导语' ? '◇' : mod.module_id}</span>
                      {mod.title}
                    </div>
                    <div className="module-meta">
                      <span className="badge word-count">{mod.word_count.chinese_chars.toLocaleString()} 字</span>
                      <span className="badge suppress">⬇ {sC}</span>
                      <span className="badge improve">⬆ {iC}</span>
                      <span className="expand-arrow">{isOpen ? '▼' : '▶'}</span>
                    </div>
                  </div>
                  {evts.length > 0 && (
                    <div className="module-events-bar">
                      {evts.map((ev, ei) => <EventTag key={ei} ev={ev} />)}
                    </div>
                  )}
                  {isOpen && ai && <ModuleDetailInner summary={ai.summary} rhythm={ai.rhythm} />}
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}

/* ── Event Library Bar ── */
function EventLibraryBar({ eventSourceMode, setEventSourceMode, eventStats, setEventStats }) {
  const [showList, setShowList] = useState(false);
  const [events, setEvents] = useState([]);
  const [uploading, setUploading] = useState(false);
  const uploadRef = useRef();

  const loadEvents = async () => {
    const res = await fetch('/api/events');
    setEvents(await res.json());
    setShowList(true);
  };

  const refreshStats = async () => {
    const res = await fetch('/api/events/stats');
    setEventStats(await res.json());
  };

  const handleUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    const form = new FormData();
    form.append('file', file);
    try {
      const res = await fetch('/api/events/upload', { method: 'POST', body: form });
      if (!res.ok) throw new Error((await res.json()).detail || '上传失败');
      const data = await res.json();
      alert(`成功导入 ${data.imported} 条事件，素材库共 ${data.total} 条`);
      refreshStats();
      if (showList) loadEvents();
    } catch (err) { alert(err.message); }
    setUploading(false);
    e.target.value = '';
  };

  const handleDelete = async (id) => {
    await fetch(`/api/events/${id}`, { method: 'DELETE' });
    setEvents(p => p.filter(e => e.id !== id));
    refreshStats();
  };

  const handleClearAll = async () => {
    if (!confirm('确认清空所有事件素材？此操作不可恢复。')) return;
    await fetch('/api/events', { method: 'DELETE' });
    setEvents([]);
    refreshStats();
  };

  const total = eventStats?.total || 0;
  const supCount = eventStats?.by_type?.['打压'] || 0;
  const impCount = eventStats?.by_type?.['好转'] || 0;

  return (
    <div className="event-lib-bar">
      <div className="event-lib-row">
        <div className="event-lib-left">
          <span className="event-lib-title">📚 事件素材库</span>
          <span className="event-lib-stat">{total} 条素材（打压 {supCount} / 好转 {impCount}）</span>
        </div>
        <div className="event-lib-actions">
          <a href="/api/events/template" className="btn-sm" download>📥 下载模板</a>
          <button className="btn-sm" onClick={() => uploadRef.current?.click()} disabled={uploading}>
            {uploading ? '导入中...' : '📤 导入素材'}
          </button>
          <input ref={uploadRef} type="file" accept=".xlsx,.xls" style={{display:'none'}} onChange={handleUpload} />
          {total > 0 && <button className="btn-sm" onClick={showList ? () => setShowList(false) : loadEvents}>
            {showList ? '收起列表' : '查看素材'}
          </button>}
          {total > 0 && <button className="btn-sm danger" onClick={handleClearAll}>清空</button>}
        </div>
      </div>
      <div className="event-source-row">
        <span className="event-source-label">改写素材来源：</span>
        <div className="event-source-tabs">
          {[['ai', '🤖 AI 自由发挥'], ['library', '📚 仅用素材库'], ['mixed', '🔀 混合（推荐）']].map(([val, label]) => (
            <button key={val}
              className={`tab ${eventSourceMode === val ? 'active' : ''} ${val === 'library' && total === 0 ? 'disabled' : ''}`}
              onClick={() => { if (val !== 'library' || total > 0) setEventSourceMode(val); }}
              disabled={val === 'library' && total === 0}>
              {label}
            </button>
          ))}
        </div>
        {eventSourceMode !== 'ai' && total === 0 && (
          <span className="event-source-warn">请先导入素材</span>
        )}
      </div>
      {showList && events.length > 0 && (
        <div className="event-lib-list">
          {events.map(ev => (
            <div key={ev.id} className={`event-lib-item ${ev.event_type === '打压' ? 'sup' : 'imp'}`}>
              <div className="event-lib-item-head">
                <span className={`badge ${ev.event_type === '打压' ? 'suppress' : 'improve'}`}>
                  {ev.event_type === '打压' ? '⬇' : '⬆'} {ev.event_type}
                </span>
                <span className="event-lib-rel">{ev.relationship}</span>
                <span className="event-lib-roles">{ev.role_a} → {ev.role_b}</span>
                {ev.scene && <span className="event-lib-scene">{ev.scene}</span>}
                <button className="btn-icon danger" onClick={() => handleDelete(ev.id)}>✕</button>
              </div>
              <div className="event-lib-desc">{ev.description}</div>
              {ev.emotional_trigger && <div className="event-lib-trigger">💡 {ev.emotional_trigger}</div>}
              {ev.tags && <div className="event-lib-tags">{ev.tags.split(',').map((t,i) => <span key={i} className="event-tag">{t.trim()}</span>)}</div>}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/* ── Rewrite panel (4-step wizard) ── */
const RW_LS_KEY = 'story-analyzer-rewrite';
function loadRW(key, fallback) {
  try { const r = JSON.parse(localStorage.getItem(RW_LS_KEY) || '{}'); return r[key] !== undefined ? r[key] : fallback; } catch { return fallback; }
}
function saveRW(patch) {
  try { const r = JSON.parse(localStorage.getItem(RW_LS_KEY) || '{}'); Object.assign(r, patch); localStorage.setItem(RW_LS_KEY, JSON.stringify(r)); } catch {}
}
function clearRW() { try { localStorage.removeItem(RW_LS_KEY); } catch {} }

function RewritePanel({ aiResult, fileData, provider, apiKey, model, onBack }) {
  const STEPS = ['人物映射', '大纲', '章纲', '正文'];
  const [step, setStep] = useState(() => loadRW('step', 0));

  // Step 0: Character mapping
  const qs = aiResult?.quick_summary;
  const defaultMapping = {
    protagonist: { original_name: qs?.protagonist?.name || '主角', new_name: '', new_identity: '' },
    mapping: (qs?.characters || []).map(c => ({
      original_name: c.name, new_name: '', new_relation: '', role: c.role, new_behavior: '',
    })),
    scenario: '',
  };
  const [suggestions, setSuggestions] = useState(() => loadRW('suggestions', []));
  const [selectedSuggestion, setSelectedSuggestion] = useState(() => loadRW('selectedSuggestion', null));
  const [charMapping, setCharMapping] = useState(() => loadRW('charMapping', defaultMapping));

  // Step 1: Outline
  const [outline, setOutline] = useState(() => loadRW('outline', null));

  // Step 2: Chapter outlines
  const [chapters, setChapters] = useState(() => loadRW('chapters', []));

  // Step 3: Full text
  const [texts, setTexts] = useState(() => loadRW('texts', {}));
  const [origTexts, setOrigTexts] = useState(() => loadRW('origTexts', {}));
  const [styleNotes, setStyleNotes] = useState(() => loadRW('styleNotes', ''));

  // Event library source mode
  const [eventSourceMode, setEventSourceMode] = useState(() => loadRW('eventSourceMode', 'ai'));
  const [eventStats, setEventStats] = useState(null);

  // Loading & UI
  const [loading, setLoading] = useState({});
  const [expandedCh, setExpandedCh] = useState(null);

  // Load event stats on mount
  useEffect(() => {
    fetch('/api/events/stats').then(r => r.json()).then(setEventStats).catch(() => {});
  }, []);

  // Persist rewrite state
  useEffect(() => { saveRW({ step }); }, [step]);
  useEffect(() => { saveRW({ eventSourceMode }); }, [eventSourceMode]);
  useEffect(() => { saveRW({ charMapping, selectedSuggestion, suggestions }); }, [charMapping, selectedSuggestion, suggestions]);
  useEffect(() => { saveRW({ outline }); }, [outline]);
  useEffect(() => { saveRW({ chapters }); }, [chapters]);
  useEffect(() => { saveRW({ texts, origTexts, styleNotes }); }, [texts, origTexts, styleNotes]);

  const aiCfg = { provider, api_key: apiKey, model, event_source_mode: eventSourceMode };

  // ── Step 0 helpers ──
  const updateProto = (f, v) => setCharMapping(p => ({ ...p, protagonist: { ...p.protagonist, [f]: v } }));
  const updateMap = (i, f, v) => setCharMapping(p => ({
    ...p, mapping: p.mapping.map((m, j) => j === i ? { ...m, [f]: v } : m),
  }));
  const addChar = () => setCharMapping(p => ({
    ...p, mapping: [...p.mapping, { original_name: '', new_name: '', new_relation: '', role: '打压', new_behavior: '' }],
  }));
  const removeChar = (i) => setCharMapping(p => ({
    ...p, mapping: p.mapping.filter((_, j) => j !== i),
  }));
  const hasEmpty = !charMapping.protagonist.new_name || charMapping.mapping.some(m => !m.new_name);

  const exportCharMapping = () => {
    const blob = new Blob([JSON.stringify(charMapping, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a'); a.href = url; a.download = '人设映射.json'; a.click();
    URL.revokeObjectURL(url);
  };
  const importCharMapping = (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (ev) => {
      try {
        const data = JSON.parse(ev.target.result);
        if (data.protagonist && Array.isArray(data.mapping)) {
          setCharMapping(data);
        } else { alert('文件格式不正确'); }
      } catch { alert('文件解析失败'); }
    };
    reader.readAsText(file);
    e.target.value = '';
  };
  const importRef = useRef();

  const handleSuggest = async () => {
    setLoading(s => ({ ...s, suggest: true }));
    setSuggestions([]);
    setSelectedSuggestion(null);
    try {
      const res = await fetch('/api/suggest-characters', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ quick_summary: qs, ...aiCfg }),
      });
      if (!res.ok) throw new Error((await res.json()).detail || '失败');
      const data = await res.json();
      const list = Array.isArray(data) ? data : [data];
      setSuggestions(list);
    } catch (e) { alert(e.message); }
    setLoading(s => ({ ...s, suggest: false }));
  };

  const applySuggestion = (idx) => {
    const d = suggestions[idx];
    if (!d) return;
    setSelectedSuggestion(idx);
    setCharMapping({
      protagonist: d.protagonist || charMapping.protagonist,
      mapping: (d.mapping || []).map(m => ({
        original_name: m.original_name, new_name: m.new_name || '',
        new_relation: m.new_relation || '', role: m.role || '中立', new_behavior: m.new_behavior || '',
      })),
      scenario: d.scenario || '',
    });
  };

  // ── Step 1 helpers ──
  const handleGenOutline = async () => {
    setLoading(s => ({ ...s, outline: true }));
    try {
      const res = await fetch('/api/rewrite/outline', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ quick_summary: qs, char_mapping: charMapping, ...aiCfg }),
      });
      if (!res.ok) throw new Error((await res.json()).detail || '失败');
      setOutline(await res.json());
      setStep(1);
    } catch (e) { alert(e.message); }
    setLoading(s => ({ ...s, outline: false }));
  };

  const updateOutline = (field, value) => setOutline(p => ({ ...p, [field]: value }));
  const updateOutlineChar = (i, f, v) => setOutline(p => ({
    ...p, characters: p.characters.map((c, j) => j === i ? { ...c, [f]: v } : c),
  }));
  const addOutlineChar = () => setOutline(p => ({
    ...p, characters: [...(p.characters || []), { name: '', relation: '', role: '打压', description: '' }],
  }));
  const removeOutlineChar = (i) => setOutline(p => ({
    ...p, characters: (p.characters || []).filter((_, j) => j !== i),
  }));

  // ── Step 2 helpers ──
  const handleGenChapters = async () => {
    setLoading(s => ({ ...s, chapters: true }));
    try {
      const res = await fetch('/api/rewrite/chapter-outlines', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          outline,
          original_modules: fileData.modules,
          original_summaries: aiResult.module_summaries,
          ...aiCfg,
        }),
      });
      if (!res.ok) throw new Error((await res.json()).detail || '失败');
      let data = await res.json();
      if (!Array.isArray(data)) {
        data = data.chapters || data.modules || data.chapter_outlines || [];
      }
      if (!Array.isArray(data) || data.length === 0) {
        alert('章纲生成结果为空，请重试');
        setLoading(s => ({ ...s, chapters: false }));
        return;
      }
      setChapters(data);
      setStep(2);
    } catch (e) { alert(e.message); }
    setLoading(s => ({ ...s, chapters: false }));
  };

  const updateCh = (i, f, v) => setChapters(p => p.map((c, j) => j === i ? { ...c, [f]: v } : c));
  const updateChEvent = (ci, type, ei, f, v) => setChapters(p => p.map((c, j) => {
    if (j !== ci) return c;
    const evts = [...(c[type] || [])];
    evts[ei] = { ...evts[ei], [f]: v };
    return { ...c, [type]: evts };
  }));
  const addChEvent = (ci, type) => setChapters(p => p.map((c, j) => {
    if (j !== ci) return c;
    return { ...c, [type]: [...(c[type] || []), { source: '', method: '', impact: '' }] };
  }));
  const removeChEvent = (ci, type, ei) => setChapters(p => p.map((c, j) => {
    if (j !== ci) return c;
    return { ...c, [type]: (c[type] || []).filter((_, k) => k !== ei) };
  }));

  // ── Step 3 helpers ──
  const handleGenText = async (chIdx) => {
    const ch = chapters[chIdx];
    setLoading(s => ({ ...s, [`text_${chIdx}`]: true }));
    try {
      const res = await fetch('/api/rewrite/chapter-text', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ outline, chapter_outline: ch, style_notes: styleNotes, ...aiCfg }),
      });
      if (!res.ok) throw new Error((await res.json()).detail || '失败');
      const d = await res.json();
      setTexts(p => ({ ...p, [chIdx]: d.text }));
      setOrigTexts(p => ({ ...p, [chIdx]: d.text }));
    } catch (e) { alert(e.message); }
    setLoading(s => ({ ...s, [`text_${chIdx}`]: false }));
  };

  const handleGenAll = async () => {
    for (let i = 0; i < chapters.length; i++) {
      await handleGenText(i);
    }
  };

  const handleExtractStyle = async (chIdx) => {
    const orig = origTexts[chIdx];
    const revised = texts[chIdx];
    if (!orig || !revised || orig === revised) { alert('请先修改正文再提取偏好'); return; }
    setLoading(s => ({ ...s, extractStyle: true }));
    try {
      const res = await fetch('/api/rewrite/extract-style', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ original_text: orig, revised_text: revised, ...aiCfg }),
      });
      if (!res.ok) throw new Error('提取失败');
      const d = await res.json();
      setStyleNotes(p => p ? p + '\n' + d.notes : d.notes);
    } catch (e) { alert(e.message); }
    setLoading(s => ({ ...s, extractStyle: false }));
  };

  const handleCopyAll = () => {
    const parts = chapters.map((ch, i) =>
      `【${ch.title || ch.module_id}】\n\n${texts[i] || '（未生成）'}`
    );
    navigator.clipboard.writeText(parts.join('\n\n---\n\n')).then(() => alert('已复制到剪贴板'));
  };

  const handleExportSkill = () => {
    let md = '# 小说改写 Skill\n\n';
    md += '## 一、分析阶段\n';
    md += '1. 上传原文（.txt / .docx）\n';
    md += '2. AI 分析：核心冲突、人物关系、各模块打压/好转节奏\n';
    md += '3. 确认分析结果后进入改写流程\n\n';
    md += '## 二、大纲阶段\n';
    if (outline) {
      md += `- **核心冲突**：${outline.core_conflict}\n`;
      md += `- **主题**：${outline.theme}\n`;
      md += `- **主角**：${outline.protagonist?.name}（${outline.protagonist?.identity}）\n`;
      md += `- **冲突弧线**：${outline.conflict_arc}\n`;
      md += '- **人物关系**：\n';
      (outline.characters || []).forEach(c => {
        md += `  - ${c.name}（${c.relation}）[${c.role}]：${c.description}\n`;
      });
    }
    md += '\n## 三、章纲阶段\n';
    chapters.forEach((ch, i) => {
      md += `\n### ${ch.title || ch.module_id}\n`;
      md += `- 目标字数：${ch.target_words}\n`;
      md += `- 概要：${ch.summary}\n`;
      md += `- 出场人物：${(ch.characters_present || []).join('、')}\n`;
      if (ch.suppressions?.length) {
        md += `- 打压事件（${ch.suppressions.length}次）：\n`;
        ch.suppressions.forEach((s, j) => { md += `  ${j+1}. [${s.source}] ${s.method} → ${s.impact}\n`; });
      }
      if (ch.improvements?.length) {
        md += `- 好转事件（${ch.improvements.length}次）：\n`;
        ch.improvements.forEach((s, j) => { md += `  ${j+1}. [${s.source}] ${s.method} → ${s.impact}\n`; });
      }
      md += `- 情感节奏：${ch.emotional_beat}\n`;
    });
    md += '\n## 四、正文撰写\n\n### 写作风格指南\n';
    md += styleNotes || '（暂无自定义风格偏好）';
    md += '\n\n### 通用注意事项\n';
    md += '- 语言简洁有力，避免过度使用形容词和副词\n';
    md += '- 以对话和行动推进情节，控制环境描写\n';
    md += '- 情感通过行为和对话传递\n';
    md += '- 保持网文节奏，段落短小紧凑\n';
    md += '- 严格按章纲中的打压/好转事件推进\n';

    const blob = new Blob([md], { type: 'text/markdown' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = '小说改写Skill.md'; a.click();
    URL.revokeObjectURL(url);
  };

  const getModuleAi = (moduleId) => aiResult?.module_summaries?.find(m => m.module_id === moduleId);
  const totalSup = aiResult.module_summaries.reduce((n, m) => n + getEvents(m.rhythm).filter(e => e.type === '打压').length, 0);
  const totalImp = aiResult.module_summaries.reduce((n, m) => n + getEvents(m.rhythm).filter(e => e.type === '好转').length, 0);

  return (
    <div className="rewrite-page">
      <div className="rewrite-header">
        <h2>✍️ 小说改写工作台 — {fileData.filename || '未命名'}</h2>
        <button className="btn-ghost" onClick={onBack}>← 返回分析</button>
      </div>

      {/* Original analysis overview (collapsible) */}
      <OriginalOverview fileData={fileData} aiResult={aiResult} totalSup={totalSup} totalImp={totalImp} />

      {/* Event library & source mode */}
      <EventLibraryBar
        eventSourceMode={eventSourceMode}
        setEventSourceMode={setEventSourceMode}
        eventStats={eventStats}
        setEventStats={setEventStats}
      />

      {/* Step indicator */}
      <div className="rw-steps">
        {STEPS.map((label, i) => (
          <div key={i} className={`rw-step ${step === i ? 'active' : ''} ${step > i ? 'done' : ''}`}
            onClick={() => { if (i < step) setStep(i); }}>
            <span className="rw-step-num">{step > i ? '✓' : i + 1}</span>
            <span className="rw-step-label">{label}</span>
          </div>
        ))}
      </div>

      {/* ═══ Step 0: Character Mapping ═══ */}
      {step === 0 && (
        <div className="rw-body">
          <p className="rewrite-desc">设定新的人物关系。可以手动填写，也可以点击「AI 建议」生成 10 个方案供你选择。</p>

          <div className="suggest-section">
            <button className="btn-suggest" onClick={handleSuggest} disabled={loading.suggest}>
              {loading.suggest ? '🤖 AI 正在生成 10 个方案...' : '🤖 AI 建议新人设（10 个方案）'}
            </button>
          </div>

          {suggestions.length > 0 && (
            <div className="suggest-grid">
              {suggestions.map((s, i) => (
                <div key={i}
                  className={`suggest-card ${selectedSuggestion === i ? 'selected' : ''} ${s.source === '参考' ? 'ref' : 'original'}`}
                  onClick={() => applySuggestion(i)}>
                  <div className="suggest-card-head">
                    <span className={`suggest-tag ${s.source === '参考' ? 'tag-ref' : 'tag-orig'}`}>
                      {s.source === '参考' ? '📚 参考作品' : '💡 原创'}
                    </span>
                    {selectedSuggestion === i && <span className="suggest-check">✓ 已选</span>}
                  </div>
                  <p className="suggest-scenario">{s.scenario}</p>
                  {s.source_detail && <p className="suggest-source">{s.source_detail}</p>}
                  <div className="suggest-chars">
                    {s.protagonist && <span className="suggest-char proto">{s.protagonist.new_name}（{s.protagonist.new_identity}）</span>}
                    {(s.mapping || []).slice(0, 4).map((m, j) => (
                      <span key={j} className={`suggest-char ${m.role === '打压' ? 'sc-sup' : m.role === '好转' ? 'sc-imp' : ''}`}>
                        {m.new_name}
                      </span>
                    ))}
                    {(s.mapping || []).length > 4 && <span className="suggest-char sc-more">+{s.mapping.length - 4}</span>}
                  </div>
                </div>
              ))}
            </div>
          )}

          {charMapping.scenario && (
            <div className="rewrite-scenario">💡 <strong>当前方案：</strong>{charMapping.scenario}</div>
          )}

          <div className="mapping-toolbar">
            <button className="btn-sm" onClick={exportCharMapping}>💾 保存人设</button>
            <button className="btn-sm" onClick={() => importRef.current?.click()}>📂 导入人设</button>
            <input ref={importRef} type="file" accept=".json" style={{display:'none'}} onChange={importCharMapping} />
          </div>

          <div className="mapping-table">
            <div className="mapping-row mapping-head">
              <span className="map-col-role">角色</span>
              <span className="map-col-orig">原人物</span>
              <span className="map-col-arrow">→</span>
              <span className="map-col-new">新人物</span>
              <span className="map-col-rel">新关系</span>
              <span className="map-col-desc">新行为</span>
              <span className="map-col-act"></span>
            </div>
            <div className="mapping-row protagonist-row">
              <span className="map-col-role"><span className="role-badge role-star">★ 主角</span></span>
              <span className="map-col-orig"><input value={charMapping.protagonist.original_name} placeholder="原主角名" onChange={e => updateProto('original_name', e.target.value)} /></span>
              <span className="map-col-arrow">→</span>
              <span className="map-col-new"><input value={charMapping.protagonist.new_name} placeholder="新主角名" onChange={e => updateProto('new_name', e.target.value)} /></span>
              <span className="map-col-rel"><input value={charMapping.protagonist.new_identity} placeholder="新身份" onChange={e => updateProto('new_identity', e.target.value)} /></span>
              <span className="map-col-desc"></span>
              <span className="map-col-act"></span>
            </div>
            {charMapping.mapping.map((m, i) => (
              <div key={i} className="mapping-row">
                <span className="map-col-role">
                  <select value={m.role} onChange={e => updateMap(i, 'role', e.target.value)} className="role-select">
                    <option value="打压">⬇ 打压</option>
                    <option value="好转">⬆ 好转</option>
                    <option value="中立">● 中立</option>
                  </select>
                </span>
                <span className="map-col-orig"><input value={m.original_name} placeholder="原人物名" onChange={e => updateMap(i, 'original_name', e.target.value)} /></span>
                <span className="map-col-arrow">→</span>
                <span className="map-col-new"><input value={m.new_name} placeholder="新人物名" onChange={e => updateMap(i, 'new_name', e.target.value)} /></span>
                <span className="map-col-rel"><input value={m.new_relation} placeholder="与主角关系" onChange={e => updateMap(i, 'new_relation', e.target.value)} /></span>
                <span className="map-col-desc"><input value={m.new_behavior} placeholder="行为简述" onChange={e => updateMap(i, 'new_behavior', e.target.value)} /></span>
                <span className="map-col-act"><button className="btn-icon danger" title="删除此人物" onClick={() => removeChar(i)}>✕</button></span>
              </div>
            ))}
            <div className="mapping-row mapping-add-row">
              <button className="btn-add-event" onClick={addChar}>+ 添加人物</button>
            </div>
          </div>
          <div className="rewrite-actions">
            <button className="btn-do-rewrite" onClick={handleGenOutline} disabled={hasEmpty || loading.outline}>
              {loading.outline ? <><div className="spinner white" /> 生成大纲中...</> : '确认人设，生成大纲 →'}
            </button>
          </div>
        </div>
      )}

      {/* ═══ Step 1: Outline ═══ */}
      {step === 1 && outline && (
        <div className="rw-body">
          <p className="rewrite-desc">以下是 AI 生成的改写大纲，你可以直接修改任何字段，确认后进入章纲阶段。</p>
          <div className="outline-editor">
            <div className="oe-field">
              <label>核心冲突</label>
              <textarea value={outline.core_conflict || ''} onChange={e => updateOutline('core_conflict', e.target.value)} rows={2} />
            </div>
            <div className="oe-field">
              <label>主题</label>
              <input value={outline.theme || ''} onChange={e => updateOutline('theme', e.target.value)} />
            </div>
            <div className="oe-row">
              <div className="oe-field">
                <label>主角名</label>
                <input value={outline.protagonist?.name || ''} onChange={e => updateOutline('protagonist', { ...outline.protagonist, name: e.target.value })} />
              </div>
              <div className="oe-field">
                <label>主角身份</label>
                <input value={outline.protagonist?.identity || ''} onChange={e => updateOutline('protagonist', { ...outline.protagonist, identity: e.target.value })} />
              </div>
            </div>
            <div className="oe-field">
              <label>冲突弧线</label>
              <textarea value={outline.conflict_arc || ''} onChange={e => updateOutline('conflict_arc', e.target.value)} rows={2} />
            </div>
            <div className="oe-field">
              <label>人物关系</label>
              <div className="oe-chars">
                {(outline.characters || []).map((c, i) => (
                  <div key={i} className="oe-char-row">
                    <select value={c.role || '中立'} onChange={e => updateOutlineChar(i, 'role', e.target.value)} className="role-select">
                      <option value="打压">⬇ 打压</option>
                      <option value="好转">⬆ 好转</option>
                      <option value="中立">● 中立</option>
                    </select>
                    <input value={c.name} placeholder="人物名" onChange={e => updateOutlineChar(i, 'name', e.target.value)} />
                    <input value={c.relation} placeholder="关系" onChange={e => updateOutlineChar(i, 'relation', e.target.value)} />
                    <input value={c.description} placeholder="作用描述" className="oe-desc-input" onChange={e => updateOutlineChar(i, 'description', e.target.value)} />
                    <button className="btn-icon danger" onClick={() => removeOutlineChar(i)}>✕</button>
                  </div>
                ))}
                <button className="btn-add-event" onClick={addOutlineChar}>+ 添加人物</button>
              </div>
            </div>
          </div>
          <div className="rewrite-actions">
            <button className="btn-ghost" onClick={() => setStep(0)}>← 返回修改人设</button>
            <button className="btn-do-rewrite" onClick={handleGenChapters} disabled={loading.chapters}>
              {loading.chapters ? <><div className="spinner white" /> 生成章纲中...</> : '确认大纲，生成章纲 →'}
            </button>
          </div>
        </div>
      )}

      {/* ═══ Step 2: Chapter Outlines (Side-by-side) ═══ */}
      {step === 2 && (
        <div className="rw-body">
          <p className="rewrite-desc">左侧为原文模块分析，右侧为改写章纲。你可以修改打压/好转事件、调整字数和概要，确认后即可生成正文。</p>
          <div className="dual-column-list">
            {chapters.map((ch, ci) => {
              const isOpen = expandedCh === ci;
              const origMod = fileData.modules[ci];
              const origAi = origMod ? getModuleAi(origMod.module_id) : null;
              const origSups = origAi?.rhythm?.suppressions || [];
              const origImps = origAi?.rhythm?.improvements || [];
              return (
                <div key={ci} className={`dual-card ${isOpen ? 'open' : ''}`}>
                  <div className="dual-card-bar" onClick={() => setExpandedCh(isOpen ? null : ci)}>
                    <span className="dual-card-num">第 {ci + 1} 章</span>
                    <span className="dual-card-titles">
                      <span className="dual-orig-title">{origMod?.title || origMod?.module_id || ''}</span>
                      <span className="dual-arrow">→</span>
                      <span className="dual-new-title">{ch.title || ch.module_id}</span>
                    </span>
                    <span className="ch-card-meta">
                      <span className="badge word-count">{ch.target_words}字</span>
                      <span className="badge suppress">⬇{(ch.suppressions || []).length}</span>
                      <span className="badge improve">⬆{(ch.improvements || []).length}</span>
                      <span className="expand-arrow">{isOpen ? '▼' : '▶'}</span>
                    </span>
                  </div>
                  {isOpen && (
                    <div className="dual-card-body">
                      <div className="dual-col dual-col-orig">
                        <h4 className="dual-col-label">📄 原文</h4>
                        <div className="dual-summary"><strong>概要：</strong>{origAi?.summary || '—'}</div>
                        <div className="dual-meta">
                          <span className="badge word-count">{origMod?.word_count?.chinese_chars?.toLocaleString() || '?'} 字</span>
                          <span className="badge suppress">⬇ {origSups.length}</span>
                          <span className="badge improve">⬆ {origImps.length}</span>
                        </div>
                        {origSups.length > 0 && (
                          <div className="dual-events">
                            <h5 className="h-red">打压事件</h5>
                            {origSups.map((s, j) => (
                              <div key={j} className="event-card suppress-card compact">
                                <span className="event-source">{s.source}</span>
                                <span className="event-content">{s.content}</span>
                              </div>
                            ))}
                          </div>
                        )}
                        {origImps.length > 0 && (
                          <div className="dual-events">
                            <h5 className="h-green">好转事件</h5>
                            {origImps.map((s, j) => (
                              <div key={j} className="event-card improve-card compact">
                                <span className="event-source">{s.source}</span>
                                <span className="event-content">{s.content}</span>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                      <div className="dual-col dual-col-new">
                        <h4 className="dual-col-label">✍️ 改写章纲</h4>
                        <div className="oe-row">
                          <div className="oe-field"><label>标题</label><input value={ch.title || ''} onChange={e => updateCh(ci, 'title', e.target.value)} /></div>
                          <div className="oe-field" style={{maxWidth: 120}}><label>目标字数</label><input type="number" value={ch.target_words || 0} onChange={e => updateCh(ci, 'target_words', +e.target.value)} /></div>
                        </div>
                        <div className="oe-field"><label>概要</label><textarea value={ch.summary || ''} onChange={e => updateCh(ci, 'summary', e.target.value)} rows={2} /></div>
                        <div className="oe-field"><label>出场人物</label><input value={(ch.characters_present || []).join('、')} onChange={e => updateCh(ci, 'characters_present', e.target.value.split('、').map(s => s.trim()).filter(Boolean))} /></div>
                        <div className="oe-field"><label>情感节奏</label><input value={ch.emotional_beat || ''} onChange={e => updateCh(ci, 'emotional_beat', e.target.value)} /></div>
                        <div className="event-edit-section">
                          <h4 className="h-red">⬇ 打压事件（{(ch.suppressions || []).length} 次）</h4>
                          {(ch.suppressions || []).map((s, ei) => (
                            <div key={ei} className="event-edit-row">
                              <input value={s.source} placeholder="施压者" onChange={e => updateChEvent(ci, 'suppressions', ei, 'source', e.target.value)} />
                              <input value={s.method} placeholder="打压方式" className="event-edit-wide" onChange={e => updateChEvent(ci, 'suppressions', ei, 'method', e.target.value)} />
                              <input value={s.impact} placeholder="影响" onChange={e => updateChEvent(ci, 'suppressions', ei, 'impact', e.target.value)} />
                              <button className="btn-icon danger" onClick={() => removeChEvent(ci, 'suppressions', ei)}>✕</button>
                            </div>
                          ))}
                          <button className="btn-add-event sup" onClick={() => addChEvent(ci, 'suppressions')}>+ 添加打压</button>
                        </div>
                        <div className="event-edit-section">
                          <h4 className="h-green">⬆ 好转事件（{(ch.improvements || []).length} 次）</h4>
                          {(ch.improvements || []).map((s, ei) => (
                            <div key={ei} className="event-edit-row">
                              <input value={s.source} placeholder="好转来源" onChange={e => updateChEvent(ci, 'improvements', ei, 'source', e.target.value)} />
                              <input value={s.method} placeholder="好转方式" className="event-edit-wide" onChange={e => updateChEvent(ci, 'improvements', ei, 'method', e.target.value)} />
                              <input value={s.impact} placeholder="影响" onChange={e => updateChEvent(ci, 'improvements', ei, 'impact', e.target.value)} />
                              <button className="btn-icon danger" onClick={() => removeChEvent(ci, 'improvements', ei)}>✕</button>
                            </div>
                          ))}
                          <button className="btn-add-event imp" onClick={() => addChEvent(ci, 'improvements')}>+ 添加好转</button>
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
          <div className="rewrite-actions">
            <button className="btn-ghost" onClick={() => setStep(1)}>← 返回修改大纲</button>
            <button className="btn-do-rewrite" onClick={() => setStep(3)}>确认章纲，进入正文 →</button>
          </div>
        </div>
      )}

      {/* ═══ Step 3: Full Text (Side-by-side) ═══ */}
      {step === 3 && (
        <div className="rw-body">
          <div className="style-panel">
            <h4>✏️ 写作风格备注</h4>
            <p className="style-hint">这些偏好会影响所有章节的正文生成。可以手动添加，也可以修改正文后点「AI 分析修改偏好」自动提取。</p>
            <textarea value={styleNotes} onChange={e => setStyleNotes(e.target.value)}
              placeholder="- 语言简洁，不要过度形容词&#10;- 对话简短有力&#10;- 不需要环境描写" rows={4} />
          </div>

          <div className="text-actions-top">
            <button className="btn-do-rewrite" onClick={handleGenAll} disabled={Object.values(loading).some(v => v === true)}>
              🚀 一键生成全部正文
            </button>
            <button className="btn-sm" onClick={handleCopyAll}>📋 复制全文</button>
            <button className="btn-sm" onClick={handleExportSkill}>📋 导出改写 Skill</button>
          </div>

          <div className="text-chapters">
            {chapters.map((ch, ci) => {
              const origMod = fileData.modules[ci];
              const origContent = origMod?.content || '';
              return (
                <div key={ci} className="text-ch-card">
                  <div className="text-ch-header">
                    <h4>第 {ci + 1} 章：{ch.title || ch.module_id}</h4>
                    <div className="text-ch-actions">
                      <button className="btn-sm" onClick={() => handleGenText(ci)} disabled={loading[`text_${ci}`]}>
                        {loading[`text_${ci}`] ? '生成中...' : texts[ci] ? '🔄 重新生成' : '✨ 生成本章'}
                      </button>
                      {texts[ci] && origTexts[ci] && texts[ci] !== origTexts[ci] && (
                        <button className="btn-sm" onClick={() => handleExtractStyle(ci)} disabled={loading.extractStyle}>
                          {loading.extractStyle ? '分析中...' : '🧠 AI 分析修改偏好'}
                        </button>
                      )}
                    </div>
                  </div>
                  <div className="text-dual-body">
                    <div className="text-dual-col text-dual-orig">
                      <div className="text-dual-label">📄 原文 — {origMod?.title || origMod?.module_id || ''}</div>
                      <div className="text-orig-content">{origContent || '（无原文内容）'}</div>
                      <div className="text-ch-footer">
                        <span className="text-wc">{origContent.replace(/\s/g, '').length} 字</span>
                      </div>
                    </div>
                    <div className="text-dual-col text-dual-new">
                      <div className="text-dual-label">✍️ 改写</div>
                      <textarea className="text-editor"
                        value={texts[ci] || ''} placeholder="点击「生成本章」开始..."
                        onChange={e => setTexts(p => ({ ...p, [ci]: e.target.value }))}
                        rows={Math.max(8, Math.max((texts[ci] || '').split('\n').length, origContent.split('\n').length) + 2)} />
                      <div className="text-ch-footer">
                        <span className="text-wc">{(texts[ci] || '').replace(/\s/g, '').length} 字</span>
                        <span className="text-target">目标 {ch.target_words} 字</span>
                      </div>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>

          <div className="rewrite-actions">
            <button className="btn-ghost" onClick={() => setStep(2)}>← 返回修改章纲</button>
          </div>
        </div>
      )}
    </div>
  );
}

/* ── Quick summary card ── */
function QuickSummaryCard({ qs, onUpdate }) {
  if (!qs) return null;
  const editable = !!onUpdate;
  const update = (field, value) => onUpdate && onUpdate({ ...qs, [field]: value });
  const updateProto = (field, value) => onUpdate && onUpdate({ ...qs, protagonist: { ...qs.protagonist, [field]: value } });
  const updateChar = (idx, field, value) => {
    if (!onUpdate) return;
    const chars = qs.characters.map((c, i) => i === idx ? { ...c, [field]: value } : c);
    onUpdate({ ...qs, characters: chars });
  };
  const roleClass = (r) => r === '打压' ? 'role-suppress' : r === '好转' ? 'role-improve' : 'role-neutral';
  const roleIcon = (r) => r === '打压' ? '⬇' : r === '好转' ? '⬆' : '●';

  return (
    <div className="quick-summary-card">
      <div className="qs-conflict">
        <span className="qs-label">核心冲突</span>
        {editable
          ? <textarea className="qs-edit-text" value={qs.one_line_conflict || ''} onChange={e => update('one_line_conflict', e.target.value)} rows={2} />
          : <span className="qs-text">{qs.one_line_conflict}</span>
        }
      </div>
      {qs.protagonist && (
        <div className="qs-protagonist">
          <span className="qs-label">主角</span>
          {editable
            ? <><input className="qs-edit-input" value={qs.protagonist.name || ''} onChange={e => updateProto('name', e.target.value)} placeholder="主角名" />
                <input className="qs-edit-input qs-edit-wide" value={qs.protagonist.identity || ''} onChange={e => updateProto('identity', e.target.value)} placeholder="身份和处境" /></>
            : <><span className="qs-name">{qs.protagonist.name}</span>{qs.protagonist.identity && <span className="qs-identity">{qs.protagonist.identity}</span>}</>
          }
        </div>
      )}
      {qs.characters?.length > 0 && (() => {
        const oppChars = qs.characters.map((c, i) => ({ ...c, _i: i })).filter(c => c.role !== '好转');
        const helpChars = qs.characters.map((c, i) => ({ ...c, _i: i })).filter(c => c.role === '好转');
        const renderChar = (c) => (
          <div key={c._i} className={`qs-char-tag ${roleClass(c.role)}`}>
            {editable
              ? <><input className="qs-edit-sm" value={c.name} onChange={e => updateChar(c._i, 'name', e.target.value)} placeholder="人物" />
                  <input className="qs-edit-sm" value={c.relation} onChange={e => updateChar(c._i, 'relation', e.target.value)} placeholder="关系" />
                  <input className="qs-edit-sm qs-edit-wide" value={c.description} onChange={e => updateChar(c._i, 'description', e.target.value)} placeholder="作用描述" /></>
              : <><span className="qs-char-name">{c.name}</span><span className="qs-char-relation">{c.relation}</span><span className="qs-char-desc">{c.description}</span></>
            }
          </div>
        );
        return (
          <div className="qs-characters">
            <span className="qs-label">人物关系</span>
            <div className="qs-camps">
              <div className="qs-camp qs-camp-opp">
                <div className="qs-camp-header">
                  <span className="qs-camp-icon">⚔️</span>
                  <span className="qs-camp-title">打压阵营</span>
                  <span className="qs-camp-count">{oppChars.length} 人</span>
                </div>
                <div className="qs-camp-list">{oppChars.map(renderChar)}</div>
              </div>
              <div className="qs-camp qs-camp-help">
                <div className="qs-camp-header">
                  <span className="qs-camp-icon">🛡️</span>
                  <span className="qs-camp-title">帮助阵营</span>
                  <span className="qs-camp-count">{helpChars.length} 人</span>
                </div>
                <div className="qs-camp-list">
                  {helpChars.length > 0 ? helpChars.map(renderChar) : <div className="qs-camp-empty">暂无</div>}
                </div>
              </div>
            </div>
          </div>
        );
      })()}
      {qs.paywall && qs.paywall.after_chapter > 0 && (
        <div className="qs-paywall">
          <span className="qs-label">💰 付费卡点</span>
          <span className="qs-paywall-pos">第{qs.paywall.after_chapter}章末尾</span>
          {qs.paywall.hook && <span className="qs-paywall-hook">{qs.paywall.hook}</span>}
        </div>
      )}
      {editable && <p className="qs-edit-hint">点击上方任意字段可直接修改</p>}
    </div>
  );
}

/* ── Compare table row ── */
function CompareRow({ label, values, className = '' }) {
  return (
    <div className="compare-row">
      <span className="compare-label">{label}</span>
      {values.map((v, i) => <span key={i} className={`compare-col ${className}`}>{v}</span>)}
    </div>
  );
}

/* ── Intro Analysis Panel ── */
const INTRO_LS_KEY = 'sa_intro_state';
function _loadIntroLS() {
  try { return JSON.parse(localStorage.getItem(INTRO_LS_KEY)) || {}; } catch { return {}; }
}

function IntroPanel({ provider, apiKey, model, verified, isActive }) {
  const saved = _loadIntroLS();
  const [inputMode, setInputMode] = useState(saved.inputMode || 'text');
  const [introText, setIntroText] = useState(saved.introText || '');
  const [imageData, setImageData] = useState(null);
  const [imagePreview, setImagePreview] = useState(null);
  const [ocrText, setOcrText] = useState(saved.ocrText || '');
  const [analysis, setAnalysis] = useState(saved.analysis || null);
  const [rewrites, setRewrites] = useState(saved.rewrites || []);
  const [tone, setTone] = useState(saved.tone || 'shuang');
  const [rewriteMode, setRewriteMode] = useState(saved.rewriteMode || 'auto');
  const [customPrompt, setCustomPrompt] = useState(saved.customPrompt || '');
  const [loading, setLoading] = useState({});
  const [selectedRewrite, setSelectedRewrite] = useState(saved.selectedRewrite ?? null);
  const [editedIntro, setEditedIntro] = useState(saved.editedIntro || '');
  const [introConfirmed, setIntroConfirmed] = useState(saved.introConfirmed || false);
  const [storyType, setStoryType] = useState(saved.storyType || '');

  // intro tab: 'write' = write directly, 'rewrite' = AI analyze + rewrite
  const [introTab, setIntroTab] = useState(saved.introTab || 'write');

  // creation workflow states
  const [coreConflict, setCoreConflict] = useState(saved.coreConflict || '');
  const [coreTropes, setCoreTropes] = useState(saved.coreTropes || '');
  // chapter design states
  const [conflictPool, setConflictPool] = useState(saved.conflictPool || []);
  const [postConflictPool, setPostConflictPool] = useState(saved.postConflictPool || []);
  const [postPaywallDirection, setPostPaywallDirection] = useState(saved.postPaywallDirection || '');
  const [chapters, setChapters] = useState(saved.chapters || []);
  const [paywallAfter, setPaywallAfter] = useState(saved.paywallAfter ?? 4);
  const [paywallHook, setPaywallHook] = useState(saved.paywallHook || '');
  const [generatedText, setGeneratedText] = useState(saved.generatedText || '');

  const imgInputRef = useRef();
  const dropRef = useRef();

  useEffect(() => {
    const data = {
      inputMode, introText, ocrText, analysis, rewrites, selectedRewrite, editedIntro, introConfirmed, storyType, tone, rewriteMode, customPrompt,
      introTab, coreConflict, coreTropes, conflictPool, postConflictPool, postPaywallDirection, chapters, paywallAfter, paywallHook, generatedText,
    };
    try { localStorage.setItem(INTRO_LS_KEY, JSON.stringify(data)); } catch {}
  }, [inputMode, introText, ocrText, analysis, rewrites, selectedRewrite, editedIntro, introConfirmed, storyType, tone, rewriteMode, customPrompt,
      introTab, coreConflict, coreTropes, conflictPool, postConflictPool, postPaywallDirection, chapters, paywallAfter, paywallHook, generatedText]);

  const activeText = inputMode === 'text' ? introText : ocrText;
  const chosenRw = selectedRewrite !== null && rewrites[selectedRewrite] ? rewrites[selectedRewrite] : null;
  const finalIntro = editedIntro || (chosenRw ? chosenRw.text : '');

  const processImage = (file) => {
    if (!file || !file.type.startsWith('image/')) return;
    const reader = new FileReader();
    reader.onload = (e) => {
      const dataUrl = e.target.result;
      setImagePreview(dataUrl);
      const b64 = dataUrl.split(',')[1];
      setImageData({ b64, mediaType: file.type });
      setOcrText('');
      setAnalysis(null);
      setRewrites([]);
    };
    reader.readAsDataURL(file);
  };

  const handleImgUpload = (e) => {
    processImage(e.target.files?.[0]);
    e.target.value = '';
  };

  const handlePaste = useCallback((e) => {
    if (!isActive || inputMode !== 'image') return;
    const items = e.clipboardData?.items;
    if (!items) return;
    for (const item of items) {
      if (item.type.startsWith('image/')) {
        e.preventDefault();
        processImage(item.getAsFile());
        return;
      }
    }
  }, [inputMode, isActive]);

  useEffect(() => {
    document.addEventListener('paste', handlePaste);
    return () => document.removeEventListener('paste', handlePaste);
  }, [handlePaste]);

  const handleDrop = (e) => {
    e.preventDefault();
    e.stopPropagation();
    processImage(e.dataTransfer?.files?.[0]);
  };

  const handleOcr = async () => {
    if (!imageData) return;
    setLoading(s => ({ ...s, ocr: true }));
    try {
      const res = await fetch('/api/intro/ocr', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          image_b64: imageData.b64, media_type: imageData.mediaType,
          provider, api_key: apiKey, model,
        }),
      });
      if (!res.ok) throw new Error((await res.json()).detail || '识别失败');
      const data = await res.json();
      setOcrText(data.text || '');
    } catch (e) { alert('图片识别失败: ' + e.message); }
    setLoading(s => ({ ...s, ocr: false }));
  };

  const handleAnalyze = async () => {
    if (!activeText.trim()) return;
    setLoading(s => ({ ...s, analyze: true }));
    setAnalysis(null);
    setRewrites([]);
    setSelectedRewrite(null);
    try {
      const res = await fetch('/api/intro/analyze', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: activeText, provider, api_key: apiKey, model }),
      });
      if (!res.ok) throw new Error((await res.json()).detail || '分析失败');
      const data = await res.json();
      setAnalysis(data);
      if (data.story_type?.type) setStoryType(data.story_type.type);
    } catch (e) { alert('导语分析失败: ' + e.message); }
    setLoading(s => ({ ...s, analyze: false }));
  };

  const handleRewrite = async () => {
    if (!activeText.trim() || !analysis) return;
    setLoading(s => ({ ...s, rewrite: true }));
    setRewrites([]);
    setSelectedRewrite(null);
    try {
      const res = await fetch('/api/intro/rewrite', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          text: activeText, analysis, provider, api_key: apiKey, model, tone,
          custom_prompt: rewriteMode === 'custom' ? customPrompt.trim() : '',
          story_type: storyType,
        }),
      });
      if (!res.ok) throw new Error((await res.json()).detail || '改写失败');
      const data = await res.json();
      setRewrites(data.versions || []);
    } catch (e) { alert('导语改写失败: ' + e.message); }
    setLoading(s => ({ ...s, rewrite: false }));
  };

  const handleConfirmIntro = () => {
    if (!chosenRw) return;
    if (!editedIntro) setEditedIntro(chosenRw.text);
    setIntroConfirmed(true);
    setConflictPool([]);
    setChapters([]);
    setPaywallHook('');
    setGeneratedText('');
  };

  // ── Trope library metadata (for badge matching) ──
  const [tropeMetaMap, setTropeMetaMap] = useState({});
  useEffect(() => {
    fetch('/api/trope-library/list?limit=200').then(r => r.json()).then(d => {
      const map = {};
      const DAY = 86400000;
      const now = Date.now();
      for (const t of (d.tropes || [])) {
        const isNew = t.source !== '预设' && t.source !== '结构分析' && t.collected_at && (now - new Date(t.collected_at).getTime()) < DAY;
        let recentCount = 0;
        if ((t.hit_count || 1) >= 2 && t.collected_at && (now - new Date(t.collected_at).getTime()) < 10 * DAY) {
          recentCount = t.hit_count;
        }
        map[t.name] = { isNew, recentCount };
      }
      setTropeMetaMap(map);
    }).catch(() => {});
  }, []);

  // ── Structure templates ──
  const [savedStructures, setSavedStructures] = useState([]);
  const [selectedTemplate, setSelectedTemplate] = useState('default');
  useEffect(() => {
    fetch('/api/structures/list').then(r => r.json()).then(d => setSavedStructures(d.structures || [])).catch(() => {});
  }, []);

  const applyTemplate = (tmplId) => {
    setSelectedTemplate(tmplId);
    if (tmplId === 'default') {
      const init = Array.from({ length: 10 }, (_, i) => ({
        num: i + 1, title: `第${i + 1}章`, summary: '', conflicts: [],
      }));
      setChapters(init);
      setPaywallAfter(4);
      setPaywallHook('');
    } else {
      const tmpl = savedStructures.find(s => s.id === Number(tmplId));
      if (tmpl) {
        setChapters((tmpl.chapters || []).map((ch, i) => ({
          num: i + 1,
          title: `第${i + 1}章`,
          summary: '',
          conflicts: [],
        })));
        setPaywallAfter(tmpl.paywall_after || 4);
        setPaywallHook('');
      }
    }
  };

  const handleGenConflicts = async () => {
    if (!finalIntro || !storyType) return;
    setLoading(s => ({ ...s, structure: true }));
    setConflictPool([]);
    try {
      const res = await fetch('/api/story/generate-structure', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          intro_text: finalIntro,
          tone, story_type: storyType, provider, api_key: apiKey, model, count: 3,
        }),
      });
      if (!res.ok) throw new Error((await res.json()).detail || '生成失败');
      const data = await res.json();
      setConflictPool(data.options || []);
      if (chapters.length === 0) {
        applyTemplate(selectedTemplate);
      }
    } catch (e) { alert('生成候选情节失败: ' + e.message); }
    setLoading(s => ({ ...s, structure: false }));
  };

  const handleGenPostPaywallConflicts = async () => {
    if (!finalIntro || !storyType) return;
    const preChapters = chapters.filter((_, i) => i < paywallAfter);
    const preStructure = preChapters.map(ch => {
      const events = ch.conflicts.map(cf => {
        const r = cf.rhythm || '打压';
        const levelStr = r === '打压' && cf.level ? `[${cf.level}·${r}]` : `[${r}]`;
        return `${levelStr} ${cf.title}${cf.summary ? `：${cf.summary}` : ''}`;
      }).join('\n  ');
      return `${ch.title}${ch.summary ? ` — ${ch.summary}` : ''}\n  ${events}`;
    }).join('\n');
    setLoading(s => ({ ...s, postStructure: true }));
    setPostConflictPool([]);
    try {
      const res = await fetch('/api/story/generate-post-paywall', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          intro_text: finalIntro,
          pre_paywall_structure: preStructure,
          paywall_hook: paywallHook,
          post_direction: postPaywallDirection,
          tone, story_type: storyType, provider, api_key: apiKey, model, count: 3,
        }),
      });
      if (!res.ok) throw new Error((await res.json()).detail || '生成失败');
      const data = await res.json();
      setPostConflictPool(data.options || []);
    } catch (e) { alert('生成付费后情节失败: ' + e.message); }
    setLoading(s => ({ ...s, postStructure: false }));
  };

  const addConflictToChapter = (chIdx, conflict) => {
    setChapters(prev => {
      const next = prev.map(c => ({ ...c, conflicts: [...c.conflicts] }));
      next[chIdx].conflicts.push({ ...conflict, _uid: Date.now() + Math.random() });
      return next;
    });
  };

  const removeConflictFromChapter = (chIdx, cIdx) => {
    setChapters(prev => {
      const next = prev.map(c => ({ ...c, conflicts: [...c.conflicts] }));
      next[chIdx].conflicts.splice(cIdx, 1);
      return next;
    });
  };

  const updateConflict = (chIdx, cIdx, field, value) => {
    setChapters(prev => {
      const next = prev.map(c => ({ ...c, conflicts: c.conflicts.map(cf => ({ ...cf })) }));
      next[chIdx].conflicts[cIdx][field] = value;
      return next;
    });
  };

  const updateChapter = (chIdx, field, value) => {
    setChapters(prev => {
      const next = prev.map(c => ({ ...c, conflicts: [...c.conflicts] }));
      next[chIdx][field] = value;
      return next;
    });
  };

  const moveConflict = (chIdx, cIdx, dir) => {
    setChapters(prev => {
      const next = prev.map(c => ({ ...c, conflicts: [...c.conflicts] }));
      const arr = next[chIdx].conflicts;
      const t = cIdx + dir;
      if (t < 0 || t >= arr.length) return prev;
      [arr[cIdx], arr[t]] = [arr[t], arr[cIdx]];
      return next;
    });
  };

  const addCustomConflict = (chIdx) => {
    addConflictToChapter(chIdx, { title: '', summary: '', level: '中', rhythm: '打压', emotion: '', tropes_used: [], applicable_relations: '' });
  };

  const addChapter = () => {
    setChapters(prev => [...prev, { num: prev.length + 1, title: `第${prev.length + 1}章`, summary: '', conflicts: [] }]);
  };

  const removeChapter = (chIdx) => {
    setChapters(prev => {
      const next = prev.filter((_, i) => i !== chIdx);
      return next.map((c, i) => ({ ...c, num: i + 1 }));
    });
  };

  const structureToText = () => {
    let text = `【导语】\n${finalIntro}\n\n`;
    chapters.forEach((ch, i) => {
      const isPaywall = i + 1 === paywallAfter;
      text += `【${ch.title}】${ch.summary ? ` — ${ch.summary}` : ''}\n`;
      ch.conflicts.forEach((cf, j) => {
        const r = cf.rhythm || '打压';
        const levelStr = r === '打压' && cf.level ? `[${cf.level}·${r}]` : `[${r}]`;
        text += `  ${j + 1}. ${levelStr} ${cf.title}`;
        if (cf.summary) text += `：${cf.summary}`;
        if (cf.tropes_used?.length) text += ` （梗：${cf.tropes_used.join('、')}）`;
        if (cf.applicable_relations) text += ` [${cf.applicable_relations}]`;
        text += '\n';
      });
      if (isPaywall) {
        text += `\n===== 💰 付费点 =====\n`;
        if (paywallHook) text += `悬念：${paywallHook}\n`;
        text += '\n';
      } else {
        text += '\n';
      }
    });
    return text.trim();
  };

  const [preTextProgress, setPreTextProgress] = useState('');

  const handleGenFullText = async () => {
    const outlineText = structureToText();
    if (!outlineText.trim() || chapters.every(c => c.conflicts.length === 0)) {
      alert('请先在文章结构中添加情节'); return;
    }
    setLoading(s => ({ ...s, fullText: true }));
    setGeneratedText('');
    try {
      const res = await fetch('/api/story/generate-full', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          intro_text: finalIntro, core_conflict: chapters.map(ch => ch.summary).filter(Boolean).join('；') || '', tone, full_outline: outlineText,
          provider, api_key: apiKey, model,
        }),
      });
      if (!res.ok) throw new Error('生成失败');
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = '';
      let full = '';
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const lines = buf.split('\n');
        buf = lines.pop();
        for (const line of lines) {
          if (!line.startsWith('data: ')) continue;
          const payload = line.slice(6).trim();
          if (payload === '[DONE]') break;
          try {
            const obj = JSON.parse(payload);
            if (obj.error) throw new Error(obj.error);
            if (obj.t) { full += obj.t; setGeneratedText(full); }
          } catch {}
        }
      }
    } catch (e) { alert('生成全文失败: ' + e.message); }
    setLoading(s => ({ ...s, fullText: false }));
  };

  const copyText = (t) => navigator.clipboard.writeText(t).then(() => alert('已复制'));

  const step = generatedText ? 3
    : (chapters.length > 0 || conflictPool.length > 0 || introConfirmed) ? 2
    : finalIntro ? 1
    : 0;

  const STEPS = [
    { num: 1, label: '导语' },
    { num: 2, label: '选结构 + 填情节' },
    { num: 3, label: '正文' },
  ];

  return (
    <div className="intro-page">
      <div className="intro-header">
        <h2>🎯 导语 & 小说创作</h2>
      </div>

      {/* Progress Steps */}
      <div className="creation-steps">
        {STEPS.map(s => (
          <div key={s.num} className={`creation-step ${step >= s.num ? 'done' : ''} ${step === s.num ? 'current' : ''}`}>
            <span className="step-num">{step > s.num ? '✓' : s.num}</span>
            <span className="step-label">{s.label}</span>
          </div>
        ))}
      </div>

      {/* ═══════════════════════════════════════════════════════ */}
      {/* PART 1: 导语（撰写 / 改写 二选一） */}
      {/* ═══════════════════════════════════════════════════════ */}
      <div className="creation-section">
        <h3>📝 第1步：导语</h3>
        <div className="intro-mode-tabs" style={{ marginBottom: 12 }}>
          <button className={`tab ${introTab === 'write' ? 'active' : ''}`}
            onClick={() => setIntroTab('write')}>✍️ 直接撰写</button>
          <button className={`tab ${introTab === 'rewrite' ? 'active' : ''}`}
            onClick={() => setIntroTab('rewrite')}>🔄 AI 改写</button>
        </div>

        {/* ─── Tab A: 直接撰写 ─── */}
        {introTab === 'write' && (
          <div>
            <textarea className="outline-editor" style={{ minHeight: 160 }}
              value={editedIntro}
              onChange={e => { setEditedIntro(e.target.value); setIntroConfirmed(false); }}
              placeholder="在此直接撰写你的导语...&#10;&#10;通常是小说的开头 200-500 字。"
            />
            <div className="intro-text-footer">
              <span>{editedIntro.replace(/\s/g, '').length} 字</span>
            </div>
            {editedIntro.trim() && !introConfirmed && (
              <div className="intro-action-row" style={{ marginTop: 8 }}>
                <button className="btn-next-step" onClick={() => {
                  setIntroConfirmed(true);
                }}>✅ 确认导语，选结构填情节</button>
              </div>
            )}
          </div>
        )}

        {/* ─── Tab B: AI 改写 ─── */}
        {introTab === 'rewrite' && (
          <div>
            {/* Input area */}
            <div className="intro-mode-tabs" style={{ marginBottom: 8, fontSize: '.85em' }}>
              <button className={`tab ${inputMode === 'text' ? 'active' : ''}`} onClick={() => setInputMode('text')}>📝 粘贴文字</button>
              <button className={`tab ${inputMode === 'image' ? 'active' : ''}`} onClick={() => setInputMode('image')}>📸 截图识别</button>
            </div>
            {inputMode === 'text' && (
              <div className="intro-input-section">
                <textarea className="intro-textarea" value={introText}
                  onChange={e => { setIntroText(e.target.value); setAnalysis(null); setRewrites([]); }}
                  placeholder="粘贴需要改写的导语原文..." rows={8} />
                <div className="intro-text-footer">
                  <span>{introText.replace(/\s/g, '').length} 字</span>
                  {introText && <button className="btn-sm" onClick={() => { setIntroText(''); setAnalysis(null); setRewrites([]); }}>清空</button>}
                </div>
              </div>
            )}
            {inputMode === 'image' && (
              <div className="intro-input-section">
                <div className="intro-image-area" ref={dropRef}
                  onClick={() => imgInputRef.current?.click()} onDragOver={e => e.preventDefault()} onDrop={handleDrop}>
                  <input ref={imgInputRef} type="file" accept="image/*" onChange={handleImgUpload} hidden />
                  {imagePreview ? (
                    <div className="intro-image-preview">
                      <img src={imagePreview} alt="导语截图" />
                      <button className="btn-sm intro-img-change" onClick={(e) => { e.stopPropagation(); setImagePreview(null); setImageData(null); setOcrText(''); }}>更换图片</button>
                    </div>
                  ) : (
                    <div className="intro-image-hint">
                      <span className="intro-image-icon">📸</span>
                      <p>点击上传截图，或直接 <strong>Ctrl+V / Cmd+V</strong> 粘贴</p>
                      <p className="sub">支持拖拽上传</p>
                    </div>
                  )}
                </div>
                {imageData && (
                  <div className="intro-ocr-section">
                    <button className="btn-ocr" onClick={handleOcr} disabled={loading.ocr || !verified}>
                      {loading.ocr ? <><div className="spinner white" /> 识别中...</> : !verified ? '请先验证 API Key' : '🔍 AI 识别文字'}
                    </button>
                    {ocrText && (
                      <div className="intro-ocr-result">
                        <div className="intro-ocr-label">识别结果（可编辑）：</div>
                        <textarea className="intro-textarea" value={ocrText}
                          onChange={e => { setOcrText(e.target.value); setAnalysis(null); setRewrites([]); }} rows={6} />
                        <div className="intro-text-footer"><span>{ocrText.replace(/\s/g, '').length} 字</span></div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            {/* Analyze button */}
            {activeText.trim() && (
              <div className="intro-action-row" style={{ marginTop: 8 }}>
                <button className="btn-analyze" onClick={handleAnalyze} disabled={!verified || loading.analyze}>
                  {loading.analyze ? <><div className="spinner white" /> 分析中...</> : !verified ? '请先验证 API Key' : '🎯 分析导语'}
                </button>
              </div>
            )}

            {/* Analysis results: tropes only */}
            {analysis && (
              <div className="intro-analysis" style={{ marginTop: 12 }}>
                <div className="story-type-section">
                  <div className="story-type-header">
                    <h4>📖 文章类型</h4>
                    <div className="story-type-toggle">
                      <button className={`story-type-btn ${storyType === '世情文' ? 'active shiqing' : ''}`} onClick={() => setStoryType('世情文')}>🏠 世情文</button>
                      <button className={`story-type-btn ${storyType === '追妻文' ? 'active zhuiqi' : ''}`} onClick={() => setStoryType('追妻文')}>💔 追妻文</button>
                    </div>
                  </div>
                  {analysis.story_type && (
                    <div className={`story-type-detail ${storyType === '世情文' ? 'shiqing' : 'zhuiqi'}`}>
                      <div className="story-type-reasoning"><span className="story-type-label">判断依据：</span><span>{analysis.story_type.reasoning}</span></div>
                    </div>
                  )}
                </div>
                {analysis.tropes_detected?.length > 0 && (
                  <div className="intro-tropes-section">
                    <h4>🎭 梗分析</h4>
                    {analysis.trope_combination && (
                      <div className="intro-trope-formula"><span className="intro-trope-formula-label">当前梗组合：</span><span className="intro-trope-formula-value">{analysis.trope_combination}</span></div>
                    )}
                    <div className="intro-trope-list">
                      {analysis.tropes_detected.map((t, i) => (
                        <div key={i} className="intro-trope-card">
                          <div className="intro-trope-head">
                            <span className="intro-trope-name">{t.name}</span>
                            <span className={`intro-trope-cat cat-${t.category === '身份梗' ? 'identity' : t.category === '金手指' ? 'cheat' : t.category === '剧情梗' ? 'plot' : 'structure'}`}>{t.category}</span>
                          </div>
                          <div className="intro-trope-evidence">📌 {t.evidence}</div>
                          <div className="intro-trope-effect">💬 {t.effectiveness}</div>
                        </div>
                      ))}
                    </div>
                    {analysis.trope_advice && (<div className="intro-trope-advice"><span className="intro-trope-advice-icon">💡</span><span>{analysis.trope_advice}</span></div>)}
                  </div>
                )}

                {/* Rewrite config */}
                <div className="intro-rewrite-config">
                  <div className="intro-mode-switch">
                    <span className="intro-tone-label">改写方式</span>
                    <div className="intro-tone-tabs">
                      <button className={`tone-tab ${rewriteMode === 'auto' ? 'active auto-mode' : ''}`} onClick={() => setRewriteMode('auto')}>🤖 AI 自动改写</button>
                      <button className={`tone-tab ${rewriteMode === 'custom' ? 'active custom-mode' : ''}`} onClick={() => setRewriteMode('custom')}>✏️ 自定义提示词</button>
                    </div>
                  </div>
                  <div className="intro-tone-row">
                    <span className="intro-tone-label">改写风格</span>
                    <div className="intro-tone-tabs">
                      <button className={`tone-tab ${tone === 'shuang' ? 'active shuang' : ''}`} onClick={() => setTone('shuang')}>🔥 爽文</button>
                      <button className={`tone-tab ${tone === 'nue' ? 'active nue' : ''}`} onClick={() => setTone('nue')}>💔 虐文</button>
                    </div>
                  </div>
                  {rewriteMode === 'custom' && (
                    <div className="intro-custom-prompt">
                      <label>你的改写要求</label>
                      <textarea className="intro-custom-textarea" value={customPrompt} onChange={e => setCustomPrompt(e.target.value)}
                        placeholder={"告诉 AI 你希望怎么改，例如：\n• 把女主设定为重生回来复仇的角色\n• 不要用系统梗，换成商战反转"} rows={3} />
                    </div>
                  )}
                </div>
                <div className="intro-action-row">
                  <button className="btn-do-rewrite" onClick={handleRewrite} disabled={loading.rewrite || (rewriteMode === 'custom' && !customPrompt.trim())}>
                    {loading.rewrite ? <><div className="spinner white" /> 改写中...</> : `✍️ AI 改写导语（${tone === 'shuang' ? '爽文' : '虐文'}）`}
                  </button>
                </div>
              </div>
            )}

            {/* Rewrite results */}
            {rewrites.length > 0 && (
              <div className="intro-rewrites" style={{ marginTop: 12 }}>
                <h4>选择一个改写版本</h4>
                <div className="intro-rewrite-grid">
                  {rewrites.map((rw, i) => (
                    <div key={i} className={`intro-rewrite-card ${selectedRewrite === i ? 'selected' : ''}`}
                      onClick={() => { setSelectedRewrite(i); setEditedIntro(rw.text); }}>
                      <div className="intro-rewrite-head">
                        <span className="intro-rewrite-style">{rw.style}</span>
                        <button className="btn-sm" onClick={(e) => { e.stopPropagation(); copyText(rw.text); }}>📋</button>
                      </div>
                      {(rw.intro_type || rw.trope_formula) && (
                        <div className="intro-rewrite-meta">
                          {rw.intro_type && <span className="intro-rewrite-type-badge">{rw.intro_type}</span>}
                          {rw.trope_formula && <span className="intro-rewrite-formula-text">🎭 {rw.trope_formula}</span>}
                        </div>
                      )}
                      {rw.tropes_used?.length > 0 && (
                        <div className="intro-rewrite-tropes">
                          {rw.tropes_used.map((t, j) => (<div key={j} className="intro-rewrite-trope-tag"><span className="irt-name">{t.name}</span><span className="irt-how">{t.how_used}</span></div>))}
                        </div>
                      )}
                      <div className="intro-rewrite-text">{rw.text}</div>
                      <div className="intro-rewrite-wc">{(rw.text || '').replace(/\s/g, '').length} 字</div>
                    </div>
                  ))}
                </div>
                {selectedRewrite !== null && (
                  <div style={{ marginTop: 12 }}>
                    <h4>📝 编辑导语（可自由修改）</h4>
                    <textarea className="outline-editor" style={{ minHeight: 140 }}
                      value={editedIntro || (chosenRw?.text || '')}
                      onChange={e => setEditedIntro(e.target.value)}
                    />
                    <div className="intro-text-footer">
                      <span>{(editedIntro || chosenRw?.text || '').replace(/\s/g, '').length} 字</span>
                    </div>
                    {!introConfirmed && (
                      <div className="intro-action-row" style={{ marginTop: 8 }}>
                        <button className="btn-next-step" onClick={handleConfirmIntro}>✅ 确认导语，选结构填情节</button>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {/* Confirmed indicator */}
        {introConfirmed && (
          <div style={{ marginTop: 8, padding: '8px 12px', background: '#ecfdf5', borderRadius: 8, fontSize: '.85em', color: '#059669', display: 'flex', alignItems: 'center', gap: 8 }}>
            <span>✅ 导语已确认（{finalIntro.replace(/\s/g, '').length} 字）</span>
            <button className="btn-ghost btn-sm" onClick={() => { setIntroConfirmed(false); setOutlineConfirmed(false); }}>重新编辑</button>
          </div>
        )}
      </div>

      {/* ═══════════════════════════════════════════════════════ */}
      {/* PART 2: 选结构 + 抽卡填情节 */}
      {/* ═══════════════════════════════════════════════════════ */}
      {introConfirmed && (
        <div className="creation-section">
          <h3>🎴 第2步：选结构 + 填情节</h3>
          <p className="creation-hint">
            选择文章类型和风格，选定结构模板后 AI 生成候选情节卡片，从中选取放入对应章节。
          </p>

          <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', marginBottom: 12 }}>
            <div className="creation-field" style={{ marginBottom: 0 }}>
              <label>文章类型</label>
              <div className="intro-tone-tabs">
                <button className={`tone-tab ${storyType === '世情文' ? 'active shuang' : ''}`} onClick={() => setStoryType('世情文')}>🏠 世情文</button>
                <button className={`tone-tab ${storyType === '追妻文' ? 'active nue' : ''}`} onClick={() => setStoryType('追妻文')}>💔 追妻文</button>
              </div>
            </div>
            <div className="creation-field" style={{ marginBottom: 0 }}>
              <label>风格</label>
              <div className="intro-tone-tabs">
                <button className={`tone-tab ${tone === 'shuang' ? 'active shuang' : ''}`} onClick={() => setTone('shuang')}>🔥 爽文</button>
                <button className={`tone-tab ${tone === 'nue' ? 'active nue' : ''}`} onClick={() => setTone('nue')}>💔 虐文</button>
              </div>
            </div>
          </div>

          <div style={{ display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap', margin: '12px 0' }}>
            <label style={{ fontWeight: 600, fontSize: '.85em' }}>结构模板</label>
            <select className="creation-input" style={{ maxWidth: 300 }} value={selectedTemplate}
              onChange={e => { applyTemplate(e.target.value); }}>
              <option value="default">默认结构（10章）</option>
              {savedStructures.map(s => (
                <option key={s.id} value={s.id}>{s.title}（{s.story_type}，{(s.chapters || []).length}章）</option>
              ))}
            </select>
            <button className="btn-next-step" onClick={handleGenConflicts} disabled={loading.structure || !storyType}>
              {loading.structure ? <><div className="spinner white" /> 生成中...</> : '🎴 AI 生成候选情节卡片'}
            </button>
            {conflictPool.length > 0 && (
              <button className="btn-ghost" onClick={handleGenConflicts} disabled={loading.structure}>
                🔄 重新生成更多
              </button>
            )}
          </div>

          <div className="structure-layout">
            {/* ── Left: Conflict Pool ── */}
            <div className="conflict-pool">
              <div className="conflict-pool-header">
                <h4>🎴 候选情节卡片池</h4>
                <button className="btn-ghost btn-sm" onClick={handleGenConflicts} disabled={loading.structure}>
                  {loading.structure ? '生成中...' : '🔄 重新生成'}
                </button>
              </div>
              {conflictPool.length > 0 && (
                <div className="conflict-pool-section-label">📖 付费点前情节</div>
              )}
              {conflictPool.map((opt, oi) => (
                <div key={oi} className="conflict-pool-group">
                  <div className="conflict-pool-group-title">
                    <span className="conflict-pool-num">方案{oi + 1}</span>
                    <span>{opt.title}</span>
                    {opt.tropes_used?.length > 0 && (
                      <span className="conflict-pool-tropes">{opt.tropes_used.join(' + ')}</span>
                    )}
                  </div>
                  {(opt.conflicts || []).map((cf, ci) => (
                    <div key={ci} className="conflict-pool-item">
                      <div className="conflict-pool-item-head">
                        {cf.rhythm === '打压' && cf.level && <span className={`ev-level ev-level-${cf.level}`}>{cf.level}</span>}
                        {cf.rhythm === '转折' && <span className="ev-level ev-level-转折">转折</span>}
                        <span className={`struct-rhythm ${cf.rhythm === '打压' ? 'down' : cf.rhythm === '转折' ? 'turning' : 'up'}`}>{cf.rhythm || '打压'}</span>
                        <strong>{cf.title}</strong>
                        {cf.applicable_relations && <span className="conflict-rel">{cf.applicable_relations}</span>}
                      </div>
                      <p className="conflict-pool-summary">{cf.summary}</p>
                      {cf.emotion && <span className="conflict-emotion">{cf.emotion}</span>}
                      {cf.tropes_used?.length > 0 && (
                        <div className="conflict-tropes-row">
                          {cf.tropes_used.map((tr, k) => <span key={k} className="plot-trope-tag">{tr}</span>)}
                        </div>
                      )}
                      <div className="conflict-pool-actions">
                        {chapters.map((ch, chi) => (
                          <button key={chi} className="btn-add-to-ch" title={`添加到${ch.title}`}
                            onClick={() => addConflictToChapter(chi, cf)}>
                            +{ch.num}
                          </button>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              ))}
              {postConflictPool.length > 0 && (
                <>
                  <div className="conflict-pool-section-label post">💰 付费点后情节</div>
                  {postConflictPool.map((opt, oi) => (
                    <div key={`post-${oi}`} className="conflict-pool-group post-pool-group">
                      <div className="conflict-pool-group-title">
                        <span className="conflict-pool-num">方案{oi + 1}</span>
                        <span>{opt.title}</span>
                        {opt.tropes_used?.length > 0 && (
                          <span className="conflict-pool-tropes">{opt.tropes_used.join(' + ')}</span>
                        )}
                      </div>
                      {(opt.conflicts || []).map((cf, ci) => (
                        <div key={ci} className="conflict-pool-item">
                          <div className="conflict-pool-item-head">
                            {cf.rhythm === '打压' && cf.level && <span className={`ev-level ev-level-${cf.level}`}>{cf.level}</span>}
                            {cf.rhythm === '转折' && <span className="ev-level ev-level-转折">转折</span>}
                            <span className={`struct-rhythm ${cf.rhythm === '打压' ? 'down' : cf.rhythm === '转折' ? 'turning' : 'up'}`}>{cf.rhythm || '打压'}</span>
                            <strong>{cf.title}</strong>
                            {cf.applicable_relations && <span className="conflict-rel">{cf.applicable_relations}</span>}
                          </div>
                          <p className="conflict-pool-summary">{cf.summary}</p>
                          {cf.emotion && <span className="conflict-emotion">{cf.emotion}</span>}
                          {cf.tropes_used?.length > 0 && (
                            <div className="conflict-tropes-row">
                              {cf.tropes_used.map((tr, k) => <span key={k} className="plot-trope-tag">{tr}</span>)}
                            </div>
                          )}
                          <div className="conflict-pool-actions">
                            {chapters.map((ch, chi) => (
                              <button key={chi} className="btn-add-to-ch" title={`添加到${ch.title}`}
                                onClick={() => addConflictToChapter(chi, cf)}>
                                +{ch.num}
                              </button>
                            ))}
                          </div>
                        </div>
                      ))}
                    </div>
                  ))}
                </>
              )}
            </div>

            {/* ── Right: Chapter Structure ── */}
            <div className="chapter-structure">
              <div className="chapter-structure-header">
                <h4>📚 文章结构</h4>
                <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                  <label style={{ fontSize: '.82em' }}>付费点在第</label>
                  <select value={paywallAfter} onChange={e => setPaywallAfter(Number(e.target.value))} style={{ width: 60 }}>
                    {chapters.map((_, i) => <option key={i} value={i + 1}>{i + 1}</option>)}
                  </select>
                  <label style={{ fontSize: '.82em' }}>章后</label>
                  <button className="btn-ghost btn-sm" onClick={addChapter}>+ 添加章节</button>
                </div>
              </div>

              {/* Intro Preview */}
              <div className="ch-card ch-card-intro">
                <div className="ch-card-head"><span className="ch-card-label">导语</span></div>
                <p className="ch-card-intro-text">{(finalIntro || '').slice(0, 120)}{(finalIntro || '').length > 120 ? '...' : ''}</p>
              </div>

              {chapters.map((ch, chi) => (
                <div key={chi}>
                  <div className={`ch-card ${chi + 1 <= paywallAfter ? '' : 'ch-card-paid'}`}>
                    <div className={`ch-card-banner ${chi + 1 <= paywallAfter ? '' : 'paid'}`}>
                      <span className="ch-card-num">{ch.num}</span>
                      <input className="ch-title-input" value={ch.title}
                        onChange={e => updateChapter(chi, 'title', e.target.value)} />
                      <div className="ch-card-actions">
                        <button className="btn-add-custom-sm" onClick={() => addCustomConflict(chi)} title="添加自定义事件">+</button>
                        {chapters.length > 1 && <button className="btn-remove-sm" onClick={() => removeChapter(chi)} title="删除章节">✕</button>}
                      </div>
                    </div>
                    <div className="ch-card-body-area">
                      <input className="ch-summary-input" value={ch.summary}
                        onChange={e => updateChapter(chi, 'summary', e.target.value)}
                        placeholder="章节概要（可选）" />
                      {ch.conflicts.length === 0 && (
                        <div className="ch-empty">从左侧卡片池点击「+{ch.num}」添加事件，或点击标题栏「+」自定义</div>
                      )}
                    {ch.conflicts.map((cf, cfi) => (
                      <div key={cf._uid || cfi} className="ch-conflict">
                        <div className="ch-conflict-order">
                          <button className="btn-move-sm" disabled={cfi === 0} onClick={() => moveConflict(chi, cfi, -1)}>▲</button>
                          <span>{cfi + 1}</span>
                          <button className="btn-move-sm" disabled={cfi === ch.conflicts.length - 1} onClick={() => moveConflict(chi, cfi, 1)}>▼</button>
                        </div>
                        <div className="ch-conflict-body">
                          <div className="ch-conflict-meta">
                            <select className="conflict-rhythm-select" value={cf.rhythm || '打压'}
                              onChange={e => updateConflict(chi, cfi, 'rhythm', e.target.value)}>
                              <option value="打压">打压</option>
                              <option value="好转">好转</option>
                              <option value="转折">转折</option>
                            </select>
                            {(cf.rhythm || '打压') === '打压' && (
                              <select className="conflict-level-select" value={cf.level || '中'}
                                onChange={e => updateConflict(chi, cfi, 'level', e.target.value)}>
                                <option value="大">大</option>
                                <option value="中">中</option>
                                <option value="小">小</option>
                              </select>
                            )}
                            <input className="ch-conflict-title-input" value={cf.title}
                              onChange={e => updateConflict(chi, cfi, 'title', e.target.value)}
                              placeholder="事件标题" />
                          </div>
                          <textarea className="ch-conflict-summary-input" value={cf.summary}
                            onChange={e => updateConflict(chi, cfi, 'summary', e.target.value)}
                            placeholder="冲突内容描述" rows={2} />
                          <div className="ch-conflict-extras">
                            <input value={cf.emotion || ''} onChange={e => updateConflict(chi, cfi, 'emotion', e.target.value)}
                              placeholder="情绪走向" className="ch-conflict-emotion-input" />
                            <input value={cf.applicable_relations || ''} onChange={e => updateConflict(chi, cfi, 'applicable_relations', e.target.value)}
                              placeholder="人物关系" className="ch-conflict-rel-input" />
                          </div>
                          {cf.tropes_used?.length > 0 && (
                            <div className="conflict-tropes-row">
                              {cf.tropes_used.map((tr, k) => <span key={k} className="plot-trope-tag">{tr}</span>)}
                            </div>
                          )}
                        </div>
                        <button className="btn-remove-sm" onClick={() => removeConflictFromChapter(chi, cfi)} title="移除">✕</button>
                      </div>
                    ))}
                    </div>
                  </div>
                  {chi + 1 === paywallAfter && (
                    <div className="paywall-divider">
                      <span className="paywall-divider-label">💰 付费点</span>
                      <input className="paywall-hook-input" value={paywallHook}
                        onChange={e => setPaywallHook(e.target.value)}
                        placeholder="付费点悬念：读者读到这里必须知道..." />
                      <div className="post-paywall-direction">
                        <textarea className="post-direction-input" value={postPaywallDirection}
                          onChange={e => setPostPaywallDirection(e.target.value)}
                          placeholder="付费后剧情走向（如：主角开始反击，揭露真相，最终逆袭...）" rows={2} />
                        <button className="btn-next-step btn-sm" onClick={handleGenPostPaywallConflicts}
                          disabled={loading.postStructure || !postPaywallDirection.trim()}>
                          {loading.postStructure ? <><div className="spinner white" /> 生成中...</> : '🎴 生成付费后情节卡片'}
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              ))}

              {/* Actions */}
              <div className="structure-actions">
                <button className="btn-primary btn-sm" onClick={() => {
                  const text = structureToText();
                  navigator.clipboard.writeText(text).then(() => alert('文章结构已复制到剪贴板'));
                }}>📋 复制结构文本</button>
                <button className="btn-next-step" onClick={handleGenFullText}
                  disabled={loading.fullText || chapters.every(c => c.conflicts.length === 0)}>
                  {loading.fullText ? <><div className="spinner white" /> 生成全文中...</> : '🚀 确认结构，生成全文'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ═══════════════════════════════════════════════════════ */}
      {/* PART 3: 正文 */}
      {/* ═══════════════════════════════════════════════════════ */}
      {generatedText && (
        <div className="creation-section">
          <h3>📚 第3步：正文</h3>
          <div className="generated-text-header">
            <span>{generatedText.replace(/\s/g, '').length} 字</span>
            <button className="btn-sm" onClick={() => { navigator.clipboard.writeText(finalIntro + '\n\n' + generatedText).then(() => alert('已复制')); }}>📋 复制全文（含导语）</button>
          </div>
          <div className="generated-text-intro">
            <div className="generated-text-label">导语（已确定）</div>
            <div className="generated-text-content">{finalIntro}</div>
          </div>
          <div className="generated-text-divider">--- 以下为 AI 生成正文 ---</div>
          <div className="generated-text-body">{generatedText}</div>
        </div>
      )}
    </div>
  );
}


/* ── 爆文结构库 ── */
function StructureLibraryPanel({ isActive, provider, apiKey, model }) {
  const [structures, setStructures] = useState([]);
  const [expandedId, setExpandedId] = useState(null);
  const [scanning, setScanning] = useState(false);
  const [scanResult, setScanResult] = useState('');

  const loadData = useCallback(async () => {
    try {
      const res = await fetch('/api/structures/list');
      if (res.ok) {
        const data = await res.json();
        setStructures(data.structures || []);
      }
    } catch {}
  }, []);

  useEffect(() => { if (isActive) loadData(); }, [isActive, loadData]);

  const handleDelete = async (id) => {
    if (!window.confirm('确认删除此结构？')) return;
    await fetch(`/api/structures/${id}`, { method: 'DELETE' });
    loadData();
  };

  const structureToText = (s) => {
    let text = `【${s.title}】（${s.story_type}）\n\n`;
    text += `导语摘要：${s.intro_summary}\n\n`;
    (s.chapters || []).forEach((ch, i) => {
      text += `【${ch.title}】${ch.summary ? ` — ${ch.summary}` : ''}\n`;
      (ch.conflicts || []).forEach((cf, j) => {
        const levelStr = cf.rhythm === '打压' && cf.level ? `[${cf.level.replace('冲突','')}·${cf.rhythm}]` : `[${cf.rhythm || '好转'}]`;
        text += `  ${j + 1}. ${levelStr} ${cf.title}`;
        if (cf.summary) text += `：${cf.summary}`;
        if (cf.tropes_used?.length) text += ` （梗：${cf.tropes_used.join('、')}）`;
        text += '\n';
      });
      if (i + 1 === s.paywall_after) text += `\n===== 💰 付费点 =====\n\n`;
      else text += '\n';
    });
    return text.trim();
  };

  const renderChapters = (chs, paywallAfter) => (
    <div className="struct-chapters">
      {(chs || []).map((ch, i) => (
        <div key={i}>
          <div className={`struct-ch ${i + 1 <= paywallAfter ? '' : 'struct-ch-paid'}`}>
            <div className="struct-ch-head">
              <strong>{ch.title}</strong>
              {ch.summary && <span className="struct-ch-summary"> — {ch.summary}</span>}
            </div>
            {(ch.conflicts || []).map((cf, j) => (
              <div key={j} className="struct-cf">
                {cf.rhythm === '打压' && cf.level && (
                  <span className={`ev-level ev-level-${cf.level.replace('冲突','')}`}>{cf.level.replace('冲突','')}</span>
                )}
                {cf.rhythm === '转折' && <span className="ev-level ev-level-转折">转折</span>}
                <span className={`struct-rhythm ${cf.rhythm === '打压' ? 'down' : cf.rhythm === '转折' ? 'turning' : 'up'}`}>{cf.rhythm}</span>
                <strong>{cf.title}</strong>
                {cf.summary && <span className="struct-cf-desc">：{cf.summary}</span>}
                {cf.tropes_used?.length > 0 && (
                  <span className="struct-cf-tropes">
                    {cf.tropes_used.map((tr, k) => <span key={k} className="plot-trope-tag">{tr}</span>)}
                  </span>
                )}
              </div>
            ))}
          </div>
          {i + 1 === paywallAfter && <div className="paywall-divider" style={{margin: '6px 0'}}><span className="paywall-divider-label">💰 付费点</span></div>}
        </div>
      ))}
    </div>
  );

  if (!isActive) return null;

  return (
    <div className="trope-lib-page">
      <div className="trope-lib-header">
        <h2>🏗️ 爆文结构库</h2>
        <p>在「结构分析」标签页分析爆文后，点击「收录到结构库」即可保存。创作时可作为模板使用。</p>
      </div>

      <div className="creation-section">
        <div style={{display:'flex',alignItems:'center',gap:12,marginBottom:8}}>
          <h3 style={{margin:0}}>📚 已收录结构（{structures.length}）</h3>
          {structures.length > 0 && (
            <button className="btn-ghost btn-sm" disabled={scanning} onClick={async () => {
              setScanning(true); setScanResult('');
              try {
                const res = await fetch('/api/structures/collect-events', { method: 'POST' });
                const data = await res.json();
                setScanResult(`已收录 ${data.added} 个情节（${data.skipped || 0} 个重复跳过）`);
              } catch (e) { setScanResult('收录失败：' + e.message); }
              setScanning(false);
            }}>
              {scanning ? '⏳ 收录中...' : '📥 收录情节到情节库'}
            </button>
          )}
          {scanResult && <span style={{fontSize:'.8em',color:'#52c41a'}}>{scanResult}</span>}
        </div>
        {structures.length === 0 && <p className="creation-hint">暂无收录的爆文结构。请在「📝 结构分析」标签页分析文章后，点击「🏗️ 收录到结构库」按钮。</p>}
        {structures.map(s => (
          <div key={s.id} className="struct-card">
            <div className="struct-card-head" onClick={() => setExpandedId(expandedId === s.id ? null : s.id)}>
              <span className="struct-card-title">{s.title}</span>
              <span className="struct-card-type">{s.story_type}</span>
              <span className="struct-card-chs">{(s.chapters || []).length}章</span>
              <span className="struct-card-pw">付费点：第{s.paywall_after}章后</span>
              <span className="struct-card-date">{s.created_at?.slice(0, 10)}</span>
              <span className="struct-card-toggle">{expandedId === s.id ? '▲' : '▼'}</span>
            </div>
            {expandedId === s.id && (
              <div className="struct-card-body">
                <div className="struct-preview-intro"><strong>导语：</strong>{s.intro_summary}</div>
                {renderChapters(s.chapters, s.paywall_after)}
                <div className="struct-card-actions">
                  <button className="btn-ghost btn-sm" onClick={() => {
                    let text = `【${s.title}】（${s.story_type}）\n\n`;
                    text += `导语摘要：${s.intro_summary}\n\n`;
                    (s.chapters || []).forEach((ch, i) => {
                      text += `${ch.title}：${ch.summary || ''}\n`;
                      if (i + 1 === s.paywall_after) text += `\n===== 付费点 =====\n\n`;
                      else text += '\n';
                    });
                    navigator.clipboard.writeText(text.trim()).then(() => alert('已复制章节梗概'));
                  }}>📋 复制梗概</button>
                  <button className="btn-ghost btn-sm" onClick={() => {
                    navigator.clipboard.writeText(structureToText(s)).then(() => alert('已复制完整结构'));
                  }}>📋 复制完整结构</button>
                  <button className="btn-ghost btn-sm" style={{ color: '#dc2626' }} onClick={() => handleDelete(s.id)}>🗑️ 删除</button>
                </div>
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}


/* ── 爆文资料库 ── */
function TropeDbPanel({ provider, apiKey, model, verified, isActive }) {
  const [entries, setEntries] = useState([]);
  const [stats, setStats] = useState(null);
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState('');
  const [viewTab, setViewTab] = useState('stats');
  const [expandedId, setExpandedId] = useState(null);
  const [pasteText, setPasteText] = useState('');
  const [pasteFilename, setPasteFilename] = useState('');
  const [isRecent, setIsRecent] = useState(false);
  const fileRef = useRef(null);

  const loadData = useCallback(async () => {
    try {
      const [listRes, statsRes] = await Promise.all([
        fetch('/api/trope-db/list'),
        fetch('/api/trope-db/stats'),
      ]);
      if (listRes.ok) setEntries((await listRes.json()).entries || []);
      if (statsRes.ok) setStats(await statsRes.json());
    } catch {}
  }, []);

  useEffect(() => { if (isActive) loadData(); }, [isActive, loadData]);

  const handleBatchUpload = async (e) => {
    const files = Array.from(e.target.files || []);
    if (!files.length) return;
    if (!verified) { alert('请先配置并验证 API Key'); return; }
    setUploading(true);
    setProgress(`准备分析 ${files.length} 个文件...`);

    let done = 0;
    let failed = 0;
    for (const file of files) {
      setProgress(`分析中 (${done + 1}/${files.length}): ${file.name}（全文摘要 + 梗提取，约需 10-20 秒）`);
      const fd = new FormData();
      fd.append('file', file);
      try {
        const res = await fetch(`/api/trope-db/upload?provider=${encodeURIComponent(provider)}&api_key=${encodeURIComponent(apiKey)}&model=${encodeURIComponent(model)}&is_recent=${isRecent}`, {
          method: 'POST', body: fd,
        });
        if (!res.ok) { failed++; }
      } catch { failed++; }
      done++;
    }
    setProgress(`完成！成功 ${done - failed}/${files.length}` + (failed ? `，失败 ${failed}` : ''));
    setUploading(false);
    loadData();
    if (fileRef.current) fileRef.current.value = '';
  };

  const handlePasteAnalyze = async () => {
    if (!pasteText.trim()) return;
    if (!verified) { alert('请先配置并验证 API Key'); return; }
    setUploading(true);
    setProgress('分析导语文本...');
    try {
      const res = await fetch('/api/trope-db/analyze-text', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: pasteText, filename: pasteFilename || '手动输入', provider, api_key: apiKey, model, is_recent: isRecent }),
      });
      if (res.ok) {
        setProgress('分析完成！');
        setPasteText('');
        setPasteFilename('');
        loadData();
      } else {
        const err = await res.json().catch(() => ({}));
        setProgress('分析失败: ' + (err.detail || '未知错误'));
      }
    } catch (e) {
      setProgress('网络错误: ' + e.message);
    }
    setUploading(false);
  };

  const handleDelete = async (id) => {
    if (!window.confirm('确定删除？')) return;
    await fetch(`/api/trope-db/${id}`, { method: 'DELETE' });
    loadData();
  };

  return (
    <div className="trope-db-panel">
      <h2>🔥 爆文梗资料库</h2>
      <p className="trope-db-desc">上传爆文全文，AI 先生成剧情摘要再提取全文中的所有梗、写法和冲突类型。每篇约消耗 2-3 万 token（用 4o-mini 约 $0.005/篇），积累数据后可统计最热门的梗组合。</p>

      {/* 上传区 */}
      <div className="trope-db-upload-zone">
        <div className="trope-db-recent-toggle">
          <label className={`trope-db-recent-label ${isRecent ? 'active' : ''}`}>
            <input type="checkbox" checked={isRecent} onChange={e => setIsRecent(e.target.checked)} />
            近期爆文（提取的梗默认热度 = 5）
          </label>
          {!isRecent && <span className="trope-db-recent-hint">非近期爆文提取的梗默认热度 = 2，仅做收录</span>}
        </div>

        <div className="trope-db-upload-row">
          <button className="btn-primary" onClick={() => fileRef.current?.click()} disabled={uploading}>
            📁 批量上传爆文文件
          </button>
          <input ref={fileRef} type="file" accept=".txt,.docx,.text,.md" multiple onChange={handleBatchUpload} hidden />
          <span className="trope-db-upload-hint">支持 .txt / .docx，可多选</span>
        </div>

        <div className="trope-db-paste-zone">
          <div className="trope-db-paste-header">或直接粘贴导语文本：</div>
          <input type="text" className="trope-db-paste-name" placeholder="来源名称（可选）" value={pasteFilename} onChange={e => setPasteFilename(e.target.value)} />
          <textarea className="trope-db-paste-textarea" rows={4} placeholder="粘贴一段爆文导语（前500-800字即可）..." value={pasteText} onChange={e => setPasteText(e.target.value)} />
          <button className="btn-primary btn-sm" onClick={handlePasteAnalyze} disabled={uploading || !pasteText.trim()}>分析并入库</button>
        </div>

        {progress && <div className="trope-db-progress">{progress}</div>}
      </div>

      {/* Tab 切换 */}
      <div className="trope-db-tabs">
        <button className={`trope-db-tab ${viewTab === 'stats' ? 'active' : ''}`} onClick={() => setViewTab('stats')}>📊 统计概览</button>
        <button className={`trope-db-tab ${viewTab === 'list' ? 'active' : ''}`} onClick={() => setViewTab('list')}>📋 全部记录 ({entries.length})</button>
      </div>

      {/* 统计概览 */}
      {viewTab === 'stats' && stats && (
        <div className="trope-db-stats">
          <div className="trope-db-stat-header">已分析 <strong>{stats.total}</strong> 篇爆文</div>

          {stats.total > 0 && (
            <>
              <div className="trope-db-stat-section">
                <h3>🏷️ 类型分布</h3>
                <div className="trope-db-tag-cloud">
                  {Object.entries(stats.by_story_type || {}).map(([t, c]) => (
                    <span key={t} className="trope-db-tag type-tag">{t} <b>{c}</b></span>
                  ))}
                </div>
              </div>

              <div className="trope-db-stat-section">
                <h3>✍️ 导语类型分布</h3>
                <div className="trope-db-tag-cloud">
                  {Object.entries(stats.by_intro_type || {}).map(([t, c]) => (
                    <span key={t} className="trope-db-tag intro-tag">{t} <b>{c}</b></span>
                  ))}
                </div>
              </div>

              <div className="trope-db-stat-section">
                <h3>🔥 最热门梗 TOP</h3>
                <div className="trope-db-bar-chart">
                  {(stats.top_tropes || []).map((t, i) => (
                    <div key={i} className="trope-db-bar-row">
                      <span className="trope-db-bar-label">{t.name}</span>
                      <div className="trope-db-bar-track">
                        <div className="trope-db-bar-fill" style={{ width: `${Math.min(100, (t.count / (stats.top_tropes[0]?.count || 1)) * 100)}%` }} />
                      </div>
                      <span className="trope-db-bar-count">{t.count}</span>
                    </div>
                  ))}
                </div>
              </div>

              <div className="trope-db-stat-section">
                <h3>🎯 最常见梗组合</h3>
                <div className="trope-db-combo-list">
                  {(stats.top_combos || []).map((c, i) => (
                    <div key={i} className="trope-db-combo-item">
                      <span className="trope-db-combo-rank">#{i + 1}</span>
                      <span className="trope-db-combo-name">{c.combo}</span>
                      <span className="trope-db-combo-count">× {c.count}</span>
                    </div>
                  ))}
                </div>
              </div>
            </>
          )}

          {stats.total === 0 && (
            <div className="trope-db-empty">还没有分析记录，上传几篇爆文试试吧！</div>
          )}
        </div>
      )}

      {/* 全部记录列表 */}
      {viewTab === 'list' && (
        <div className="trope-db-list">
          {entries.length === 0 && <div className="trope-db-empty">暂无记录</div>}
          {entries.map(e => (
            <div key={e.id} className={`trope-db-entry ${expandedId === e.id ? 'expanded' : ''}`}>
              <div className="trope-db-entry-header" onClick={() => setExpandedId(expandedId === e.id ? null : e.id)}>
                <span className="trope-db-entry-name">{e.filename}</span>
                <span className={`trope-db-entry-type ${e.story_type === '世情文' ? 'shiqing' : 'zhuiqi'}`}>{e.story_type}</span>
                <span className="trope-db-entry-intro-type">{e.intro_type}</span>
                <span className="trope-db-entry-score">⭐ {e.score}</span>
                <span className="trope-db-entry-combo">{e.trope_combination}</span>
                <span className="trope-db-entry-expand">{expandedId === e.id ? '▼' : '▶'}</span>
              </div>
              {expandedId === e.id && (
                <TropeDbEntryDetail id={e.id} onDelete={() => handleDelete(e.id)} />
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}


function TropeDbEntryDetail({ id, onDelete }) {
  const [detail, setDetail] = useState(null);
  useEffect(() => {
    fetch(`/api/trope-db/${id}`).then(r => r.json()).then(setDetail).catch(() => {});
  }, [id]);

  if (!detail) return <div className="trope-db-detail-loading">加载中...</div>;

  return (
    <div className="trope-db-detail">
      <div className="trope-db-detail-section">
        <div className="trope-db-detail-label">导语原文</div>
        <div className="trope-db-detail-text">{detail.intro_text}</div>
      </div>
      {detail.plot_summary && (
        <div className="trope-db-detail-section">
          <div className="trope-db-detail-label">全文剧情摘要</div>
          <div className="trope-db-detail-text">{detail.plot_summary}</div>
        </div>
      )}
      <div className="trope-db-detail-section">
        <div className="trope-db-detail-label">核心冲突</div>
        <div className="trope-db-detail-text">{detail.conflict_type}</div>
      </div>
      {detail.plot_structure && (
        <div className="trope-db-detail-section">
          <div className="trope-db-detail-label">剧情节奏</div>
          <div className="trope-db-detail-text">{detail.plot_structure}</div>
        </div>
      )}
      <div className="trope-db-detail-section">
        <div className="trope-db-detail-label">吸引力分析</div>
        <div className="trope-db-detail-text">{detail.hook_summary}</div>
      </div>
      <div className="trope-db-detail-section">
        <div className="trope-db-detail-label">梗拆解（全文）</div>
        <div className="trope-db-detail-tropes">
          {(detail.tropes || []).map((t, i) => (
            <div key={i} className="trope-db-trope-card">
              <div className="trope-db-trope-name">{t.name}</div>
              {t.category && <div className="trope-db-trope-cat">{t.category}</div>}
              {t.where && <div className="trope-db-trope-where">📍 {t.where}</div>}
              {t.evidence && <div className="trope-db-trope-evidence">「{t.evidence}」</div>}
            </div>
          ))}
        </div>
      </div>
      <button className="btn-danger btn-sm" onClick={onDelete}>🗑 删除此条</button>
    </div>
  );
}


/* ══════════════════════════════════════ 梗库 ══════════════════════════════════════ */

function TropeLibraryPanel({ isActive, provider, apiKey, model, verified }) {
  const [tropes, setTropes] = useState([]);
  const [stats, setStats] = useState(null);
  const [filterType, setFilterType] = useState('');
  const [filterCat, setFilterCat] = useState('');
  const [filterRhythm, setFilterRhythm] = useState('');
  const [searchText, setSearchText] = useState('');
  const [showAdd, setShowAdd] = useState(false);
  const [addForm, setAddForm] = useState({ name: '', category: '', description: '', story_type: '', heat: 3, applicable_relations: '' });
  const [editingHeat, setEditingHeat] = useState(null);
  const [showImport, setShowImport] = useState(false);
  const [importText, setImportText] = useState('');
  const [importImgs, setImportImgs] = useState([]);
  const [importing, setImporting] = useState(false);
  const [importResult, setImportResult] = useState('');
  const imgRef = useRef(null);
  const dropRef = useRef(null);

  const fmtDate = (iso) => { if (!iso) return '-'; const d = new Date(iso); return `${d.getMonth()+1}/${d.getDate()}`; };

  const loadData = useCallback(async () => {
    const params = new URLSearchParams();
    if (filterType) params.set('story_type', filterType);
    if (filterCat) params.set('category', filterCat);
    const [listRes, statsRes] = await Promise.all([
      fetch(`/api/trope-library/list?${params}`),
      fetch('/api/trope-library/stats'),
    ]);
    if (listRes.ok) setTropes((await listRes.json()).tropes || []);
    if (statsRes.ok) setStats(await statsRes.json());
  }, [filterType, filterCat]);

  useEffect(() => { if (isActive) loadData(); }, [isActive, loadData]);

  const handleAdd = async () => {
    if (!addForm.name.trim()) return;
    await fetch('/api/trope-library/add', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...addForm, source: '手动' }),
    });
    setAddForm({ name: '', category: '', description: '', story_type: '', heat: 3, applicable_relations: '' });
    setShowAdd(false);
    loadData();
  };

  const handleDelete = async (id) => {
    if (!window.confirm('确定删除这个梗？')) return;
    await fetch(`/api/trope-library/${id}`, { method: 'DELETE' });
    loadData();
  };

  const handleHeatSave = async (id, newHeat) => {
    const v = Math.max(0, Math.min(5, parseInt(newHeat) || 0));
    await fetch(`/api/trope-library/${id}`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ heat: v }),
    });
    setEditingHeat(null);
    loadData();
  };

  const readFileAsB64 = (file) => new Promise((resolve) => {
    const reader = new FileReader();
    reader.onload = () => resolve({ b64: reader.result.split(',')[1], type: file.type || 'image/png', name: file.name });
    reader.readAsDataURL(file);
  });

  const addImgFiles = async (files) => {
    const imgs = [];
    for (const f of files) {
      if (!f.type.startsWith('image/')) continue;
      imgs.push(await readFileAsB64(f));
    }
    if (imgs.length) setImportImgs(prev => [...prev, ...imgs]);
  };

  const [fillingRel, setFillingRel] = useState(false);
  const handleFillRelations = async () => {
    if (!verified) { alert('请先配置并验证 API Key'); return; }
    setFillingRel(true);
    try {
      const res = await fetch('/api/trope-library/fill-relations', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ provider, api_key: apiKey, model }),
      });
      const data = await res.json();
      if (data.ok) {
        alert(`已补全 ${data.filled} 个梗的人物关系`);
        loadData();
      } else {
        alert(data.error || '补全失败');
      }
    } catch (e) { alert('请求失败：' + e.message); }
    setFillingRel(false);
  };

  const handleSmartImport = async () => {
    if (!verified) { alert('请先配置并验证 API Key'); return; }
    const hasImgs = importImgs.length > 0;
    const hasText = importText.trim().length > 0;
    if (!hasImgs && !hasText) { setImportResult('请上传截图或输入文字'); return; }

    setImporting(true);
    let totalFound = 0, totalAdded = 0;

    if (hasImgs) {
      for (let i = 0; i < importImgs.length; i++) {
        setImportResult(`识别图片 (${i + 1}/${importImgs.length}): ${importImgs[i].name || '图片'}...`);
        try {
          const res = await fetch('/api/trope-library/import-smart', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ image_b64: importImgs[i].b64, media_type: importImgs[i].type, provider, api_key: apiKey, model }),
          });
          const data = await res.json();
          if (res.ok) { totalFound += data.tropes_found || 0; totalAdded += data.new_added || 0; }
        } catch {}
      }
    }

    if (hasText) {
      setImportResult(hasImgs ? `图片完成，正在处理文字...` : '识别并提取中...');
      try {
        const res = await fetch('/api/trope-library/import-smart', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ text: importText, provider, api_key: apiKey, model }),
        });
        const data = await res.json();
        if (res.ok) { totalFound += data.tropes_found || 0; totalAdded += data.new_added || 0; }
      } catch {}
    }

    setImportResult(`完成！共提取 ${totalFound} 个梗，新入库 ${totalAdded} 个（热度 5）`);
    setImportText('');
    setImportImgs([]);
    if (imgRef.current) imgRef.current.value = '';
    loadData();
    setImporting(false);
  };

  const handleImgChange = (e) => { addImgFiles(Array.from(e.target.files || [])); };

  const handleDrop = (e) => { e.preventDefault(); e.stopPropagation(); addImgFiles(Array.from(e.dataTransfer.files || [])); };
  const handleDragOver = (e) => { e.preventDefault(); e.stopPropagation(); };

  const handlePaste = useCallback((e) => {
    if (!showImport) return;
    const items = e.clipboardData?.items;
    if (!items) return;
    const files = [];
    for (const item of items) {
      if (item.type.startsWith('image/')) {
        const f = item.getAsFile();
        if (f) files.push(f);
      }
    }
    if (files.length) { e.preventDefault(); addImgFiles(files); }
  }, [showImport]);

  useEffect(() => {
    document.addEventListener('paste', handlePaste);
    return () => document.removeEventListener('paste', handlePaste);
  }, [handlePaste]);

  const filtered = tropes.filter(t => {
    if (filterRhythm && (t.rhythm || '') !== filterRhythm) return false;
    if (!searchText) return true;
    const s = searchText.toLowerCase();
    return t.name.toLowerCase().includes(s) || (t.description || '').toLowerCase().includes(s) || (t.category || '').toLowerCase().includes(s);
  });

  const categories = stats ? Object.keys(stats.by_category || {}) : [];
  const heatStars = (h) => '★'.repeat(h) + '☆'.repeat(5 - h);

  const now = Date.now();
  const DAY = 86400000;
  const isNew = (t) => t.source !== '预设' && t.source !== '结构分析' && t.collected_at && (now - new Date(t.collected_at).getTime()) < DAY;
  const recentCount = (t) => {
    const c = t.hit_count || 1;
    if (c < 2) return 0;
    if (!t.collected_at) return 0;
    return (now - new Date(t.collected_at).getTime()) < 10 * DAY ? c : 0;
  };

  return (
    <div className="trope-lib-panel">
      <h2>🎭 情节库</h2>
      <p className="trope-lib-desc">
        收录爆文中的打压/好转情节。热度 0-5，AI 创作时优先使用高热度情节。收录超过 7 天且未手动改过热度的自动降为 0。
      </p>

      {stats && (
        <div className="trope-lib-stats-bar">
          <span>共 <b>{stats.total}</b> 个情节</span>
          {Object.entries(stats.by_type || {}).map(([t, c]) => (
            <span key={t} className={`trope-lib-type-badge ${t === '世情文' ? 'shiqing' : t === '追妻文' ? 'zhuiqi' : 'tongyong'}`}>{t} {c}</span>
          ))}
        </div>
      )}

      {/* 工具栏 */}
      <div className="trope-lib-toolbar">
        <input type="text" className="trope-lib-search" placeholder="搜索情节/描述..." value={searchText} onChange={e => setSearchText(e.target.value)} />
        <select className="trope-lib-filter" value={filterType} onChange={e => setFilterType(e.target.value)}>
          <option value="">全部类型</option>
          <option value="世情文">世情文</option>
          <option value="追妻文">追妻文</option>
          <option value="通用">通用</option>
        </select>
        <select className="trope-lib-filter" value={filterCat} onChange={e => setFilterCat(e.target.value)}>
          <option value="">全部分类</option>
          {categories.map(c => <option key={c} value={c}>{c}</option>)}
        </select>
        <select className="trope-lib-filter" value={filterRhythm || ''} onChange={e => setFilterRhythm(e.target.value)}>
          <option value="">全部节奏</option>
          <option value="打压">打压</option>
          <option value="好转">好转</option>
        </select>
        <button className="btn-primary btn-sm" onClick={() => { setShowAdd(!showAdd); setShowImport(false); }}>+ 手动添加</button>
        <button className="btn-primary btn-sm" style={{background: '#f97316'}} onClick={() => { setShowImport(!showImport); setShowAdd(false); }}>📸 截图/文字导入</button>
        <button className="btn-ghost btn-sm" onClick={handleFillRelations} disabled={fillingRel} style={{fontSize: '.78em'}}>{fillingRel ? '补全中...' : '🔗 补全人物关系'}</button>
      </div>

      {/* 手动添加表单 */}
      {showAdd && (
        <div className="trope-lib-add-form">
          <input type="text" placeholder="情节名称 *（如：婆婆当众撕毁嫁妆清单）" value={addForm.name} onChange={e => setAddForm(p => ({...p, name: e.target.value}))} />
          <input type="text" placeholder="关联梗（如：道德绑架、明码标价）" value={addForm.category} onChange={e => setAddForm(p => ({...p, category: e.target.value}))} />
          <textarea placeholder="情节描述/影响" rows={2} value={addForm.description} onChange={e => setAddForm(p => ({...p, description: e.target.value}))} />
          <input type="text" placeholder="适用人物关系（如：夫妻、父母与子女、婆媳）" value={addForm.applicable_relations} onChange={e => setAddForm(p => ({...p, applicable_relations: e.target.value}))} />
          <div className="trope-lib-add-row">
            <select value={addForm.rhythm || ''} onChange={e => setAddForm(p => ({...p, rhythm: e.target.value}))}>
              <option value="">节奏</option>
              <option value="打压">打压</option>
              <option value="好转">好转</option>
            </select>
            <select value={addForm.story_type} onChange={e => setAddForm(p => ({...p, story_type: e.target.value}))}>
              <option value="">适用类型</option>
              <option value="世情文">世情文</option>
              <option value="追妻文">追妻文</option>
              <option value="通用">通用</option>
            </select>
            <label>热度(0-5)</label>
            <input type="number" min={0} max={5} value={addForm.heat} onChange={e => setAddForm(p => ({...p, heat: Math.min(5, Math.max(0, parseInt(e.target.value) || 0))}))} style={{width: 50}} />
            <button className="btn-primary btn-sm" onClick={handleAdd}>确认添加</button>
            <button className="btn-ghost btn-sm" onClick={() => setShowAdd(false)}>取消</button>
          </div>
        </div>
      )}

      {/* 截图/文字智能导入 */}
      {showImport && (
        <div className="trope-lib-add-form" style={{borderColor: '#fdba74', background: '#fff7ed'}}>
          <div style={{fontWeight: 600, marginBottom: 4}}>从小红书截图或文字中提取梗（默认热度 = 5）</div>

          <div className="trope-lib-drop-zone" ref={dropRef}
            onDrop={handleDrop} onDragOver={handleDragOver}
            onClick={() => imgRef.current?.click()}
          >
            <input ref={imgRef} type="file" accept="image/*" multiple onChange={handleImgChange} hidden />
            <div className="trope-lib-drop-text">
              拖拽图片到这里 / 点击选择 / Ctrl+V 粘贴截图
            </div>
            <div className="trope-lib-drop-hint">支持多张图片，每张单独识别</div>
          </div>

          {importImgs.length > 0 && (
            <div className="trope-lib-img-preview">
              {importImgs.map((img, i) => (
                <div key={i} className="trope-lib-img-thumb">
                  <img src={`data:${img.type};base64,${img.b64}`} alt="" />
                  <button className="trope-lib-img-remove" onClick={() => setImportImgs(prev => prev.filter((_, j) => j !== i))}>✕</button>
                </div>
              ))}
              <button className="btn-ghost btn-sm" onClick={() => setImportImgs([])}>清除全部</button>
            </div>
          )}

          <textarea placeholder="或直接粘贴文字内容（梗列表、编辑收文要求、导语片段等），可同时配合图片" rows={3} value={importText} onChange={e => setImportText(e.target.value)} />
          <div className="trope-lib-add-row">
            <button className="btn-primary btn-sm" onClick={handleSmartImport} disabled={importing || (!importText.trim() && !importImgs.length)}>
              {importing ? '提取中...' : `AI 提取并入库${importImgs.length ? ` (${importImgs.length} 张图)` : ''}`}
            </button>
            <button className="btn-ghost btn-sm" onClick={() => setShowImport(false)}>取消</button>
            {importResult && <span style={{fontSize: '.85em', color: '#ea580c'}}>{importResult}</span>}
          </div>
        </div>
      )}

      {/* 情节列表 */}
      <div className="trope-lib-table">
        <div className="trope-lib-thead">
          <span className="trope-lib-col-name">情节</span>
          <span className="trope-lib-col-cat">关联梗</span>
          <span className="trope-lib-col-type">类型</span>
          <span className="trope-lib-col-heat">热度</span>
          <span className="trope-lib-col-desc">描述</span>
          <span className="trope-lib-col-rel">适用关系</span>
          <span className="trope-lib-col-src">来源</span>
          <span className="trope-lib-col-date">收录</span>
          <span className="trope-lib-col-act">操作</span>
        </div>
        {filtered.length === 0 && <div className="trope-lib-empty">无匹配的情节</div>}
        {filtered.map(t => (
          <div key={t.id} className={`trope-lib-row ${t.heat === 0 ? 'dimmed' : ''}`}>
            <span className="trope-lib-col-name trope-lib-name-text">
              {t.rhythm === '打压' ? (
                <span className="trope-lib-rhythm-tag trope-lib-rhythm-down">打压{t.level ? `·${t.level}` : ''}</span>
              ) : t.rhythm === '好转' ? (
                <span className="trope-lib-rhythm-tag trope-lib-rhythm-up">好转</span>
              ) : (
                <span className="trope-lib-rhythm-tag trope-lib-rhythm-trope">梗</span>
              )}
              {t.name}
              {isNew(t) && <span className="trope-lib-badge trope-lib-badge-new">new</span>}
              {recentCount(t) > 0 && <span className="trope-lib-badge trope-lib-badge-count">{recentCount(t)}次</span>}
            </span>
            <span className="trope-lib-col-cat">
              <span className="trope-lib-cat-badge">{t.category}</span>
            </span>
            <span className={`trope-lib-col-type trope-lib-type-label ${t.story_type === '世情文' ? 'shiqing' : t.story_type === '追妻文' ? 'zhuiqi' : ''}`}>
              {t.story_type}
            </span>
            <span className="trope-lib-col-heat">
              {editingHeat === t.id ? (
                <input type="number" min={0} max={5} defaultValue={t.heat} autoFocus className="trope-lib-heat-input"
                  onBlur={e => handleHeatSave(t.id, e.target.value)}
                  onKeyDown={e => { if (e.key === 'Enter') handleHeatSave(t.id, e.target.value); if (e.key === 'Escape') setEditingHeat(null); }}
                />
              ) : (
                <span className={`trope-lib-heat-display ${t.heat >= 4 ? 'hot' : t.heat >= 2 ? 'warm' : ''}`} onClick={() => setEditingHeat(t.id)} title="点击编辑热度">
                  {heatStars(t.heat)}
                </span>
              )}
            </span>
            <span className="trope-lib-col-desc trope-lib-desc-text" title={t.description}>{t.description}</span>
            <span className="trope-lib-col-rel trope-lib-rel-text" title={t.applicable_relations}>{t.applicable_relations}</span>
            <span className="trope-lib-col-src trope-lib-src-text">{t.source}</span>
            <span className="trope-lib-col-date trope-lib-date-text">{fmtDate(t.collected_at)}</span>
            <span className="trope-lib-col-act">
              <button className="btn-danger-mini" onClick={() => handleDelete(t.id)} title="删除">✕</button>
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
