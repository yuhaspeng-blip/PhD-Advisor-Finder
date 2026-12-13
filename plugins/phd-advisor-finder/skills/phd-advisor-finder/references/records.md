# 数据约定 v1

工作区根文件 `case.json` 包含 `schema: 1`、`profile` 对象和 sources、people、works、routes、coverage、queries 六个数组。`init` 创建这些容器。`merge` 只传有变化的部分，不带 schema。下文各行以字段名为准。无值省略键，不用 null、空字符串或杜撰的默认值。记录 ID 用英文字母或数字开头，可包含下划线、点、连字符，1 至 80 个字符，同类内唯一。时间采用含偏移量的 ISO 8601，日期为 YYYY-MM-DD。完整闭合例见 [example.json](../assets/example.json)。

## 偏好 profile

| 字段 | 格式及含义 |
|---|---|
| title、cycle、as_of | 项目标题、目标入学季字符串、核验时点。未设 cycle 不判可申。截止时刻本身按关闭处理，若官方精确规定边界可另注。 |
| purpose | 默认 application。仅核对名册职务时设 roster，配合 match 为 none，不填写申请目标、硬门槛或 routes。不会提示反查招生和论文。 |
| search_mode | 默认 discover 建议跨渠道检索。仅限给定材料或指定名册时显式选 provided，只核给定范围。不可为提高检查分数而缩小用户范围。 |
| institutions、regions、departments、programs、channels | 各为精确匹配的字符串数组，留空不限制。按培养单位和申请路径判断范围，另存实际任职。不同入口分别建档。 |
| unit_targets | 可按学校列出必须对账的分支，如 `{"云纺大学":["文物保护系","染织研究中心"]}`。学校需在 institutions 内。与 coverage 的 institution 和 unit 逐项对应，缺项产生待办。最低检查范围不限制对其他单位建池。 |
| exclude_institutions、exclude_topics | 排除培养单位，或排除已核实的研究问题与对象标签。相邻而无法确认的方向保留待核。 |
| topics、objects、methods | 用户的研究问题、对象和方法。分开列。选择可核实的标签，不要整段搬入私有申请材料。 |
| aliases | 规范词到同义词数组的映射，帮助生成检索词与识别标签。机构硬条件仍比较规范名。 |
| match | any 为任一标签，topic 为问题，topic_or_object 为问题或对象，topic_method 为问题和方法各有交集，all 为每条已设轴各至少一项，none 仅在无需研究匹配时使用。未命中不能证明反证。 |
| since、paper_types、author_roles、min_papers | 窗口起日含当天，止于 as_of 当地日。类型默认 journal，作者位置不限制，缺省最低 0 篇。标签按本轮统一字符串。仅已核作者且相关、日期类型合格、出版依据成立的作品计数。 |
| require_full_funding、require_consent、require_capacity、require_advisor | 布尔值，缺省 false。依次要求明确全额资助、接收意愿、个人余量和博导身份。年度目录和申请条件总要核查。 |
| requirements | 额外硬条件的字符串数组。将复杂的资助细节、语言、排名年度或身份限制拆成可独立判断的条目。每条在 route.requirements 里给出判断与来源。 |
| target、quotas | 总人数目标，0 表示不额外设总限。quotas 为地区到最低人数的对象。只设地区配额时目标取总和。先在可行路径中分配不同人员，再按偏好补足，单列地区缺口。 |
| priority | 依次比较的字段数组，可用 topics、objects、methods、papers、funding，分别为已核证的命中标签数、合格成果数和是否证实全额资助。缺省依次比较这五项，同值按姓名和 ID。未指定总数时保留所有合格人员。 |
| max_age_days、language | 正整数限制时效性事实的核验年龄，0 不设上限。language 取 zh、en、both，影响查询模板，不翻译用户研究术语。 |

## 事实与证据

判断字段如 advisor、listing、criteria、capacity、consent、额外条件 value 取字符串 `yes`、`no`、`unknown`。其余开关如 verified、relevant 用布尔值。来源编号由本轮自定，原文不能访问或发生冲突时不提升为真。

### sources

每条必填 `id kind title checked`，另需公开 `url` 或可定位的 `locator`。`checked` 记录核验日。使用 `note` 概述支持的事实和局限。`verified:true` 只给已核原文。`disputed:true` 暂停采信。`supersedes` 引用被更正的同类、同范围旧来源，补充 note，更新使用旧来源的记录，旧值可在修订历史中查看。

- faculty / roster 核实任职。lab 支撑研究，不能单独证明教师资格。publication / index 对应正式出版物或可信学术索引。新闻、摘要和转载用 secondary。
- directory 支持年度招考目录。notice 对应简章、截止、申请条件或专项说明。funding 和 statement 分别表示正式资助文件与可追溯的个人说明。个人说明只保存已获准记录的结论和脱敏定位。
- 人事和名册来源填 institution。所有招生类来源须填 institution、cycle、channel，与具体路径完全一致，专业特定的再填 program。不同渠道各建来源。`subjects` 可列关联人员 ID，`work_ids` 可列作品 ID，给出后会拦截误配。单人或单篇来源尽量填写，集合来源逐项核对位置。

公开采集同一范围的页面发生变化时，新增未核来源可以通过 `review_of` 关联同网址旧版本，旧版本暂停采信。比较原页面的适用条款。确定是更正时用 `supersedes` 和说明替换引用，未解决时保留冲突。仅属页面布局变化则在核对后移除 `review_of`，为实际支持判断的原文更新定位和核验日。不要因为采集时间更新就直接延长资格有效期。

### people

必填 `id name institution`，其余可填 department、faculty_source、advisor、research_sources、topics、objects、methods、aliases、identifiers、discovery、note。faculty_source 指向 faculty/roster。research_sources 为研究证据编号数组。aliases 放姓名变体，identifiers 用稳定个人主页或 ORCID，不能用一组人共享的机构页。按人去重后再计算配额。关键词是受控标签，需读原文后填写。用 note 说明交集和差距，discovery 记录命中渠道。

### works

必填 `id person title`。type（如 journal、conference、preprint）、date、venue、doi（不含网址前缀）、role（如 first、corresponding）、source、relevant、author_confirmed、note。作者已核且相关才把两个布尔字段设为 true。每人每篇各建一条，按同人 DOI 或归一化标题去重。只有年份时不填 date，在 note 写已知粒度。未达到最低数，保留证据不足状态。

只有资料明确覆盖完整成果范围时，可在 people 对应人上填 `works_complete_source`，引用当日已核实的 publication、index、faculty 或 statement。该来源的 `subjects` 必须包括本人，`note` 须说明时段与穷尽依据。只有已确认完整且连同待查成果也不可能达到篇数时才按硬性不足排除。不能把普通检索无结果、主页没有更新或个人 CV 节选当作完整证明。

### routes

必填 `id person institution program cycle channel`。补充 department、region、code、direction、note。相同导师、不同培养单位或渠道要分行。不能以项目总计划折算成个人余量。 同人、单位、院系、地区、入学季、渠道、专业、代码和方向都相同的记录不能用不同编号重复录入。区分实质不同的渠道或方向，资料更正时保留旧证据并更新同一条路径。

- `directory` 是目录来源，`listing` 表示该渠道的列名或有正式依据的组内资格，不能只凭组名。`mode` 填 group、individual 或 unknown。
- `notice` 是简章来源，`criteria` 为该申请人所有适用的申报资格。没有获知申请者条件时不代填 yes。
- `opens` 及必经步骤 `deadlines` 需要明确时区。每步填 `step` 和 `at`，可用 `source` 单独覆盖简章来源，已完成步骤再给 `done_at`。无证据不得设 `schedule_complete:true`。仅有日期或未知时区会进入待核。所有步骤已完成时转核提交状态。
- `funding` 可用 full、partial、none、competitive、unknown，`funding_source` 指向 funding 或 notice。`capacity` 和 `capacity_source` 仅用于个人剩余名额，须有 statement 或明确的 notice。`consent` 和 `consent_source` 仅用明确的 statement。已核信息未满足全额要求时按 partial 或 none 判断，竞争资格仍待核。 个人余量和接收意愿的依据必须在 `subjects` 中明确列出人员 ID。院系总指标或泛化表述不代表每位导师的个人情况。
- `requirements` 格式为 `{"条件名称":{"value":"yes","source":"S1","note":"支持判断的具体位置"}}`，缺证用 unknown。适用的 notice、directory、funding 或 statement 均须与该路径的单位、渠道和年度吻合。

### coverage 与 queries

- coverage 必填 `id institution unit source`。`expected` 为真实的名册分母，`members` 为已展开人员 ID 数组，`excluded` 按 `{"name":"对照项","reason":"原文依据与排除理由"}` 填。`complete:true` 表示已展开所有相关分支，程序核对数量和来源，不替代人工确认。缺口记 note。 来源列有 subjects 时成员须在该清单内。仅查名册时，指定的 departments 需与人员院系或已对账的单位名称吻合。
- queries 必填 `id query status`。done 附非空 sources，empty、blocked、skipped 附 note 注明边界。与计划相同的 query 原文可消除对应待办。适配检索词时记录实际查询，不伪造已执行计划。未按原式执行的分支仍会被列作待核。

## 最小批次示例

以下为虚构离线资料。演练时把核验时点设在资料日期以后。例子没有任何招生来源，只能建池。

```json
{
  "sources": [
    {"id":"F1","kind":"faculty","title":"虚构档案中的教师名册","checked":"2042-01-06","institution":"镜川学院","locator":"演练名册第 2 行","verified":true,"subjects":["P1"]}
  ],
  "people": [
    {"id":"P1","name":"隋杉","institution":"镜川学院","faculty_source":"F1","research_sources":["F1"],"topics":["馆藏保护"],"methods":["显微成像"],"discovery":"名册"}
  ]
}
```
