# 核对复现条件

对收录的每项方法查阅论文实验设置、附录、作者项目页和官方仓库。分别说明试跑一次和复现主要实验的用量。记录所读版本、访问日期和来源位置。查不到的数据留空。旧项目按已核范围逐步补充。

## 代码与权重

从论文或作者主页确认仓库归属，检查训练入口、推理入口、模型文件和许可。能看到代码不代表有开源许可。仅限非商业研究时注明限制，未找到许可证时写“许可未确认”。代码和权重条款不同时分别说明。第三方复现单独标明。检索失败不能写成作者未公开。

在查询时读取 GitHub 官方仓库页面或仓库 API 的 `stargazers_count`，记录准确数字和当天日期。只有缩写或遇到限流时保留上次有日期的数值，首次查询失败则留空。离线卡片不请求网络，星标不参与学术评价。

| 核查结果 | “复现”中的写法 |
|---|---|
| 作者明确说明未发布实现 | `not_open` 显示“未开源”，附声明链接 `source_url`、说明 `note` 与核查日 `checked_at` |
| 官方仓库有明确开源许可 | `official` 配合 `openness: open` 显示“已开源” |
| 源码可见但仅限研究等用途 | `restricted` 显示“未开源（源码公开，许可受限）”，保留链接与限制 |
| 各组件条款不同，或许可未查清 | `mixed` 标明受限组件，`unknown` 显示“许可未确认” |
| 找到第三方复现 | `third_party` 标明复现团队，星标属于该仓库 |
| 已查但没有找到官方实现 | `not_found` 显示“未找到官方实现” |
| 还未核查 | 省略代码记录或用 `unconfirmed`，复现栏显示“开源状态待核查” |

判断官方许可时将 `openness` 写入 `code`。除 unknown 外，附实际条款 `license` 及链接 `license_url`。如果只发布了某个模块，在 `note` 中说明范围。

## 工作量与费用

| 项目 | 核对方法 |
|---|---|
| 训练 | 按实验分别记录显卡型号、数量、峰值显存、时间、重复次数。卡时等于卡数乘运行小时数，再按场景、种子与阶段累加。并行卡时与实际等待时间分列。 |
| 推理 | 给出任务、输入尺寸或上下文长度、批量、显存、延迟或吞吐。只有同等批量和输入条件下的速度才可外推。 |
| 数据 | 区分数据集总量与本次使用的子集，记录样本数、下载量、解压和中间文件占用。模型文件大小不能当作峰值显存。 |
| 模型调用 | 按模型和轮次分组，计入历史上下文、输出、额外重试和工具费。单次用量不同时拆为多行。使用当日官方单价或用户报价，记录币种、日期和来源。 |

只有硬件型号时不推测最低显存。有用量但没有单价时只报告用量。区分论文实测、作者建议和推算。不同设置分开写，避免把多种可选实验相加。先在 `summary` 概括主要配置和整组工作量，细节放入以下可选字段。

## 数据写法

在 `methods[].reproduction` 中按需填入以下字段。实测数据在方法的 `evidence` 中记录出处。详细示例见 [2DGS](../examples/3dgs/project-data.json) 和[虚构多智能体任务](../assets/example-data.json)。

- `code` 含 `status`（official、third_party、not_open、not_found、unconfirmed）、`url`、`stars`、`checked_at`（年-月-日）、`training`、`inference`、`weights`、`license`、`license_url`。训练、推理和权重用“已公开”“未确认”等短语。
- `training[]` 和 `inference[]` 每项含实验名称 `name` 和依据 `basis`。可补 `hardware`、`gpus`、`minutes`（单次）、`runs`、`gpu_hour_cny`（每卡时人民币）、`input`、`batch`、`memory`、`latency`、`throughput` 和 `note`。有卡数和用时才显示租价试算。
- `datasets[]` 含 `name`、`basis`，可补 `total`、`used`、`download`、`storage` 和 `note`。每项用含单位的短语。
- `calls` 含 `basis`、任务数 `tasks`、每任务工具费 `tool_usd` 和 `models[]`。每行写 `name`、每次 `input_tokens`、`output_tokens` 和每百万 Token 美元单价 `input_usd_per_million`、`output_usd_per_million`。单任务调用次数为 `agents × rounds × calls_per_round + retries`，前三项默认 1，额外重试默认 0。逐行计算输入和输出费用后，工具费每任务只加一次，整组费用再乘任务数。

卡片中的试算只改变当前显示。需要保留预算时，将采用的配置和报价依据写入项目文件。

原文仅有平均调用次数时，可在 reproduction 中用 `call_budget` 保存 model、tasks、per_task、usage_source、price_date、price_scope、input_usd_per_million 和 output_usd_per_million。报价分档时填写 input_limit。未填实际或假设的 Token 用量前只显示次数，不给出总价。
