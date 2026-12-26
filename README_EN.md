<div align='center'>
  <img src="./docs/assets/site/How-Agentic.png" alt="How-Agentic Banner" width="100%">
  <h1>How-Agentic</h1>
  <h3>🐋 Designing an AI Agent from Scratch</h3>
  <p><em>From core concepts to system design, from context organization to environment interaction — understand and design agents that can take action.</em></p>
  <img src="https://img.shields.io/github/stars/datawhalechina/how-agentic?style=flat&logo=github" alt="GitHub stars"/>
  <img src="https://img.shields.io/github/forks/datawhalechina/how-agentic?style=flat&logo=github" alt="GitHub forks"/>
  <a href="https://github.com/datawhalechina/how-agentic"><img src="https://img.shields.io/badge/GitHub-Project-blue?style=flat&logo=github" alt="GitHub Project"></a>
  <a href="https://datawhalechina.github.io/how-agentic/en/"><img src="https://img.shields.io/badge/%E5%9C%A8%E7%BA%BF%E9%98%85%E8%AF%BB-Online%20Reading-green?style=flat&logo=readthedocs&logoColor=white" alt="Online Reading · 在线阅读"></a>
  <img src="https://visitor-badge.laobi.icu/badge?page_id=datawhalechina.how-agentic&left_color=%23555&right_color=%23007ec6" alt="Page views · Visitors">
</div>


## 🎯 Project Overview

> <em>Many readers who finished the Datawhale open-source project [Hello-Agents: Building an AI Agent from Scratch](https://github.com/datawhalechina/hello-agents) wanted to go further — to understand why agents can act reliably and which research directions are worth exploring next. How-Agentic aims to take that understanding one step deeper.</em>

2025 was called the "Year of Agents," and 2026 has already brought a wave of agent-driven applications. Previously, [Hello-Agents](https://github.com/datawhalechina/hello-agents) systematically covered core agent fundamentals through 2025, and [Agent Learning Hub](https://github.com/datawhalechina/Agent-Learning-Hub) (released in May 2026) organized a concise learning roadmap and open-source project index. Following this thread, we hope to use **How-Agentic** to cover and clearly explain the key concepts and representative applications emerging in 2026.

At the same time, learning with AI tools is now the fastest and most effective way to study. Given that, what is the value of writing a tutorial today? I prefer to view **How-Agentic: Designing an AI Agent from Scratch** as a **learning handbook**. It aims to organize essential agent concepts in concise language, preserve strong hands-on practicality, and walk through the design principles and implementation methods behind several popular agent applications in Part II. Throughout your study, we **strongly encourage learning and building alongside AI tools**.

## 📚 Quick Start

> **Maintainer**: Sizhou Chen (Datawhale Member · [GitHub](https://github.com/jjyaoao) · [RedNote](https://www.xiaohongshu.com/user/profile/67b9cc34000000000e013517))

<div align="center">
  <p>📖 <strong>Reading:</strong> <a href="https://datawhalechina.github.io/how-agentic/en/">Read Online (EN)</a> · <a href="https://datawhalechina.github.io/how-agentic/zh/">中文在线阅读</a> · <a href="tools/README.md">Local Reader</a> &nbsp;｜&nbsp; 💬 <strong>Community:</strong> <a href="https://github.com/datawhalechina/how-agentic/issues/1">WeChat Study Group QR</a></p>
  <p>⭐ If you’ve found this project helpful, consider giving it a star to support future updates!</p>
</div>

## 📖 Contents

**Part I establishes a shared foundation; Part II offers independent topic tracks.** Part I systematically introduces the core mechanics of AI agents paired with hands-on experiments so you can see system design choices and trade-offs in action. Part II explores six specialized directions — Agent Memory, Multi-Agent Collaboration, Self-Evolving Agents, Agentic RL, Embodied Agents, and Agent Infra — pairing full-featured theme projects with focused experiments so you can jump into any topic that interests you.

<details open>
<summary><strong>Part I: Agent Fundamentals</strong></summary>

We recommend reading Chapters 1–4 in order, progressively adding tool orchestration, context management, knowledge retrieval, and memory to the same Travel Assistant codebase.

| Chapter | Core Content | Hands-On Practice |
| --- | --- | --- |
| [Chapter 1 Understanding Agents](docs/en/part01/chapter01.md) | Break down how models, tools, and feedback form a continuous Agent Loop, and build a Travel Assistant from scratch | [Travel Assistant Starter](code/chapter01/README.md) |
| [Chapter 2 Tools and Execution](docs/en/part01/chapter02.md) | Design an Agent Harness with fault recovery, integrating local tools, MCP servers, and on-demand Agent Skills | [Tools and Plugins](code/chapter02/README.md) |
| [Chapter 3 Understanding Context](docs/en/part01/chapter03.md) | Implement multi-turn state, token budgets, and compression with source lookup, and analyze KV & prefix caching | [Context Management](code/chapter03/README.md) |
| [Chapter 4 Knowledge and Memory](docs/en/part01/chapter04.md) | Combine hybrid RAG retrieval and reranking with cross-session preference memory for grounded, evolving answers | [Retrieval and Memory](code/chapter04/README.md) |

</details>

<details open>
<summary><strong>Part II: System Design and Practice</strong></summary>

Once you have the shared foundation, pick any chapter according to your interests. See the [Part II Guide](docs/en/part02/introduction.md) for study and practice advice.

| Chapter | Core Content | Theme Project |
| --- | --- | --- |
| [Chapter 5 Agent Memory](docs/en/part02/chapter05.md) | Build a Personal Agent with long-term memory, temporal versioning, original-text lookup, and memory-writer fine-tuning | [Feya Personal Assistant](code/chapter05/README.md) |
| [Chapter 6 Multi-Agent Collaboration](docs/en/part02/chapter06.md) | Coordinate storyboard, production, review, and audio agents into an automated short-film workflow | [Gudang's Kitchen](code/chapter06/README.md) |
| [Chapter 7 Self-Evolving Agents](docs/en/part02/chapter07.md) | Build an interactive agent-town game where agents accumulate experience and evolve skills across resident tasks | [Lantern Town](code/chapter07/README.md) |
| [Chapter 8 Agentic RL](docs/en/part02/chapter08.md) | Go from a calculator GRPO loop to a simulated returns environment, training decision policies with GiGPO | [E-Commerce After-Sales Assistant](code/chapter08/README.md) |
| [Chapter 9 Embodied Agents](docs/en/part02/chapter09.md) | Drive a simulated dual-arm robot to plate meal combos with VLA, covering multi-view perception, imitation, and closed-loop control | [Robot Snack Shop](code/chapter09/README.md) |
| [Chapter 10 Agent Infra](docs/en/part02/chapter10.md) | Dissect a browser-visible sandboxed computer covering isolation, durable execution, scheduling, and runtime budgets | [Agent Workbench](code/chapter10/README.md) |

</details>

### Companion Code and Experiments

The manuscript and companion code are organized separately so each chapter can be configured and run independently. See the [Companion Code Guide](docs/en/guide/code.md) for full details.

- **Local Execution**: Open the target chapter folder and follow its `README.md` to set up the environment. For chapters requiring shared datasets or assets, download and unpack the unified resource bundle once following [`resources/下载与放置.md`](resources/下载与放置.md).
- **Cloud Execution (Recommended for GPU Chapters)**: Use the [AutoDL Community Image](https://www.autodl.art/i/datawhalechina/how-agentic/how-agentic-lab-v1.0.1), which pre-packages CPU/API environments, GPU environments for Chapters 5, 8, and 9, and shared assets. See the [AutoDL Environment Guide](deployment/autodl/README.md) for setup instructions, and [AMD Compute Support](deployment/amd/README_EN.md) for AMD Radeon Cloud GPU instances, public template launch, and free Token Factory APIs.
- **Community Study Tool**: A zero-setup visual learning aid maintained by community contributors. Open the [interactive web demo](https://liu567may.github.io/How-Agentic-Companion/) to step through agent execution alongside live data and source code right in your browser, with source files hosted in the [companion repository](https://github.com/Liu567MAY/How-Agentic-Companion).

### PDF Download

***This How-Agentic PDF handbook is completely open-source and free. To prevent unauthorized reselling with third-party watermarks, we have included an unobtrusive Datawhale open-source watermark. Thank you for understanding!***

> *How-Agentic PDF: [V1.0.0](https://github.com/datawhalechina/how-agentic/releases/tag/V1.0.0) is now available (2026-12-09). [English PDF](https://github.com/datawhalechina/how-agentic/releases/download/V1.0.0/How-Agentic-EN-V1.0.0-20261209.pdf) | [Chinese PDF](https://github.com/datawhalechina/how-agentic/releases/download/V1.0.0/How-Agentic-V1.0.0-20261209.pdf).*
>
> *How-Agentic PDF Mirror (China): [https://www.datawhale.cn/learn/summary/449](https://www.datawhale.cn/learn/summary/449)*

## 💡 How to Study

This project balances conceptual clarity with engineering practice. Reading this handbook does not require a deep background in model training or prior familiarity with any specific agent framework. Basic Python syntax, a general understanding of large language models, and the habit of using AI tools to read code and debug are all you need to get started. Beginners and readers interested in agents can start directly with Chapter 1. Developers who have already built agent applications can jump straight to specific mechanisms via the table of contents. Students, graduate researchers, and engineers aiming for deeper system design can pick any track in Part II after completing Part I.

The handbook is organized into two parts:

- **Part I: Agent Fundamentals.** Built around a progressively evolving Travel Assistant, this part takes you from scratch through the Agent Loop, Agent Harness and tool integration, context management, cache reuse, and RAG with memory — giving you a solid foundation for understanding and designing any agent system.
- **Part II: System Design and Practice.** Focused on six active areas — memory, multi-agent collaboration, self-evolution, Agentic RL, embodied agents, and Agent Infra — each track pairs a full theme project with focused experiments so you gain architectural intuition, hands-on reproduction experience, and judgment on system trade-offs.

For hands-on practice, the `code/` directory provides complete runnable implementations alongside companion cloud images. Whenever you hit friction setting up environments, reading source code, or troubleshooting errors, we strongly encourage leaning on AI tools to assist. As a continuously evolving open-source handbook, questions are always welcome in GitHub Issues, and we welcome PRs sharing your insights and improvements to co-create this project together!

## 🙏 Contributors

As a continuously evolving open-source handbook, we welcome every learner and builder to get involved:

- If you run into errata, code bugs, or study questions, feel free to open a [GitHub Issue](https://github.com/datawhalechina/how-agentic/issues/new/choose) referencing the specific section for feedback and discussion.
- If you want to present your own paper, share a method reproduction, or pioneer an uncovered research direction, submit a [Content Co-Creation Proposal](https://github.com/datawhalechina/how-agentic/issues/new?template=03-co-creation.yml) to help enrich Part II!

See the [Part II Guide](docs/en/part02/introduction.md) and [Contributing Guide](CONTRIBUTING.md) for submission conventions and details.

### 🧩 Community Contributors

- [Guoyi Liu - Content Contributor](https://github.com/Liu567MAY) (Nanjing Vocational University of Industry Technology, Community Study Tool)

### 🌍 Translations

- 🇹🇷 **Turkish (Türkçe)** — [Translation in progress](https://github.com/datawhalechina/how-agentic/issues/15)

### Special Thanks

Finally, we extend our sincere thanks to the following organizations and partners for their generous support (in no particular order):

<div class="table-scroll">
<table class="supporters" width="100%">
  <tr>
    <td width="25%" align="center" valign="top">
      <a href="https://www.datawhale.cn/"><img src="docs/assets/supporters/datawhale.svg" alt="Datawhale Logo" width="180" height="72"></a>
      <p><strong>Datawhale</strong></p>
      <p>Open-source community ecosystem</p>
    </td>
    <td width="25%" align="center" valign="top">
      <a href="https://www.tup.tsinghua.edu.cn/"><img src="docs/assets/supporters/tsinghua-press.svg" alt="Tsinghua University Press Logo" width="180" height="72"></a>
      <p><strong>Tsinghua University Press</strong></p>
      <p>Publishing support</p>
    </td>
    <td width="25%" align="center" valign="top">
      <a href="https://www.autodl.com/"><img src="docs/assets/supporters/autodl.svg" alt="AutoDL Logo" width="180" height="72"></a>
      <p><strong>AutoDL</strong></p>
      <p>Compute infrastructure support</p>
    </td>
    <td width="25%" align="center" valign="top">
      <a href="https://www.amd.com/"><img src="docs/assets/supporters/aup.svg" alt="AMD University Program (AUP) Logo" width="180" height="72"></a>
      <p><strong>AMD AUP</strong></p>
      <p>Compute infrastructure support</p>
    </td>
  </tr>
</table>
</div>

- Thanks to [@Sm1les](https://github.com/Sm1les) and [@Kichi](https://github.com/isaacahahah) for their guidance and support
- If you spot any errors or unclear passages, please open an Issue to let us know
- Thank you to every developer who contributes to this project ❤️

<div align="center">
  <a href="https://github.com/datawhalechina/how-agentic/graphs/contributors"><img src="https://avatars.githubusercontent.com/u/88936287?v=4" alt="Contributor jjyaoao" width="64" height="64"></a>
</div>

## 🎓 Citation

If How-Agentic helps your research or engineering work, feel free to cite it:

```bibtex
@misc{how_agentic2026,
  title  = {How-Agentic: Designing an AI Agent from Scratch},
  author = {Sizhou Chen},
  year   = {2026},
  url    = {https://github.com/datawhalechina/how-agentic},
  note   = {GitHub repository}
}
```

## 📜 License

This work is licensed under the [Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International License (CC BY-NC-SA 4.0)](LICENSE). See also the [official license summary](https://creativecommons.org/licenses/by-nc-sa/4.0/).

Third-party code, data, images, and other materials referenced or included in this repository remain subject to their respective original licenses and attribution requirements. This project's license statement does not replace those original licenses.

---

<div align="center">
  <p><strong>🐋 How-Agentic - Designing an AI Agent from Scratch</strong></p>
  <p><em>From Fundamentals to Agent Design and Research</em></p>
</div>
