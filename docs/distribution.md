# 分发与上架

只在清洁源码中打包。无需把申请人工作区上传到任何平台。本仓库没有发布令牌、服务器、账户绑定、遥测、远程 MCP 或自动发布步骤。包名中的版本来自 [插件清单](../plugins/phd-advisor-finder/plugin.json)。MIT 署名为项目贡献者。

## 本地构建与校验

```sh
python -B -m unittest discover -s tests -v
python -B tools/package.py --out dist
python -B tools/package.py --out dist --verify
```

使用同样的源码、Python 和压缩库重新构建即可比对压缩字节。跨环境核验使用发布目录内的 `SHA256SUMS.txt`，不要对不同工具生成的 ZIP 直接假定哈希相同。生成器拒绝覆盖内容不同的旧包，改用新目录。清单、文档和测试全部为 UTF-8 文本。下列步骤由有权限的发布者自行选择，构建命令不会执行。

## GitHub 源码

[下载目录](https://github.com/yuhaspeng-blip/PhD-Advisor-Finder/tree/main/downloads/v1.0.0) 提供四种 ZIP 和对应的 SHA-256。GitHub 仓库另含两张虚构演示截图。源码压缩包仅包含构建与运行所需的文本文件，不重复装入这些 ZIP 和截图。

- 解开 `-github.zip`，进入 `phd-advisor-finder` 文件夹，仓库根目录应直接可见 README.md、plugins、tests、tools 以及隐藏的 .agents、.github。不要只把 ZIP 文件放进仓库，也不要把上层私人目录当成仓库根。
- 用自己的 GitHub 项目上传完整源码，保留隐藏目录和 MIT 文件。可将构建好的 ZIP 和校验和附到同版本 Release。CI 只在提交、合并请求或手动触发时测试，不接收发布凭据，不提交到任何商店。
- 作为本地 Codex 市场时，在解压的仓库根执行以下命令。从 [GitHub 仓库](https://github.com/yuhaspeng-blip/PhD-Advisor-Finder) 安装时，把第一行的点替换为 `yuhaspeng-blip/PhD-Advisor-Finder`。仅在用户希望安装时执行。

```sh
codex plugin marketplace add .
codex plugin list --available --marketplace advisor-research --json
codex plugin add phd-advisor-finder@advisor-research
codex plugin list --marketplace advisor-research --json
```

## ChatGPT 与 Codex 插件目录

- 选择 `-codex.zip`。根目录应含 `plugin.json`、`assets/advisor.svg` 和 `skills/phd-advisor-finder/SKILL.md`。包使用 [Agent Plugins 规范](https://agent-plugins.org/schemas/1.0.0/plugin.schema.json) 与 [OpenAI 插件封装格式](https://developers.openai.com/plugins/build/plugins)。无 MCP，宿主不支持执行代码时仍可按指令做受限的材料核查。
- 按 [官方提交流程](https://developers.openai.com/plugins/deploy/submission) 选择已验证的开发者身份及有权提交的组织项目，使用 Skills only 路径上传。实际开发者显示名由所选身份决定。请先确认该显示名适合公开，包内项目署名不会替代平台认证。
- 核对标题、描述和图标，处理自动扫描结果，用 [演练与评审材料](review.md) 验证工作流。完成政策确认和平台要求的审核，获准后再决定是否发布。[平台的上传与提交校验](https://developers.openai.com/plugins/deploy/submission-errors) 可能随版本调整。本地安装成功不保证公开审核通过。

## WorkBuddy 与通用技能

- 按 [WorkBuddy 官方技能指南](https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Skills-Market) 在技能页选择“添加技能 → 上传技能”，导入 `-workbuddy.zip`。压缩包根直接包含 SKILL.md、LICENSE.txt、scripts、assets 和 references，使用标准 [Agent Skills](https://agentskills.io/specification) 头部。文件夹模式请把解压内容置于名为 `phd-advisor-finder` 的独立目录。
- 验收时开启新对话，先试“用内置虚构数据演示博士择导，生成本地比较报告”。确认宿主允许 Python 脚本在技能目录外写入。无代码执行权限时只能使用文字工作流。本地导入不会自动发布到公开市场。

## 腾讯 SkillHub 公开提交

- 使用 `-skillhub.zip`。该包额外提供 slug、displayName、version、summary、license、tags，和通用版共享核心指令与脚本。可在 [SkillHub 官方教程](https://skillhub.cn/tutorials) 了解网页或 CLI 流程。由发布者完成账号认证，按平台规则提交。
- 有官方 CLI 时可以在发布目录检查 ZIP。若使用的旧版工具只接受目录，请把包解压到临时文件夹，再传该文件夹。以下为 dry-run，只校验，不执行上传。

```sh
skillhub publish phd-advisor-finder-1.0.0-skillhub.zip --dry-run
```

- 默认 slug 为 `phd-advisor-finder`，未预占名称。若被占用，执行 `python -B tools/package.py --slug 自选英文短名 --out dist-new`，使用小写字母、数字和短横线，选择可长期维护的标识。重新执行验收和校验，同时给 `--verify` 传相同的 slug 与目录。
- 登录令牌仅交给平台官方认证工具。不要将其写入 SKILL.md、GitHub、工作区、报告或对话。发布审批和平台推荐属于平台决策。
