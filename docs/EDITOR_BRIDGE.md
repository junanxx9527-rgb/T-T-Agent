# Word/WPS 活动文档桥接

## 用途

桌面工作台的“活动文档”菜单可以从正在运行的 Microsoft Word 或 WPS Writer 中取得当前
DOCX 的本地路径，省去再次浏览文件。命令行入口为：

```powershell
python -m tt_agent editor active --editor word
python -m tt_agent editor active --editor wps
python -m tt_agent editor open final.docx --editor word
python -m tt_agent editor open final.docx --editor wps
```

## 安全契约

桥接通过 Windows COM 运行对象表连接现有编辑器，只读取以下元数据：

- 编辑器 ProgID；
- 活动文档本地完整路径和文件名；
- 文档是否已经保存；
- 文档是否为只读。

桥接不会读取论文正文，不调用保存，不关闭文档或编辑器，也不会把路径或论文发送到网络。
随后 Agent 仍从磁盘读取确定版本，并把修改结果写入独立项目目录。

以下情况会停止并提示用户：

- 编辑器未运行或没有活动文档；
- 活动文档存在未保存修改；
- 文档尚未保存到本地；
- 文件不是 `.docx`。

## 当前边界

这是一层本地薄适配器，不是 Word/WPS 内嵌侧边栏。Agent 完成后，用户通过“打开结果”
查看新的格式化 DOCX，也可以在“打开”菜单中明确选择 Word 或 WPS。系统从 32/64 位
注册表白名单解析编辑器程序，不经 shell 拼接命令，也不会静默替换当前打开的原文。
未来侧边栏应继续复用相同的
核心引擎、权限问题和 `session.json`，不得另写一套格式规则。
