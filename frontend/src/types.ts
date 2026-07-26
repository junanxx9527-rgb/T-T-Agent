export type WorkspaceKind = "format" | "research" | "language";

export interface WorkspaceRecord {
  kind: WorkspaceKind;
  project_dir: string;
  title: string;
  state: string;
  session_id: string;
  updated_at: string;
}

export interface TemplateEntry {
  id: string;
  name: string;
  publication: string;
  version: string;
  coverage: "full" | "partial";
  warning: string;
  supported_scope: string[];
  unsupported_scope: string[];
}

export interface Bootstrap {
  product: { name: string; locale: string };
  privacy: {
    default_mode: string;
    network_policy: string;
    workspace_index_policy: string;
  };
  capabilities: Record<string, boolean>;
  agent_tools: Array<{ name: string; scope: string; description: string }>;
  settings: Record<string, string>;
  credential_status: Record<string, boolean>;
  credential_sources: Record<string, "environment" | "windows_dpapi" | "none">;
  research_providers: string[];
  templates: TemplateEntry[];
  private_rules: Array<Record<string, string>>;
  workspaces: WorkspaceRecord[];
  startup_project: string | null;
}

export interface AgentQuestion {
  id: string;
  prompt: string;
  reason: string;
  answer: string | null;
  kind: "confirmation" | "choice" | "number";
  options: Array<{ value: string; label: string }>;
  min_value?: number;
  max_value?: number;
  step_value?: number;
  unit?: string;
}

export interface AgentStage {
  id: string;
  label: string;
  category: string;
  issue_count: number;
  status: string;
  remaining_issue_count: number | null;
  output_document: string | null;
  audit_report: string | null;
  review_note: string | null;
  attempt_count: number;
}

export interface AgentEvent {
  action: string;
  detail: Record<string, unknown>;
  created_at: string;
}

export interface EvidenceSearchSummary {
  id: string;
  query: string;
  project_dir: string;
  candidates_file: string;
  report_file: string;
  candidate_count: number;
  document_count: number;
  created_at: string;
}

export interface ModelRequestSummary {
  id: string;
  status: string;
  provider: string;
  model: string;
  content_character_count: number;
  input_file: string;
  evidence_search_id?: string;
  paragraph_keys?: string[];
  report_file?: string | null;
  synthesis_file?: string | null;
  error?: string | null;
}

export interface ConversationMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  attachments: string[];
  action: {
    type: string;
    kind?: WorkspaceKind;
    kinds?: WorkspaceKind[];
    request_id?: string;
    tool_name?: string;
    arguments?: Record<string, string | boolean>;
  } | null;
  created_at: string;
}

export interface ConversationPayload {
  scope: "home" | "workspace";
  project_dir: string | null;
  messages: ConversationMessage[];
  storage_file: string;
  network_used: boolean;
  planner_requests: ChatPlannerRequestSummary[];
}

export interface ChatPlannerRequestSummary {
  id: string;
  status: string;
  project_dir: string | null;
  provider: string;
  endpoint: string;
  model: string;
  data_scope: string;
  user_message_id: string;
  input_sha256: string;
  input_integrity: "verified" | "changed" | "missing";
  input_content: string;
  content_character_count: number;
  approved_at: string | null;
  network_attempted_at: string | null;
  executed_at: string | null;
  plan: {
    message: string;
    intent: string;
    needs_clarification: boolean;
    clarification_question: string;
    tool_call: {
      name: string;
      accepted: boolean;
      note: string;
      query: string;
      question_id: string;
      answer: string;
    };
  } | null;
  error: string | null;
}

export interface FormatPayload {
  kind: "format";
  session: {
    id: string;
    state: string;
    project_dir: string;
    original_document: string;
    current_document: string;
    privacy_mode: string;
    questions: AgentQuestion[];
    stages: AgentStage[];
    events: AgentEvent[];
    final_document: string | null;
    final_pdf: string | null;
    final_report: string | null;
    template_preview: string | null;
    pdf_export_report: string | null;
  };
  snapshot: Record<string, unknown>;
}

export interface ResearchPayload {
  kind: "research";
  session: {
    id: string;
    state: string;
    project_dir: string;
    idea: string;
    queries: string[];
    providers: string[];
    limit_per_provider: number;
    result_count: number;
    results_file: string | null;
    report_file: string | null;
    attempts: Array<Record<string, unknown>>;
    error: string | null;
  };
  summary: Record<string, unknown>;
  documents: Array<Record<string, unknown>>;
  results: Array<{
    id: string;
    title: string;
    authors: string[];
    year: number | null;
    venue: string | null;
    doi: string | null;
    abstract: string | null;
    url: string | null;
    relevance_score: number;
  }>;
  evidence_searches: EvidenceSearchSummary[];
  synthesis_requests: ModelRequestSummary[];
}

export interface LanguageCandidate {
  id: string;
  category: string;
  location: string;
  original: string;
  replacement: string;
  excerpt: string;
  confidence: string;
  reason: string;
  autofix: boolean;
  decision: "accepted" | "rejected" | "manual" | null;
}

export interface LanguagePayload {
  kind: "language";
  session: {
    id: string;
    state: string;
    project_dir: string;
    source_document: string;
    candidates: LanguageCandidate[];
    output_document: string | null;
    audit_file: string | null;
  };
  summary: Record<string, unknown>;
  model_requests: ModelRequestSummary[];
}

export type WorkspacePayload = FormatPayload | ResearchPayload | LanguagePayload;

export interface ChatResponse {
  conversation: ConversationPayload;
  workspace: WorkspacePayload | null;
}
