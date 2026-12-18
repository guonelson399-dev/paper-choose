# 本地操作说明

供助手执行。用户只需看清单、选择或答复 Q。以下 `pc.py` 应替换为本技能目录中 `scripts/pc.py` 的实际路径。使用 Python 3.10 或以上，各轮在独立工作目录操作。路径有空格时加引号。示例用 A 稿和第一轮，不要将示例选择视为授权。

## 1　输入

```text
python -B pc.py doctor
python -B pc.py start --paper A --source original.md --draft 717.md --out case --engine auto --lang en-US
```

- 正文使用 UTF-8 的 TXT 或 Markdown，原始 BOM 和换行保留。使用 `Path.read_bytes().decode("utf-8-sig")` 读取偏移，避免常规文本读取把 CRLF 改成 LF。二进制 Word/PDF 要先提取可核对的纯文本副本。原排版文件和转换结果分开验证，不用纯文本证据冒充排版无变化。
- `--paper` 是 1 至 40 位英文、数字、短横线或下划线，以英文字母或数字开头。有回执时务必使用相同的稿号。`--segments 目录` 读取 `segments.json` 及各批 JSON，要求原稿各输入顺次拼接，网页返回各批以两个 LF 拼接。批内空行原样保留，断批或顺序不符需先查明原因。
- `--notes 文件` 绑定实际使用的术语和说明。`--protect 文件` 传入形如 `[{"text":"固定片段","start":125}]` 的额外保护范围，唯一文字可省略 start。检查实际识别的 `protected`。复杂公式和需保护的引用块由助手补锁，不能擅改。
- `auto` 优先调用现有本地 LanguageTool，无安装时只用内置筛查。`local` 必须实际完成本地语言检查。`builtin` 只用内置规则。已装引擎运行失败时先排查，不能静默降级。`doctor` 只检查合成句。如果确需安装，`scripts/setup_grammar.py` 可独立下载并校验固定版本，也可用 `--archives 目录` 读取已下载的压缩包。自有 Java 和命令行 JAR 可分别通过 `PAPER_CHOOSE_JAVA`、`PAPER_CHOOSE_LT_JAR` 指定。检查论文时不联网。
- 没有认可的原稿时省略 `--source`，输出仅限只读诊断。不要伪造原稿、回填网页结果充当原稿或用早一版作者稿规避检查。

## 2　首轮复核记录

`case` 目录包含输入原始副本、`case.json`、`reading.md` 和配对模式下的 `review.template.json`。把模板复制到独立的 `review.json`，保留底册不变。

| 字段 | 填写要求 |
| --- | --- |
| key | 原样保留，指向实际读过的底册 |
| reviewer | 本轮实际复核者，例如 Codex。不要署作者名或虚构他人 |
| units | 原稿 S 和 717 稿 D 的所有单元必须实际读完。按已读单元逐项填 `checked` |
| findings | 对应每条 F、SAME 或批次提示。`decision` 只能是实际覆盖该处的建议编号、Q 编号或 `dismiss`。`reason` 写明该句所依据的语法、证据或具体排除理由 |
| checks | 分别记录 grammar、meaning、cross_section、minimality 的实查结果和未核范围，不能用“OK”代替 |
| items | 自主通读发现的问题与工具提示合并去重，按下节字段逐条填写 |

对每条 `PAIR.CLAIM` 先核对原稿和 717 引文是否确实对应。明确误配可排除并解释原因。一个提示含多个问题时链接主要条目，其余全部单列并在理由中列出编号。若修改的是决定动词形式的真正主语，提示仅落在正确的动词上，可以说明为何排除该动词建议并交叉注明主语改动。不要为了过检查而扩大选区。

### 条目示例

```json
{
  "id": "A-P1-001",
  "category": "grammar",
  "reason": "主语 results 是复数，谓语应用 show。",
  "evidence": "The results show a decline.",
  "edits": [{"old": "shows", "new": "show"}]
}
```

```json
{
  "id": "A-Q-001",
  "category": "question",
  "reason": "原稿中的第二组是指哪一个样本？两处表注给出了不同定义。",
  "evidence": {"text": "the second group", "start": 44},
  "edits": [{"old": "the other group", "start": 56}]
}
```

- 编号可为 `P1-001` 或含完全匹配的稿号前缀，例如 `A-P1-001`。P2 和 Q 同理。全文唯一。Q 没有 `new` 字段。
- `evidence` 为原稿中实际存在的精确引文。若重复，给出 `{"text":"引文","start":整数}`。`edits` 的每条 `old` 是 717 精确文字，重复时同样给出 `start`。从零开始，按 Unicode 码点计数，不含文件 BOM，CR 和 LF 分别计入。
- 删除写 `"new":""`。插入写 `"old":""` 并提供起点。连带替换放在同一条 `edits` 中。位置不能重叠，不能切开 CRLF。请勿修改原始文本去配合工具。
- P1 的 `category` 为 `grammar`、`meaning`、`number`、`logic`、`omission`、`term`、`attribution`、`citation`、`reference` 或 `strength`。语法涉及结论变化时选择对应实质分类并在理由里说明。
- P2 只用 `capitalization`、`name_form`、`hyphen`、`citation_form`、`technical`。专名或术语校正要提供有依据的局部写法。Q 只用 `question`。
- 作者澄清 Q 后，在新版清单中为新建议增加同级字段 `"parent":"A-Q-001","answer":"作者的具体答复"`。新清单中不要保留同一个仍待确认的 Q。保留旧版清单及答复记录供追溯。

```text
python -B pc.py plan --case case --review review.json --out list-01
```

命令预检三种组合，生成 `plan.json`、`list.md`、`choose.html`。检查清单，给出两种人可读版本，记录已展示清单的完整 `plan` 编号。**未获选择时到此为止。**

## 3　选定后生成预览

只选一种授权方式。用已展示清单上的完整编号替换 PLAN_KEY。对话记录里的 `P1-all` 只适用于作者作选择时看到的这一版。

```text
python -B pc.py preview --case case --plan list-01 --lock PLAN_KEY --select P1-all --out R1-preview
python -B pc.py preview --case case --plan list-01 --choice author-choice.json --out R1-preview
```

读 `preview.txt`、`stage.json` 和 `evidence.md`。第一遍选项判断时的复核不替代这次全文复读。尤其检查数字、载体、主语、否定和上下文。预览是工作副本，不能直接交作正式稿。

## 4　交付并复核

将 `check.template.json` 在工作区另存为 `check.json`。重新读完每个 R 单元，记录实际 `grammar`、`meaning`、`in_context`、`cross_section`、`exact_spans` 检查。每条残留的机器提示都必须独立复核，确有排除依据方可填写 `dismiss` 和具体理由。仍有实质问题就另开补充清单。不能为了完成定稿而消除真实告警。

符合完整复核条件时运行以下命令。

```text
python -B pc.py finish --case case --plan list-01 --stage R1-preview --check check.json --out R1
```

仅执行已选项时改用以下命令。保留未选编号和 Q 状态，不标记为已完整复核。

```text
python -B pc.py finish --case case --plan list-01 --stage R1-preview --exact --out R1
```

两种交付均再执行实际文件核验。

```text
python -B pc.py verify --case case --plan list-01 --delivery R1
```

交付目录包含正文、`receipt.json` 和 `evidence.md`。保留相应 `case` 与 `list-01` 以便日后重建。不要覆盖已存在目录、直接改写清单、修改已封存的键或通过手工编辑预览绕过保护。错误时排查原始原因，写入新的工作目录。工具无法运行时仍可进行只读人工对照，使用其他本地方式交付前也必须验证逐项跨度和全部未选文字。
