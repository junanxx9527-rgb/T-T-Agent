import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowUp,
  BookOpen,
  Check,
  ChevronRight,
  FileCheck2,
  FilePlus2,
  FileText,
  FolderOpen,
  Languages,
  Library,
  LoaderCircle,
  LockKeyhole,
  KeyRound,
  Menu,
  MessageSquareText,
  Paperclip,
  PanelRight,
  Play,
  Plus,
  Quote,
  RefreshCw,
  Search,
  Settings,
  ShieldCheck,
  Upload,
  Trash2,
  UserRound,
  X,
} from "lucide-react";
import { chooseFile, chooseFolder, openDocument, openPath, rpc } from "./api";
import type {
  AgentEvent,
  AgentQuestion,
  AgentStage,
  Bootstrap,
  ChatResponse,
  ConversationMessage,
  ConversationPayload,
  FormatPayload,
  LanguageCandidate,
  LanguagePayload,
  ModelRequestSummary,
  ResearchPayload,
  WorkspaceKind,
  WorkspacePayload,
  WorkspaceRecord,
} from "./types";

type MainView = "workspace" | "new" | "settings";
type ConversationActionMethod = "agent.planner_approve" | "agent.planner_cancel" | "agent.planner_run" | "agent.tool_execute";

const KIND_LABELS: Record<WorkspaceKind, string> = {
  format: "格式处理",
  research: "文献研究",
  language: "语言检查",
};

const STATE_LABELS: Record<string, string> = {
  awaiting_input: "等待确认",
  ready: "可以执行",
  running: "正在处理",
  stage_review: "等待复核",
  pending_approval: "等待授权",
  approved: "已授权",
  executing: "正在联网",
  reviewing: "逐项复核",
  completed: "已完成",
  completed_with_warnings: "完成，有警告",
  completed_with_pending_items: "完成，有待办",
  needs_attention: "需要检查",
  failed: "执行失败",
  completed_pending_review: "等待人工复核",
  accepted: "已接受",
  rejected: "已退回",
  imported: "已导入候选",
  approval_invalidated: "授权已失效",
  tool_executing: "正在执行工具",
  tool_executed: "工具已执行",
  tool_failed: "工具执行失败",
  cancelled: "已取消",
  superseded: "已被新消息替代",
};

function App() {
  const [bootstrap, setBootstrap] = useState<Bootstrap | null>(null);
  const [workspace, setWorkspace] = useState<WorkspacePayload | null>(null);
  const [conversation, setConversation] = useState<ConversationPayload | null>(null);
  const [chatDraft, setChatDraft] = useState<WorkspaceKind | null>(null);
  const [view, setView] = useState<MainView>("workspace");
  const [newKind, setNewKind] = useState<WorkspaceKind>("format");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const mainScrollRef = useRef<HTMLDivElement>(null);

  const loadBootstrap = async () => {
    const result = await rpc<Bootstrap>("system.bootstrap");
    setBootstrap(result);
    return result;
  };

  const loadConversation = async (projectDir?: string) => {
    const result = await rpc<ConversationPayload>(
      "agent.chat_history",
      projectDir ? { project_dir: projectDir } : {},
    );
    setConversation(result);
    return result;
  };

  useEffect(() => {
    loadBootstrap()
      .then(async (result) => {
        const recent = result.startup_project ?? window.localStorage.getItem("tt-agent.active-project");
        if (!recent) {
          await loadConversation();
          return;
        }
        if (!result.workspaces.some((item) => item.project_dir === recent)) {
          window.localStorage.removeItem("tt-agent.active-project");
          await loadConversation();
          return;
        }
        const restored = await rpc<WorkspacePayload>("workspace.open", {
          project_dir: recent,
        });
        setWorkspace(restored);
        await loadConversation(restored.session.project_dir);
        window.localStorage.setItem("tt-agent.active-project", restored.session.project_dir);
      })
      .catch((reason: Error) => setError(reason.message));
  }, []);

  useEffect(() => {
    const handleNativeError = (event: Event) => {
      setError((event as CustomEvent<string>).detail || "无法打开本地产物。");
    };
    window.addEventListener("tt-agent:native-error", handleNativeError);
    return () => window.removeEventListener("tt-agent:native-error", handleNativeError);
  }, []);

  useEffect(() => {
    const theme = bootstrap?.settings.theme ?? "system";
    document.documentElement.dataset.theme = theme;
  }, [bootstrap?.settings.theme]);

  useEffect(() => {
    const target = mainScrollRef.current;
    if (!target || !conversation?.messages.length) return;
    target.scrollTo({ top: target.scrollHeight, behavior: "smooth" });
  }, [conversation?.messages.length]);

  const run = async <T,>(action: () => Promise<T>): Promise<T | undefined> => {
    setBusy(true);
    setError(null);
    try {
      const result = await action();
      await loadBootstrap();
      return result;
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
      return undefined;
    } finally {
      setBusy(false);
    }
  };

  const openWorkspace = async (projectDir: string) => {
    const result = await run(async () => {
      const opened = await rpc<WorkspacePayload>("workspace.open", { project_dir: projectDir });
      const history = await rpc<ConversationPayload>("agent.chat_history", { project_dir: projectDir });
      return { opened, history };
    });
    if (result) {
      setWorkspace(result.opened);
      setConversation(result.history);
      setChatDraft(null);
      window.localStorage.setItem("tt-agent.active-project", result.opened.session.project_dir);
      setView("workspace");
      setSidebarOpen(false);
    }
  };

  const updateWorkspace = (payload: WorkspacePayload | undefined) => {
    if (payload) setWorkspace(payload);
  };

  const showNew = (kind: WorkspaceKind = "format") => {
    setChatDraft(null);
    setNewKind(kind);
    setView("new");
    setSidebarOpen(false);
  };

  const openChatDraft = (kind: WorkspaceKind) => {
    setChatDraft(kind);
    setView("workspace");
  };

  const activateWorkspace = (payload: WorkspacePayload) => {
    setWorkspace(payload);
    setChatDraft(null);
    void loadConversation(payload.session.project_dir);
    window.localStorage.setItem("tt-agent.active-project", payload.session.project_dir);
    setView("workspace");
  };

  const sendChat = async (content: string, attachments: string[]) => {
    const projectDir = workspace?.session.project_dir;
    const result = await run(() => rpc<ChatResponse>("agent.chat_send", {
      content,
      attachments,
      ...(projectDir ? { project_dir: projectDir } : {}),
    }));
    if (!result) return false;
    setConversation(result.conversation);
    if (result.workspace) setWorkspace(result.workspace);
    const action = result.conversation.messages.at(-1)?.action;
    if (!projectDir && action?.type === "start_task" && action.kind) {
      setChatDraft(action.kind);
    }
    return true;
  };

  const runConversationAction = async (
    method: ConversationActionMethod,
    requestId: string,
  ) => {
    const projectDir = workspace?.session.project_dir;
    const result = await run(() => rpc<ChatResponse>(method, {
      request_id: requestId,
      ...(projectDir ? { project_dir: projectDir } : {}),
    }));
    if (!result) return;
    setConversation(result.conversation);
    if (result.workspace) setWorkspace(result.workspace);
    const action = result.conversation.messages.at(-1)?.action;
    if (!projectDir && action?.type === "start_task" && action.kind) {
      setChatDraft(action.kind);
    }
  };

  if (!bootstrap) {
    return (
      <div className="boot-screen" role="status">
        <div className="brand-mark" aria-hidden="true">TT</div>
        <LoaderCircle className="spin" size={20} />
        <span>正在连接本地工作区</span>
      </div>
    );
  }

  return (
    <div className={`app-shell ${view === "workspace" && workspace ? "has-inspector" : ""}`}>
      <Rail
        view={view}
        onNew={() => showNew()}
        onWorkspace={() => setView("workspace")}
        onSettings={() => setView("settings")}
      />
      <Sidebar
        open={sidebarOpen}
        records={bootstrap.workspaces}
        selected={workspace?.session.project_dir ?? null}
        onClose={() => setSidebarOpen(false)}
        onNew={() => showNew()}
        onOpen={openWorkspace}
        onSettings={() => {
          setView("settings");
          setSidebarOpen(false);
        }}
      />
      <main className="main-column">
        <Topbar
          workspace={workspace}
          view={view}
          busy={busy}
          onMenu={() => setSidebarOpen(true)}
          onRefresh={() => workspace && openWorkspace(workspace.session.project_dir)}
          onInspector={() => setInspectorOpen((value) => !value)}
        />
        {error && (
          <div className="error-banner" role="alert">
            <AlertCircle size={18} />
            <span>{error}</span>
            <button className="icon-button" onClick={() => setError(null)} aria-label="关闭错误">
              <X size={17} />
            </button>
          </div>
        )}
        <div ref={mainScrollRef} className={`main-scroll ${view === "workspace" ? "has-composer" : ""}`}>
          {view === "new" && (
            <NewTask
              bootstrap={bootstrap}
              kind={newKind}
              busy={busy}
              onKind={setNewKind}
              onCreated={(payload) => {
                activateWorkspace(payload);
              }}
              run={run}
            />
          )}
          {view === "settings" && (
            <SettingsView bootstrap={bootstrap} run={run} onUpdated={setBootstrap} />
          )}
          {view === "workspace" && !workspace && (
            <EmptyWorkspace bootstrap={bootstrap} conversation={conversation} draftKind={chatDraft} busy={busy} run={run} onCreated={activateWorkspace} onNew={openChatDraft} onCancelDraft={() => setChatDraft(null)} records={bootstrap.workspaces} onOpen={openWorkspace} onConversationAction={runConversationAction} onSettings={() => setView("settings")} />
          )}
          {view === "workspace" && workspace?.kind === "format" && (
            <FormatWorkspace payload={workspace} editor={bootstrap.settings.editor} busy={busy} run={run} onUpdate={updateWorkspace} />
          )}
          {view === "workspace" && workspace?.kind === "research" && (
            <ResearchWorkspace key={workspace.session.project_dir} bootstrap={bootstrap} payload={workspace} busy={busy} run={run} onUpdate={updateWorkspace} />
          )}
          {view === "workspace" && workspace?.kind === "language" && (
            <LanguageWorkspace key={workspace.session.project_dir} bootstrap={bootstrap} payload={workspace} busy={busy} run={run} onUpdate={updateWorkspace} />
          )}
          {view === "workspace" && workspace && conversation && (
            <ConversationThread conversation={conversation} onTask={openChatDraft} onAction={runConversationAction} onSettings={() => setView("settings")} />
          )}
        </div>
        {view === "workspace" && (
          <AgentComposer key={workspace?.session.project_dir ?? "home"} busy={busy} workspace={workspace} onSend={sendChat} />
        )}
      </main>
      {view === "workspace" && workspace && (
        <Inspector
          workspace={workspace}
          editor={bootstrap.settings.editor}
          open={inspectorOpen}
          onClose={() => setInspectorOpen(false)}
        />
      )}
    </div>
  );
}

function Rail({
  view,
  onNew,
  onWorkspace,
  onSettings,
}: {
  view: MainView;
  onNew: () => void;
  onWorkspace: () => void;
  onSettings: () => void;
}) {
  return (
    <nav className="rail" aria-label="主导航">
      <button className="brand-mark" onClick={onWorkspace} title="T-T Agent" aria-label="T-T Agent 工作区">TT</button>
      <div className="rail-actions">
        <IconNav label="新建任务" active={view === "new"} onClick={onNew}><Plus /></IconNav>
        <IconNav label="工作区" active={view === "workspace"} onClick={onWorkspace}><MessageSquareText /></IconNav>
      </div>
      <div className="rail-bottom">
        <IconNav label="设置" active={view === "settings"} onClick={onSettings}><Settings /></IconNav>
      </div>
    </nav>
  );
}

function IconNav({ label, active, onClick, children }: { label: string; active: boolean; onClick: () => void; children: React.ReactNode }) {
  return <button className={`rail-button ${active ? "active" : ""}`} onClick={onClick} title={label} aria-label={label}>{children}</button>;
}

function Sidebar({ open, records, selected, onClose, onNew, onOpen, onSettings }: {
  open: boolean;
  records: WorkspaceRecord[];
  selected: string | null;
  onClose: () => void;
  onNew: () => void;
  onOpen: (path: string) => void;
  onSettings: () => void;
}) {
  const [query, setQuery] = useState("");
  const filtered = records.filter((item) => `${item.title} ${item.project_dir}`.toLowerCase().includes(query.toLowerCase()));
  return (
    <aside className={`sidebar ${open ? "mobile-open" : ""}`}>
      <div className="sidebar-heading">
        <strong>任务</strong>
        <button className="icon-button mobile-only" onClick={onClose} aria-label="关闭任务栏"><X size={18} /></button>
      </div>
      <button className="primary-button full" onClick={onNew}><Plus size={17} />新建任务</button>
      <label className="search-field">
        <Search size={16} />
        <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索本地任务" aria-label="搜索本地任务" />
      </label>
      <div className="task-list">
        {filtered.map((item) => (
          <button key={item.session_id} className={`task-row ${selected === item.project_dir ? "selected" : ""}`} onClick={() => onOpen(item.project_dir)}>
            <KindIcon kind={item.kind} />
            <span className="task-copy">
              <strong>{item.title}</strong>
              <small>{KIND_LABELS[item.kind]} · {STATE_LABELS[item.state] ?? item.state}</small>
            </span>
            <ChevronRight size={15} />
          </button>
        ))}
        {!filtered.length && <p className="empty-list">没有匹配的本地任务</p>}
      </div>
      <button className="sidebar-settings mobile-only" onClick={onSettings}><Settings size={16} />设置</button>
      <div className="privacy-foot"><LockKeyhole size={15} /><span>本地优先 · 外发逐次授权</span></div>
    </aside>
  );
}

function Topbar({ workspace, view, busy, onMenu, onRefresh, onInspector }: {
  workspace: WorkspacePayload | null;
  view: MainView;
  busy: boolean;
  onMenu: () => void;
  onRefresh: () => void;
  onInspector: () => void;
}) {
  const title = view === "settings" ? "设置" : view === "new" ? "新建任务" : workspace ? workspaceTitle(workspace) : "工作区";
  return (
    <header className="topbar">
      <button className="icon-button mobile-only" onClick={onMenu} aria-label="打开任务栏"><Menu size={19} /></button>
      <div className="topbar-title"><strong>{title}</strong>{workspace && view === "workspace" && <span className={`state-dot state-${workspace.session.state}`}><i />{STATE_LABELS[workspace.session.state] ?? workspace.session.state}</span>}</div>
      <div className="topbar-actions">
        {busy && <LoaderCircle className="spin" size={17} aria-label="正在处理" />}
        {workspace && view === "workspace" && <button className="icon-button" onClick={onRefresh} title="刷新" aria-label="刷新"><RefreshCw size={17} /></button>}
        {workspace && view === "workspace" && <button className="icon-button inspector-toggle" onClick={onInspector} title="产物与详情" aria-label="产物与详情"><PanelRight size={18} /></button>}
      </div>
    </header>
  );
}

function EmptyWorkspace({ bootstrap, conversation, draftKind, busy, run, onCreated, onNew, onCancelDraft, records, onOpen, onConversationAction, onSettings }: { bootstrap: Bootstrap; conversation: ConversationPayload | null; draftKind: WorkspaceKind | null; busy: boolean; run: <T>(action: () => Promise<T>) => Promise<T | undefined>; onCreated: (payload: WorkspacePayload) => void; onNew: (kind: WorkspaceKind) => void; onCancelDraft: () => void; records: WorkspaceRecord[]; onOpen: (path: string) => void; onConversationAction: (method: ConversationActionMethod, requestId: string) => Promise<void>; onSettings: () => void }) {
  const messages = conversation?.messages ?? [];
  const latestAssistant = messages.at(-1);
  const draftMatchesLatest = latestAssistant?.role === "assistant" && (
    latestAssistant.action?.kind === draftKind
    || draftKind !== null && latestAssistant.action?.type === "choose_task" && latestAssistant.action.kinds?.includes(draftKind)
  );
  const recentUsers = [...messages.slice(0, -1)].reverse().filter((item) => item.role === "user");
  const latestUser = draftMatchesLatest
    ? recentUsers.find((item) => item.attachments.length > 0) ?? recentUsers[0] ?? null
    : null;
  return (
    <section className="empty-workspace">
      <div className="empty-heading"><span className="agent-seal"><FileCheck2 /></span><div><h1>T-T Agent</h1><p>学术任务工作区</p></div></div>
      <ConversationThread conversation={conversation} onTask={onNew} onAction={onConversationAction} onSettings={onSettings} home />
      {draftKind && <ChatTaskDraft key={`${draftKind}-${latestUser?.id ?? "new"}`} bootstrap={bootstrap} kind={draftKind} context={latestUser} busy={busy} run={run} onCreated={onCreated} onCancel={onCancelDraft} />}
      {!draftKind && <div className="task-choices">
        <TaskChoice icon={<FileText />} title="格式处理" detail="DOCX 检查、分阶段修复与 PDF 复核" onClick={() => onNew("format")} />
        <TaskChoice icon={<Library />} title="文献研究" detail="公开元数据、本地全文证据与综述审批" onClick={() => onNew("research")} />
        <TaskChoice icon={<Languages />} title="语言检查" detail="错字、术语与段落级模型候选" onClick={() => onNew("language")} />
      </div>}
      {records.length > 0 && <div className="recent-strip"><span>最近</span>{records.slice(0, 3).map((item) => <button key={item.session_id} onClick={() => onOpen(item.project_dir)}>{item.title}<ChevronRight size={14} /></button>)}</div>}
    </section>
  );
}

function ChatTaskDraft({ bootstrap, kind, context, busy, run, onCreated, onCancel }: { bootstrap: Bootstrap; kind: WorkspaceKind; context: ConversationMessage | null; busy: boolean; run: <T>(action: () => Promise<T>) => Promise<T | undefined>; onCreated: (payload: WorkspacePayload) => void; onCancel: () => void }) {
  const attachments = context?.attachments ?? [];
  const documents = attachments.filter((path) => path.toLowerCase().endsWith(".docx"));
  const requirement = attachments.find((path) => /\.(txt|md|pdf)$/i.test(path));
  const rules = attachments.find((path) => path.toLowerCase().endsWith(".json"));
  const source = requirement ?? rules ?? documents[1] ?? "";
  const sourceKind = requirement ? "requirements" : rules ? "rules" : documents[1] ? "reference" : "requirements";
  return <section className="chat-task-draft"><div className="chat-draft-heading"><span className="chat-avatar">TT</span><div><strong>准备{KIND_LABELS[kind]}</strong><p>确认本地材料和输出位置后，我会开始执行。</p></div><button className="icon-button" onClick={onCancel} title="收起任务卡" aria-label="收起任务卡"><X size={17} /></button></div>{kind === "format" && <FormatCreateForm bootstrap={bootstrap} busy={busy} run={run} onCreated={onCreated} initialDocument={documents[0]} initialSource={source} initialSourceKind={sourceKind} />}{kind === "research" && <ResearchCreateForm bootstrap={bootstrap} busy={busy} run={run} onCreated={onCreated} initialIdea={context?.content} />}{kind === "language" && <LanguageCreateForm busy={busy} run={run} onCreated={onCreated} initialDocument={documents[0]} initialGlossary={rules} />}</section>;
}

function ConversationThread({ conversation, onTask, onAction, onSettings, home = false }: { conversation: ConversationPayload | null; onTask: (kind: WorkspaceKind) => void; onAction: (method: ConversationActionMethod, requestId: string) => Promise<void>; onSettings: () => void; home?: boolean }) {
  const messages = conversation?.messages ?? [];
  const planners = new Map((conversation?.planner_requests ?? []).map((item) => [item.id, item]));
  const visible = messages.length ? messages : home ? [{
    id: "local-greeting",
    role: "assistant" as const,
    content: "告诉我你想完成什么。我会先理解任务，再调用格式、文献或语言工具执行。",
    attachments: [],
    action: null,
    created_at: "",
  }] : [];
  if (!visible.length) return null;
  return <section className={`chat-thread ${home ? "chat-thread-home" : ""}`} aria-label="与 TT 的对话">{visible.map((message) => {
    const request = message.action?.request_id ? planners.get(message.action.request_id) : null;
    return <article key={message.id} className={`chat-message chat-${message.role}`}>
      <span className="chat-avatar" aria-hidden="true">{message.role === "assistant" ? "TT" : <UserRound size={16} />}</span>
      <div className="chat-body">
        <p>{message.content}</p>
        {message.attachments.length > 0 && <div className="message-attachments">{message.attachments.map((path) => <span key={path} title={path}><FileText size={13} />{fileName(path)}</span>)}</div>}
        {message.action?.type === "start_task" && message.action.kind && <button className="secondary-button compact message-action" onClick={() => onTask(message.action!.kind!)}><Plus size={15} />开始{KIND_LABELS[message.action.kind]}</button>}
        {message.action?.type === "choose_task" && message.action.kinds && <div className="inline-actions message-action">{message.action.kinds.map((kind) => <button key={kind} className="secondary-button compact" onClick={() => onTask(kind)}>{KIND_LABELS[kind]}</button>)}</div>}
        {message.action?.type === "configure_model" && <button className="secondary-button compact message-action" onClick={onSettings}><Settings size={15} />配置对话模型</button>}
        {message.action?.type === "planner_approval" && request && <PlannerApprovalCard request={request} onAction={onAction} />}
        {message.action?.type === "tool_proposal" && request && <ToolProposalCard request={request} onAction={onAction} />}
      </div>
    </article>;
  })}</section>;
}

function PlannerApprovalCard({ request, onAction }: { request: ConversationPayload["planner_requests"][number]; onAction: (method: ConversationActionMethod, requestId: string) => Promise<void> }) {
  const pending = request.status === "pending_approval";
  const approved = request.status === "approved";
  return <div className="planner-card">
    <div className="planner-card-heading"><span><ShieldCheck size={15} />模型理解请求</span><small>{request.provider} · {request.model}</small></div>
    <div className="planner-meta"><span>{request.content_character_count} 字符</span><span>仅对话文字、附件名与工作区状态</span><span className={request.input_integrity === "verified" ? "integrity-ok" : "integrity-bad"}>{request.input_integrity === "verified" ? "哈希已核验" : "内容已变化"}</span></div>
    <details><summary>查看将发送的精确用户数据</summary><pre>{request.input_content}</pre></details>
    {request.error && <p className="planner-error">{request.error}</p>}
    <div className="planner-actions">
      {pending && <button className="primary-button compact" disabled={request.input_integrity !== "verified"} onClick={() => void onAction("agent.planner_approve", request.id)}><ShieldCheck size={15} />批准本次理解</button>}
      {approved && <button className="primary-button compact" onClick={() => void onAction("agent.planner_run", request.id)}><Play size={15} />发送并理解</button>}
      {(pending || approved) && <button className="text-button compact" onClick={() => void onAction("agent.planner_cancel", request.id)}>取消</button>}
      {!pending && !approved && <span className="request-status">{STATE_LABELS[request.status] ?? request.status}</span>}
    </div>
  </div>;
}

function ToolProposalCard({ request, onAction }: { request: ConversationPayload["planner_requests"][number]; onAction: (method: ConversationActionMethod, requestId: string) => Promise<void> }) {
  const tool = request.plan?.tool_call;
  if (!tool || tool.name === "none") return null;
  const detail = toolProposalDetail(tool);
  const executable = request.status === "completed" || request.status === "tool_failed";
  return <div className="tool-proposal">
    <div><span className="tool-icon"><Play size={15} /></span><span><strong>{toolLabel(tool.name)}</strong><small>{detail}</small></span></div>
    {executable ? <button className="secondary-button compact" onClick={() => void onAction("agent.tool_execute", request.id)}><Check size={15} />确认执行</button> : <span className="request-status">{STATE_LABELS[request.status] ?? request.status}</span>}
  </div>;
}

function AgentComposer({ busy, workspace, onSend }: { busy: boolean; workspace: WorkspacePayload | null; onSend: (content: string, attachments: string[]) => Promise<boolean> }) {
  const [content, setContent] = useState("");
  const [attachments, setAttachments] = useState<string[]>([]);
  const attach = async () => {
    const path = await chooseFile("file");
    if (path) setAttachments((items) => items.includes(path) ? items : [...items, path].slice(0, 8));
  };
  const submit = async () => {
    if (!content.trim() || busy) return;
    const sent = await onSend(content, attachments);
    if (sent) {
      setContent("");
      setAttachments([]);
    }
  };
  return <div className="agent-composer-wrap"><div className="agent-composer">{attachments.length > 0 && <div className="composer-attachments">{attachments.map((path) => <span key={path} title={path}><FileText size={13} />{fileName(path)}<button type="button" onClick={() => setAttachments((items) => items.filter((item) => item !== path))} aria-label={`移除 ${fileName(path)}`}><X size={13} /></button></span>)}</div>}<textarea rows={1} value={content} onChange={(event) => setContent(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); void submit(); } }} placeholder={workspace ? "告诉 TT 接下来要做什么" : "描述你的学术任务"} aria-label="给 TT 发送消息" /><div className="composer-actions"><button type="button" className="icon-button" onClick={attach} disabled={busy || attachments.length >= 8} title="添加本地材料" aria-label="添加本地材料"><Paperclip size={18} /></button><span><LockKeyhole size={13} />默认本地 · 外发前确认</span><button type="button" className="send-button" onClick={() => void submit()} disabled={busy || !content.trim()} title="发送" aria-label="发送消息">{busy ? <LoaderCircle className="spin" size={17} /> : <ArrowUp size={18} />}</button></div></div></div>;
}

function TaskChoice({ icon, title, detail, onClick }: { icon: React.ReactNode; title: string; detail: string; onClick: () => void }) {
  return <button className="task-choice" onClick={onClick}><span>{icon}</span><strong>{title}</strong><small>{detail}</small><ChevronRight size={17} /></button>;
}

function NewTask({ bootstrap, kind, busy, onKind, onCreated, run }: {
  bootstrap: Bootstrap;
  kind: WorkspaceKind;
  busy: boolean;
  onKind: (kind: WorkspaceKind) => void;
  onCreated: (payload: WorkspacePayload) => void;
  run: <T>(action: () => Promise<T>) => Promise<T | undefined>;
}) {
  return (
    <section className="new-task-page">
      <div className="page-heading"><h1>新建任务</h1><p>{KIND_LABELS[kind]}</p></div>
      <div className="segmented" role="tablist" aria-label="任务类型">
        {(["format", "research", "language"] as WorkspaceKind[]).map((item) => <button key={item} className={kind === item ? "active" : ""} onClick={() => onKind(item)} role="tab" aria-selected={kind === item}><KindIcon kind={item} />{KIND_LABELS[item]}</button>)}
      </div>
      {kind === "format" && <FormatCreateForm bootstrap={bootstrap} busy={busy} run={run} onCreated={onCreated} />}
      {kind === "research" && <ResearchCreateForm bootstrap={bootstrap} busy={busy} run={run} onCreated={onCreated} />}
      {kind === "language" && <LanguageCreateForm busy={busy} run={run} onCreated={onCreated} />}
    </section>
  );
}

function FormatCreateForm({ bootstrap, busy, run, onCreated, initialDocument = "", initialSource = "", initialSourceKind = "requirements" }: { bootstrap: Bootstrap; busy: boolean; run: <T>(action: () => Promise<T>) => Promise<T | undefined>; onCreated: (payload: WorkspacePayload) => void; initialDocument?: string; initialSource?: string; initialSourceKind?: string }) {
  const [document, setDocument] = useState(initialDocument);
  const [project, setProject] = useState("");
  const [sourceKind, setSourceKind] = useState(initialSourceKind);
  const [source, setSource] = useState(initialSource);
  const [pdf, setPdf] = useState(true);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const result = await run(() => rpc<FormatPayload>("format.create", { document, project_dir: project, source_kind: sourceKind, source_path: source, export_pdf: pdf }));
    if (result) onCreated(result);
  };
  return <form className="task-form" onSubmit={submit}>
    <PathField label="论文 DOCX" value={document} onChange={setDocument} kind="docx" required />
    <div className="form-row"><label><span>规范来源</span><select value={sourceKind} onChange={(event) => { setSourceKind(event.target.value); setSource(""); }}><option value="requirements">文字规范</option><option value="reference">参考 DOCX</option><option value="template">期刊模板</option><option value="rules">规则包</option><option value="memory">已确认规则</option></select></label>{sourceKind === "template" ? <label><span>期刊模板</span><select value={source} onChange={(event) => setSource(event.target.value)} required><option value="">请选择</option>{bootstrap.templates.map((item) => <option key={item.id} value={item.id}>{item.publication} · {item.version} · {item.coverage === "partial" ? "部分覆盖" : "完整"}</option>)}</select></label> : sourceKind === "memory" ? <label><span>已确认规则</span><select value={source} onChange={(event) => setSource(event.target.value)} required><option value="">请选择</option>{bootstrap.private_rules.map((item) => <option key={item.key} value={item.key}>{item.name} · {item.version}</option>)}</select></label> : <PathField label="模板或规范" value={source} onChange={setSource} kind={sourceKind} required />}</div>
    <PathField label="新项目文件夹" value={project} onChange={setProject} folder required />
    <label className="check-row"><input type="checkbox" checked={pdf} onChange={(event) => setPdf(event.target.checked)} /><span>完成后生成 PDF</span></label>
    <div className="form-actions"><button className="primary-button" disabled={busy || !document || !project || !source}><FilePlus2 size={17} />分析文档</button></div>
  </form>;
}

function ResearchCreateForm({ bootstrap, busy, run, onCreated, initialIdea = "" }: { bootstrap: Bootstrap; busy: boolean; run: <T>(action: () => Promise<T>) => Promise<T | undefined>; onCreated: (payload: WorkspacePayload) => void; initialIdea?: string }) {
  const [idea, setIdea] = useState(initialIdea);
  const [project, setProject] = useState("");
  const [providers, setProviders] = useState(["crossref", "semantic-scholar", "pubmed"]);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const result = await run(() => rpc<ResearchPayload>("research.create", { idea, project_dir: project, providers, limit: 20 }));
    if (result) onCreated(result);
  };
  return <form className="task-form" onSubmit={submit}>
    <label><span>选题或研究问题</span><textarea value={idea} onChange={(event) => setIdea(event.target.value)} rows={4} required /></label>
    <fieldset><legend>公开元数据来源</legend><div className="provider-grid">{bootstrap.research_providers.map((provider) => <label className="check-row" key={provider}><input type="checkbox" checked={providers.includes(provider)} onChange={(event) => setProviders((items) => event.target.checked ? [...items, provider] : items.filter((item) => item !== provider))} /><span>{provider}</span></label>)}</div></fieldset>
    <PathField label="新项目文件夹" value={project} onChange={setProject} folder required />
    <div className="form-actions"><span className="scope-note"><LockKeyhole size={15} />此步骤只在本地生成查询预览</span><button className="primary-button" disabled={busy || !idea || !project || providers.length === 0}><Search size={17} />准备检索</button></div>
  </form>;
}

function LanguageCreateForm({ busy, run, onCreated, initialDocument = "", initialGlossary = "" }: { busy: boolean; run: <T>(action: () => Promise<T>) => Promise<T | undefined>; onCreated: (payload: WorkspacePayload) => void; initialDocument?: string; initialGlossary?: string }) {
  const [document, setDocument] = useState(initialDocument);
  const [project, setProject] = useState("");
  const [glossary, setGlossary] = useState(initialGlossary);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const result = await run(() => rpc<LanguagePayload>("language.create", { document, project_dir: project, glossary: glossary || null }));
    if (result) onCreated(result);
  };
  return <form className="task-form" onSubmit={submit}>
    <PathField label="论文 DOCX" value={document} onChange={setDocument} kind="docx" required />
    <PathField label="术语表 JSON（可选）" value={glossary} onChange={setGlossary} kind="json" />
    <PathField label="新项目文件夹" value={project} onChange={setProject} folder required />
    <div className="form-actions"><button className="primary-button" disabled={busy || !document || !project}><Languages size={17} />生成候选</button></div>
  </form>;
}

function PathField({ label, value, onChange, kind = "file", folder = false, required = false }: { label: string; value: string; onChange: (value: string) => void; kind?: string; folder?: boolean; required?: boolean }) {
  const browse = async () => {
    const selected = folder ? await chooseFolder() : await chooseFile(kind);
    if (selected) onChange(selected);
  };
  return <label><span>{label}</span><div className="path-input"><input value={value} onChange={(event) => onChange(event.target.value)} required={required} /><button type="button" className="icon-button" onClick={browse} title="浏览" aria-label={`浏览${label}`}><FolderOpen size={17} /></button></div></label>;
}

function FormatWorkspace({ payload, editor, busy, run, onUpdate }: { payload: FormatPayload; editor: string; busy: boolean; run: <T>(action: () => Promise<T>) => Promise<T | undefined>; onUpdate: (payload: WorkspacePayload | undefined) => void }) {
  const session = payload.session;
  const pending = session.questions.find((item) => item.answer === null);
  const reviewStage = session.stages.find((item) => item.status === "awaiting_review");
  const action = async (method: string, params: Record<string, unknown> = {}) => onUpdate(await run(() => rpc<FormatPayload>(method, { project_dir: session.project_dir, ...params })));
  return <section className="workspace-view">
    <TimelineIntro icon={<FileText />} title="格式任务" subtitle={session.original_document} privacy="论文正文保持本地" />
    <div className="timeline">
      {session.events.slice(-16).map((event, index) => <EventItem key={`${event.created_at}-${index}`} event={event} />)}
      {pending && <QuestionItem question={pending} busy={busy} onAnswer={(value) => action("format.answer", { question_id: pending.id, value })} />}
      {reviewStage && <StageReviewItem stage={reviewStage} busy={busy} onOpen={(path) => openArtifact(path, editor)} onReview={(accepted, note) => action("format.review", { accepted, note })} />}
      {!pending && !reviewStage && !session.state.startsWith("completed") && <div className="assistant-action"><span className="avatar">TT</span><div><strong>下一阶段已就绪</strong><p>执行后将生成独立中间稿与审计，并停下等待复核。</p><button className="primary-button" disabled={busy} onClick={() => action("format.next")}><Play size={16} />执行下一阶段</button></div></div>}
      {session.state.startsWith("completed") && <CompletionItem title="格式处理完成" paths={[session.final_document, session.final_pdf, session.final_report]} editor={editor} />}
    </div>
  </section>;
}

type EvidenceSearchPayload = {
  search: { id: string; candidate_count: number; report_file: string };
  evidence: {
    query: string;
    candidates: Array<{
      evidence_id: string;
      document_title: string;
      locator_type: string;
      locator_value: string;
      text: string;
      score: number;
    }>;
  };
};

function ResearchWorkspace({ bootstrap, payload, busy, run, onUpdate }: { bootstrap: Bootstrap; payload: ResearchPayload; busy: boolean; run: <T>(action: () => Promise<T>) => Promise<T | undefined>; onUpdate: (payload: WorkspacePayload | undefined) => void }) {
  const session = payload.session;
  const restoredSynthesis = payload.synthesis_requests[0] ?? null;
  const restoredEvidenceId = restoredSynthesis?.evidence_search_id ?? payload.evidence_searches[0]?.id;
  const [evidenceQuery, setEvidenceQuery] = useState(payload.evidence_searches[0]?.query ?? session.idea);
  const [evidence, setEvidence] = useState<EvidenceSearchPayload | null>(null);
  const [synthesis, setSynthesis] = useState<ModelRequestSummary | null>(restoredSynthesis);
  const [restoreError, setRestoreError] = useState<string | null>(null);
  const [model, setModel] = useState(bootstrap.settings.default_model ?? "");
  const [provider, setProvider] = useState(bootstrap.settings.default_model_provider ?? "openai");
  useEffect(() => {
    if (!restoredEvidenceId) return;
    let active = true;
    rpc<EvidenceSearchPayload>("research.evidence_open", {
      project_dir: session.project_dir,
      evidence_search_id: restoredEvidenceId,
    }).then((result) => {
      if (active) {
        setEvidence(result);
        setEvidenceQuery(result.evidence.query);
      }
    }).catch((reason: Error) => {
      if (active) setRestoreError(reason.message);
    });
    return () => { active = false; };
  }, [restoredEvidenceId, session.project_dir]);
  const action = async (method: string) => onUpdate(await run(() => rpc<ResearchPayload>(method, { project_dir: session.project_dir })));
  const importRis = async () => {
    const source = await chooseFile("ris");
    if (!source) return;
    onUpdate(await run(() => rpc<ResearchPayload>("research.import_ris", { project_dir: session.project_dir, source_file: source, source_label: "user-ris" })));
  };
  const addDocument = async () => {
    const source = await chooseFile("reading");
    if (!source) return;
    const result = await run(() => rpc("research.add_document", { project_dir: session.project_dir, source_file: source }));
    if (result) onUpdate(await run(() => rpc<ResearchPayload>("research.open", { project_dir: session.project_dir })));
  };
  const searchEvidence = async () => {
    const result = await run(() => rpc<EvidenceSearchPayload>("research.search_evidence", { project_dir: session.project_dir, query: evidenceQuery, limit: 12 }));
    if (result) {
      setEvidence(result);
      setSynthesis(null);
      setRestoreError(null);
    }
  };
  const prepareSynthesis = async () => {
    if (!evidence || !model) return;
    const result = await run(() => rpc<ModelRequestSummary>("research.synthesis_prepare", {
      project_dir: session.project_dir,
      evidence_search_id: evidence.search.id,
      provider,
      model,
      endpoint: provider === "responses-compatible" ? bootstrap.settings.compatible_endpoint : null,
      max_evidence: 8,
    }));
    if (result) setSynthesis(result);
  };
  const synthesisAction = async (method: string, extra: Record<string, unknown> = {}) => {
    if (!synthesis) return;
    const result = await run(() => rpc<ModelRequestSummary>(method, { project_dir: session.project_dir, request_id: synthesis.id, ...extra }));
    if (result) setSynthesis(result);
  };
  return <section className="workspace-view">
    <TimelineIntro icon={<BookOpen />} title="文献研究" subtitle={session.idea} privacy={session.state === "approved" || session.state === "executing" ? "查询文本已获一次执行授权" : "尚未授权联网"} />
    <div className="timeline">
      <div className="assistant-action"><span className="avatar">TT</span><div><strong>查询预览</strong><div className="query-list">{session.queries.map((query) => <code key={query}>{query}</code>)}</div><p>{session.providers.join(" · ")} · 每来源最多 {session.limit_per_provider} 条</p>{session.state === "pending_approval" && <button className="primary-button" disabled={busy} onClick={() => action("research.approve")}><ShieldCheck size={16} />批准本次查询</button>}{session.state === "approved" && <button className="primary-button" disabled={busy} onClick={() => action("research.run")}><Search size={16} />执行已批准检索</button>}</div></div>
      {(session.state === "completed" || session.state === "completed_with_warnings") && <div className="result-summary"><span className="avatar success"><Check /></span><div><strong>检索完成</strong><p>合并去重后 {session.result_count} 条记录，本地全文 {payload.documents.length} 份。</p>{session.report_file && <button className="secondary-button" onClick={() => openPath(session.report_file!)}><FileText size={16} />打开报告</button>}</div></div>}
      {(session.error || restoreError) && <div className="timeline-warning"><AlertCircle size={18} /><span>{session.error ?? restoreError}</span></div>}
    </div>
    <div className="research-toolbar">
      <button className="secondary-button" disabled={busy} onClick={importRis}><Upload size={16} />导入 RIS</button>
      <button className="secondary-button" disabled={busy} onClick={addDocument}><FilePlus2 size={16} />添加本地全文</button>
      <span>{payload.documents.length} 份全文</span>
    </div>
    {payload.results.length > 0 && <section className="research-section"><div className="section-heading"><h2>检索结果</h2><span>{payload.results.length} 条</span></div><div className="paper-list">{payload.results.slice(0, 20).map((work) => <article key={work.id}><div className="paper-year">{work.year ?? "—"}</div><div><h3>{work.title}</h3><p>{work.authors.slice(0, 4).join("、") || "作者未知"}{work.venue ? ` · ${work.venue}` : ""}</p>{work.abstract && <small>{work.abstract}</small>}</div></article>)}</div></section>}
    <section className="research-section"><div className="section-heading"><h2>全文证据</h2><span>只检索已导入的本地 PDF/DOCX</span></div><div className="evidence-search"><input value={evidenceQuery} onChange={(event) => setEvidenceQuery(event.target.value)} aria-label="证据检索问题" /><button className="primary-button" disabled={busy || !evidenceQuery || payload.documents.length === 0} onClick={searchEvidence}><Search size={16} />检索证据</button></div>{evidence && (evidence.evidence.candidates.length ? <div className="evidence-list">{evidence.evidence.candidates.map((item) => <article key={item.evidence_id}><div className="evidence-meta"><strong>{item.document_title}</strong><span>{item.locator_value}</span></div><p>{item.text}</p><code>{item.evidence_id}</code></article>)}</div> : <p className="empty-list">本地全文中没有匹配证据</p>)}</section>
    {evidence && evidence.evidence.candidates.length > 0 && <section className="research-section"><div className="section-heading"><h2>证据综述</h2><span>仅发送所选证据片段</span></div><div className="model-config"><select value={provider} onChange={(event) => setProvider(event.target.value)} aria-label="综述模型提供方"><option value="openai">OpenAI</option><option value="responses-compatible">Responses 兼容接口</option></select><input value={model} onChange={(event) => setModel(event.target.value)} placeholder="模型名称" aria-label="综述模型名称" /><button className="secondary-button" disabled={busy || !model || !!synthesis} onClick={prepareSynthesis}><Quote size={16} />准备综述</button></div>{synthesis && <ModelApproval request={synthesis} busy={busy} onApprove={() => synthesisAction("research.synthesis_approve")} onRun={() => synthesisAction("research.synthesis_run")} onAccept={(accepted) => synthesisAction("research.synthesis_review", { accepted })} onNew={() => setSynthesis(null)} />}</section>}
  </section>;
}

function LanguageWorkspace({ bootstrap, payload, busy, run, onUpdate }: { bootstrap: Bootstrap; payload: LanguagePayload; busy: boolean; run: <T>(action: () => Promise<T>) => Promise<T | undefined>; onUpdate: (payload: WorkspacePayload | undefined) => void }) {
  const session = payload.session;
  const pending = session.candidates.filter((item) => item.decision === null);
  const restoredModelRequest = payload.model_requests[0] ?? null;
  const [paragraphs, setParagraphs] = useState<Array<{ key: string; location: string; text: string }> | null>(null);
  const [selected, setSelected] = useState<string[]>(restoredModelRequest?.paragraph_keys ?? []);
  const [modelRequest, setModelRequest] = useState<ModelRequestSummary | null>(restoredModelRequest);
  const [restoreError, setRestoreError] = useState<string | null>(null);
  const [model, setModel] = useState(bootstrap.settings.default_model ?? "");
  const [provider, setProvider] = useState(bootstrap.settings.default_model_provider ?? "openai");
  useEffect(() => {
    if (!restoredModelRequest) return;
    let active = true;
    rpc<{ paragraphs: Array<{ key: string; location: string; text: string }> }>("language.paragraphs", {
      project_dir: session.project_dir,
    }).then((result) => {
      if (active) setParagraphs(result.paragraphs);
    }).catch((reason: Error) => {
      if (active) setRestoreError(reason.message);
    });
    return () => { active = false; };
  }, [restoredModelRequest?.id, session.project_dir]);
  const decide = async (candidate: LanguageCandidate, decision: string) => onUpdate(await run(() => rpc<LanguagePayload>("language.decide", { project_dir: session.project_dir, candidate_id: candidate.id, decision })));
  const apply = async () => onUpdate(await run(() => rpc<LanguagePayload>("language.apply", { project_dir: session.project_dir })));
  const openModelReview = async () => {
    const result = await run(() => rpc<{ paragraphs: Array<{ key: string; location: string; text: string }> }>("language.paragraphs", { project_dir: session.project_dir }));
    if (result) setParagraphs(result.paragraphs);
  };
  const prepareModel = async () => {
    const result = await run(() => rpc<ModelRequestSummary>("language.model_prepare", {
      project_dir: session.project_dir,
      paragraph_keys: selected,
      provider,
      model,
      endpoint: provider === "responses-compatible" ? bootstrap.settings.compatible_endpoint : null,
    }));
    if (result) setModelRequest(result);
  };
  const modelAction = async (method: string) => {
    if (!modelRequest) return;
    if (method === "language.model_import") {
      const result = await run(() => rpc<{ request: ModelRequestSummary; language: LanguagePayload }>(method, { project_dir: session.project_dir, request_id: modelRequest.id }));
      if (result) {
        setModelRequest(result.request);
        onUpdate(result.language);
      }
      return;
    }
    const result = await run(() => rpc<ModelRequestSummary>(method, { project_dir: session.project_dir, request_id: modelRequest.id }));
    if (result) setModelRequest(result);
  };
  return <section className="workspace-view">
    <TimelineIntro icon={<Languages />} title="语言检查" subtitle={session.source_document} privacy="本地规则不调用模型" />
    <div className="candidate-header"><strong>{pending.length ? `${pending.length} 项待决定` : "候选已处理"}</strong><div><span>全部候选 {session.candidates.length}</span><button className="secondary-button compact" disabled={busy || session.state === "completed"} onClick={openModelReview}><Quote size={15} />段落模型检查</button></div></div>
    {restoreError && <div className="timeline-warning"><AlertCircle size={18} /><span>{restoreError}</span></div>}
    {paragraphs && <section className="language-model-panel"><div className="section-heading"><h2>选择发送段落</h2><span>{selected.length} / 50</span></div><div className="paragraph-list">{paragraphs.map((paragraph) => <label key={paragraph.key}><input type="checkbox" checked={selected.includes(paragraph.key)} disabled={!!modelRequest || (!selected.includes(paragraph.key) && selected.length >= 50)} onChange={(event) => setSelected((items) => event.target.checked ? [...items, paragraph.key] : items.filter((key) => key !== paragraph.key))} /><span><strong>{paragraph.location}</strong><small>{paragraph.text}</small></span></label>)}</div><div className="model-config"><select value={provider} disabled={!!modelRequest} onChange={(event) => setProvider(event.target.value)} aria-label="语言模型提供方"><option value="openai">OpenAI</option><option value="responses-compatible">Responses 兼容接口</option></select><input value={model} disabled={!!modelRequest} onChange={(event) => setModel(event.target.value)} placeholder="模型名称" aria-label="语言模型名称" /><button className="secondary-button" disabled={busy || !model || selected.length === 0 || !!modelRequest} onClick={prepareModel}><FileCheck2 size={16} />准备模型检查</button></div>{modelRequest && <ModelApproval request={modelRequest} busy={busy} onApprove={() => modelAction("language.model_approve")} onRun={() => modelAction("language.model_run")} onImport={() => modelAction("language.model_import")} onNew={() => { setModelRequest(null); setSelected([]); }} />}</section>}
    <div className="candidate-list">{session.candidates.map((candidate) => <CandidateRow key={candidate.id} candidate={candidate} disabled={busy} onDecide={(decision) => decide(candidate, decision)} />)}</div>
    {!pending.length && session.state !== "completed" && <div className="sticky-action"><button className="primary-button" disabled={busy} onClick={apply}><FileCheck2 size={17} />生成语言检查稿</button></div>}
    {session.state === "completed" && <CompletionItem title="语言检查完成" paths={[session.output_document, session.audit_file]} editor={bootstrap.settings.editor} />}
  </section>;
}

function ModelApproval({ request, busy, onApprove, onRun, onAccept, onImport, onNew }: { request: ModelRequestSummary; busy: boolean; onApprove: () => void; onRun: () => void; onAccept?: (accepted: boolean) => void; onImport?: () => void; onNew?: () => void }) {
  const terminal = ["accepted", "rejected", "failed", "approval_invalidated", "imported"].includes(request.status);
  return <div className="model-approval"><div><strong>{request.model}</strong><span>{request.content_character_count} 字符 · {STATE_LABELS[request.status] ?? request.status}</span></div>{request.status === "pending_approval" && <button className="primary-button compact" disabled={busy} onClick={onApprove}><ShieldCheck size={15} />批准本次内容</button>}{request.status === "approved" && <button className="primary-button compact" disabled={busy} onClick={onRun}><Play size={15} />执行已批准请求</button>}{request.status === "completed" && onImport && <button className="primary-button compact" disabled={busy} onClick={onImport}><Check size={15} />导入为候选</button>}{request.status === "completed_pending_review" && onAccept && <div className="inline-actions"><button className="primary-button compact" disabled={busy} onClick={() => onAccept(true)}><Check size={15} />接受综述</button><button className="secondary-button compact" disabled={busy} onClick={() => onAccept(false)}><X size={15} />退回</button></div>}{terminal && onNew && <button className="secondary-button compact" disabled={busy} onClick={onNew}><Plus size={15} />新建一轮</button>}{request.report_file && <button className="text-button" onClick={() => openPath(request.report_file!)}>打开报告</button>}{request.error && <p className="model-error">{request.error}</p>}</div>;
}

function CandidateRow({ candidate, disabled, onDecide }: { candidate: LanguageCandidate; disabled: boolean; onDecide: (decision: string) => void }) {
  return <article className={`candidate-row decision-${candidate.decision ?? "pending"}`}><div className="candidate-meta"><span>{candidate.location}</span><span>{candidate.category}</span></div><blockquote>{candidate.excerpt}</blockquote><div className="replacement"><del>{candidate.original}</del><ChevronRight size={15} /><ins>{candidate.replacement}</ins></div><p>{candidate.reason}</p>{candidate.decision ? <span className="decision-label"><Check size={14} />{candidate.decision === "accepted" ? "接受" : candidate.decision === "rejected" ? "忽略" : "人工处理"}</span> : <div className="candidate-actions"><button className="primary-button compact" disabled={disabled || !candidate.autofix} onClick={() => onDecide("accepted")}><Check size={15} />接受</button><button className="secondary-button compact" disabled={disabled} onClick={() => onDecide("rejected")}><X size={15} />忽略</button><button className="text-button" disabled={disabled} onClick={() => onDecide("manual")}>人工处理</button></div>}</article>;
}

function QuestionItem({ question, busy, onAnswer }: { question: AgentQuestion; busy: boolean; onAnswer: (value: string | boolean) => void }) {
  const [value, setValue] = useState("");
  return <div className="question-item"><span className="avatar">TT</span><div><strong>{question.prompt}</strong><p>{question.reason}</p>{question.kind === "confirmation" && <div className="inline-actions"><button className="primary-button compact" disabled={busy} onClick={() => onAnswer(true)}><Check size={15} />允许</button><button className="secondary-button compact" disabled={busy} onClick={() => onAnswer(false)}><X size={15} />不允许</button></div>}{question.kind === "choice" && <div className="inline-actions">{question.options.map((option) => <button key={option.value} className="secondary-button compact" disabled={busy} onClick={() => onAnswer(option.value)}>{option.label}</button>)}</div>}{question.kind === "number" && <form className="inline-actions" onSubmit={(event) => { event.preventDefault(); onAnswer(value); }}><input className="number-input" type="number" value={value} min={question.min_value} max={question.max_value} step={question.step_value ?? "any"} onChange={(event) => setValue(event.target.value)} /><span>{question.unit}</span><button className="primary-button compact" disabled={busy || !value}>确认</button></form>}</div></div>;
}

function StageReviewItem({ stage, busy, onOpen, onReview }: { stage: AgentStage; busy: boolean; onOpen: (path: string) => void; onReview: (accepted: boolean, note?: string) => void }) {
  const [note, setNote] = useState("");
  return <div className="stage-review"><span className="avatar">TT</span><div><strong>{stage.label}已生成，等待复核</strong><p>本轮 {stage.issue_count} 项，残留 {stage.remaining_issue_count ?? 0} 项，尝试 {stage.attempt_count}。</p><div className="inline-actions">{stage.output_document && <button className="secondary-button compact" onClick={() => onOpen(stage.output_document!)}><FolderOpen size={15} />打开中间稿</button>}{stage.audit_report && <button className="text-button" onClick={() => onOpen(stage.audit_report!)}>查看审计</button>}</div><textarea value={note} onChange={(event) => setNote(event.target.value)} placeholder="复核备注（可选）" rows={2} /><div className="inline-actions"><button className="primary-button compact" disabled={busy} onClick={() => onReview(true, note)}><Check size={15} />接受阶段</button><button className="secondary-button compact danger-text" disabled={busy} onClick={() => onReview(false, note)}><X size={15} />退回阶段</button></div></div></div>;
}

function TimelineIntro({ icon, title, subtitle, privacy }: { icon: React.ReactNode; title: string; subtitle: string; privacy: string }) {
  return <div className="timeline-intro"><span className="task-icon">{icon}</span><div><h1>{title}</h1><p title={subtitle}>{subtitle}</p></div><span className="privacy-badge"><LockKeyhole size={14} />{privacy}</span></div>;
}

function EventItem({ event }: { event: AgentEvent }) {
  const label = eventLabel(event.action);
  return <div className="event-item"><span className="event-line" /><span className="event-dot" /><div><strong>{label}</strong><time>{formatTime(event.created_at)}</time>{event.action.includes("failed") && <p>{String(event.detail.error ?? "阶段复检未通过")}</p>}</div></div>;
}

function CompletionItem({ title, paths, editor = "auto" }: { title: string; paths: Array<string | null>; editor?: string }) {
  const available = paths.filter(Boolean) as string[];
  return <div className="result-summary"><span className="avatar success"><Check /></span><div><strong>{title}</strong><p>源文件未覆盖，结果与审计已写入项目目录。</p><div className="inline-actions">{available.map((path) => <button key={path} className="secondary-button compact" onClick={() => openArtifact(path, editor)}><FolderOpen size={15} />{resultLabel(path)}</button>)}</div></div></div>;
}

function Inspector({ workspace, editor, open, onClose }: { workspace: WorkspacePayload; editor: string; open: boolean; onClose: () => void }) {
  const paths = workspacePaths(workspace);
  return <aside className={`inspector ${open ? "mobile-open" : ""}`}><div className="inspector-heading"><strong>产物与详情</strong><button className="icon-button inspector-close" onClick={onClose} aria-label="关闭详情"><X size={17} /></button></div><section><h2>本地项目</h2><p className="path-copy">{workspace.session.project_dir}</p><button className="secondary-button full" onClick={() => openPath(workspace.session.project_dir)}><FolderOpen size={16} />打开项目文件夹</button></section><section><h2>产物</h2><div className="artifact-list">{paths.length ? paths.map((path) => <button key={path} onClick={() => openArtifact(path, editor)}><FileText size={16} /><span><strong>{resultLabel(path)}</strong><small>{path}</small></span><ChevronRight size={15} /></button>) : <p className="empty-list">尚未生成可打开的产物</p>}</div></section><section><h2>隐私边界</h2><div className="trust-list"><p><ShieldCheck size={16} />原文不覆盖</p><p><LockKeyhole size={16} />外发逐次授权</p><p><FileCheck2 size={16} />结果带审计</p></div></section></aside>;
}

function SettingsView({ bootstrap, run, onUpdated }: { bootstrap: Bootstrap; run: <T>(action: () => Promise<T>) => Promise<T | undefined>; onUpdated: (bootstrap: Bootstrap) => void }) {
  const [settings, setSettings] = useState(bootstrap.settings);
  const [credentialValues, setCredentialValues] = useState<Record<string, string>>({});
  const save = async () => {
    const result = await run(() => rpc<Record<string, string>>("settings.update", { changes: settings }));
    if (result) onUpdated({ ...bootstrap, settings: result });
  };
  const saveCredential = async (name: string) => {
    const value = credentialValues[name] ?? "";
    if (!value) return;
    const result = await run(() => rpc<Record<string, { configured: boolean; source: string }>>("credentials.set", { name, value }));
    if (result) {
      setCredentialValues((items) => ({ ...items, [name]: "" }));
    }
  };
  const deleteCredential = async (name: string) => {
    if (!window.confirm(`确认删除 ${name} 的本地加密密钥？`)) return;
    await run(() => rpc("credentials.delete", { name }));
  };
  return <section className="settings-page"><div className="page-heading"><h1>设置</h1><p>本地工作区</p></div><div className="settings-section"><h2>常规</h2><div className="settings-grid"><label><span>界面主题</span><select value={settings.theme} onChange={(event) => setSettings({ ...settings, theme: event.target.value })}><option value="system">跟随系统</option><option value="light">浅色</option><option value="dark">深色</option></select></label><label><span>默认编辑器</span><select value={settings.editor} onChange={(event) => setSettings({ ...settings, editor: event.target.value })}><option value="auto">自动</option><option value="word">Word</option><option value="wps">WPS</option></select></label><label><span>PDF 提供方</span><select value={settings.pdf_provider} onChange={(event) => setSettings({ ...settings, pdf_provider: event.target.value })}><option value="auto">自动</option><option value="word">Word</option><option value="wps">WPS</option></select></label></div></div><div className="settings-section"><h2>模型</h2><div className="settings-grid"><label><span>默认提供方</span><select value={settings.default_model_provider} onChange={(event) => setSettings({ ...settings, default_model_provider: event.target.value })}><option value="openai">OpenAI</option><option value="responses-compatible">Responses 兼容接口</option></select></label><label><span>默认模型</span><input value={settings.default_model} onChange={(event) => setSettings({ ...settings, default_model: event.target.value })} /></label><label className="wide"><span>Responses 兼容端点</span><input value={settings.compatible_endpoint} onChange={(event) => setSettings({ ...settings, compatible_endpoint: event.target.value })} placeholder="http://127.0.0.1:8000/v1/responses" /></label></div><div className="credential-list">{Object.entries(bootstrap.credential_status).map(([name, configured]) => { const source = bootstrap.credential_sources[name] ?? "none"; const environment = source === "environment"; return <div className="credential-row" key={name}><span className="credential-name"><KeyRound size={15} /><code>{name}</code><small className={configured ? "configured" : "not-configured"}>{environment ? "环境变量" : configured ? "已加密保存" : "未配置"}</small></span><input type="password" value={credentialValues[name] ?? ""} onChange={(event) => setCredentialValues((items) => ({ ...items, [name]: event.target.value }))} disabled={environment} placeholder={environment ? "由环境变量提供" : "输入新密钥"} aria-label={`${name} 密钥`} autoComplete="off" /><button className="secondary-button compact" disabled={environment || !(credentialValues[name] ?? "")} onClick={() => saveCredential(name)}>保存</button><button className="icon-button" disabled={environment || !configured} onClick={() => deleteCredential(name)} title="删除密钥" aria-label={`删除 ${name}`}><Trash2 size={16} /></button></div>; })}</div></div><div className="settings-section"><h2>数据与权限</h2><div className="trust-list horizontal"><p><LockKeyhole size={16} />默认只在本地处理</p><p><ShieldCheck size={16} />对话与联网逐次授权</p><p><FileCheck2 size={16} />索引不保存论文正文</p></div></div><div className="settings-save"><button className="primary-button" onClick={save}><Check size={17} />保存设置</button></div></section>;
}

function KindIcon({ kind }: { kind: WorkspaceKind }) {
  if (kind === "research") return <Library size={17} />;
  if (kind === "language") return <Languages size={17} />;
  return <FileText size={17} />;
}

function workspaceTitle(workspace: WorkspacePayload): string {
  if (workspace.kind === "research") return workspace.session.idea;
  const source = workspace.kind === "format" ? workspace.session.original_document : workspace.session.source_document;
  return source.split(/[\\/]/).pop()?.replace(/\.docx$/i, "") ?? KIND_LABELS[workspace.kind];
}

function workspacePaths(workspace: WorkspacePayload): string[] {
  if (workspace.kind === "format") return [workspace.session.template_preview, workspace.session.final_document, workspace.session.final_pdf, workspace.session.final_report, workspace.session.pdf_export_report].filter(Boolean) as string[];
  if (workspace.kind === "research") return [workspace.session.results_file, workspace.session.report_file].filter(Boolean) as string[];
  return [workspace.session.output_document, workspace.session.audit_file].filter(Boolean) as string[];
}

function resultLabel(path: string): string {
  const name = path.split(/[\\/]/).pop() ?? path;
  if (name.endsWith(".pdf")) return "PDF";
  if (name.includes("audit")) return "审计报告";
  if (name.includes("preview")) return "模板预览";
  if (name === "results.json") return "检索结果";
  if (name === "report.md") return "研究报告";
  return name.endsWith(".docx") ? "DOCX" : name;
}

function fileName(path: string): string {
  return path.split(/[\\/]/).pop() ?? path;
}

function toolLabel(name: string): string {
  const labels: Record<string, string> = {
    "format.answer_question": "记录格式确认",
    "format.next_stage": "执行下一格式阶段",
    "format.review_stage": "提交阶段复核",
    "format.retry_pdf": "重新导出 PDF",
    "research.approve_query": "批准查询配置",
    "research.run_approved_query": "执行已批准检索",
    "research.search_local_evidence": "检索本地证据",
    "language.apply_review": "生成语言检查稿",
  };
  return labels[name] ?? name;
}

function toolProposalDetail(tool: NonNullable<ConversationPayload["planner_requests"][number]["plan"]>["tool_call"]): string {
  if (tool.name === "format.answer_question") return `回答：${tool.answer}`;
  if (tool.name === "format.review_stage") return tool.accepted ? "接受当前中间稿" : `退回当前中间稿${tool.note ? `：${tool.note}` : ""}`;
  if (tool.name === "research.search_local_evidence") return tool.query;
  return "模型只提出操作，确认后才由本地工具执行";
}

function openArtifact(path: string, editor: string): Promise<boolean> {
  return path.toLowerCase().endsWith(".docx")
    ? openDocument(path, editor)
    : openPath(path);
}

function eventLabel(action: string): string {
  const labels: Record<string, string> = {
    session_started: "已扫描文档并生成阶段计划",
    template_preview_generated: "模板预览已生成",
    question_answered: "已记录确认",
    stage_started: "开始处理阶段",
    stage_ready_for_review: "阶段中间稿已生成",
    stage_accepted: "阶段已接受",
    stage_rejected: "阶段已退回",
    stage_completed: "阶段已完成",
    stage_skipped: "阶段已跳过",
    run_completed: "全部阶段已完成",
    pdf_exported: "PDF 已导出",
    pdf_export_failed: "PDF 导出失败",
  };
  return labels[action] ?? action.replaceAll("_", " ");
}

function formatTime(value: string): string {
  try { return new Intl.DateTimeFormat("zh-CN", { hour: "2-digit", minute: "2-digit" }).format(new Date(value)); } catch { return value; }
}

export default App;
