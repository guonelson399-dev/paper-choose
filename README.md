# Paper Choose

对照作者认可的英文原稿与 717study 返回稿。先列清单，再按作者选择做最小修改。版本 4.0.0。

## Windows 双稿复核

双击 `PaperChoose.exe`，点「同时导入两稿」，核对左侧原稿和右侧 717 改写稿后点「开始复核」。支持 MD、TXT、普通 DOCX 和粘贴。也可以从源码目录运行 `python -B paper_choose_app.py`。

页面先在本机检查。需要阅读全文时，点「交给当前 Codex 复核」，把生成的请求发到这台电脑的 Codex 对话。复核完成后，页面可以读取同一对稿件的清单。新清单从未选状态开始。详见[Windows 使用说明](desktop/README.md)。

## 日常使用

把同版原稿和 717 稿交给助手，说“用 `$paper-choose` 逐句对照，先列 P1、P2 和 Q”。每篇论文独立建档。提交给 717 的操作不在本项目中。

| 类别 | 内容 | 如何采用 |
| --- | --- | --- |
| P1 | 首轮全部已确认语法错误和实质错误 | 回复 `P1-all` 或具体编号 |
| P2 | 可核实的专名、连字符、引用等形式修正 | 回复 `P2-all` 或具体编号 |
| Q | 原稿含糊、证据冲突、需要澄清的判断 | 回答问题。若需修改，另看新建议后再选 |

也可以用离线的 `choose.html`。打开“清单”搜索、筛选和跳转。左右两栏显示当前篇段的 717 原文和修改预览。底部开关控制当前项，点编号展开原稿依据、位置和替换细节。顶部“只选 P1”“只选 P2”“P1 + P2”会重设全篇选择，Q 永不执行。使用“保存选择”后可在同一版清单导入，也可把选择文件交给助手。

选择文件只含清单标识和选项。清单和核对记录含正文片段，请私下保存。程序不自动发送论文或测试检测分数。

## 输出

- `list.md` 与 `choose.html` 对应作者看到的那版清单。
- `*_selected` 是精确选择稿，可能仍有保留项。`*_reviewed` 还经过该组合的全文回读，不能保证所有语法或论证问题都已排除。
- `evidence.md` 与 `receipt.json` 记录原始选择、每处修改、未选项、清单外差异与反向核验。保留输入底册和对应清单可重新验证。

## 安装与验证

Python 3.10 或以上。核心仅使用标准库。以下命令在项目根目录运行。

```text
python -B scripts/manage.py status
python -B scripts/manage.py install
python -B scripts/pc.py doctor
```

安装到 `CODEX_HOME/skills/paper-choose`，未设 CODEX_HOME 时默认在用户的 `.codex/skills` 中。传入 `--root` 可指定技能父目录。若当前会话尚未列出新技能，打开新会话加载。已有同名手工安装或本地修改会被保留。只有在用户决定更新时，才从新发布副本运行 `python -B scripts/manage.py update --backup prior.zip`。该命令先备份再切换，切换失败可恢复。

可选本地 LanguageTool 通过 `python -B scripts/setup_grammar.py` 安装，首次下载依赖时需要网络，检查正文时不使用云端服务。可指定 `--archives` 使用已下载的离线压缩包。Windows x64 可安装独立的 Java 17 运行环境。其他系统需自行提供合适的 Java。没有本地检查器时，明确报告内置检查的范围。

开发副本可运行以下命令。安装包不含测试、论文或第三方运行环境。

```text
python -B -m unittest discover -s tests
python -B scripts/manage.py pack --out PaperChoose_4.0.0.zip
```

更多信息见[处理规则](SKILL.md)、[操作与记录格式](references/commands.md)、[语法和逻辑复核](references/grammar-logic.md)及[可选检测记录](references/quality-rounds.md)。

界面参考用户提供的 [Unslop](https://heydamir.design/unslop) 设计方法，由 Damir Sokolovsky（@heydamir）创作，采用 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 许可。此处针对双语校样、自主选择和离线工作重新设计。Paper Choose 是独立工具。
