# 补检与分类复审

每批先读完相关论文，再决定是否改动全图。Codex 整理下列文件。用户只需提供论文。图上仍然只展示分支、工作和有原文依据的关系。

## 根据问题补检

先读每篇起点的主实验表，抄出所有外部对照，逐项判断是否属于同一任务。回到正文找每个关键步骤的来源，再查独立后续。另用问题描述、旧术语和不同的输入输出搜索平行方法。发现相反结果、陌生术语或近年空白时，追加问题，优先补查可能改变判断的工作。

每个问题分配一次独立的检索额度，按分支轮流展开。下面是 `questions.json` 的示例。只提交公开 DOI 或 OpenAlex 编号及可公开查询的检索词。

~~~json
{
  "intensity": "deep",
  "questions": [{
    "branch": "场景压缩",
    "question": "怎样压缩锚点属性？",
    "seed": "10.48550/arxiv.2312.00109",
    "queries": ["anchor feature compression", "entropy coded gaussian splatting", "compact scene representation"]
  }]
}
~~~

~~~bash
python scripts/investigate.py questions.json --output-dir searches --limit 3
python scripts/investigate.py questions.json --output-dir searches
~~~

第二条命令接着执行尚未查过的问题。每项可指定 `intensity`、`anchors`，上限沿用[单篇回溯](research-workflow.md#选择回溯强度)。`queue.json` 区分排队、检索不完整和待阅读。用 `--retry-incomplete` 重查有缺口的任务，先前的候选留在 `history/`，合并时一并去重。换日期重新调查请用新目录。索引受阻时另查会刊、作者页面或其他索引。

**候选仅供筛选。** 对照原文写步骤、条件、结果与失败案例。推测明确标出。引用和实验对照本身不足以连边。快速档优先完成直接来源和主要对照。深度档再查各分支的平行方案与后续，扩展档加入早期术语和跨领域来源。各档使用相同的原文标准。

## 检查遗漏的关系

每批合并后，检查新论文怎样使用旧方法，也检查旧论文是否采用了这次才补入的早期工作。回看旧文之间的联系，优先查跨分支的通用模型、训练方法、损失和渲染组件。检查孤立节点时，先判断它是否本来就属于独立路线。

合并命令自动生成同名 `.relations.json`。构建时的 `relation-review.json` 默认只检查项目内的方法字段与证据摘要。若有本地正文，给合并或构建命令加 `--texts pages.json`，或单独执行下列命令。没有旧项目时省略 `--previous`。

~~~bash
python scripts/review_relations.py next/project.json --previous project-data.json --texts pages.json --output next/review-pages.json
~~~

`pages.json` 用论文 ID 作键，值为按 PDF 页序排列的字符串数组。空页留空字符串。正文保留在本地，报告只保存命中位置、缺少正文的论文和检查范围。短英文名称按原大小写匹配，拼写变体可录入别名。缩写、扫描件和跨页断词可能漏检，还需对照文末引文和方法描述。

回读命中的方法、训练、实验和附录段落，必要时再核对官方实现。按[实际用途](relationship-classification.md)记录。专题外的上游单列，范围合适时保留原边界。核实后更新相关专题，重建并复测。未提供正文时，明确说明仅查过项目文字。

## 每批都要复审

1. 沿项目既有问题和用户确定的范围，先按旧规则安置新论文。比较论文自身的任务、输出和评价对象。工具被某篇论文采用，可出现在它的专题里。
2. 按[批次格式](paper-extraction-schema.md#持续调研批次)准备草稿。下列命令生成两份卡片，只保留问题、机制、贡献和局限。先留出一部分旧工作，再由独立阅读者归类。对齐类别含义后，把每张卡片的 `key` 映射到拟采用的分支 ID。脚本隐藏结构化标签，正文可能仍有方法名。
3. 对照旧方案，找最能推翻新边界的工作，回读证据。仅换模型时优先保留。分类修改须能解释具体旧问题，逐项说明新增歧义。检查受影响分支的所有成员、早期与近期代表、标注和专题。再次移动同一方法须补出此前遗漏的正文位置。
4. 修改分类时另做一次反序独立判断，再检查留出的旧工作。多起点时比较不同加入顺序及合批结果。若顺序改变关键结论，保留原结构，补查分歧。仅让脚本反转卡片顺序不能代替独立判断。

~~~bash
python scripts/review_atlas.py blind prev.json --batch batch.json --output first.json
python scripts/review_atlas.py blind prev.json --batch batch.json --reverse --output second.json
~~~

## 合入与回退

把以下两部分放入批次的 `audit` 对象。

| 字段 | 内容 |
|---|---|
| `taxonomy` | `decision` 取 `keep` 或 `revise`。写入分类依据 `criterion`、决定理由 `reason`、边界反例 `counterexample`、全库独立判断 `independent`。与最终归属不同的工作在 `exceptions` 中按方法 ID 解释。 |
| 调整时的附加字段 | 在 `taxonomy` 中补充代价 `tradeoff`、旧方法留出名单 `holdout`、反序判断 `reordered`、各旧方法改类理由 `moves`。两次分类均为卡片键到主分支 ID 的字典，理由为方法 ID 到文字的字典。 |
| `branches[]` | 每个重点问题记录 `name`、对照表出处 `source`、逐项抄录的名称数组 `expected` 和等长的 `baselines`。没有对照时两项均为空数组，用 `no_comparisons` 说明原因。 |
| `baselines[]` | 每项有 `name`、`reason` 和 `decision`。收录填 `included` 并给出有正文依据的 `method_id`。排除填 `excluded`，待查填 `pending`。 |
| 分支补查 | `checks` 的 `prior`、`parallel`、`followup` 逐项填布尔值。`rounds[]` 按实际顺序写 `query`、`source`、`finding` 和布尔值 `changed`、`blocked`。用 `gaps` 数组列缺口，`next` 写下一步。 |

对照均已处理、三项核查完成、无缺口，且连续两次独立补查未改变判断时，可暂时结束该分支。重复查询不累加，受阻或改变判断后重新计数。其余分支必须填写下一步。脚本检查记录的一致性，原表是否抄全、论文结论和两次判断是否独立仍须人工核实。

~~~bash
python scripts/extend_atlas.py prev.json batch.json --output next/project.json
python scripts/build_html.py next/project.json --output next/index.html
python scripts/review_atlas.py restore prev.json next/project.json --placements placements.json --output restored/project.json
python scripts/build_html.py restored/project.json --output restored/index.html
~~~

最后两条命令在副本中试回退。仅恢复最近一批前的分类。若新方法引用了旧版没有的分支，逐项指定旧版位置，例如 `{"new-id":{"primary_group":"compression","classification_basis":"沿用旧版编码任务定义"}}`。没有此类方法可省略 `--placements`。重新核对新增文献、证据、人工专题与连线。回退前的判断仍在历史里。
