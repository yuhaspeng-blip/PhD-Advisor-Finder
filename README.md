# PhD Advisor Finder · 博士择导助手

Find potential PhD supervisors across departments, trace claims to sources and compare application routes. [English quick start](#english-quick-start)

跨院系查找博士导师，核实申请路径，留下可以逐条检查的证据。随包提供 Agent Skill 和本地 Python 执行引擎，支持中文、英文或双语检索词。由宿主负责开放检索与原文理解，脚本完成公开页面采集、复核队列、证据检查、时间计算、按人去重、旧表审计与报告。

**默认本地运行 · 无必装第三方依赖 · MIT · 无需配置 API 密钥**

## 安装

使用 Codex CLI 从本仓库安装插件。

~~~sh
codex plugin marketplace add yuhaspeng-blip/PhD-Advisor-Finder
codex plugin add phd-advisor-finder@advisor-research
~~~

在 WorkBuddy 中，下载下方的 WorkBuddy 包，在技能管理中选择“添加技能 → 上传技能”。使用其他宿主时，先确认它能读取 Skill 并执行本地 Python。

[WorkBuddy 安装包](https://github.com/yuhaspeng-blip/PhD-Advisor-Finder/raw/main/downloads/v1.0.0/phd-advisor-finder-1.0.0-workbuddy.zip) · [Codex 插件包](https://github.com/yuhaspeng-blip/PhD-Advisor-Finder/raw/main/downloads/v1.0.0/phd-advisor-finder-1.0.0-codex.zip) · [SkillHub 提交包](https://github.com/yuhaspeng-blip/PhD-Advisor-Finder/raw/main/downloads/v1.0.0/phd-advisor-finder-1.0.0-skillhub.zip) · [源码 ZIP](https://github.com/yuhaspeng-blip/PhD-Advisor-Finder/raw/main/downloads/v1.0.0/phd-advisor-finder-1.0.0-github.zip) · [SHA-256](https://github.com/yuhaspeng-blip/PhD-Advisor-Finder/blob/main/downloads/v1.0.0/SHA256SUMS.txt)

## 用一句话启动

安装后，向助手说明目标院校、研究问题和申请年份。

> 请用博士择导助手查找我指定院校中研究馆藏保护的博士导师，分别检索研究问题和方法，核对目标年度目录、近年期刊和所有申请截止步骤。生成可筛选的报告。没有原文依据的项目标为待核。

也可以要求“用内置虚构数据演示”。用户只需说明希望解决的问题，助手负责整理结构化记录。研究者不必上传 CV 或其他个人原件。

**可选的偏好向导**。解压后用浏览器打开 [start.html](plugins/phd-advisor-finder/skills/phd-advisor-finder/assets/start.html)，可填写偏好、检查地区人数与时区，再复制给助手或下载 JSON。页面完全离线，支持不经向导直接向助手描述需求。

## 报告预览

下图使用随包提供的虚构案例。可以按条件筛选候选人，再逐项对比证据与截止日期。

![博士择导助手的筛选与研究匹配报告](https://raw.githubusercontent.com/yuhaspeng-blip/PhD-Advisor-Finder/main/docs/images/01-research.png)

<details>
<summary>展开查看四位候选人的并排比较</summary>

![虚构候选人的比较视图](https://raw.githubusercontent.com/yuhaspeng-blip/PhD-Advisor-Finder/main/docs/images/02-compare.png)

</details>

## 一分钟离线演练

解压源码并进入仓库根目录。Python 3.8 以上即可，建议使用仍受维护的版本。Windows 可把 `python` 换成 `py -3`，macOS 或 Linux 可换成 `python3`。

```sh
python plugins/phd-advisor-finder/skills/phd-advisor-finder/scripts/advisor.py doctor
python plugins/phd-advisor-finder/skills/phd-advisor-finder/scripts/advisor.py demo --work ../advisor-demo
```

打开输出提示的 `../advisor-demo/out/run-…/report.html`。演练中的学校与成果均为虚构，8 人、9 条路径、2 人符合当前条件，目标缺 1 人。找到同名者，查看一个人的两条路径，再比较两个院系的最早必经截止步骤。演示有意保留缺口，`quality.passed` 会是 false。已使用过该目录时，另选新目录或对现有工作区执行 `run`。

## 测试另一位助手能做到哪一步

另开对话，只给助手安装包。输入“请用博士择导助手从内置原始资料开始做完整独立测验”。[测验说明](plugins/phd-advisor-finder/skills/phd-advisor-finder/references/practice.md) 要求先从两份虚构名册建立发现池并冻结，再读目录、公告、经费和作品。保留第一次冻结记录，补录必须说明。评分者持有源码，在答卷固定后用下面的命令离线检查。

```sh
python tools/grade.py --work ../practice --run RUN_ID
```

把 RUN_ID 换成受测助手返回的运行编号，工作区路径按实际调整。评分只读虚构练习工作区，校验快照、重新计算判断，再对照 16 个分项。分数不能替代对原文依据的人工复核。阅卷程序只在 GitHub 源码中，测试前不要将其提供给受测助手。

## 更多安装与分发方式

| 场景 | 对应入口 |
|---|---|
| GitHub 源码 | [查看源码](https://github.com/yuhaspeng-blip/PhD-Advisor-Finder)，解压时保留隐藏的 `.agents` 和 `.github` 目录。 |
| Codex 本地市场 | 在仓库根执行 `codex plugin marketplace add .`，再执行 `codex plugin add phd-advisor-finder@advisor-research`。 |
| ChatGPT / Codex 公开目录 | 使用构建出的 `-codex.zip`，插件清单位于压缩包根目录。 |
| WorkBuddy 本地技能 | 在技能管理的“添加技能 → 上传技能”选择 `-workbuddy.zip`。 |
| 腾讯 SkillHub 社区 | 用 `-skillhub.zip`，包含独立发布元数据。 |
| 兼容 Agent Skills 的宿主 | 导入 [完整技能目录](plugins/phd-advisor-finder/skills/phd-advisor-finder/SKILL.md) 所在文件夹，保留 scripts、assets 和 references。 |

上述渠道由同一份源码构建。提交前核对 [分发指南](docs/distribution.md)、[评审示例](docs/review.md)、[数据与隐私](docs/privacy.md)。导入和公开审核的结果由相应平台决定。

## 从实际问题到报告

1. 从 [偏好表](plugins/phd-advisor-finder/skills/phd-advisor-finder/references/preferences.md) 提炼本轮范围，按用户条件创建独立工作区。执行 `plan` 查看待查分支。
2. 宿主检索官方来源。指定入口后，`agent` 可按页数预算读取公开页面或本地 HTML 并断点续跑。`crossref` 可查 DOI 或公开作者元数据。没有明确的联网参数时脚本不发起网络请求。
3. 核查原文，把事实与证据成批 `merge`。运行 `next` 补缺。名册导入时的职务标签、论文检索命中都保持未验证。反查正式培养单位和当年资格，不能从教师头衔直接推断剩余名额。
4. `scan` 只读核对历史 CSV 或 XLSX。`freeze` 在接触测试答案前保存发现池。`evaluate` 对照已知分母计算漏项和误收。`run --baseline` 跟踪字段变化。
5. `run` 输出离线比较网页、13 张表的 Excel、Markdown、可读 JSON 和补查任务。`verify` 检查文件指纹。一条可申路径也不成立时如实返回空清单。

详细说明见 [命令](plugins/phd-advisor-finder/skills/phd-advisor-finder/references/commands.md)、[记录字段](plugins/phd-advisor-finder/skills/phd-advisor-finder/references/records.md) 与 [引擎设计](docs/engine.md)。

## 测试和打包

```sh
python -B -m unittest discover -s tests -v
python -B tools/package.py
python -B tools/package.py --verify
```

构建结果写到 `dist`，包含四份 ZIP 及 SHA256SUMS.txt。再次构建条件变动的版本请使用新的 `--out` 目录。生成器按文件白名单打包，拒绝链接和可疑内容。不要把运行工作区放入发布仓库。内置测试全程离线，远程站点可用性须另行核对。

## English quick start

PhD Advisor Finder is an Agent Skill with a standard-library Python engine. Use the two offline demo commands above. To run a real study, give the host your institutions, research questions, methods, application cycle and constraints. The host discovers sources and checks what they actually say. The engine processes explicit public URLs or local HTML, preserves evidence, applies deadlines and eligibility rules, compares versions, audits CSV/XLSX lists and exports local reports. The workflow and report interface use Chinese. Search plans support English terms. No hosted backend, secret, sign-in or automatic submission is needed to run the local engine.

See the [MIT license](LICENSE) and [security notes](SECURITY.md).
