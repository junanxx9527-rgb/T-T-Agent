let sequence = 0;
let runtimeToken: Promise<string> | null = null;

export class RpcError extends Error {
  code: number;

  constructor(code: number, message: string) {
    super(message);
    this.name = "RpcError";
    this.code = code;
  }
}

export async function rpc<T>(
  method: string,
  params: Record<string, unknown> = {},
): Promise<T> {
  const token = await getRuntimeToken();
  const response = await fetch("/api/rpc", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-TT-Token": token,
    },
    body: JSON.stringify({
      jsonrpc: "2.0",
      id: `web-${++sequence}`,
      method,
      params,
    }),
  });
  if (!response.ok) {
    throw new RpcError(response.status, `本地服务请求失败（${response.status}）`);
  }
  const payload = await response.json();
  if (payload.error) {
    throw new RpcError(payload.error.code, payload.error.message);
  }
  return payload.result as T;
}

async function getRuntimeToken(): Promise<string> {
  const injected = window.__TT_RUNTIME__?.rpcToken;
  if (injected) return injected;
  if (!runtimeToken) {
    runtimeToken = fetch("/api/runtime", { cache: "no-store", credentials: "same-origin" })
      .then(async (response) => {
        if (!response.ok) throw new RpcError(response.status, "本地工作区令牌不可用。");
        const payload = await response.json();
        if (typeof payload.rpcToken !== "string" || !payload.rpcToken) {
          throw new RpcError(-32098, "本地工作区令牌无效。");
        }
        return payload.rpcToken;
      });
  }
  return runtimeToken;
}

export async function chooseFile(kind: string): Promise<string | null> {
  const chooser = window.pywebview?.api?.choose_file;
  return chooser ? chooser(kind) : null;
}

export async function chooseFolder(): Promise<string | null> {
  const chooser = window.pywebview?.api?.choose_folder;
  return chooser ? chooser() : null;
}

export async function openPath(path: string): Promise<boolean> {
  const opener = window.pywebview?.api?.open_path;
  if (!opener) return false;
  try {
    return await opener(path);
  } catch (reason) {
    reportNativeError(reason);
    return false;
  }
}

export async function openDocument(path: string, editor = "auto"): Promise<boolean> {
  const opener = window.pywebview?.api?.open_document;
  if (!opener) return openPath(path);
  try {
    return await opener(path, editor);
  } catch (reason) {
    reportNativeError(reason);
    return false;
  }
}

function reportNativeError(reason: unknown): void {
  const message = reason instanceof Error ? reason.message : String(reason);
  window.dispatchEvent(new CustomEvent("tt-agent:native-error", { detail: message }));
}
