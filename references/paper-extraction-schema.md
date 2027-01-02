# 数据契约 1.0

顶层必需数组 papers、methods、groups、edges、surveys、research_tracks，metadata 为对象。允许附加审计字段。未知字符串用 null，列表用 []；必需 ID/名称不能空。ID 使用字母、数字、下划线、点、冒号或连字符，每个实体数组内唯一；边 ID 在全域与专题间全局唯一。勿用数组序号重建已有身份。

## papers

id、title（完整标题）、authors（原署名顺序字符串数组）、url、doi、arxiv_id；first_public_date、publication_date 分列，格式 YYYY / YYYY-MM / YYYY-MM-DD，精度不足不造日。date_basis 说明最早记录的证据范围，不把 arXiv v1 当绝对首次公开。venue、publication_status（preprint/accepted/published/unknown）。verification（verified/partial/pending/disputed）、provenance[]、evidence[]。字段级证据优先，总体已核不能掩盖缺项。

新增记录填 inclusion_reason、route_status（existing/new_branch/bridge）、related_method_ids。aliases、previous_ids、legacy 保存别名、合并身份和无损旧记录。

### 发表与奖项

逐篇按题名、作者和版本核对出版社、正式论文集、会议日程或录用公告。把期刊或会议简称和年份写入 `venue`。经核实的期刊发表与会议报告可以并列。区分已录用和正式发表。只有预印本时标明平台和预印本状态，保留首次公开日期。同名会议摘要不能直接认作正式全文。

查主办方获奖公告、证书和提名名单。核对具体论文、奖项全称、年份和颁发方。多年后颁发的奖按实际获奖年份填写。仅把明确授予论文的奖项记入论文，作者个人荣誉、竞赛名次和展示形式分开处理。最终获奖后，同一奖项只保留获奖结果。

在每篇已核论文上填写 `recognition` 对象，旧项目可缺省。信息不全时保留已核字段，不得虚构获奖或断言未获奖。

| 字段 | 内容 |
|---|---|
| `checked_at`、`venue_url` | 核验日期 YYYY-MM-DD 和发表、录用或预印本出处 |
| `presentation`、`presentation_url` | 可选。按日程写 Oral、Spotlight、Highlight、Poster 等及来源。若跨会展示，写清实际展示会议和年份 |
| `award_sources` | 实际查过的官方获奖或提名名单网址数组。名单无法打开、年份不符或只有搜索摘要时留空 |
| `awards` | 数组。每项写入 `kind`（award 或 nomination）、`name`、`issuer`、整数 `year` 和官方 `award_url`。同一论文可以获得多项不同的奖 |

速读卡片在论文标题下显示两行，可分别关闭。查过名单但没有匹配时显示“未查到获奖记录”，缺少有效名单时显示“待核实”。完整依据保存在项目和 CSV。图中节点不追加刊会与奖项。新一轮收到论文时回查先前预印本、待核项目和后来颁发的奖项。

新建单篇回溯项目用 `metadata.trace_intensity` 记录 quick、deep 或 extended。对照目标版本的文末书目后，在其他论文上填写 `seed_reference`。列入书目为 true，核实未列入为 false，尚未核对为 null。数据库没有返回一篇论文时，不能据此填 false。检索来源与技术关系另记。报告按方法关联的论文去重，排除目标论文。旧项目可不填。

## methods

id、name、paper_ids（至少一个有效论文）、primary_group、group_ids（含主分类）、tags、aliases、modules；分析字段 problem、mechanism、contributions、value、scenarios、limitations 为字符串或 null。featured 布尔及 featured_reason；classification_basis、verification、provenance、evidence。一文多法写分拆理由，别名不得重复建方法。name 优先采用论文简称或简短技术短语（建议 ≤ 36 字符，清洗裸 LaTeX 数学语法，如 `$L^{2}DGS$` 转为 `L²DGS`），完整标题保存在 paper.title。problem 与 mechanism 分开提炼；只有单句机制概述时将 problem 置 null，不得复制 mechanism 充当 problem。

## groups

id、name、parent_id（一级 null，二级指一级）、definition、problem、rationale、representative_method_ids、index。survey_mappings 保存原综述分类及异同，candidate_alternatives 保存争议。主归属优先二级，可先保留一级待补，不创建无依据空壳。groups 数组须按“一级分类紧跟其全部二级子类”连续排列；增量新增二级子类时插入所属一级分类末尾并重排 index，不改变已有 ID。

## edges

id、source、target 指方法 ID，起点是前驱，终点是使用者；论文经 paper_ids 追溯。type 仅 direct/extension/borrow/theme。description、basis、claim_basis（fact/inference）、confidence（0–1，未校准时用 null，已核原文事实无需估计概率）、verification、evidence[]。theme 存储顺序无继承语义。已核非 theme 边必须为 fact，有原始全文证据、位置和核验日期；仅凭题名/元数据记录不得标为 fact；推断继承候选只能待核并明确显示。同一对方法已有技术边时不重复添加 theme 边。

## supporting_relations

可选顶层数组。每条填写全局唯一的 `id`、已有方法的 `source` 和 `target`、`type`、简短的 `description`、说明实际用途的 `basis` 和 `evidence`。只收录 `claim_basis=fact` 且 `verification=verified` 的记录。来源指向采用者，同向同用途的多个依据合并在一条内。

- `implementation` 记录官方实现的具体调用。证据使用 `source_type=repository`，给出固定版本文件链接、配置或行号。
- `evaluation` 记录评测借鉴。证据使用 `source_type=primary_paper`，注明终点论文实际使用指标或协议的位置。

两类都须提供 `access_level=full_text`、来源、定位、核验日及概述或短摘录。新增批次可提供同名数组，用 `edits` 修订时补充对应类型的新证据。补充关系不写入专题的 `global_edge_ids`。待核线索留在复核清单。

## 来源和证据

provenance[]：survey_id（来自综述时）、reference_label（如 [42]）、locator（节/页/表）、url 或 source_id（本地材料键）、access_level（full_text/abstract/survey_paraphrase/metadata/legacy_import）。

evidence[]：field、url 或 source_id、source_type（primary_paper/survey/publisher/registry/legacy/synthetic）、access_level、locator、summary、可选短 quote、checked_at。支持哪个字段要明确。url_status 为 verified/pending/invalid 并保存访问日志；链接可达不等于支持论断。

## 其他顶层

surveys：id、title、url/source_id、authors、日期、access_level、taxonomy（原分类）、references（参考文献及编号）。

research_tracks：id、name、definition、enabled、method_ids、groups（同分类形状）、assignments（method、primary、memberships、role、reason）、edges（专题新增）、inclusions/exclusions（ID及理由）、global_edge_ids（可选，选择复用的全域边ID），可选 sections、update、date_audits、evidence。

metadata：schema_version="1.0"、domain、title、description、version、search_cutoff、search_range、search_log（实际 date/channel/query/scope/hits/included/excluded/failures）、coverage_limitations、first_html_delivered（交付记录）、review_decisions、unresolved、is_synthetic。统计由脚本计算，不能相信手填数量。完整示例见 assets/example-data.json。

## 可选扩展

项目格式仍为 `1.0`。旧项目可省略以下全部字段。

- `methods[].milestone` 每方法至多一项，填 `kind`（field、branch 或 breakthrough）、`scope`（具体范围）、`reason`（判断依据）、`paper_id`（须属于该方法）、`verification` 和 `evidence[]`。只有 verified 显示。代表性 `featured` 独立保留。
- 新标注在 `milestone.point` 中用一句话说明[开创点或突破点](evidence-and-verification.md#开创与突破)。界面自动添加标签。旧记录省略此字段时显示原有的 `reason`，不自动推断新结论。
- 标注证据沿用原字段，增加 `role`。开创需原文 origin、前作 prior_art 和独立采用 adoption。领域开创至少提供两条不同分支的独立采用文献。突破需可比实验 comparison 和独立验证 replication。前作可引用摘要，其余须有原始全文、定位、概述和核验日。程序能检查来源是否重复，团队独立性与实验可比性由研究者回查。
- `methods[].reproduction` 保存代码、复现概览、训练、推理、数据规模和调用费用，详见[复现指南](reproduction.md)。来源类型可补 project、repository 和官方价目表。
- `metadata.target_method_id` 指定独立图的目标方法。每个方法都应在 `evidence` 中提供原始论文的正文或摘要位置。全图限于已核事实技术边，可以保留没有连线的并行方法。
- `research_tracks[].target_method_id` 指定已有库专题的目标，必须属于 `method_ids`。省略 groups 与 assignments 时复用全域分类。专题仅显示有原文依据的已核技术边，全域数据保持不变。

## 持续调研批次

由 Codex 根据已核材料生成 `batch.json`。下例是供独立分类使用的草稿。合入前须按[补检与分类复审](continuous-review.md)填写 `audit.taxonomy` 和 `audit.branches`。命令行的 `--replay-legacy` 仅供重放旧批次。已开始复审的项目须持续复审。

~~~json
{
  "id": "round-02",
  "date": "2026-12-30",
  "domain": "三维表示与压缩",
  "inputs": ["hac-paper"],
  "search": {"scope": "复读 HAC 和 Scaffold-GS 的方法段落"},
  "focus": [{"method_id": "hac", "reference_checks": {"seed-paper": true}}],
  "review": [{
    "group_id": "compression",
    "methods": ["hac", "seed"],
    "finding": "HAC 这里改变的是锚点属性的编码方式，保留锚点表示。",
    "question": "固定渲染质量后，哪些属性贡献了主要的空间节省？"
  }]
}
~~~

- `inputs` 只列用户本轮补充且已核对的论文 ID。`review` 的每项判断对应分支、方法和可选的下一步问题。原文位置在方法与关系记录中。每轮加到 `metadata.study_rounds`，同一批次不能重复提交。
- 当正文证据回答了旧问题，在对应的 `review` 条目里用 `resolves` 数组逐条列出原待核问题，在 `finding` 写明结论。已解答的问题移出待核清单，在核验报告中保留。部分解决时把剩余问题写入本轮 `unresolved`。
- 新记录按原格式放进 `papers`、`methods`、`groups`、`edges`。候选重复须先核对。改旧记录用 `edits`，每项包含 `table`、`id`、`before` 和 `after`。前后只列同一组要改的字段，旧值必须和项目一致，新增字段的旧值为 null。改写机制、贡献或局限时一并更新 evidence，旧记录保留在 change_log 中。
- `focus` 指定可切换的论文入口。可带 name、definition、intensity 和额外并列的 `parallel` 方法 ID。`reference_checks` 按论文 ID 分别记录该起点书目中有（true）或没有（false）的工作，未核的键省略。旧 `seed_reference` 仅描述最初的论文。书目和技术关系分开统计。
- 从单篇项目继续时，原范围会保留为首个专题。之后仅对 `atlas_trace` 标记的专题重算前驱和后继。未托管的人工专题不变。可选字段还有 description、version、coverage_limitations 和本轮追加的 unresolved。
