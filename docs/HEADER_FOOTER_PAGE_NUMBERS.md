# 页眉、页脚与页码 v0.1

## 节级规则

`sections` 中的每条规则使用 `SectionSelector` 选择全部 Word 节或明确的第 N 节，支持：

- `header_distance_cm` / `footer_distance_cm`：页眉、页脚距页面边界；
- `different_first_page`：首页页眉页脚是否不同；
- `page_number_required`：是否要求存在 PAGE 字段；
- `page_number_format`：阿拉伯数字、大小写罗马数字或大小写字母；
- `page_number_start`：当前节页码起始值；
- `page_number_position`：页眉/页脚的左、居中或右侧。

一条全部节规则可作为基础规则，明确节规则覆盖它。规则校验会拒绝重复覆盖同一个节。

## 保守修复边界

页眉页脚距离、首页不同、`w:pgNumType` 格式/起始值和现有 PAGE 字段段落对齐可以自动修复。
PAGE 字段缺失、出现在错误容器或规范要求删除页码时只报告人工项；当前版本不新增、删除或
从页眉搬到页脚。检查器直接读取已有 `headerReference/footerReference`，不会因为访问
`python-docx` 的惰性属性而创建空页眉页脚部件。

## 规范与模板学习

离线编译器识别页眉/页脚距边界、首页不同、页码格式、起始值、位置和“第 N 节”。
“正文页码”“目录页码”等语义范围必须先映射到实际 Word 节，否则只生成警告。参考 DOCX
学习会逐节提取距离、首页设置、现有 PAGE 字段、格式、起始值和一致的位置。

## 真实验证

`examples/create_header_footer_demo.py` 生成两节四页文档。Microsoft Word 2024 导出的修复版
依次显示 `i`、`ii`、`1`、`2`：前置节为小写罗马页码且页脚居中，正文节使用阿拉伯页码
从 1 重启并位于页脚右侧。DOCX 读回与 PDF 四页视觉检查均通过，审计结果为 `9 -> 0`。
