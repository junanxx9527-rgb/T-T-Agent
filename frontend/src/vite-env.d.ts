/// <reference types="vite/client" />

interface Window {
  __TT_RUNTIME__?: { rpcToken?: string };
  pywebview?: {
    api?: {
      choose_file?: (kind: string) => Promise<string | null>;
      choose_folder?: () => Promise<string | null>;
      open_path?: (path: string) => Promise<boolean>;
      open_document?: (path: string, editor: string) => Promise<boolean>;
    };
  };
}
