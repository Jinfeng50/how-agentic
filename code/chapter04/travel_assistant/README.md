# 旅行助手：检索与记忆

本章沿用第 3 章的行动循环、工具登记与上下文组装器，在此基础上新增本地资料检索与跨会话偏好记忆。三项[随文实验](../README.md)均直接调用本目录的实现。

## 准备环境

如果尚未安装 `uv`，先执行 `python -m pip install uv==0.12.23`，再在 `code/chapter04/travel_assistant` 目录安装锁定环境：

```bash
uv sync --locked
```

Python 版本与依赖由 `.python-version` 和 `uv.lock` 统一锁定。将 `.env.example` 复制为 `.env`，填入 `BOOK_BASE_URL`、`BOOK_MODEL` 与 `BOOK_API_KEY`。模型须支持 Chat Completions 原生工具调用，纯本地资料任务无需配置 Tavily 密钥。以下命令适用于 Windows、macOS 与 Linux。

> **按需安装扩展与 pip 替代方式**：启用向量检索与重排时执行 `uv sync --locked --extra retrieval`，启用 MCP 时附加 `--extra mcp`。如果使用 `pip`，请先创建独立虚拟环境，再按需安装由 `uv.lock` 导出的 `requirements-lock.txt`、`requirements-retrieval-lock.txt` 或 `requirements-mcp-lock.txt`。

本章默认输入总预算为 32,000 个估算 token（其中预留 4,000 个 token），多次原文回读以及服务返回的推理内容均会计入长度。请确保所选模型服务支持相应上下文长度，也可以在 `config.toml` 中调整预算。预算超限时程序会明确停止，不会静默删除本轮依据。

## 从资料到回答

```bash
uv run --locked python practice.py documents
uv run --locked python practice.py chunks
uv run --locked python practice.py retrieve
uv run --locked python run.py --knowledge --once
```

前三步不调用生成模型，依次演示文档来源读取、文本片段切分、词项命中及周边原文回读。最后一步启动真实模型，自主检索并解释杭州东站的出口与地铁线路信息。默认资料位于 `cases/long_guide/knowledge/`，包含两篇真实长文快照及其出处与年份说明。

如需带页面对照的问答体验，可直接运行[实验 4-2](../4-2_grounded_answers/README.md)，它调用同一个 `run_agent`，并额外将回答与读取到的原文整理为 `experience.html`。

## 在交谈中保存要求

```bash
uv run --locked python run.py --knowledge --memory
```

启动后在对话中告知你的兴趣偏好或步行上限，模型会提炼出候选字段，经你在终端逐项确认后才正式写入数据库。交互中常用命令如下。

- `/new`：清空当前聊天历史，保留数据库中的持久偏好。
- `/memory`：查看当前生效的偏好记录。
- `/quit`：退出程序。

如果另一会话在生成候选或等待确认时修改了同一项偏好，终端可能提示“偏好版本已变化”。助手会跳过这一项，继续确认其他候选。确认结束后，可用 `/memory` 查看当前生效的记录，再提出需要保存的要求。

在本目录运行 `uv run --locked python -m unittest -v test_memory_review` 可验证冲突处理。测试使用临时数据库，不调用模型。

重新启动程序后，同一用户与行程范围可继续读取此前确认过的偏好。带可视化对照的完整流程见[实验 4-3](../4-3_conversation_memory/README.md)。

此外，程序区分临时调整与持久记忆：`/walk 2` 仅修改当前会话的任务状态，`--remember "/walk 2"` 为不调用模型的显式保存入口，`--forget walk_km_per_day` 用于撤回步行上限。偏好默认存储在 `workspace/preferences.sqlite`，适用范围由 `config.toml` 的 `scope` 字段指定，也可以通过 `--memory-path` 指定自定义数据库路径，通过 `--memory-at` 按有效时间查询历史记录。

## 替换资料与检索方法

```bash
uv run --locked python run.py --knowledge-dir ../my_knowledge --once --task "只根据本地资料说明报名条件，缺少信息时明确指出。"
uv run --locked --extra retrieval python run.py --knowledge --retrieval rerank --once
```

把你自己的 UTF-8 Markdown 文档放入 `my_knowledge` 即可直接接入检索。程序会保存文件名、正文哈希与字符区间，源文件改动后会拒绝依据旧版本继续回读。默认词项检索调用 [rank_bm25](https://github.com/dorianbrown/rank_bm25)，向量检索与重排调用 Sentence Transformers（模型仓库固定提交记录在 `retrieval.py` 中，也可在 `config.toml` 的 `[retrieval]` 段填入本地完整权重路径）。

## 顺着代码阅读

1. `knowledge.py`：完成来源读取、切分、词项排序、按位置回读与工具登记。
2. `retrieval.py`、`fusion.py`：提供向量编码、RRF 融合与交叉编码器重排，保持统一的片段数据结构。
3. `memory_review.py`、`memory.py`：串联本轮原话提取、用户逐项确认、SQLite 持久化与跨会话读取。
4. `harness.py`：在每次调用模型前刷新资料版本与当前记忆，再交由既有的 `ContextBuilder` 组装输入。

不启用新开关时，程序继续运行原有的旅行规划任务，MCP、Skill 与工具发现仍可独立组合（例如 `uv run --locked --extra mcp python run.py --mcp --skill --knowledge --memory`）。如需联网搜索，请另行配置 Tavily 密钥。

每次运行产出的 `answer.md`、`messages.json` 与 `requests.jsonl` 分别保存最终回答、工具交互历史与实际模型输入。个人 API 密钥统一存放在 `.env` 中，不要随学习材料公开分享。

## 组合已有的地图能力

第 4 章继续保留 `--maps`、`--skill` 与 `--discovery` 开关，行动循环与上下文组装逻辑保持不变。如需结合地图路线查询，请按[地图服务配置](地图服务配置.md)在本章 `.env` 中补充高德 Key（纯本地检索与记忆实验不需要该 Key）：

```bash
uv run --locked --extra mcp python run.py --maps --knowledge --memory --skill --once --task "先读取我确认的偏好，再根据本地杭州指南介绍断桥；查询龙翔桥地铁站到断桥的步行距离，分别说明指南依据与地图依据。"
```

在该组合任务中，本地指南负责介绍景点特色，地图服务负责提供真实步行距离，持久记忆负责提供已确认的个人要求。如果尚未保存偏好，助手应如实说明缺失，绝不能从地图或公共资料中自行推断个人偏好。
