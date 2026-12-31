# 合议 · heyi-legal

macOS 上的法律工作台。把原文、待审稿、修改意见和未决事项放在同一项目里，在对话中推进工作，也可以打开本机看板逐项核对。

**v1.8.0** · [下载本版安装包](https://github.com/Anony-zz/heyi-legal/releases/download/v1.8.0/heyi-legal-v1.8.0.zip) · [使用说明](使用说明.md) · [版本记录](CHANGELOG.md) · [MIT 许可证](LICENSE)

> [!TIP]
> **使用前请先检查账号和额度。** 经常处理长文稿或多轮复核，建议使用 [ChatGPT Pro 100（每月 100 美元）](https://help.openai.com/en/articles/9793128-about-chatgpt-pro-tiers)，较低档位的额度可能不够。反重力（Google Antigravity）建议使用 [Google AI Pro](https://antigravity.google/pricing/)。免费账号可以打开反重力，但可能无法调用本版使用的 Gemini Neon 和 Claude Opus。
>
> 首次使用前，请先打开 Codex 和反重力，分别登录并完成初始化，再确认两端的命令行工具能调用所需模型。实际权限和额度以自己的账号为准。

只做本机索引、记录或文书排版时，无须为此购买会员。合议不附带模型账号、调用额度或专业数据库权限。

## 一份合同怎样审

假设合同原文约定「验收合格并收到发票后十个工作日内支付首期款 60%」，初稿却写成「收货后十日内付清全款」。在测试项目中选择「发起任务」，填入上述两段文字，要求核对付款触发条件、期限和比例。先查看分工，再决定是否提交。

工作台会分别记录各方意见、原文位置和修改建议。涉及付款义务的分歧交给经办人判断。改稿后按新版本复核，不能拿旧稿的复核记录核准新稿。

## 模型分工

| 角色 | 本版请求的型号 | 工作范围 |
| --- | --- | --- |
| GPT 主办 | GPT-6.3 Astra · 极高 | 事实与依据核查、分析、统筹和复核 |
| Gemini 执笔 | Gemini Neon · High | 通篇起草、材料阅读和独立复核 |
| Claude 设计顾问 | Claude Opus 5.5 · High | 出点子、顶层设计、PPT 等视觉方案 |

设计任务按目标分流。Opus 提交备选思路后再展开具体方案。确认其额度用尽时，Codex 端 GPT 可沿用已完成的阶段接续。超时、普通限流和额度未知不自动转派。构思意见不计入正式双审。合议提供 PPT 设计建议，实际演示文稿制作和渲染仍需相应工具。

## 安装与升级

1. 使用 macOS 和 Python 3.11 或更新版本。下载并解压安装包，在终端进入解压后的目录。升级前先结束在办任务，另行备份本机记录。
2. 如已有包含 `python-docx`、`lxml` 和 `pypdf` 的 Python 环境，直接运行 `/bin/zsh ./安装合议.command`。否则可按下面的命令建立长期保留的独立环境。安装依赖需要联网。
3. 打开 [本机工作台](http://127.0.0.1:17641/)，登记一个专用测试文件夹，先用虚构材料试跑。已打开的客户端可能需要新建会话才能识别技能。

```sh
python3 -m venv "$HOME/Library/Application Support/LexCouncil/venv"
source "$HOME/Library/Application Support/LexCouncil/venv/bin/activate"
python -m pip install -r requirements.txt
/bin/zsh ./安装合议.command
```

安装器会为当前 macOS 用户登记后台服务，向两端添加 `lex-council` 与 `decision-grill` 技能入口。遇到其他同名技能会停下，不覆盖全局指令。旧版项目与记录沿用原数据库，详情见[升级和停用](使用说明.md#升级和停用)。

## 材料、联网与交付

- 登记后在本机索引。新文件不会自动送审。后台启动时会尝试读取账号额度。新项目默认关闭摘要同步。
- 发起任务会把所需文字交给分工中列出的云端模型，Gemini 或 Opus 还可能读取所选原件的完整副本。使用前应确认客户、机构、接收方及材料范围的授权。限制某一模型时请提前说明，并在提交前核对分工。
- 公开检索只提交必要的脱敏问题或公开查询词。不要上传含案件信息的 Issue、日志、截图、数据库、账号配置或密钥。
- 数据目录位于 `~/Library/Application Support/LexCouncil/`。本机数据库没有额外加密。仅限单用户使用，勿共享会话或向公网转发端口。
- 原图、OCR、引用依据和结论均需人工核实。对外副本须通过本版交付检查并由经办人明确核准，程序不会代发。

## 开发与测试

在已安装依赖的 Python 环境中，从源码目录运行以下命令。各组测试独立启动，使用临时目录和模拟材料，不需要真实案件或模型调用。

```sh
for file in test_*.py; do python3 -B "$file" || exit 1; done
```

本项目按 [MIT 许可证](LICENSE)发布。模型、专业数据库和第三方依赖各自适用其服务条款或许可证。
