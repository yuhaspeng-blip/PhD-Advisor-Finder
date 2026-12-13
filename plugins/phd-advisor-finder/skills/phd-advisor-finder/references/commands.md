# 从自然语言到本地报告

`scripts/advisor.py` 为统一入口。示例从技能根目录执行，`../study` 表示技能外的示意工作区。实际使用把脚本和工作区换成各自绝对路径，包含空格时分别加引号。已安装版本不在缓存目录或其父目录保存资料。使用宿主提供的 Python 3，Windows 可用 `py -3`，其他系统可用 `python3`。全部输入为 UTF-8 JSON。命令不加载密钥，也不需要额外安装包。

## 最小路径

```sh
python scripts/advisor.py doctor
python scripts/advisor.py demo --work ../sample-study
```

`demo` 在**新目录**创建完全虚构的案例并输出 `run_id` 与相对路径。演示故意保留未核事项。打开同目录里的 `report.html` 可筛选、按姓名或专业查找并并排比较最多四人。示例中有同名者，按 ID 区分。

## 新研究

把用户需求整理成偏好文件。可从 [空白模板](../assets/profile.json) 仅保留用到的字段，加入本轮的 `cycle`、`as_of` 和 `since`。`as_of` 未提供时由 `init` 读取当前 UTC 时间，做历史模拟或跨时区研究时应明确给出。`init --case` 可导入完整的六类记录。只传一种初始化参数。

```sh
python scripts/advisor.py init --work ../study --profile ../preferences.json
python scripts/advisor.py plan --work ../study
python scripts/advisor.py next --work ../study --limit 8
```

用宿主的检索能力执行公开查询。`plan` 给出机构与学科的预计检索式，`--all` 包含已查项。`next --kind route` 可查看未核报考路径。执行者应根据原始网页、公告和附件填记录，不能仅输出这些命令。

## 批量入口与断点

可选的 `agent` 能从明确的名册页面启动。按每所院校和页面建立入口清单。下面是保留域名的离线示例。`file` 指向入口清单同目录或下层的本地 HTML，不能引用外部目录。`url` 是页面公开来源，用于解析相对链接。用户没有提供可联网入口时优先通过宿主授权的公共检索定位，绝不把私有文件名转换成远程地址。

```json
{"seeds":[
  {"url":"https://museum.example/faculty","file":"roster.html","kind":"roster","institution":"镜川学院","unit":"文博系"}
]}
```

```sh
python scripts/advisor.py agent --work ../study --seeds ../seeds.json --budget 6
```

联网入口省略 `file`，将 `url` 换成实际查得的 HTTPS，明确授权后才附加 `--online`。入口类型支持 roster、directory、lab、faculty、notice、funding、publication，年度资料可加 cycle、channel、program。每批页数默认 8，可在 1 至 30 间选择。失败项与超预算项留在审阅记录。重复执行同一清单时复用成功项的缓存，`--refresh` 显式更新。网页变化生成新的采集记录，按来源更正规则处理，不自动覆盖人工复核。

程序把新名册线索提为**未验证**人员，学生等放进待复查对照。`captures/review-*.json` 提供页面出处、可能的日期、DOI、角色和标签。同时查阅 `unlinked`、`ambiguous_links` 及人员条目的 `alternatives`。程序能识别部分图文分离的名片，共用地址、互相冲突的链接和未链接线索先对原文消歧，随后人工补录或修正。纯文本、动态页面及不规范名册仍可能漏提。复核姓名与现任单位、页内角色、漏项、查询词、分母和未查分支。把已证实事实写入补丁，先用 `validate` 读取当前状态。没有原文支持则继续保留未知。 名册尚未对账时，执行 `next --kind capture` 直接查看无链接姓名、特殊岗位、地址冲突和正文截断等线索。不同页面以同一主页指向不同姓名时，先核姓名变体，未消歧的重复标识会阻止直接入选。

结构明确的 HTML 表格可按姓名表头或序号列读取姓名和职务，保留表号与行号。没有个人主页时，名册地址只当作来源，不能当作每个人的唯一标识。岗位和专业列相邻、同名跨行、合并单元格、扫描件与未标明表头的记录要逐个核对。

如需从名册进一步查个人主页，在获得公开页面阅读许可后可在 `agent --online` 增加 `--profiles 3`。这在种子预算外最多读取三条同主机的疑似个人主页，上限 12，默认 0。仅跟进一级，排除登录、未知域名和带参数链接。学生、荣休和访问人员仍需对照原页，启发式规则不能代替原文。缓存命中不消耗网络预算。多批清单前后换行或顺序改变不影响稳定入口。遇到页面变更，检查来源的 `review_of`，旧事实在复核前不能继续作为确定结论。

遇到暂时不可解的事项先检查官方替代入口。可用 `defer -w ../study 任务ID --reason "已查官方公告，尚无本期目录"` 记录原因并处理其余任务。默认暂缓到本轮核验日结束，`--through` 可延至指定日期，`defer -w ../study 任务ID --resume` 恢复。时点以 `profile.as_of` 为准，不在后台自动执行。`next --include-deferred` 能看到全部待办。暂缓只改变队列顺序，仍显示在报告中并保留质量缺口。

## 单页与论文检索

```sh
python scripts/advisor.py collect -w ../study --url https://museum.example/faculty --file ../roster.html
python scripts/advisor.py leads -w ../study
```

`collect` 只保存采集件，`leads` 返回线索文件。`collect --url` 也接受 `--online` 替代 `--file`。默认只取指定页，用户同意扩展本域公开页面时可加 `--follow 2`，最多跟进 6 条。遇 403 或 429 停止相关跟进。不接受账户页、密钥链接、私有网络、跨站重定向、超 3 MiB 或非文本页面。网络受限时回到宿主或离线证据流程。

已获联网许可且仅涉及**公开论文数据**时，用 `crossref -w ../study --online --doi "已核实的 DOI"` 或 `crossref -w ../study --online --author "公开作者名" --term "公开学术词" --count 5`。每次最多 15 条。只向 Crossref 提交这次指定的公开搜索内容。不要把申请者资料或未公开选题传入。原始返回作为线索，复查作者、正式出版物及日期后再建 works。

## 写入、比对和验收

```sh
python scripts/advisor.py validate -w ../study
python scripts/advisor.py merge -w ../study ../batch.json
python scripts/advisor.py next -w ../study
python scripts/advisor.py run -w ../study
```

按 [数据约定](records.md) 生成 JSON 补丁。新增默认不能覆盖已有事实。更正前重读 `case.json`，通过 `merge --replace` 替换整条记录，建议用 `--expect` 传入 `validate` 返回的原指纹。删除须核对依赖，使用 `{"id":"旧ID","remove":true}` 和 `--replace`。偏好按键更新。批次先做全量校验，旧状态另存 `revisions`。不要并发改同一份工作区。单个工作区内保留修订历史。

- `run` 输出 `out/run-编号`，含 Markdown、Excel、离线网页、`result.json`、`tasks.json` 和 `manifest.json`。相同文件复用旧快照，内容改变则另存。网页与工作簿需放在同一个目录。
- `verify -w ../study --run 实际运行编号` 检查五个产物的文件指纹。`run --baseline 旧运行编号` 另出字段变化，`run --audit 审计编号` 关联旧表位置。详见 [审计手册](audit.md)。
- 正常完成返回 0。输入、文件或网络错误返回 2。`agent` 有受阻或超预算项、`evaluate` 未通过或 `run --strict` 存在质量缺口时返回 3。读取已保存的结果并继续补查。普通 `run` 即使返回 0 也应检查 `quality`，不能把报告已生成写成全部研究已核实。
