# 展览讲义校样与合稿

公益展览馆的撰稿员提交展签和藏品出处，版务员按页栏容量排版。两条同文展签仍可分别选排。校对员领样后可断开正式服务，在本地剪贴、复印和校字，再逐件回交。印前人员按正式预览核印，封册后凭册号领取固定内容。

## 运行

需要 Python 3.11 标准库。以下命令从项目根目录执行。标准检查入口由平台物化时提供。

```sh
python3 -B check_project.py
python3 -B demo.py
```

演示使用 `samples/handout.json` 和自动清理的演练库。直接运行 unittest 时使用 `python3 -B -m unittest discover -s tests -t .`。需要保留人工演练数据时，可分别启动以下两个服务。

```sh
python3 -B -m book.edition.http --db formal.sqlite --port 8765
python3 -B -m book.proof.http --db proof.sqlite --port 8766 --formal-url http://127.0.0.1:8765
```

两个数据库文件独立保存。服务只监听回环地址。调用方是同一本机的馆务进程，领样号和本台号用于业务归属。ID 使用 1 至 80 个 ASCII 字母、数字、点、下划线或连字符，首字符为字母或数字。系统生成的册号为 `print-` 加稿轮号。正文以 JSON 字符串传递，不能为空字符串。空白、换行和 Unicode 码点保留。出处不能为空白。

## 正式服务

| 接口 | HTTP 路径 | 请求与结果 |
| --- | --- | --- |
| I1 | `POST /submissions` | `submission` 和有序 `entries`。每签含 `entry`、`text`、`source` 和可选 `revision`，缺省为 `v1`。同号同参复领。 |
| I1 | `GET /submissions/{submission}` | 读取冻结录稿。`GET /originals/{entry}/{revision}` 查同一固定修订和出处。 |
| I2 | `POST /rounds` | `round`、`submission`、有序 `pages` 和有序 `placements`。每页含 `page` 和 `columns`，每栏含 `column`、`width`、`height`。每个排位含 `entry` 和 `column`。返回正式预览。 |
| I2 | `PATCH /rounds/{round}/columns` | `changes` 中的每项为 `{ "column": "west", "remove": true }` 或 `{ "column": "east", "width": 4, "height": 2 }`。可带 `placements` 补排尚未入版的冻结展签。整次按候选版面检查。 |
| I5 | `POST /intake` | 原样提交 I4 返回的操作件。返回 `accepted`、`pending` 或 `rejected` 和原操作号。操作号在正式服务内唯一。 |
| I5 | `GET /receipts/{op}` | 查已有实收结果。待收按原件重投续办，已结同参复领终局。 |
| I6 | `GET /previews/{round}` | 返回稿轮、录稿和有序 `pages`，各栏含 `width`、`height`、`used` 和有序 `entries`。展签含 `entry`、`text`、`source`、`root`、`revision`、`origin` 和 `lines`。 |
| I6 | `POST /previews/{round}` | 校样服务首次领样使用。传 `proof` 和 `station`，固定其领样依据并返回该次预览。同领样号同参复领。 |
| I7 | `POST /seals` | `round` 和 `request`。有待收时返回 `pending`、`open` 和原号。结清后原参续办可领 `edition` 与 `sealed` 回执。`GET /seals/{request}` 查已有申请。 |
| I8 | `GET /editions/{edition}` | 返回 `edition`、原 `seal` 回执及冻结 `preview`。 |

页和栏按请求列表顺序编号。栏号在稿轮内唯一。栏内按排位顺序显示，剪贴或复印落到目标栏末尾。栏宽单位为 Unicode 码点，栏高单位为行，尺寸必须为正整数。显式 LF、CRLF 或 CR 切开一段。每段占行是码点数除以栏宽向上取整，空段也占一行。空栏占零行。尺寸变更和收件均按当时的正式版面验算。超高候选整次拒绝。

## 本地校样服务

| 接口 | HTTP 路径 | 请求与结果 |
| --- | --- | --- |
| I3 | `POST /proofs` | `round`、`proof` 和 `station`。返回 `fixed` 固定输入和 `draft` 当前工作稿。 |
| I3 | `GET /proofs/{proof}` | 从本地读取固定输入和当前工作稿。 |
| I4 | `POST /operations` | 共同字段为 `proof`、`op`、`kind` 和选中的 `entry`。`cut` 增加 `column`，`copy` 增加 `column` 和新编号 `copy`，`edit` 增加 `text`。返回可逐件交回的操作件。 |
| I4 | `GET /operations/{op}` | 从本地读取最初的操作件。工作稿后来发生变化时，原件仍可复取。 |

例如将 X 剪到西栏后改字。先将两次操作保存到本地，再分别把返回的 JSON 提交到正式服务。

```json
{"proof":"P","op":"M","kind":"cut","entry":"X","column":"west"}
```

```json
{"proof":"P","op":"E","kind":"edit","entry":"X","text":"陶罐"}
```

操作件包含 `version`、`round`、`proof`、`station`、`op`、`kind` 和 `data`。它记录实际选中的展签、必要的复印关联，以及编辑时看到的位置。剪贴不会改变原件身份，先到的原件改字在当前正式位置验算并显示。剪贴获准后同一展签随正式位置移动，剪贴退回后原位置和已办改字仍有效。新副本的改字先到时只记待收，复印办成后重投原改字件即可续办。复印退回时相关待收件会结为拒绝。对新副本再次剪贴或复印时，先交回建立该副本的复印件。

JSON 请求成功处理返回 HTTP 200。I5 的业务拒绝也是可查询的回执。请求格式或字段错误返回 400 或 422，无记录返回 404，原号冲突或已封册写入返回 409，首次领样暂时无法联系正式服务返回 503。已结实收和成功封册的原参复领在封册后仍可用。未交本地工作不计入封册待结，已实收待收件计入其所在稿轮。重复启动保留已有数据。
