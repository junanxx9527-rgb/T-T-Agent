# React 本地工作区

## 正式入口

Windows 双击 `启动-T-T-Agent.cmd`，或运行：

```powershell
python -m tt_agent workspace
```

旧 Tk 工程界面仍可通过 `python -m tt_agent desktop` 启动，只作为兼容入口。

浏览器调试模式：

```powershell
python -m tt_agent workspace --browser
python -m tt_agent workspace --no-open --port 9236
```

前端源代码位于 `frontend/`，生产资源构建到 `tt_agent/web_dist/`：

```powershell
cd frontend
npm install
npm run typecheck
npm run build
```

## 可用工作流

### 对话

- 底部输入框是主交互入口，对话按主页或项目本地持久化；
- 自然语言可识别三类任务，并在回复中展开材料与输出目录任务卡；
- 已有任务可通过明确命令推进，结构化页面继续展示状态、差异、证据与审计；
- 本地无法确定的自由表达可创建模型理解预览，批准后由 API 返回澄清或受限工具提案；
- 模型提案仍须单独确认，含糊指令不替代对话外发、联网或论文片段外发批准。

### 格式

- 新建或恢复格式项目；
- 选择文字规范、参考 DOCX、公共模板、规则包或私有规则；
- 逐项回答确认/选择/数值问题；
- 单阶段执行、打开中间稿、查看审计、接受或退回；
- 打开最终 DOCX、PDF 与审计结果。

### 研究

- 本地准备公开元数据查询；
- 查看查询、来源和限额后单独批准并执行；
- 导入知网、万方等用户自行导出的 RIS；
- 添加本地 PDF/DOCX/EPUB 全文；
- 在本地全文中检索页码/段落证据；
- 为精确证据片段准备、批准、执行和复核模型综述。

### 语言

- 逐条接受、忽略或标记人工处理错字/术语候选；
- 仅选择明确段落创建模型检查预览；
- 单独批准和执行模型请求；
- 把模型建议导入普通候选后继续人工决定；
- 生成新的语言检查 DOCX 和审计。

## 本地边界

- 服务只允许绑定 `127.0.0.1`、`localhost` 或 `::1`。
- `/api/rpc` 要求每次启动生成的随机令牌，不开放 CORS。
- RPC 方法使用固定 allowlist，不提供任意文件读写或 shell 执行。
- 原生桥接只允许文件/文件夹选择和打开 `.docx/.pdf/.json/.md/.txt/.ris` 或文件夹。
- 打开动作只接受已登记项目目录内的产物；DOCX 按设置使用 Word、WPS 或自动回退。
- 工作区索引不保存论文、证据片段或密钥。
- API 密钥只以环境变量或 Windows 当前用户 DPAPI 密文存在。
- 源码运行的设置目录固定为项目内 `local-data/workspace/`；冻结发布版固定为当前用户的
  `%LOCALAPPDATA%\T-T Agent\workspace\`，不依赖启动时的工作目录。

## 当前边界

- Word/WPS 内嵌侧边栏仍是后续版本；当前为独立 Windows 工作区。
- 公共模板覆盖仍以目录声明为准；目前 IEEE TQE 仍是部分覆盖，不能宣称完整格式化。
- 跨模板 95%/99% 仍需真实 `independent_holdout` 证明。
- TT 名称含义和用户所指 Hermes 尚待确认，当前视觉是产品结构基线，不是最终品牌定稿。
