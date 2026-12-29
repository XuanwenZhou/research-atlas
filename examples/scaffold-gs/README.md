# 从一篇 Scaffold-GS 论文出发

[下载离线演进图](https://github.com/XuanwenZhou/research-atlas/releases/download/v1.2.1/research-atlas-scaffold-gs.html) · [查看原始论文](https://arxiv.org/abs/2312.00109) · [查看独立数据](project-data.json)

只需把论文交给 Skill。例如输入下面这句话。

> 使用 $research-evolution-map，从 https://arxiv.org/abs/2312.00109 回溯锚点表示从哪里来，后续有哪些改进，整理成一张独立演进图。

打开 [index.html](index.html) 即可看到目标论文，标题下的“开创点”说明锚点如何减少存储开销。点击箭头可查原文位置，切换“复现”可看仓库、许可和实验条件。

![Scaffold-GS 的独立演进图](../../docs/images/scaffold-gs-trace.png)

## 图里的四条关系

- **3DGS → Scaffold-GS**。从逐个优化高斯转向按视角从锚点生成高斯。
- **Scaffold-GS → HAC**。用锚点位置预测属性的概率分布，减少模型存储量。
- **Scaffold-GS → Octree-GS**。把锚点按八叉树分层，远处场景可以少绘制一些高斯。
- **3DGS → SOGS**。同期的另一条压缩路线把高斯属性排入二维网格。这篇论文没有被连到 Scaffold-GS。

示例围绕一个问题选读五篇原文。OpenAlex 前向引用只取首页，未穷尽所有后作。各论文的实验场景、设备和基线配置可能不同，性能差异应在同一实验内比较。

## 本地重建

在仓库根目录执行以下命令。它只读取本目录的数据和通用构建程序。

~~~bash
python scripts/build_html.py examples/scaffold-gs/project-data.json --output output/scaffold-gs/index.html --strict
~~~

要换一篇论文重新调研，参见[单篇论文回溯](../../references/research-workflow.md#单篇论文回溯)。
