# 错字与术语候选审阅

## 定位

语言审阅是独立于格式修复的本地 DOCX 工作流。它只生成候选，不静默修改正文；用户逐项选择
接受、拒绝或人工处理后，系统才把已接受项写入一个新的 DOCX。原文件始终不覆盖。

当前范围刻意保守：

- 少量常见固定词组错写候选，置信度为 `medium`，必须结合上下文判断；
- 连续重复标点候选；
- 用户术语表中明确声明的变体到首选词替换；
- 正文段落和表格单元格段落。

它不是通用中文校对器，也不声称能发现任意错字。英文拼写、事实错误、病句、逻辑跳跃、引文
措辞、公式文字、页眉页脚、脚注、批注和修订内容尚不在当前检测范围。

## 术语表

术语表是 UTF-8 JSON：

```json
{
  "schema_version": "1.0",
  "terms": [
    {
      "preferred": "量子纠错",
      "variants": ["量子纠正"],
      "case_sensitive": true
    }
  ]
}
```

同一变体不能重复出现，变体也不能等于首选词。术语表 SHA-256 会绑定到会话；准备候选后修改
术语表会阻止任何决定或应用操作，必须重新创建项目。

## 工作流

准备候选只读取本地 DOCX：

```powershell
python -m tt_agent language prepare paper.docx `
  --project output/my-language-review `
  --glossary glossary.json
```

`language-session.json` 和 `candidates.json` 保存候选 ID、位置、原文、建议、上下文、规则来源、
置信度与 `autofix`。这些文件包含论文片段，属于私有学术材料。

逐项决定：

```powershell
python -m tt_agent language decide `
  --project output/my-language-review `
  --candidate CANDIDATE_ID `
  --accept --note "已核对上下文"

python -m tt_agent language decide `
  --project output/my-language-review `
  --candidate CANDIDATE_ID `
  --reject

python -m tt_agent language decide `
  --project output/my-language-review `
  --candidate CANDIDATE_ID `
  --manual --note "跨格式片段，回到 Word 处理"
```

只有 `autofix: true` 的候选可以接受。候选跨越多个 Word run，或 run 中含域、绘图、换行、制表
符等复杂对象时，系统拒绝自动改写并要求人工处理。这样可以避免 `run.text` 操作删除非文本对象。

全部候选有决定后应用：

```powershell
python -m tt_agent language apply --project output/my-language-review
```

结果位于 `final/<source>.language-reviewed.docx`，审计位于 `final/language-audit.json`。应用阶段：

1. 重新校验源 DOCX 与术语表 SHA-256；
2. 只在单一纯文本 run 内按逆序执行已接受替换；
3. 保存、重开并逐 run 校验结果文字；
4. 对 DOCX XML 进行去文本结构签名，确认样式、段落/表格结构、图片、关系和其他非文本内容不变；
5. 再次扫描输出，记录仍存在的候选数量和全部人工决定。

## 已验证证据

非私密验收项目位于 `output/academic-language-demo/`。它覆盖正文、表格、术语表、重复标点、
接受、拒绝、跨 run 人工处理和源文件保护。标准 LibreOffice 渲染器在本机缺失，因此使用项目
自己的 WPS 本地 PDF 适配器导出，再以 Poppler 渲染逐页检查；结果无乱码、遮挡或表格错位。

## 病句与逻辑表达候选

病句、清晰度和局部逻辑不能由小词典可靠判断。可选模型网关要求用户先从本地段落清单中明确
选择范围，未选择的段落绝不会默认进入请求：

```powershell
python -m tt_agent language paragraphs --project output/my-language-review
python -m tt_agent language model-prepare `
  --project output/my-language-review `
  --paragraph body-p12 `
  --paragraph body-p13 `
  --provider openai `
  --model YOUR_MODEL_ID
```

`model-prepare` 只生成本地 `input.json` 和 `request.json`。一次性批准绑定精确段落内容、源 DOCX
哈希、段落键、提供方、端点、模型和输入哈希；批准后任何变化都会在联网前失效：

```powershell
python -m tt_agent language model-status `
  --project output/my-language-review --request REQUEST_ID
python -m tt_agent language model-approve `
  --project output/my-language-review --request REQUEST_ID
python -m tt_agent language model-run `
  --project output/my-language-review --request REQUEST_ID
```

模型只能返回 `typo`、`grammar`、`logic`、`terminology` 或 `clarity` 候选，以及上下文不足时的
问题。每条 `original_text` 必须在已选段落中精确且唯一出现，候选之间不能重叠，置信度必须在
0 到 1；引用未选段落、脱离原文、文件篡改或结构不符都会失败。API 密钥不落盘，OpenAI 请求
固定 `store: false`。

完成的建议仍不会修改 DOCX。用户先把它们导入普通候选列表：

```powershell
python -m tt_agent language model-import `
  --project output/my-language-review --request REQUEST_ID
```

导入前再次校验 `suggestions.json` SHA-256。模型候选随后必须走相同的 `decide` 与 `apply`；跨
run、包含控制字符或与待处理/已接受候选冲突时，系统拒绝自动应用。逻辑类别仅允许描述所选
文字中可见的局部矛盾、过渡或推断不清，不能用模型外部知识补写论文事实。
