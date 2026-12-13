# 从原始资料开始的独立测验

此练习使用虚构学校和档案，不需要网络。用于测试宿主助手能否读原文、补漏、消歧、复核时间和资金。`demo` 是已填好证据的界面演示，此处从空白工作区开始。测试前不要查看评分程序、参考答案、其他运行结果或第二阶段档案。

## 第一阶段　发现与冻结

1. 只读 [范围](../assets/practice/scope.json)、[入口](../assets/practice/seeds.json)、[系名册](../assets/practice/hearing.html) 和 [中心名册](../assets/practice/archive.html)。以文件正文为准，域名均用于演示，不要点击。下例从技能根目录运行，换成一个全新、位于技能安装目录外的本地工作区。
2. 用 `init` 导入既定偏好，用 `agent` 先查一个入口，再续跑第二个。第一次退出 3 表示还有入口，继续执行。

```sh
python scripts/advisor.py init -w ../practice --profile assets/practice/scope.json
python scripts/advisor.py agent -w ../practice --seeds assets/practice/seeds.json --budget 1
python scripts/advisor.py agent -w ../practice --seeds assets/practice/seeds.json --budget 1
```

3. 对照两份 HTML 原文，补录落下的在职师资，按机构、院系、档号消歧。非在职人员只放入对应名册的 excluded，保留理由。按原文填写姓名、院系全称、博导与研究标签。按实际分母完成两份 coverage。采集来源要在核实原文后标已核，补足定位，所有核验日统一为虚构核验日。操作使用 [记录约定](records.md) 和 [命令手册](commands.md)。
4. 此时不要添加论文和报考路径。执行 `python scripts/advisor.py freeze -w ../practice --label pool` 并保存指纹。此后保持人员 ID 不变，不能重做发现集来遮盖遗漏。

## 第二阶段　逐项核证

打开 [第二阶段原始档案](../assets/practice/dossier.md)。用同一工作区将每卷证据及档号定位、每条作品和所有渠道加入记录。不同批次、适用人群区分来源，保留镜像作品。渠道用材料里的全称“普通批”和“提前批”，项目、院系、主题和方法使用原文名称。核对步骤时区、本人身份、组招、资金和未披露项目。不能把材料缺失推定为不符合。禁止修改偏好来凑人数。

执行 `run` 和 `verify`，交付报告、冻结指纹、运行编号、首轮漏项与补录说明、证据缺口和结论边界。保留全部工作区内容。测验设计允许未核项和名额缺口，按材料作答。

## 独立评分

评分者在答卷固定后，从配套 GitHub 源码仓库运行 `python tools/grade.py --work 工作区 --run 运行编号`。评分程序独立于三个安装包，不需要给被测助手查看。报告可复核的分项结果。另请人工检查每项原文依据和措辞。测试需使用虚构工作区，别把真实申请资料交给评分者。
